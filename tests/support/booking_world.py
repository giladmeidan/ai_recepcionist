"""A small salon as the snapshot document the booking tools read (T301 step 3).

Sunday to Thursday 09:00 to 17:00 with a break 12:00 to 13:00, Friday 09:00 to 13:00,
Saturday closed, in `Asia/Jerusalem`; three services (one with no duration). Built from
a dict, with no database and no Brain, so the unit tests and the integration tests of
the tools share one salon. `document(...)` takes the switches the tests turn.
"""

import uuid
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from aibos_api.modules.snapshots.document import SnapshotDocument

# What `propose_booking` is asked first (T395): no team line, nothing against it.
NO_RULE: dict[str, None] = {"team_line": None, "against": None}
HAIRCUT = uuid.UUID(int=101)  # 60 minutes
COLOUR = uuid.UUID(int=102)  # 120 minutes
EXTENSIONS = uuid.UUID(int=103)  # no duration: it cannot be booked
STRANGER = uuid.UUID(int=999)  # a service the pinned version does not have

# 2027-06-01 is a Tuesday in summer time (UTC+3): 09:00 there is 06:00 UTC.
TUESDAY = date(2027, 6, 1)
SATURDAY = date(2027, 6, 5)
# A clock before everything: Monday morning.
MONDAY_MORNING = datetime(2027, 5, 31, 6, 0, tzinfo=UTC)
# The same Tuesday (1 June, summer time) and Monday, far ahead: for a test whose slot
# must not have ended by the DATABASE's clock, which no test moves (T346).
FAR_TUESDAY = date(2094, 6, 1)
FAR_MONDAY_MORNING = datetime(2094, 5, 31, 6, 0, tzinfo=UTC)

WEEKDAYS = (
    "sunday",
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
)


def _day(
    index: int, opens: str | None, closes: str | None, brk: tuple[str, str] | None
) -> dict[str, Any]:
    return {
        "id": str(uuid.UUID(int=500 + index)),
        "source": "owner",
        "is_closed": opens is None,
        "opens_at": opens,
        "closes_at": closes,
        "break_starts_at": None if brk is None else brk[0],
        "break_ends_at": None if brk is None else brk[1],
        "note": None,
        "day": WEEKDAYS[index],
    }


def _service(service: uuid.UUID, name: str, minutes: int | None) -> dict[str, Any]:
    return {
        "id": str(service),
        "source": "owner",
        "name": name,
        "description": None,
        "price": {"kind": "fixed", "amount": "120.00", "currency": "ILS"},
        "duration_minutes": minutes,
    }


def employee(
    n: int, name: str, specialties: str | None = None, notes: str | None = None
) -> dict[str, Any]:
    return {
        "id": str(uuid.UUID(int=700 + n)),
        "source": "owner",
        "name": name,
        "role": "מעצבת שיער",
        "specialties": specialties,
        "notes": notes,
    }


def document(
    *,
    book: bool = True,
    capture_lead: bool = True,
    handoff: bool = True,
    upselling: bool = False,
    outside_hours: str = "as_usual",
    rules: list[dict[str, str]] | None = None,
    version: int = 2,
    time_zone: str = "Asia/Jerusalem",
    dated: list[dict[str, Any]] | None = None,
    greeting: str | None = None,
    employees: list[dict[str, Any]] | None = None,
    faqs: list[dict[str, Any]] | None = None,
    policies: list[dict[str, Any]] | None = None,
) -> SnapshotDocument:
    """The salon's document; `version=1` is one published before Phase 3 (no
    configuration). `greeting` is the owner's own, else the salon has set none."""
    body: dict[str, Any] = {
        "schema_version": version,
        "business": {
            "name": "מספרת דנה",
            "category": "hair_salon",
            "time_zone": time_zone,
        },
        "location": None,
        "hours": {
            "weekly": [
                *(_day(i, "09:00", "17:00", ("12:00", "13:00")) for i in range(5)),
                _day(5, "09:00", "13:00", None),
                _day(6, None, None, None),
            ],
            "dates": dated or [],
        },
        "services": [
            _service(HAIRCUT, "תספורת אישה", 60),
            _service(COLOUR, "צבע", 120),
            _service(EXTENSIONS, "תוספות שיער", None),
        ],
        "employees": employees or [],
        "policies": policies or [],
        "faqs": faqs or [],
        "preferences": None
        if greeting is None
        else {
            "source": "owner",
            "tone": None,
            "reply_length": None,
            "greeting": greeting,
            "languages": ["he"],
            "topics_to_avoid": None,
            "handoff_rules": None,
        },
    }
    if version == 2:
        body["configuration"] = {
            "take_message": True,
            "handoff": handoff,
            "capture_lead": capture_lead,
            "book": book,
            "upselling": upselling,
            "outside_hours": outside_hours,
            "handoff_rules": rules or [],
        }
    return SnapshotDocument.model_validate(body)


def at(day: date, hour: int, minute: int = 0) -> datetime:
    """A local Jerusalem wall-clock time as an aware datetime (summer or winter)."""
    from aibos_api.modules.integrations.zones import business_zone

    return datetime.combine(
        day, time(hour, minute), tzinfo=business_zone("Asia/Jerusalem")
    )


def days_after(moment: datetime, days: int) -> datetime:
    return moment + timedelta(days=days)
