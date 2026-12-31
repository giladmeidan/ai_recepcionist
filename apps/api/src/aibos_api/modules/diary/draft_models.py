"""The draft of our diary (T351): what is stored in `diary_drafts.items`, and what its
routes take and return.

The stored document holds only what something said: a template's length, the reading's
items, the owner's answers, each with a fingerprint of the text it was read or answered
against. An item nothing is stored for is empty and to check, so an
employee or a treatment added after the draft was made is asked about too. Names, notes
and the Brain's lengths are read live and never stored.
"""

import hashlib
import json
import uuid
from enum import StrEnum
from typing import Annotated, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StrictStr,
    model_validator,
)

from aibos_api.core.quotes import normal
from aibos_api.modules.brain.models import Clock
from aibos_api.modules.diary.models import SHIFTS_A_DAY, Shift, StaffRequest, Template

# The most the Brain holds of each (`brain.service`), and a week's shifts.
_PEOPLE, _TREATMENTS, _SHIFTS = 50, 200, 7 * SHIFTS_A_DAY


class DraftState(StrEnum):
    DECLINED = "declined"
    OPEN = "open"
    CONFIRMED = "confirmed"
    DISCARDED = "discarded"


class DraftReading(StrEnum):
    """How the reading of the owner's free text went."""

    DONE = "done"
    NOTHING = "nothing"  # there was nothing to read, or nothing read it yet
    FAILED = "failed"
    SPEND_LIMIT = "spend_limit"


class ItemSource(StrEnum):
    SETUP = "setup"
    TEMPLATE = "template"
    READ = "read"
    OWNER = "owner"


class ItemKind(StrEnum):
    HOURS = "hours"
    SERVICES = "services"
    CANCEL = "cancel"
    LENGTH = "length"


class _Model(BaseModel):
    # A stored item holds the owner's own words: an error must not carry them.
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class DraftShift(_Model):
    """A working day as far as it is known: a day nobody gave times for has none."""

    weekday: Annotated[StrictInt, Field(ge=0, le=6)]
    starts_at: Clock | None = None
    ends_at: Clock | None = None
    # The words say only a part of this day ("in the afternoon").
    part_of_day: StrictBool = False

    @model_validator(mode="after")
    def _both_or_neither(self) -> Self:
        if (self.starts_at is None) != (self.ends_at is None):
            raise ValueError("both times or neither")
        if self.starts_at and self.ends_at and not self.starts_at < self.ends_at:
            raise ValueError("starts_at must be before ends_at")
        return self


Hours = Annotated[list[DraftShift], Field(max_length=_SHIFTS)]
Treatments = Annotated[list[uuid.UUID], Field(max_length=_TREATMENTS)]
CancelMinutes = Annotated[StrictInt, Field(ge=0, le=20160)]
Minutes = Annotated[StrictInt, Field(ge=1, le=1440)]
Words = Annotated[StrictStr, Field(max_length=1000)]


# --- stored ---------------------------------------------------------------------------


def text_basis(*texts: str | None) -> str:
    """A fingerprint of the texts an item stands on (a person's notes and specialties,
    or the cancellation policy). White space apart, any change makes another one. It
    stays in the row: never in a response or a log."""
    said = json.dumps([normal(one or "") for one in texts])
    return hashlib.sha256(said.encode()).hexdigest()


class Stored(_Model):
    source: ItemSource
    words: Words | None = None
    to_check: StrictBool
    basis: Annotated[StrictStr, Field(max_length=64)] | None = None  # `text_basis`


class StoredHours(Stored):
    value: Hours


class StoredServices(Stored):
    value: Treatments


class StoredCancel(Stored):
    value: CancelMinutes | None


class StoredLength(Stored):
    service_id: uuid.UUID
    value: Minutes | None


class StoredPerson(_Model):
    employee_id: uuid.UUID
    included: StrictBool = True
    hours: StoredHours | None = None
    services: StoredServices | None = None


