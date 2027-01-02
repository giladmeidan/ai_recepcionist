"""What a switch of diaries shows and takes back (T354): the move to our own, and the
way back to Google.

An event's title and a customer's name and phone are for the page and the diary only:
left out of every repr, and the title is never stored, logged or audited."""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictStr,
    model_validator,
)

from aibos_api.modules.diary.models import DiarySettings, Instant
from aibos_api.modules.integrations.calendar_list import MAX_LIST_EVENTS

__all__ = [
    "BackAnswer",
    "BackAppointment",
    "BackChoice",
    "BackCopyRequest",
    "BackFinishRequest",
    "BackIncomplete",
    "BackLeaveRequest",
    "BackStay",
    "BackStep",
    "BackView",
    "BlockFor",
    "EventChoice",
    "GoogleRead",
    "Keep",
    "PersonChoice",
    "SwitchAnswer",
    "SwitchAppointment",
    "SwitchChanged",
    "SwitchDone",
    "SwitchEvent",
    "SwitchList",
    "SwitchPress",
]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class SwitchAppointment(_Model):
    """An appointment whose event still stands in Google, at the event's time now: a
    booking the receptionist made (`id` is the booking's), or one that is in our diary
    already and was changed in Google since (`id` is the appointment's). `staff_id` is
    filled in only where nothing is guessed: the one active person, or whoever had it in
    our diary before. `too_long`: it is an all-day event now, or longer than a day, and
    cannot be an appointment until it is changed in Google."""

    id: uuid.UUID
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
    # Booked in our diary and deleted in Google since: the press cancels them, at their
    # time in our diary.
    removed: list[SwitchAppointment]
    # Cancelled in our diary (or nobody came), and their events still stand in Google,
    # at the time shown: as they were, or changed there since. They stay cancelled, and
    # their hour is free, unless the press brings one back.
    cancelled_here: list[SwitchAppointment]
    # In our diary already, as Google has them (the salon was here before).
    already_here: int
    # Her bookings ahead whose event is no longer in Google: not moved.
    gone: list[SwitchAppointment]
    # Not known, at the times we have: her bookings ahead that no calendar read here
    # holds (not moved), and appointments that are in our diary already whose event is
    # in another Google account, or with none connected (they stay as they are).
    not_read: list[SwitchAppointment]
    # Blocks of an earlier move that stay, because Google was not read.
    blocks_kept: int


