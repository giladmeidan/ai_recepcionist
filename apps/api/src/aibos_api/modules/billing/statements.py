"""The statement preview and the period close (T455, ADR-040; plan rows B4 and B5).

ONE INPUTS BUILDER, TWO CALLERS. The owner's preview and the close both build the same
`rate()` inputs from the same reads (`_computed`): the subscription's items that touch
the period, the usage the ledger holds for it, the pending adjustments and, in period 0,
the trial. The preview rates the period that holds the database's clock now and writes
nothing; the close rates the oldest period without a statement and stores it.

THE CLOSE (`close_period`), one job-principal transaction, `now` passed in (the handler
reads the database's clock, a test passes its own):

1. Lock the live subscription's row (`for update`). Two runs of one business wait on it;
   the unique `(business, subscription, period number)` is the second line.
2. Not yet due (`next_close_at` in the future), or the period has not ended: write
nothing
   but `next_close_at` (the end of that period). A canceled subscription is never read
   here, and never due.
3. Ended: read the usage by `recorded_at` in `[period.start, period.end)`, so a row at
   `period.end` is the next period's and a late event is counted when it was recorded,
   never in a closed period; read every pending adjustment; `rate()`; insert the
   statement, its lines, the carry-forward credit (a new pending adjustment, the credit
   that did not fit under the net), `next_close_at` (the end of the next period) and ONE
   audit event, all in this transaction, so a failure leaves no half statement.
4. A failure of the compute or the store (a `RatingError`, or a database error of the
   insert) is not a crash: it is rolled back to a savepoint, one
   `billing_period.close_failed` event (`reason` `not_rateable` or `error`), and
   `next_close_at` an hour later; the job succeeds (a retry storm cannot help a catalog
   that lost a price, nor a bound the data broke).

ONE PERIOD PER RUN (decision D4): a business many periods behind is closed one period
per tick, oldest first.

TRIAL (decision D5). In period 0, `[period.start, trial_ends_at)` is the trial: its days
are not billed (the items start at its end) and its usage is counted apart
(`trial_usage`); the paid usage window starts at its end. A trial that does not end at a
local midnight of a day inside period 0 cannot be rated.

RECONCILIATION (T453's residual). The caller may pass `sources`, a reader of what the
period's writers hold (the confirmed bookings and the parts sent): `billing` imports no
`tools` or `channels`, so the worker supplies it. The close checks that each of those
ids has its row in the ledger, and reports the counts of the missing in the closed event
and a warning log. It never writes usage: a miss is for a person to look at.

KNOWN RESIDUAL (ADR-040): a usage row whose transaction began before `period.end` but
committed after the close read the ledger is not in the statement (its `recorded_at` is
the transaction's start, which is before the end). It is never billed and never flagged:
once committed it is "found" by the reconciliation (which looks at any time) and its
`recorded_at` keeps it out of the next period's window too. A turn is not reconciled at
all. A settle margin (close a while after the end) is a later decision (BEFORE_PILOT).
"""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Final, Literal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.audit.service import AuditAction, AuditTarget, record
from aibos_api.modules.billing.adjustments import (
    Pending,
    carry_forward,
    pending_adjustments,
)
from aibos_api.modules.billing.catalog import Catalog, load_catalog
from aibos_api.modules.billing.charges import held_by_amounts
from aibos_api.modules.billing.periods import Period, period_number
from aibos_api.modules.billing.rating import (
    LineKind,
    PinnedItem,
    RatingError,
    StatementDraft,
    Trial,
    included_units,
    rate,
)
from aibos_api.modules.billing.subscriptions import (
    Item,
    Status,
    Subscription,
    TransitionRefused,
    current_period,
    items_overlapping,
    lock_live,
    read_live,
    set_next_close,
    transition,
    zone_of,
)
from aibos_api.modules.billing.usage import (
    BOOKING_CONFIRMED,
    SOURCE_BOOKING,
    SOURCE_CHANNEL_MESSAGE,
    WHATSAPP_OUTBOUND_PART,
    usage_totals,
)

