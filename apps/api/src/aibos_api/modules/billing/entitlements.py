"""What the plan would limit: one read, then a pure decision (T458, ADR-038 note,
`docs/plan/billing-foundation-plan.md` 3.8, billing row B6c).

IN SHADOW ONLY, so far. `channels/turn.py` asks `would_limit_each` ONCE, when the job
has delivered its last reply, and writes one audit record for each yes
(`record_would_limit`). Nothing here stops, shortens or delays anything; `enforce` is
its own row and the owner's yes (the setting refuses it).

LIMITED (the owner, 2026-12-16), the first reason that applies:

1. `no_subscription`: the business has no live subscription (none, or canceled).
2. `suspended`: the subscription is suspended (dunning ran out, T457).
3. `feature_not_included`: no item active TODAY (local date, the business's zone) gives
   the feature the event needs (`receptionist.whatsapp` for a turn,
   `receptionist.booking` for a booking).
4. `allowance_used`: with the event counted, the metric is in
   `rate(...).limits_exceeded`, that is, used past an allowance that no active item
   sells overage for.

NOT limited, whatever the status: `trialing`, `active` and `past_due` (a late payment is
dunning's business, ADR-041, not a reason to stop answering); use past an allowance that
has an overage price (it is billed: an `overage` line); a trial's use past
`trial_included` (a `trial_overage` line) and a trial with none set (free). There is
no second copy of the allowance arithmetic: the decision calls `rating.rate` on the
inputs the preview and the close read (`statements.period_windows`), and what is left of
a trial is `rating.trial_free_units`, the function the `trial_overage` lines are made
from, so the screen, the bill and the limit cannot disagree.

ONE READ, THEN A PURE DECISION. `read_facts` reads the subscription, the items that
touch the period and `period_windows` (the usage in the paid window, the trial's apart,
the allowance), all as the job principal in the caller's transaction, and returns
`Facts`. `decide` and `left` take only `Facts` and the catalog: no database, no clock.
A suspended subscription's usage is not read (nothing needs it).

`counted`: True (the default) when the event is already in the ledger (a turn is written
in the transaction of its reply, a booking with its row), False when it is not yet, and
its quantity is added before deciding (for the `enforce` row, which asks first).
`later`: how many units of the same metric were counted AFTER this event, taken off
first, so the k-th of n bookings made in one turn is judged by the count at that booking
and not at the turn's end (`would_limit_each`: one read for all of them).

THE OWNER'S OWN TOOLS ARE NEVER LIMITED: the playground and a simulation
(`OWNER_CHANNELS`) get no verdict, as `usage.record_chat_usage` records nothing for
them.

A FAULT RAISES (`RatingError` for a lost price or a trial that cannot be rated, a
database error): the caller's rule, not this file's, is to swallow it
(`channels/turn.py`).

THE RECORD carries codes, ids and counts and nothing a person said or is: no phone, no
contact id, no user id, no name, no text (the audit payload rule, `audit/service.py`).
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from typing import Final, Literal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.audit.service import AuditAction, AuditTarget, record
from aibos_api.modules.billing.catalog import Catalog, load_catalog
from aibos_api.modules.billing.periods import Period
from aibos_api.modules.billing.rating import (
    PinnedItem,
    RatingError,
    Trial,
    rate,
    trial_free_units,
)
from aibos_api.modules.billing.statements import Windows, period_windows, pinned_items
from aibos_api.modules.billing.subscriptions import (
    NoSubscription,
    Status,
    current_period,
    items_overlapping,
    read_live,
    zone_of,
)
from aibos_api.modules.billing.usage import (
    BOOKING_CONFIRMED,
    OWNER_CHANNELS,
    RECEPTIONIST_TURN,
)

__all__ = [
    "FEATURE_BOOKING",
    "FEATURE_WHATSAPP",
    "PAYLOAD_KEYS",
    "Facts",
    "Reason",
    "Verdict",
    "allowance_left",
    "decide",
    "left",
    "read_facts",
    "record_would_limit",
    "would_limit",
    "would_limit_each",
]

# The catalog's two features, as a turn and a booking need them.
FEATURE_WHATSAPP: Final = "receptionist.whatsapp"
FEATURE_BOOKING: Final = "receptionist.booking"

# What a record's payload holds, exactly (the privacy test pins the keys).
PAYLOAD_KEYS: Final = (
    "event",
    "reason",
    "metric",
    "status",
    "used",
    "included",
    "period",
    "conversation_id",
)

type Event = Literal["turn", "booking"]
# What an event is counted as, per record kind (the catalog's metric of each).
EVENT_METRIC: Final[Mapping[Event, str]] = {
    "turn": RECEPTIONIST_TURN,
    "booking": BOOKING_CONFIRMED,
}
EVENT_FEATURE: Final[Mapping[Event, str]] = {
    "turn": FEATURE_WHATSAPP,
    "booking": FEATURE_BOOKING,
}


class Reason(StrEnum):
    NO_SUBSCRIPTION = "no_subscription"
    SUSPENDED = "suspended"
    FEATURE_NOT_INCLUDED = "feature_not_included"
    ALLOWANCE_USED = "allowance_used"


@dataclass(frozen=True, slots=True)
class Facts:
    """Everything the decision reads. `status` None: no live subscription (then nothing
    else is set). `windows` is None when it was not read (a suspended subscription);
    `in_trial`: the instant asked about is inside period 0's trial."""

    status: Status | None
    period: Period | None
    today: date | None
    items: tuple[PinnedItem, ...]
    windows: Windows | None
    in_trial: bool