class StoredItems(_Model):
    people: Annotated[list[StoredPerson], Field(max_length=_PEOPLE)] = []
    cancel: StoredCancel | None = None
    lengths: Annotated[list[StoredLength], Field(max_length=_TREATMENTS)] = []


# --- shown ----------------------------------------------------------------------------


class _Item(_Model):
    """`to_check`: the item is open, and confirming and switching wait for it."""

    id: str
    source: ItemSource | None
    words: str | None
    to_check: bool


class DraftHours(_Item):
    value: list[DraftShift]


class DraftServices(_Item):
    value: list[uuid.UUID]


class DraftCancel(_Item):
    """Until how many minutes before the start a customer may cancel; `statement` is
    the Brain's cancellation policy."""

    value: int | None
    statement: str


class DraftLength(_Item):
    service_id: uuid.UUID
    value: int | None


class DraftPerson(_Model):
    """An employee of the Brain. `already_there`: the diary has them, so they have no
    items. `services` is null too when the Brain has no treatment."""

    employee_id: uuid.UUID
    name: str
    role: str | None
    specialties: str | None
    notes: str | None
    already_there: bool
    included: bool
    hours: DraftHours | None
    services: DraftServices | None


class DraftTreatment(_Model):
    service_id: uuid.UUID
    name: str
    duration_minutes: int | None


class OpenItem(_Model):
    id: str
    kind: ItemKind


class DraftView(_Model):
    state: DraftState
    template: str | None
    reading: DraftReading
    people: list[DraftPerson]
    treatments: list[DraftTreatment]
    cancel: DraftCancel | None
    lengths: list[DraftLength]
    # Empty once confirmed.
    open_items: list[OpenItem]


class DraftStatus(_Model):
    """`offer`: suggest our diary now. `allowed`: it can be switched on here at all.
    `draft` is given while it is open or confirmed."""

    offer: bool
    allowed: bool
    state: DraftState | None
    draft: DraftView | None


# --- taken ----------------------------------------------------------------------------


class SuggestedLength(_Model):
    service_id: uuid.UUID
    minutes: Minutes


class DraftRequest(_Model):
    """The template of the file that fits the business, and its suggested minutes for
    treatments that have no length."""

    template: Template | None = None
    lengths: Annotated[list[SuggestedLength], Field(max_length=_TREATMENTS)] = []


class ItemAnswer(_Model):
    """One whole value, under the name the item's kind takes: `hours`, `service_ids`
    or `minutes` (cancel and length). Only a length may be null."""

    hours: Annotated[list[Shift], Field(min_length=1, max_length=_SHIFTS)] | None = None
    service_ids: Annotated[Treatments, Field(min_length=1)] | None = None
    minutes: CancelMinutes | None = None

    @model_validator(mode="after")
    def _one_whole_value(self) -> Self:
        if len(self.model_fields_set) != 1:
            raise ValueError("give exactly one of hours, service_ids or minutes")
        if self.model_fields_set != {"minutes"} and not (
            self.hours or self.service_ids
        ):
            raise ValueError("the value is missing")
        if self.hours is not None:
            StaffRequest(name="-", hours=self.hours)  # the week's own rules
        if self.service_ids and len(set(self.service_ids)) != len(self.service_ids):
            raise ValueError("a treatment is listed twice")
        return self


class DraftPersonRequest(_Model):
    """False leaves a person out: they take no customers."""

    included: StrictBool


class DraftPersonRef(_Model):
    employee_id: uuid.UUID
    name: str


class PendingLength(_Model):
    service_id: uuid.UUID
    minutes: int


class DraftConfirmed(_Model):
    """What the confirm did. `lengths` are the checked lengths the Brain does not hold
    yet: the caller writes them through the Brain's own route."""

    added: list[DraftPersonRef]
    already_there: list[DraftPersonRef]
    rules_changed: list[str]
    lengths: list[PendingLength]