__all__ = [
    "RETRY_AFTER",
    "STATEMENTS_SHOWN",
    "CloseResult",
    "Computed",
    "PeriodSources",
    "StatementLine",
    "StatementRow",
    "Windows",
    "close_period",
    "close_period_now",
    "due_businesses",
    "list_statements",
    "period_windows",
    "pinned_items",
    "preview",
]

# After a period that could not be rated, the close waits this long before it tries
# again.
RETRY_AFTER: Final = timedelta(hours=1)
STATEMENTS_SHOWN: Final = 24
_CHUNK = 5000

_log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class PeriodSources:
    """The ids the writers hold for a period: the booking keys confirmed in it and the
    ids of the parts sent in it (the ledger's `source_id` of each)."""

    booking_keys: Sequence[str]
    part_ids: Sequence[str]


# What the worker supplies: the reader of a period's sources (`tools` and `channels`).
SourcesReader = Callable[
    [AsyncSession, uuid.UUID, datetime, datetime], Awaitable[PeriodSources]
]


@dataclass(frozen=True, slots=True)
class Computed:
    """One period rated: what `rate()` was given and what it returned."""

    subscription: Subscription
    period: Period
    catalog_version: int
    usage: dict[str, int]  # in the paid window
    trial_usage: dict[str, int]  # in the trial window (period 0), else empty
    trial_end_day: date | None
    adjustments: tuple[Pending, ...]
    draft: StatementDraft
    included: dict[str, int]  # the allowance per metric over the billed days


@dataclass(frozen=True, slots=True)
class Windows:
    """The usage of one period split as it is billed: `usage` in the paid window, the
    trial's apart (period 0 only), and the allowance over the billed days."""

    usage: dict[str, int]
    trial_usage: dict[str, int]
    trial_end_day: date | None
    trial: Trial | None
    included: dict[str, int]


async def period_windows(
    session: AsyncSession,
    subscription: Subscription,
    period: Period,
    pinned: Sequence[PinnedItem],
    catalog: Catalog,
) -> Windows:
    """What the engine counts for `period`: the preview, the close AND the usage card
    all read it, so the screen cannot say one thing and the bill another. Raises
    `RatingError` for what cannot be rated (a trial that does not end at a local
    midnight, a price the catalog lost)."""
    business_id = subscription.business_id
    trial: Trial | None = None
    trial_usage: dict[str, int] = {}
    trial_end_day: date | None = None
    paid_from = period.start
    if period.number == 0 and subscription.trial_ends_at is not None:
        ends = subscription.trial_ends_at
        local = ends.astimezone(await zone_of(session, business_id))
        if local.time() != time(0):
            raise RatingError("the trial does not end at a local midnight")
        trial_end_day = local.date()
        trial_usage = await usage_totals(session, business_id, period.start, ends)
        trial = Trial(trial_end_day, trial_usage)
        paid_from = ends
    usage = await usage_totals(
        session, business_id, paid_from, max(paid_from, period.end)
    )
    return Windows(
        usage,
        trial_usage,
        trial_end_day,
        trial,
        included_units(catalog, period, pinned, trial_end_day),
    )


def pinned_items(items: Sequence[Item]) -> list[PinnedItem]:
    return [
        PinnedItem(i.price_id, i.quantity, i.active_from, i.active_to) for i in items
    ]