@dataclass(frozen=True, slots=True)
class Verdict:
    """A limit, and what it was measured by. `status` is the subscription's, or `none`;
    `used` the metric's units in the window the instant is in (the event counted), None
    when no window was read; `included` the allowance, only for `allowance_used`;
    `period` the billing period's number, None with no subscription."""

    reason: Reason
    metric: str
    status: str
    used: int | None
    included: int | None
    period: int | None


_NONE_FACTS = Facts(None, None, None, (), None, False)


async def read_facts(
    session: AsyncSession, business_id: uuid.UUID, now: datetime
) -> Facts:
    """The one read. Raises `RatingError` for what cannot be rated (a price the catalog
    lost, a trial that does not end at a local midnight) and whatever the database
    raises; it writes nothing."""
    live = await read_live(session, business_id)
    if live is None:
        return _NONE_FACTS
    subscription, _ = live
    period = await current_period(session, subscription, now)
    today = now.astimezone(await zone_of(session, business_id)).date()
    pinned = tuple(pinned_items(await items_overlapping(session, subscription, period)))
    in_trial = (
        period.number == 0
        and subscription.trial_ends_at is not None
        and now < subscription.trial_ends_at
    )
    windows: Windows | None = None
    # A suspended subscription is decided by its status alone, and one with no item in
    # the period cannot be rated (nothing to read the usage against): neither needs it.
    if subscription.status is not Status.SUSPENDED and pinned:
        windows = await period_windows(
            session, subscription, period, list(pinned), load_catalog()
        )
    return Facts(subscription.status, period, today, pinned, windows, in_trial)


def _active_today(item: PinnedItem, today: date) -> bool:
    return item.active_from <= today and (
        item.active_to is None or today < item.active_to
    )


def _used(facts: Facts, metric: str, shift: int) -> int | None:
    """The metric's units in the window the instant is in, moved by `shift` (never
    below zero: a ledger write that failed in its savepoint leaves fewer rows than
    events)."""
    windows = facts.windows
    if windows is None:
        return None
    base = windows.trial_usage if facts.in_trial else windows.usage
    return max(0, base.get(metric, 0) + shift)


def decide(
    facts: Facts,
    catalog: Catalog,
    *,
    feature: str,
    metric: str,
    counted: bool = True,
    quantity: int = 1,
    later: int = 0,
) -> Verdict | None:
    """The first reason the plan limits an event of `metric` that needs `feature`, or
    None. Pure. `counted` False adds `quantity` to the metric's use before deciding;
    `later` takes off the units counted after the event. Raises `RatingError` for
    inputs `rate` refuses."""
    shift = (0 if counted else quantity) - later
    status = "none" if facts.status is None else facts.status.value
    number = None if facts.period is None else facts.period.number

    def verdict(reason: Reason, included: int | None = None) -> Verdict:
        return Verdict(
            reason, metric, status, _used(facts, metric, shift), included, number
        )

    if facts.status is None or facts.status is Status.CANCELED:
        return Verdict(Reason.NO_SUBSCRIPTION, metric, status, None, None, None)
    if facts.status is Status.SUSPENDED:
        return verdict(Reason.SUSPENDED)
    assert facts.period is not None and facts.today is not None
    if not _has_feature_today(catalog, facts, feature):
        return verdict(Reason.FEATURE_NOT_INCLUDED)
    windows = facts.windows
    assert windows is not None  # a subscription with an item active today has items
    usage = dict(windows.usage)
    trial = windows.trial
    if shift and facts.in_trial and trial is not None:
        trial = Trial(
            trial.end_day,
            {**trial.usage, metric: max(0, trial.usage.get(metric, 0) + shift)},
        )
    elif shift:
        usage[metric] = max(0, usage.get(metric, 0) + shift)
    draft = rate(catalog, facts.period, list(facts.items), usage, (), trial)
    if metric in draft.limits_exceeded:
        return verdict(Reason.ALLOWANCE_USED, windows.included.get(metric, 0))
    return None


