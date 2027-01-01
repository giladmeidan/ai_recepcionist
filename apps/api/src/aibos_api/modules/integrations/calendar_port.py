"""`CalendarPort`: how application code reads and writes a business's calendar (T301,
ADR-014, ADR-008, product plan IN-1 and IN-2).

Four operations booking needs: free/busy over a range, create an event under an id the
caller chose, read an event back by that id, and (T331) delete an event by that id; and
one read for the same single caller. `read_event_state` and `delete_event` are for the
reconciler that removes an event our own create left behind with no booking row
(`tools.claims`); they are no tool of the receptionist, so a customer can never cancel,
move or edit anything (ADR-014). The delete is CONDITIONAL: it names the version the
reconciler read (`EventState.version`), and the calendar refuses it (`CHANGED`) if the
event has changed since, so the owner's edit between the read and the delete is never
lost.

THE EVENT ID IS THE IDEMPOTENCY KEY. The caller makes it from the booking key with
`event_id_from_key` (never from model text), so a retry after a timeout asks for the
same event: `create_event` then fails with `DUPLICATE_ID` and the caller reads the event
back with `get_event` to see it was its own. The id's form is Google Calendar's (lower
case `a`-`v` and `0`-`9`, 5 to 1024 characters; docs/references/google-calendar.md), so
what the fake accepts the real adapter will accept.

A TIMEOUT OR AN UNKNOWN RESULT IS NEVER SUCCESS. An adapter raises `CalendarError`; the
code says what is known: `TIMEOUT` and `UNAVAILABLE` leave the event's existence unknown
(read it back or ask the customer for another time), `SLOT_TAKEN` and `BAD_REQUEST`
mean nothing was written. The error carries the code only: no title, no name, no phone.

CAPABILITIES (IN-2). Connecting a provider never implies every operation works the same
way; `capabilities` says what this adapter does, and callers ask it instead of assuming.

A CALENDAR THAT KNOWS PEOPLE (T352, ADR-046). `PeopleCalendarPort` is a `CalendarPort`
whose free times are per person and whose create also takes the person, the treatment,
the customer and their answers: our own diary. `capabilities.people` says which kind a
calendar is (`knows_people`); a caller asks, it does not look at classes. Its reads are
the port's own two plus `read_booking`; a taken or no longer allowed time is
`SLOT_TAKEN` (nothing written), and a refusal of the business's own rules is
`PeopleRefused`, a code.

A CUSTOMER'S MOVE OR CANCELLATION (T353) is named by the booking's event id, never by an
id of the calendar's. WHOSE it is, is the caller's to decide: it hands over only the
event ids of the chat's own contact. `move` and `cancel` take the person and start the
customer was shown, and write only if the appointment still stands there.

NO TRANSACTION IS OPEN DURING A CALL. The caller holds no database transaction and no
conversation lock while it awaits a port (ADR-030, T301): a port call can take seconds
and the real one is a network call.
"""

import base64
import hashlib
import re
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import StrEnum
from typing import Protocol, TypeGuard

__all__ = [
    "MAX_DESCRIPTION_CHARS",
    "MAX_SUMMARY_CHARS",
    "BusyInterval",
    "CalendarCapabilities",
    "CalendarCode",
    "CalendarError",
    "CalendarEvent",
    "CalendarPort",
    "EventState",
    "OwnAppointment",
    "PeopleCalendarPort",
    "PeopleCode",
    "PeopleLook",
    "PeopleRefused",
    "PeopleRules",
    "PersonAnswer",
    "PersonBooking",
    "PersonTimes",
    "TeamMember",
    "TreatmentAsk",
    "event_id_from_key",
    "knows_people",
    "untouched_since_made",
    "valid_event_id",
]

_EVENT_ID = re.compile(r"[a-v0-9]{5,1024}")
MAX_SUMMARY_CHARS = 200
# The bound on an event's description (T328). A bound on the port's input, like the
# summary's and the id's, not a behaviour threshold: the text is built by code (a label
# and a phone, about 25 characters), so there is nothing for the owner to tune.
MAX_DESCRIPTION_CHARS = 500