async def _computed(
    session: AsyncSession,
    subscription: Subscription,
    period: Period,
    adjustments: Sequence[Pending],
    catalog: Catalog,
) -> Computed:
    """Rate `period`. Raises `RatingError` for what cannot be rated."""
    pinned = pinned_items(await items_overlapping(session, subscription, period))
    windows = await period_windows(session, subscription, period, pinned, catalog)
    draft = rate(
        catalog,
        period,
        pinned,
        windows.usage,
        [p.adjustment for p in adjustments],
        windows.trial,
    )
    for pending in adjustments:
        if pending.currency is not None and pending.currency != draft.net.currency:
            raise RatingError("a credit is not in the subscription's currency")
    return Computed(
        subscription,
        period,
        catalog.version,
        windows.usage,
        windows.trial_usage,
        windows.trial_end_day,
        tuple(adjustments),
        draft,
        windows.included,
    )


async def preview(
    session: AsyncSession, business_id: uuid.UUID, now: datetime
) -> Computed | None:
    """What the current period would cost with the usage so far, or None when the
    business has no live subscription. Reads only. Raises `RatingError`."""
    live = await read_live(session, business_id)
    if live is None:
        return None
    subscription, _ = live
    period = await current_period(session, subscription, now)
    return await _computed(
        session,
        subscription,
        period,
        await pending_adjustments(session, business_id),
        load_catalog(),
    )


async def due_businesses(session: AsyncSession, limit: int = 1000) -> list[uuid.UUID]:
    """The ids of the businesses whose oldest unclosed period has ended, oldest first,
    at most `limit` (1 to 1000): `private.billing_due_businesses`, which only the
    worker's login (`aibos_worker`) executes (T043). The one call that crosses
    businesses; it returns ids and nothing else."""
    rows = (
        await session.execute(
            text("select business_id from private.billing_due_businesses(:max)"),
            {"max": limit},
        )
    ).scalars()
    return list(rows)


@dataclass(frozen=True, slots=True)
class CloseResult:
    """What one run did. `outcome`: `closed` (a statement was written), `not_ended` (the
    period is still running: only `next_close_at` was set), `waiting` (not due yet: a
    retry's hour, or a duplicate run), `failed` (could not be rated),
    `no_subscription`."""

    outcome: Literal["closed", "not_ended", "waiting", "failed", "no_subscription"]
    statement_id: uuid.UUID | None = None
    period_number: int | None = None
    missing_bookings: int = 0
    missing_parts: int = 0
    reconciled: bool = False


async def _missing(
    session: AsyncSession,
    business_id: uuid.UUID,
    metric: str,
    kind: str,
    ids: Sequence[str],
) -> int:
    """How many of `ids` have no ledger row of this metric and source kind (at any
    time: a row recorded after the period ended still is the event's)."""
    found = 0
    for start in range(0, len(ids), _CHUNK):
        chunk = list(ids[start : start + _CHUNK])
        found += int(
            (
                await session.execute(
                    text(
                        "select count(*) from public.usage_events "
                        "where business_id = :b and metric = :metric "
                        "and source_kind = :kind and source_id = any(:ids)"
                    ),
                    {"b": business_id, "metric": metric, "kind": kind, "ids": chunk},
                )
            ).scalar_one()
        )
    return len(ids) - found


_INSERT_STATEMENT = text(
    "insert into public.billing_statements (business_id, subscription_id, "
    "period_number, period_first_day, period_end_day, period_days, period_start, "
    "period_end, catalog_version, currency, net_minor, vat_minor, gross_minor, "
    "vat_basis_points, carry_forward_minor, limits_exceeded, usage, trial_usage, "
    "trial_end_day, adjustment_ids, fingerprint) values (:b, :s, :n, :first, :end_day, "
    ":days, :start, :end, :version, :currency, :net, :vat, :gross, :vat_bp, :carry, "
    "cast(:limits as text[]), cast(:usage as jsonb), cast(:trial_usage as jsonb), "
    ":trial_end, cast(:adjustments as uuid[]), :fingerprint) returning id"
)
_INSERT_LINE = text(
    "insert into public.billing_statement_lines (business_id, statement_id, position, "
    "kind, price_id, metric, quantity, amount_minor, currency, reason) values "
    "(:b, :statement, :position, :kind, :price, :metric, :quantity, :amount, "
    ":currency, :reason)"
)


