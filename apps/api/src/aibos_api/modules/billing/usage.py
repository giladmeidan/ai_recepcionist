"""The usage ledger's one writer and its one reader (T453, ADR-038).

Every billable thing a customer causes leaves ONE immutable row in `usage_events`,
written in the same transaction as the event, so a statement can be computed from the
ledger alone (the rating engine takes `usage_totals`). This file is the only code that
writes the table, and the only file of `billing` that `channels`, `receptionist` and
`tools` may import (the import-linter contract `billing-usage`, overview section 3).

THE THREE METRICS and where each is recorded (`docs/plan/billing-foundation-plan.md`
3.4); each call sits in the transaction that already exists, with a source id that is
already unique:

- `whatsapp.outbound_part`: `channels/outbox.py`, when a part is recorded as sent;
  source kind `channel_message`, the `channel_messages` id.
- `receptionist.turn`: `receptionist/turn.py`, when a turn the MODEL answered has its
  reply stored (any channel); source kind `conversation_turn`,
  `<conversation id>:<turn>`.
  A fixed reply code writes without a model call (the line for a voice note or a
  picture, a per-contact limit line, `channels/turn.py` `closed()`) is NOT a turn and
  records nothing, nor does a turn that ended `turn_failed` or `interrupted`.
- `booking.confirmed`: `tools/booking.py`, when the booking row is written after the
  calendar confirmed it; source kind `booking`, the booking's own key.

A source is recorded ONCE: the key is `(business, metric, source kind, source id)` and
the insert is `on conflict do nothing`, so a retried job or a repeated webhook finds the
first row and writes nothing.

THE OWNER'S OWN TOOLS RECORD NOTHING. The playground and a simulation are the owner's
tool, not a customer's use: `record_chat_usage` looks at the conversation's own channel
(`playground`, `simulation`) and then does not even issue the insert, which the owner's
session could not make anyway (no `authenticated` privilege writes the ledger). A caller
that is not in a conversation (there is none yet) uses `record_usage`.

WHO WRITES. Only the job principal inserts (the migration's grant: five named columns,
no SELECT, no UPDATE, no DELETE; `recorded_at` is the database's clock), so a caller's
session is the job's.

A WRITE THAT FAILS has two shapes, by what already happened outside. Where nothing
outside has happened (a turn's reply: the customer is not yet answered)
`record_chat_usage` fails the transaction it is in, and the turn ends as
`internal_error`: a ledger that silently misses an event is a revenue leak. Where the
outside world already has the event (the calendar made the booking, the provider
accepted the part) the row of what happened must not be lost for the ledger's sake:
`record_chat_usage_kept` writes in a savepoint, so a fault rolls back only the usage
row, is logged (error class and ids, no customer data) and the caller's transaction
commits. The miss is then found by B5's period close against the bookings and parts,
not here. Either way, a transaction that rolls back leaves no usage row: the row and
the savepoint are inside it.

THE JOB'S INSERT STAYS `on conflict do nothing` WITH NO CONFLICT TARGET: a target needs
SELECT on the table, which the job role does not have (the insert would fail
`permission denied` on every call).

PERIODS. `usage_totals` sums the rows whose `recorded_at` falls in `[start, end)`: a row
at the exact end belongs to the next period, and a late event is counted when it was
recorded, never in a period that has closed. It reads as a member (the screen); a job
that must read the ledger (the period close, B5) is granted that in its own row.
"""

from __future__ import annotations

import logging
import re
import uuid
from datetime import date, datetime
from typing import Final

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.billing.catalog import load_catalog

__all__ = [
    "BOOKING_CONFIRMED",
    "MAX_QUANTITY",
    "OWNER_CHANNELS",
    "RECEPTIONIST_TURN",
    "SOURCE_BOOKING",
    "SOURCE_CHANNEL_MESSAGE",
    "SOURCE_CONVERSATION_TURN",
    "WHATSAPP_OUTBOUND_PART",
    "UnknownMetric",
    "UsageRefused",
    "record_chat_usage",
    "record_chat_usage_kept",
    "record_usage",
    "usage_by_day",
    "usage_totals",
]

# The three metrics the call sites record (they are in the catalog, which is checked).
WHATSAPP_OUTBOUND_PART: Final = "whatsapp.outbound_part"
RECEPTIONIST_TURN: Final = "receptionist.turn"
BOOKING_CONFIRMED: Final = "booking.confirmed"

SOURCE_CHANNEL_MESSAGE: Final = "channel_message"
SOURCE_CONVERSATION_TURN: Final = "conversation_turn"
SOURCE_BOOKING: Final = "booking"

# The channels of a conversation that is the owner's own tool, never a customer's.
OWNER_CHANNELS: Final = frozenset({"playground", "simulation"})

MAX_QUANTITY: Final = 1_000_000
_SOURCE_KIND = re.compile(r"[a-z][a-z0-9_]{0,31}")
_SOURCE_ID_MAX = 128


class UsageRefused(ValueError):
    """An argument the ledger would not hold (a bug of the caller, not a customer)."""


class UnknownMetric(UsageRefused):
    """A metric the catalog does not list."""


_log = logging.getLogger(__name__)

# No `on conflict (...)` target here, ever: a conflict target needs SELECT, which the
# job role lacks. The bare form needs no read and still makes a repeat a no-op.
_INSERT = text(
    "insert into public.usage_events (business_id, metric, quantity, source_kind, "
    "source_id) values (:b, :metric, :quantity, :kind, :source) on conflict do nothing"
)