class CalendarCode(StrEnum):
    UNAVAILABLE = "unavailable"  # the provider failed or cannot be reached: unknown
    TIMEOUT = "timeout"  # no answer in time: unknown
    SLOT_TAKEN = (
        "slot_taken"  # the time overlaps a busy time or an event: nothing written
    )
    DUPLICATE_ID = "duplicate_id"  # an event with this id exists: read it back
    NOT_FOUND = "not_found"
    BAD_REQUEST = "bad_request"  # an id, a time or a summary the port refuses
    # A conditional delete named a version that is no longer the event's: someone
    # changed it after it was read. Nothing was deleted (T331).
    CHANGED = "changed"


class CalendarError(Exception):
    """What a port raises on purpose. The message is the code."""

    def __init__(self, code: CalendarCode) -> None:
        super().__init__(code.value)
        self.code = code


@dataclass(frozen=True)
class BusyInterval:
    """Busy from `start` (inclusive) to `end` (exclusive). Both are timezone-aware."""

    start: datetime
    end: datetime


@dataclass(frozen=True)
class CalendarEvent:
    event_id: str
    start: datetime
    end: datetime
    summary: str
    description: str = ""


@dataclass(frozen=True)
class EventState:
    """What the reconciler needs to know about an event to decide whether it is still
    exactly what our own create made (T331). Provider-neutral, and every fact may be
    missing: a missing fact is never read as "untouched".

    - `version`: an opaque token the calendar changes whenever the event changes; `""`
      when unknown. `delete_event` names it.
    - `start`, `end`: the times of a TIMED event; `None` for an event that is not one
      (an all-day event, which has dates and no times) or whose times cannot be read.
    - `created`, `updated`: the calendar's own times of the event's creation and last
      change; `None` when unknown.
    - `recurring`: the event is, or belongs to, a series."""

    event_id: str
    version: str = ""
    start: datetime | None = None
    end: datetime | None = None
    created: datetime | None = None
    updated: datetime | None = None
    recurring: bool = False


def untouched_since_made(
    created: datetime | None, updated: datetime | None, tolerance: timedelta
) -> bool:
    """Was an event's last change no later than `tolerance` after it was made? A time
    the calendar did not give counts as touched (`tools/claims.py`, rule 3)."""
    if created is None or updated is None:
        return False
    return timedelta(0) <= updated - created <= tolerance


@dataclass(frozen=True)
class CalendarCapabilities:
    """What an adapter does (IN-2)."""

    # What the settings screen shows as the calendar behind booking: "demo" (the fake
    # reports it too, so a test sees what the owner sees) and, from T303, "google".
    provider: str
    free_busy: bool = True
    create_event: bool = True
    client_event_ids: bool = True  # create_event keeps the id the caller chose
    reads_events_back: bool = True
    # Does a create refuse an overlap itself, or only the caller's re-check does?
    refuses_overlap: bool = False
    max_free_busy_days: int = 31
    # True only for the calendar a simulation makes for itself (T306 D8): a `simulation`
    # chat may write to no other. Real adapters and the demo calendar leave it False.
    simulated: bool = False
    # Free times are per person: the calendar is a `PeopleCalendarPort` (T352).
    people: bool = False


class PeopleCode(StrEnum):
    """Why the business's own rules refuse a look or a booking. Nothing was written."""

    DIARY_OFF = "diary_off"  # the business does not book in this calendar now
    APPROVAL_NEEDED = "approval_needed"  # the business approves this booking itself
    NOT_BOOKABLE = "not_bookable"  # no length, deleted, or nobody active does it
    TIME_ZONE = "time_zone_differs"  # the published and the live zone differ
    # A change only. No such appointment of the receptionist's: one answer for all.
    NOT_CHANGEABLE = "not_changeable"
    TOO_LATE = "too_late"  # past the business's limit before the start
    CHANGED = "appointment_changed"  # no longer booked where it was shown