async def _store(
    session: AsyncSession, computed: Computed
) -> tuple[uuid.UUID, uuid.UUID | None]:
    """Insert the statement, its lines and the carry-forward credit. Returns the
    statement's id and the carry-forward adjustment's, if any."""
    sub, period, draft = computed.subscription, computed.period, computed.draft
    statement_id = (
        await session.execute(
            _INSERT_STATEMENT,
            {
                "b": sub.business_id,
                "s": sub.id,
                "n": period.number,
                "first": period.first_day,
                "end_day": period.end_day,
                "days": period.days,
                "start": period.start,
                "end": period.end,
                "version": computed.catalog_version,
                "currency": draft.net.currency,
                "net": draft.net.minor,
                "vat": draft.vat.minor,
                "gross": draft.gross.minor,
                "vat_bp": draft.vat_basis_points,
                "carry": draft.carry_forward.minor,
                "limits": list(draft.limits_exceeded),
                "usage": json.dumps(computed.usage, sort_keys=True),
                "trial_usage": json.dumps(computed.trial_usage, sort_keys=True),
                "trial_end": computed.trial_end_day,
                "adjustments": [p.id for p in computed.adjustments],
                "fingerprint": draft.fingerprint,
            },
        )
    ).scalar_one()
    if draft.lines:
        await session.execute(
            _INSERT_LINE,
            [
                {
                    "b": sub.business_id,
                    "statement": statement_id,
                    "position": position,
                    "kind": line.kind.value,
                    "price": line.price_id,
                    "metric": line.metric,
                    "quantity": line.quantity,
                    "amount": line.amount.minor,
                    "currency": line.amount.currency,
                    "reason": line.reason,
                }
                for position, line in enumerate(draft.lines, start=1)
            ],
        )
    carried: uuid.UUID | None = None
    if draft.carry_forward.minor > 0:
        carried = await carry_forward(
            session, sub.business_id, draft.carry_forward.minor, draft.net.currency
        )
    assert isinstance(statement_id, uuid.UUID)
    return statement_id, carried


async def _after_close(
    session: AsyncSession,
    subscription: Subscription,
    computed: Computed,
    statement_id: uuid.UUID,
    number: int,
    now: datetime,
) -> None:
    """What the close does beside the statement for the charge (T457, ADR-041): the end
    of period 0 ends the trial (`trialing` to `active`), a statement with an amount
    makes the business due for collection (no later than now), and an unusual bill (the
    usage charges above the plan's own, `held_by_amounts`) is held: one event, nothing
    due, until an operator releases it."""
    business_id = subscription.business_id
    if number == 0 and subscription.status is Status.TRIALING:
        try:
            await transition(session, subscription, Status.ACTIVE, "trial_ended")
        except TransitionRefused:
            pass  # canceled in between: nothing to end
    draft = computed.draft
    if draft.gross.minor <= 0:
        return
    over = sum(
        line.amount.minor
        for line in draft.lines
        if line.kind in (LineKind.OVERAGE, LineKind.TRIAL_OVERAGE)
    )
    base = sum(
        line.amount.minor
        for line in draft.lines
        if line.kind in (LineKind.BASE, LineKind.PRORATION)
    )
    if held_by_amounts(over, base):
        await record(
            session,
            business_id=business_id,
            action=AuditAction.BILLING_STATEMENT_HELD,
            target_type=AuditTarget.BILLING_STATEMENT,
            target_id=statement_id,
            payload={"period": number, "overage_minor": over, "base_minor": base},
        )
        return
    await session.execute(
        text(
            "update public.billing_subscriptions set next_collect_at = :now "
            "where business_id = :b and id = :id "
            "and (next_collect_at is null or next_collect_at > :now)"
        ),
        {"now": now, "b": business_id, "id": subscription.id},
    )