class PersonChoice(_Model):
    id: uuid.UUID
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
    no person is refused. `come_back`: those of `cancelled_here` to book again, each
    with its person; the others stay cancelled."""

    seen_at: Instant
    fingerprint: Annotated[StrictStr, Field(pattern=r"^[0-9a-f]{64}$")]
    appointments: Annotated[list[PersonChoice], Field(max_length=MAX_LIST_EVENTS)] = []
    come_back: Annotated[list[PersonChoice], Field(max_length=MAX_LIST_EVENTS)] = []
    events: Annotated[list[EventChoice], Field(max_length=MAX_LIST_EVENTS)] = []

    @model_validator(mode="after")
    def _once(self) -> Self:
        people = [a.id for a in (*self.appointments, *self.come_back)]
        keys = [e.key for e in self.events]
        if len(set(people)) != len(people) or len(set(keys)) != len(keys):
            raise ValueError("a choice is given twice")
        return self


class SwitchDone(_Model):
    """The business books in the other calendar from now on, or did already."""

    outcome: Literal["switched"] = "switched"
    settings: DiarySettings


class SwitchChanged(_Model):
    """Nothing was written: something changed since the list that was pressed on. The
    new one, to decide on again."""

    outcome: Literal["changed"] = "changed"
    seen: SwitchList


type SwitchAnswer = Annotated[
    SwitchDone | SwitchChanged, Field(discriminator="outcome")
]


# --- the way back to Google (`switch_back.py`) ---


class GoogleRead(StrEnum):
    """What the view knows of Google."""

    READ = "read"
    NONE = "none"  # no calendar is connected
    UNREADABLE = "unreadable"  # connected, and it did not answer whole


class BackAppointment(_Model):
    """An appointment of our diary, at its time here, with the event of its own that
    stands in Google, if it is about one: its id, its times there and `version`, which
    says exactly what the owner saw. `booked`: False for one that was cancelled here, or
    whose customer did not come."""

    appointment_id: uuid.UUID
    service_name: str
    customer_name: str = Field(repr=False)
    person: str
    starts_at: datetime
    ends_at: datetime
    booked: bool
    event_id: str | None = None
    google_starts_at: datetime | None = None
    google_ends_at: datetime | None = None
    google_all_day: bool = False
    # The owner made it a whole series: it is never moved nor removed, whoever says so.
    google_series: bool = False
    version: str | None = None


class BackView(_Model):
    """Where the way back stands. Read before it starts it says what will happen; during
    it, what is left. All but `paused_at`, `total` and `copied` need Google
    (`google` is `read`), and are empty without it."""

    # Since when nothing in our diary can be booked or changed; None: not started.
    paused_at: datetime | None
    google: GoogleRead
    # The booked appointments ahead, and how many of them Google has as they are here.
    total: int
    copied: int
    # How many more get a new event, and how many events move to the time here.
    to_add: int
    to_move: int
    # Events of ours that no appointment ahead stands behind any more (cancelled here):
    # removed from Google at the very end.
    removals: list[BackAppointment]
    # Changed in Google since we last had them: the owner says whose word counts.
    conflicts: list[BackAppointment]
    # Blocks written in our diary that are still ahead: they do not go to Google.
    time_off: int
    # Whether leaving with nothing copied is open: not while a working connection is
    # there, for she would book in Google without knowing what is only here.
    can_leave: bool


class Keep(StrEnum):
    GOOGLE = "google"  # leave the event as it is there
    # The time here; for a cancelled one, remove the event. A series stays whatever is
    # said: the appointment gets an event of its own beside it.
    OURS = "ours"


class BackChoice(_Model):
    """The owner's word on one conflict, about the version they saw and no other."""

    event_id: Annotated[StrictStr, Field(min_length=1, max_length=1024)]
    version: Annotated[StrictStr, Field(min_length=1, max_length=200)]
    keep: Keep


class BackFinishRequest(_Model):
    """`choices`: the owner's word on the conflicts, all of them each time: nothing of
    them is stored."""

    choices: Annotated[list[BackChoice], Field(max_length=MAX_LIST_EVENTS)] = []
    # The event ids of `removals` the owner was shown. One not here is not removed:
    # the view comes back instead.
    removals: Annotated[
        list[Annotated[StrictStr, Field(min_length=1, max_length=1024)]],
        Field(max_length=MAX_LIST_EVENTS),
    ] = []

    @model_validator(mode="after")
    def _once(self) -> Self:
        if len({choice.event_id for choice in self.choices}) != len(self.choices):
            raise ValueError("a choice is given twice")
        return self


class BackCopyRequest(BackFinishRequest):
    """`after`: the last batch's own `after`; None begins again."""

    after: uuid.UUID | None = None


class BackLeaveRequest(_Model):
    """`confirmed`: the owner's own yes to leaving with nothing copied."""

    confirmed: StrictBool = False


class BackStep(_Model):
    """What one batch did. `after` is where the next one goes on, None when this was the
    last. `failed`: Google did not confirm them; a run from the start tries them
    again."""

    after: uuid.UUID | None
    total: int
    copied: int
    failed: list[BackAppointment]
    conflicts: list[BackAppointment]


class BackStay(_Model):
    """The salon stays on our diary and books again. `left`: copies that Google could
    not be asked to remove; `edited`: copies the owner changed, which stay there;
    `unknown`: copies Google never answered for and does not have now, which may still
    come. "Stay" again after a few minutes tells."""

    left: list[BackAppointment]
    edited: list[BackAppointment]
    unknown: list[BackAppointment]


class BackIncomplete(_Model):
    """The mode did not change: Google does not have everything. What is left."""

    outcome: Literal["incomplete"] = "incomplete"
    view: BackView


type BackAnswer = Annotated[SwitchDone | BackIncomplete, Field(discriminator="outcome")]
