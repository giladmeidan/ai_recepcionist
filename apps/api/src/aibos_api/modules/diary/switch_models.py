"""What the move to our own diary shows and takes back (T354).

An event's title and a customer's name and phone are for the page and the diary only:
left out of every repr, and the title is never stored, logged or audited."""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictStr,
    model_validator,
)

from aibos_api.modules.diary.models import Instant
from aibos_api.modules.integrations.calendar_list import MAX_LIST_EVENTS

__all__ = [
    "BlockFor",
    "EventChoice",
    "PersonChoice",
    "SwitchAppointment",
    "SwitchEvent",
    "SwitchList",
    "SwitchPress",
]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class SwitchAppointment(_Model):
    """A booking the receptionist made whose event still stands, at the event's time
    now. `staff_id` is filled in only where nothing is guessed: the one active person,
    or whoever had it in our diary before. `too_long`: it is an all-day event now, or
    longer than a day, and cannot be an appointment until it is changed in Google."""

    booking_id: uuid.UUID
    service_name: str
    customer_name: str = Field(repr=False)
    phone: str = Field(repr=False)
    starts_at: datetime
    ends_at: datetime
    staff_id: uuid.UUID | None = None
    too_long: bool = False


class SwitchEvent(_Model):
    """Another event that takes time, or a whole series as one line: `starts_at` and
    `ends_at` are the next one's, `times` how many there are in the days read."""

    key: str
    title: str = Field(repr=False)
    starts_at: datetime
    ends_at: datetime
    all_day: bool
    times: int


class SwitchList(_Model):
    """What is ahead in Google, read from `seen_at` to `until`. The press sends back
    `seen_at` and `fingerprint`, which say exactly what the owner saw."""

    seen_at: datetime
    until: datetime
    fingerprint: str
    # False: no Google calendar is connected, so nothing was read.
    google_read: bool
    appointments: list[SwitchAppointment]
    events: list[SwitchEvent]
    # In our diary already, as Google has them (the salon was here before).
    already_here: int
    # Her bookings ahead whose event is no longer in Google: not moved.
    gone: int
    # Her bookings ahead that no calendar read here holds: not moved.
    not_read: int


class PersonChoice(_Model):
    booking_id: uuid.UUID
    staff_id: uuid.UUID


class BlockFor(StrEnum):
    EVERYONE = "everyone"
    PERSON = "person"
    NOBODY = "nobody"


class EventChoice(_Model):
    """Whose time an event, or a whole series, blocks. `staff_id` for one person."""

    key: Annotated[StrictStr, Field(min_length=1, max_length=1024)]
    block: BlockFor
    staff_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _person(self) -> Self:
        if (self.block is BlockFor.PERSON) != (self.staff_id is not None):
            raise ValueError("staff_id goes with one person and nothing else")
        return self


class SwitchPress(_Model):
    """The owner's press. An event with no choice blocks everyone; an appointment with
    no person is refused."""

    seen_at: Instant
    fingerprint: Annotated[StrictStr, Field(pattern=r"^[0-9a-f]{64}$")]
    appointments: Annotated[list[PersonChoice], Field(max_length=MAX_LIST_EVENTS)] = []
    events: Annotated[list[EventChoice], Field(max_length=MAX_LIST_EVENTS)] = []

    @model_validator(mode="after")
    def _once(self) -> Self:
        if len({a.booking_id for a in self.appointments}) != len(
            self.appointments
        ) or len({e.key for e in self.events}) != len(self.events):
            raise ValueError("a choice is given twice")
        return self