async def close_period(
    session: AsyncSession,
    business_id: uuid.UUID,
    now: datetime,
    *,
    sources: SourcesReader | None = None,
) -> CloseResult:
    """Close the business's oldest unclosed period if it has ended at `now` (the
    database's clock, passed in). The session is the job principal's, in a transaction
    the caller commits. See the module docstring."""
    if now.tzinfo is None:
        raise ValueError("now is an aware instant")
    locked = await lock_live(session, business_id)
    if locked is None:
        return CloseResult("no_subscription")
    subscription, next_close = locked
    if next_close is not None and now < next_close:
        return CloseResult("waiting")
    last = (
        await session.execute(
            text(
                "select max(period_number) from public.billing_statements "
                "where business_id = :b and subscription_id = :s"
            ),
            {"b": business_id, "s": subscription.id},
        )
    ).scalar_one()
    number = 0 if last is None else last + 1
    zone = await zone_of(session, business_id)
    period = period_number(subscription.anchor_date, subscription.cycle, number, zone)
    if now < period.end:
        await set_next_close(session, subscription, period.end)
        return CloseResult("not_ended", period_number=number)
    pending = await pending_adjustments(session, business_id)
    try:
        # A savepoint around everything that can fail: a database error of the store (a
        # line over a bound, a document too large) rolls back to here and the
        # transaction stays usable to say so and to wait.
        async with session.begin_nested():
            computed = await _computed(
                session, subscription, period, pending, load_catalog()
            )
            statement_id, _ = await _store(session, computed)
    except Exception as error:  # noqa: BLE001 - any failure is the same one-hour wait
        reason = "not_rateable" if isinstance(error, RatingError) else "error"
        _log.warning(
            "a billing period could not be closed",
            extra={
                "fields": {
                    "business_id": str(business_id),
                    "period": number,
                    "error": type(error).__name__,
                }
            },
        )
        await record(
            session,
            business_id=business_id,
            action=AuditAction.BILLING_PERIOD_CLOSE_FAILED,
            target_type=AuditTarget.BILLING_SUBSCRIPTION,
            target_id=subscription.id,
            payload={"period": number, "reason": reason},
        )
        await set_next_close(session, subscription, now + RETRY_AFTER)
        return CloseResult("failed", period_number=number)
    await set_next_close(
        session,
        subscription,
        period_number(
            subscription.anchor_date, subscription.cycle, number + 1, zone
        ).end,
    )
    await _after_close(session, subscription, computed, statement_id, number, now)
    missing_bookings = missing_parts = 0
    reconciled = False
    if sources is not None:
        try:
            # A savepoint: a database error of the check must not abort the close.
            async with session.begin_nested():
                found = await sources(session, business_id, period.start, period.end)
                missing_bookings = await _missing(
                    session,
                    business_id,
                    BOOKING_CONFIRMED,
                    SOURCE_BOOKING,
                    found.booking_keys,
                )
                missing_parts = await _missing(
                    session,
                    business_id,
                    WHATSAPP_OUTBOUND_PART,
                    SOURCE_CHANNEL_MESSAGE,
                    found.part_ids,
                )
                reconciled = True
        except Exception as error:  # noqa: BLE001 - a failed check never undoes the close
            missing_bookings = missing_parts = 0
            _log.error(
                "a billing period's usage could not be reconciled",
                extra={
                    "fields": {
                        "business_id": str(business_id),
                        "period": number,
                        "error": type(error).__name__,
                    }
                },
            )
        if missing_bookings or missing_parts:
            _log.warning(
                "usage is missing from the ledger",
                extra={
                    "fields": {
                        "business_id": str(business_id),
                        "period": number,
                        "missing_bookings": missing_bookings,
                        "missing_parts": missing_parts,
                    }
                },
            )
    draft = computed.draft
    await record(
        session,
        business_id=business_id,
        action=AuditAction.BILLING_PERIOD_CLOSED,
        target_type=AuditTarget.BILLING_STATEMENT,
        target_id=statement_id,
        payload={
            "period": number,
            "currency": draft.net.currency,
            "gross_minor": draft.gross.minor,
            "carry_minor": draft.carry_forward.minor,
            "adjustments": len(computed.adjustments),
            "missing_bookings": missing_bookings,
            "missing_parts": missing_parts,
            "reconciled": reconciled,
        },
    )
    return CloseResult(
        "closed",
        statement_id,
        number,
        missing_bookings,
        missing_parts,
        reconciled,
    )