class PeopleRefused(Exception):
    """The message is the code."""

    def __init__(self, code: PeopleCode) -> None:
        super().__init__(code.value)
        self.code = code


@dataclass(frozen=True)
class TreatmentAsk:
    """The treatment as the chat's published version has it: an unpublished edit never
    reaches a customer."""

    service_id: uuid.UUID
    name: str
    duration_minutes: int
    time_zone: str


@dataclass(frozen=True)
class TeamMember:
    """One active person of the salon and the treatments they do. For code only: the
    id never reaches the model."""

    person_id: uuid.UUID
    name: str
    service_ids: frozenset[uuid.UUID]


@dataclass(frozen=True)
class PeopleRules:
    """What a chat needs of the business's booking rules, as they are now."""

    customer_picks: bool
    questions: tuple[str, ...]


@dataclass(frozen=True)
class PersonTimes:
    """One active person who does the treatment. `starts` are in the business's zone,
    earliest first. `booked` counts their booked appointments per local day looked
    at."""

    person_id: uuid.UUID
    name: str
    starts: Sequence[datetime]
    booked: Mapping[date, int]


@dataclass(frozen=True)
class PeopleLook:
    """`people` in the calendar's own order; `last_day` is the last day a customer may
    book now."""

    customer_picks: bool
    last_day: date
    people: tuple[PersonTimes, ...]


@dataclass(frozen=True)
class PersonAnswer:
    """One of the business's questions with the customer's words to it, or None."""

    question: str
    answer: str | None


@dataclass(frozen=True)
class PersonBooking:
    """An appointment as the calendar has it NOW. `booked` is False when it was
    cancelled (or marked as not come). `customer_change` is "moved" or "cancelled" when
    the customer did that and the business has not changed it since."""

    event_id: str
    start: datetime
    end: datetime
    person_id: uuid.UUID
    booked: bool
    customer_change: str | None = None


@dataclass(frozen=True)
class OwnAppointment:
    """A booked appointment that is still ahead, at its time now. `changeable`: the
    customer may move or cancel it here now."""

    event_id: str
    start: datetime
    end: datetime
    person_id: uuid.UUID
    person_name: str
    service_id: uuid.UUID
    service_name: str
    changeable: bool


class CalendarPort(Protocol):
    @property
    def capabilities(self) -> CalendarCapabilities: ...

    async def free_busy(self, start: datetime, end: datetime) -> list[BusyInterval]:
        """Busy times that overlap [`start`, `end`), earliest first."""
        ...

    async def create_event(
        self,
        *,
        event_id: str,
        start: datetime,
        end: datetime,
        summary: str,
        description: str | None = None,
    ) -> CalendarEvent:
        """Create one event. `description` is text the caller's code built (never model
        text), at most `MAX_DESCRIPTION_CHARS`; none or empty sends no description.
        Raises `CalendarError`: `DUPLICATE_ID` when the id exists,
        `SLOT_TAKEN` when an adapter that checks finds the time busy, `BAD_REQUEST`,
        `TIMEOUT` or `UNAVAILABLE` (the event may or may not exist)."""
        ...

    async def get_event(self, event_id: str) -> CalendarEvent | None:
        """The event with this id, or `None` when there is none (or it was deleted)."""
        ...

    async def read_event_state(self, event_id: str) -> EventState | None:
        """What `EventState` says about the event with this id, or `None` when there is
        none (or it was deleted). Unlike `get_event` it answers for an event that is not
        a timed one (an all-day event: `start` and `end` are `None`). For the
        reconciler only; the booking's own reads keep `get_event`."""
        ...

    async def delete_event(self, event_id: str, *, version: str) -> bool:
        """Delete the event with this id IF it is still at `version` (an
        `EventState.version` just read), sending no notice to anyone. `True`: it was
        removed by this call. `False`: it is gone already (never existed, or deleted
        before): the same end state, so a retry is safe. Raises `CalendarError`:
        `CHANGED` when the event is no longer at `version` (nothing was deleted),
        `BAD_REQUEST` for an id or a version the port refuses (no call is made),
        `TIMEOUT` or `UNAVAILABLE` (the event may or may not be gone: read it back)."""
        ...


