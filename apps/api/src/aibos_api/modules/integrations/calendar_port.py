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

NO TRANSACTION IS OPEN DURING A CALL. The caller holds no database transaction and no
conversation lock while it awaits a port (ADR-030, T301): a port call can take seconds
and the real one is a network call.
"""

import base64
import hashlib
import re
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol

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
    "event_id_from_key",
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


def valid_event_id(event_id: str) -> bool:
    return _EVENT_ID.fullmatch(event_id) is not None


def event_id_from_key(key: str) -> str:
    """The event id of a booking key: the SHA-256 of the key in base32hex, lower case
    and unpadded (52 characters), which is a valid Google Calendar id."""
    digest = hashlib.sha256(key.encode("utf-8")).digest()
    return base64.b32hexencode(digest).decode("ascii").rstrip("=").lower()