def _has_feature_today(catalog: Catalog, facts: Facts, feature: str) -> bool:
    assert facts.today is not None
    for item in facts.items:
        if not _active_today(item, facts.today):
            continue
        try:
            price = catalog.price(item.price_id)
        except KeyError:
            raise RatingError(f"price {item.price_id} is not in the catalog") from None
        if feature in price.features:
            return True
    return False


def left(facts: Facts, catalog: Catalog, metric: str) -> int | None:
    """Units of `metric` left in the window the instant is in: what the preview shows
    (`included - used`, below zero past it; in a trial, the trial's free threshold less
    the trial's use). None when it is unlimited (a trial that sets no threshold for it).
    Pure; raises `NoSubscription` with none to measure against."""
    windows = facts.windows
    if facts.status is None or facts.period is None or windows is None:
        raise NoSubscription("there is no allowance to measure")
    if facts.in_trial and windows.trial is not None:
        free = trial_free_units(catalog, facts.period, list(facts.items), windows.trial)
        if metric not in free:
            return None
        return free[metric] - windows.trial_usage.get(metric, 0)
    return windows.included.get(metric, 0) - windows.usage.get(metric, 0)


async def would_limit_each(
    session: AsyncSession,
    business_id: uuid.UUID,
    conversation_id: uuid.UUID,
    *,
    events: Sequence[Event],
    now: datetime,
) -> list[Verdict | None]:
    """The verdict for each of `events`, in order: the events one customer turn made,
    all already in the ledger. One read for all. Of several events of one metric, the
    k-th is judged by the count at that event (the ones after it taken off), so with an
    allowance of 2, one booking before and two in the turn, only the second is over.
    Each verdict is None when not limited, or when the conversation is not a customer's
    (not there, the owner's playground or a simulation). Nothing written; raises on a
    fault."""
    channel = (
        await session.execute(
            text(
                "select channel from public.conversations "
                "where business_id = :b and id = :c"
            ),
            {"b": business_id, "c": conversation_id},
        )
    ).scalar_one_or_none()
    if channel is None or channel in OWNER_CHANNELS:
        return [None] * len(events)
    facts = await read_facts(session, business_id, now)
    catalog = load_catalog()
    verdicts: list[Verdict | None] = []
    for index, event in enumerate(events):
        metric = EVENT_METRIC[event]
        later = sum(1 for other in events[index + 1 :] if EVENT_METRIC[other] == metric)
        verdicts.append(
            decide(
                facts,
                catalog,
                feature=EVENT_FEATURE[event],
                metric=metric,
                later=later,
            )
        )
    return verdicts


async def would_limit(
    session: AsyncSession,
    business_id: uuid.UUID,
    conversation_id: uuid.UUID,
    *,
    event: Event,
    now: datetime,
) -> Verdict | None:
    """The verdict for one customer event already in the ledger, or None (not limited,
    or not a customer's). One read, nothing written."""
    (verdict,) = await would_limit_each(
        session, business_id, conversation_id, events=[event], now=now
    )
    return verdict


async def allowance_left(
    session: AsyncSession, business_id: uuid.UUID, metric: str, now: datetime
) -> int | None:
    """`left` for the business now: one read."""
    return left(await read_facts(session, business_id, now), load_catalog(), metric)


def payload_of(
    verdict: Verdict, event: Event, conversation_id: uuid.UUID
) -> dict[str, str | int | None]:
    """The record's payload: exactly `PAYLOAD_KEYS`."""
    return {
        "event": event,
        "reason": verdict.reason.value,
        "metric": verdict.metric,
        "status": verdict.status,
        "used": verdict.used,
        "included": verdict.included,
        "period": verdict.period,
        "conversation_id": str(conversation_id),
    }


async def record_would_limit(
    session: AsyncSession,
    business_id: uuid.UUID,
    verdict: Verdict,
    *,
    event: Event,
    conversation_id: uuid.UUID,
    booking_id: uuid.UUID | None = None,
) -> None:
    """Write the `billing_entitlement.would_limit` audit event in the caller's
    transaction: its target is the booking for a booking, the business for a turn."""
    await record(
        session,
        business_id=business_id,
        action=AuditAction.BILLING_ENTITLEMENT_WOULD_LIMIT,
        target_type=AuditTarget.BOOKING if booking_id else AuditTarget.BUSINESS,
        target_id=booking_id or business_id,
        payload=payload_of(verdict, event, conversation_id),
    )
