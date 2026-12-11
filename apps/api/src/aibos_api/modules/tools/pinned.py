"""What the pinned version and the world say, for the tools that book (T301).

The receptionist answers from one pinned snapshot (ADR-005). The booking tools read the
same document: its services (the model names one by id, and only an id in the document
counts), its hours, its zone and its configuration (what she may do). Nothing here does
I/O; the caller hands over the document, the clock and the calendar in the
`ToolContext`.

PERMISSION IS TWO GATES. The caller grants `PERMISSION_BOOK` and
`PERMISSION_CAPTURE_LEAD` from `booking_permissions`, and each tool asks the same
question itself of the document it was given, so a caller that grants too much cannot
make a booking the configuration does not allow. A version with no configuration (schema
1, published before Phase 3) allows neither. The model never sees a permission.

HOURS. The snapshot's `Hours` (a day is closed, or open with an optional break; a dated
day replaces its weekday) become the availability function's `OpeningHours`. A day the
snapshot cannot describe as one that opens before it closes, with a break inside it, is
read as closed: unknown is never open.
"""

import datetime
import uuid

from aibos_api.modules.integrations.availability import OpenDay, OpeningHours
from aibos_api.modules.integrations.calendar_port import CalendarPort
from aibos_api.modules.snapshots.document import (
    DatedDay,
    Hours,
    Service,
    SnapshotDocument,
    WeeklyDay,
)
from aibos_api.modules.tools.contracts import (
    PERMISSION_BOOK,
    PERMISSION_CAPTURE_LEAD,
    ToolContext,
    ToolRefusal,
)
from aibos_api.modules.tools.validation import normalize_phone, phone_in_texts

__all__ = [
    "booking_permissions",
    "opening_hours_of",
    "pinned_service",
    "resolve_phone",
]


def _clock(value: str) -> datetime.time:
    return datetime.time(int(value[:2]), int(value[3:]))


def _open_day(day: WeeklyDay | DatedDay) -> OpenDay | None:
    """One snapshot day as an `OpenDay`, or None for a closed day and for one that
    cannot be read as open."""
    if day.is_closed or day.opens_at is None or day.closes_at is None:
        return None
    starts, ends = day.break_starts_at, day.break_ends_at
    try:
        return OpenDay(
            _clock(day.opens_at),
            _clock(day.closes_at),
            None if starts is None else _clock(starts),
            None if ends is None else _clock(ends),
        )
    except ValueError:
        return None


def opening_hours_of(hours: Hours) -> OpeningHours:
    """The snapshot's hours as the availability function reads them: the weekdays the
    owner described (a closed one is `None`; one nobody described is not a key) and the
    dated days, which win over their weekday."""
    return OpeningHours(
        weekly={day.day.value: _open_day(day) for day in hours.weekly},
        dated={day.date: _open_day(day) for day in hours.dates},
    )


def pinned_service(document: SnapshotDocument, service_id: uuid.UUID) -> Service | None:
    """The service of the pinned version with this id, or None: a service the model
    made up, or one from another business, is not there."""
    for service in document.services:
        if service.id == service_id:
            return service
    return None


def booking_permissions(
    document: SnapshotDocument | None, calendar: CalendarPort | None
) -> frozenset[str]:
    """What the pinned configuration allows, with the calendar there is: booking needs
    `book` on and a calendar; a lead needs `capture_lead` on. A version with no
    configuration allows neither."""
    configuration = None if document is None else document.configuration
    if configuration is None:
        return frozenset()
    granted: set[str] = set()
    if configuration.book and calendar is not None:
        granted.add(PERMISSION_BOOK)
    if configuration.capture_lead:
        granted.add(PERMISSION_CAPTURE_LEAD)
    return frozenset(granted)


def resolve_phone(given: str | None, context: ToolContext) -> str:
    """The phone a tool stores, as `take_message` checks it: the channel's verified
    number wins over the model's; otherwise the model's must be a phone and the customer
    must have written it in this chat. Raises `ToolRefusal`."""
    if context.contact_phone is not None:
        return context.contact_phone
    if given is None:
        raise ToolRefusal("phone_missing")
    normalized = normalize_phone(given)
    if normalized is None:
        raise ToolRefusal("phone_invalid")
    if not phone_in_texts(normalized, context.customer_texts):
        raise ToolRefusal("phone_unverified")
    return normalized