async def close_period_now(
    session: AsyncSession,
    business_id: uuid.UUID,
    *,
    sources: SourcesReader | None = None,
) -> CloseResult:
    """`close_period` at the database's clock (the job handler's call: the instant is
    read in the close's own transaction, never from the worker machine)."""
    now: datetime = (await session.execute(text("select now()"))).scalar_one()
    return await close_period(session, business_id, now, sources=sources)


@dataclass(frozen=True, slots=True)
class StatementLine:
    position: int
    kind: LineKind
    price_id: str | None
    metric: str | None
    quantity: int
    amount_minor: int
    currency: str
    reason: str | None


@dataclass(frozen=True, slots=True)
class StatementRow:
    id: uuid.UUID
    period_number: int
    period_first_day: date
    period_end_day: date
    period_start: datetime
    period_end: datetime
    currency: str
    net_minor: int
    vat_minor: int
    gross_minor: int
    vat_basis_points: int
    carry_forward_minor: int
    limits_exceeded: list[str]
    usage: Mapping[str, int]
    trial_usage: Mapping[str, int]
    trial_end_day: date | None
    created_at: datetime
    lines: list[StatementLine]


async def list_statements(
    session: AsyncSession, business_id: uuid.UUID, limit: int = STATEMENTS_SHOWN
) -> list[StatementRow]:
    """The business's closed statements, newest first, at most `limit`, with their
    lines. A user's session sees them only as an owner or administrator (RLS)."""
    rows = (
        await session.execute(
            text(
                "select id, period_number, period_first_day, period_end_day, "
                "period_start, period_end, currency, net_minor, vat_minor, "
                "gross_minor, vat_basis_points, carry_forward_minor, limits_exceeded, "
                "usage, trial_usage, trial_end_day, created_at "
                "from public.billing_statements "
                "where business_id = :b order by period_first_day desc, "
                "created_at desc, id limit :limit"
            ),
            {"b": business_id, "limit": limit},
        )
    ).all()
    lines: dict[uuid.UUID, list[StatementLine]] = {row[0]: [] for row in rows}
    if lines:
        for r in (
            await session.execute(
                text(
                    "select statement_id, position, kind, price_id, metric, "
                    "quantity, amount_minor, currency, reason "
                    "from public.billing_statement_lines "
                    "where business_id = :b and statement_id = any(:ids) "
                    "order by statement_id, position"
                ),
                {"b": business_id, "ids": list(lines)},
            )
        ).all():
            position, kind, price_id, metric, quantity, amount, currency, reason = (
                tuple(r)[1:]
            )
            lines[r[0]].append(
                StatementLine(
                    position,
                    LineKind(kind),
                    price_id,
                    metric,
                    quantity,
                    amount,
                    currency,
                    reason,
                )
            )
    out: list[StatementRow] = []
    for row in rows:
        (
            id_,
            number,
            first_day,
            end_day,
            start,
            end,
            currency,
            net,
            vat,
            gross,
            vat_bp,
            carry,
            limits,
            usage,
            trial_usage,
            trial_end,
            created,
        ) = tuple(row)
        out.append(
            StatementRow(
                id_,
                number,
                first_day,
                end_day,
                start,
                end,
                currency,
                net,
                vat,
                gross,
                vat_bp,
                carry,
                list(limits),
                dict(usage),
                dict(trial_usage),
                trial_end,
                created,
                lines[id_],
            )
        )
    return out