def _checked(metric: str, quantity: int, source_kind: str, source_id: str) -> None:
    if metric not in {m.code for m in load_catalog().metrics}:
        raise UnknownMetric("the metric is not in the catalog")
    if (
        isinstance(quantity, bool)
        or not isinstance(quantity, int)
        or not 1 <= quantity <= MAX_QUANTITY
    ):
        raise UsageRefused(f"a quantity is a whole number from 1 to {MAX_QUANTITY}")
    if _SOURCE_KIND.fullmatch(source_kind) is None:
        raise UsageRefused("a source kind is a lower-case word")
    if not 1 <= len(source_id) <= _SOURCE_ID_MAX:
        raise UsageRefused(f"a source id is 1 to {_SOURCE_ID_MAX} characters")


async def record_usage(
    session: AsyncSession,
    business_id: uuid.UUID,
    metric: str,
    quantity: int,
    source_kind: str,
    source_id: str,
) -> bool:
    """Append one usage row in the caller's transaction, unless this source is already
    there. True when a row was written, False for a duplicate (the first stands).

    `metric` must be a catalog metric (`UnknownMetric`), `quantity` a whole number
    from 1 to `MAX_QUANTITY`. The session is the job principal's; the row's time is
    the database's clock."""
    _checked(metric, quantity, source_kind, source_id)
    result = await session.execute(
        _INSERT,
        {
            "b": business_id,
            "metric": metric,
            "quantity": quantity,
            "kind": source_kind,
            "source": source_id,
        },
    )
    return result.rowcount == 1  # type: ignore[attr-defined, no-any-return]


async def record_chat_usage(
    session: AsyncSession,
    business_id: uuid.UUID,
    conversation_id: uuid.UUID,
    metric: str,
    quantity: int,
    source_kind: str,
    source_id: str,
) -> bool:
    """`record_usage` for something a conversation caused, if the conversation is a
    customer's: not the owner's playground and not a simulation (`OWNER_CHANNELS`),
    which record nothing. The conversation is read in the caller's transaction; a
    conversation that is not there records nothing. False for all of these and for a
    duplicate."""
    _checked(metric, quantity, source_kind, source_id)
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
        return False
    return await record_usage(
        session, business_id, metric, quantity, source_kind, source_id
    )


async def record_chat_usage_kept(
    session: AsyncSession,
    business_id: uuid.UUID,
    conversation_id: uuid.UUID,
    metric: str,
    quantity: int,
    source_kind: str,
    source_id: str,
) -> bool:
    """`record_chat_usage` for a caller whose event already happened outside (a booking
    the calendar made, a part the provider accepted): in a savepoint, so a fault rolls
    back only the usage row and the caller's transaction (its row, its audit event)
    still commits. A fault is logged and the result is False; it never raises. If the
    caller's transaction rolls back, the usage row goes with it."""
    try:
        async with session.begin_nested():
            return await record_chat_usage(
                session,
                business_id,
                conversation_id,
                metric,
                quantity,
                source_kind,
                source_id,
            )
    except Exception as error:  # noqa: BLE001 - the event stands; the miss is logged
        _log.error(
            "a usage row was not recorded",
            extra={
                "fields": {
                    "error": type(error).__name__,
                    "business_id": str(business_id),
                    "metric": metric,
                    "source_kind": source_kind,
                    "source_id": source_id,
                }
            },
        )
        return False


async def usage_totals(
    session: AsyncSession,
    business_id: uuid.UUID,
    start: datetime,
    end: datetime,
) -> dict[str, int]:
    """The units recorded per metric in the period `[start, end)` by `recorded_at`: a
    row at exactly `end` is the next period's. A metric with no row is absent. `start`
    and `end` are aware instants (a naive one would be read in the session's zone)."""
    if start.tzinfo is None or end.tzinfo is None:
        raise UsageRefused("a period's ends are aware instants")
    rows = (
        await session.execute(
            text(
                "select metric, sum(quantity)::bigint from public.usage_events "
                "where business_id = :b and recorded_at >= :start "
                "and recorded_at < :end group by metric"
            ),
            {"b": business_id, "start": start, "end": end},
        )
    ).all()
    return {metric: int(total) for metric, total in rows}


async def usage_by_day(
    session: AsyncSession,
    business_id: uuid.UUID,
    start: datetime,
    end: datetime,
    time_zone: str,
) -> dict[tuple[date, str], int]:
    """The units recorded in `[start, end)` (aware instants), per local day of
    `time_zone` (an IANA name) and metric, as `usage_totals` counts a period (T458: the
    model turns and bookings per day of `make billing-shadow`). A day and metric with
    no row is absent. Read in the caller's session: a member's, under Row-Level
    Security."""
    if start.tzinfo is None or end.tzinfo is None:
        raise UsageRefused("a window's ends are aware instants")
    rows = (
        await session.execute(
            text(
                "select (recorded_at at time zone :zone)::date, metric, "
                "sum(quantity)::bigint from public.usage_events "
                "where business_id = :b and recorded_at >= :start "
                "and recorded_at < :end group by 1, 2"
            ),
            {"b": business_id, "zone": time_zone, "start": start, "end": end},
        )
    ).all()
    return {(day, metric): int(total) for day, metric, total in rows}