class PeopleCalendarPort(CalendarPort, Protocol):
    """A calendar that knows people. `now` is the caller's clock; `verified_phone` is
    the channel's own number for the chat, or None."""

    async def rules(self) -> PeopleRules:
        """Raises `CalendarError`."""
        ...

    async def team(self, now: datetime) -> tuple[TeamMember, ...]:
        """Every active person, as the diary names them now. Raises
        `CalendarError`."""
        ...

    async def look(
        self,
        ask: TreatmentAsk,
        first_day: date,
        last_day: date,
        *,
        now: datetime,
        verified_phone: str | None,
        moving: str | None = None,
    ) -> PeopleLook:
        """Each person's free starts from `first_day` to `last_day`, by every rule of a
        customer's booking. `moving` is the event id of an appointment to move: its own
        time counts as free, the times are for its own length (`ask.duration_minutes`
        is not used), and where it stands now is not offered. Raises `PeopleRefused` or
        `CalendarError`."""
        ...

    async def book(
        self,
        ask: TreatmentAsk,
        *,
        event_id: str,
        person_id: uuid.UUID,
        start: datetime,
        customer_name: str,
        phone: str,
        answers: Sequence[PersonAnswer],
        now: datetime,
        verified_phone: str | None,
    ) -> PersonBooking:
        """Book one person, every rule checked again, and return only once it is
        stored. An `event_id` used already gives its appointment as it is now and
        writes nothing: the caller compares. Raises `PeopleRefused`, or `CalendarError`:
        `SLOT_TAKEN` (the time is not free for this person, nothing written),
        `BAD_REQUEST` (nothing written), `TIMEOUT` or `UNAVAILABLE` (unknown: read it
        back, never write again)."""
        ...

    async def read_booking(self, event_id: str) -> PersonBooking | None:
        """The appointment this event id made, whatever its status, or None. Raises
        `CalendarError`."""
        ...

    async def upcoming(
        self, event_ids: Sequence[str], *, now: datetime
    ) -> tuple[OwnAppointment, ...]:
        """Which of the appointments these event ids made are booked and ahead,
        earliest first. Raises `CalendarError`."""
        ...

    async def move(
        self,
        ask: TreatmentAsk,
        *,
        event_id: str,
        shown_person_id: uuid.UUID,
        shown_start: datetime,
        person_id: uuid.UUID,
        start: datetime,
        now: datetime,
        verified_phone: str | None,
    ) -> PersonBooking:
        """Move the appointment of `event_id` from where it was shown to `person_id` at
        `start`, keeping its treatment and length, and return only once it is stored. A
        move made already is returned again and writes nothing. Raises `PeopleRefused`,
        or `CalendarError`: `SLOT_TAKEN` (not free for this person), `BAD_REQUEST`,
        `TIMEOUT` or `UNAVAILABLE` (unknown: read it back, never write again). Except
        for the unknown ones, nothing was written."""
        ...

    async def cancel(
        self,
        *,
        event_id: str,
        shown_person_id: uuid.UUID,
        shown_start: datetime,
        now: datetime,
    ) -> PersonBooking:
        """Cancel the appointment of `event_id` if it stands where it was shown; as
        `move` for what is returned and raised."""
        ...


def knows_people(calendar: CalendarPort | None) -> TypeGuard[PeopleCalendarPort]:
    """Is this a calendar that knows people? By its capability, so a wrapper around one
    answers as the one inside."""
    return calendar is not None and calendar.capabilities.people


def valid_event_id(event_id: str) -> bool:
    return _EVENT_ID.fullmatch(event_id) is not None


def event_id_from_key(key: str) -> str:
    """The event id of a booking key: the SHA-256 of the key in base32hex, lower case
    and unpadded (52 characters), which is a valid Google Calendar id."""
    digest = hashlib.sha256(key.encode("utf-8")).digest()
    return base64.b32hexencode(digest).decode("ascii").rstrip("=").lower()
