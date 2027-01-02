"""What the waiting list's routes take and return (T394). Shapes match the checks of
`supabase/migrations/20270102120000_diary_waitlist.sql`."""

import uuid
from datetime import date, datetime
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

from aibos_api.modules.brain.models import Clock, line
from aibos_api.modules.diary.models import AppointmentView, Day, Instant, Phone


class _Model(BaseModel):
    # As in `models.py`: an error in a log must not carry a name or a phone.
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class WaitlistRequest(_Model):
    """One customer who waits. `any_time`: whatever opens from today to a month ahead,
    with no days of its own. Otherwise both days are needed, the salon's local days; a
    first day that passed becomes today and a last day past a month is cut."""

    customer_name: Annotated[StrictStr, line(100)]
    phone: Phone
    service_id: uuid.UUID
    staff_id: uuid.UUID | None = None  # null: anybody
    any_time: StrictBool
    first_day: Day | None = None
    last_day: Day | None = None
    from_time: Clock | None = None  # the start is at or after it
    until_time: Clock | None = None  # and before this
    weekdays: (
        Annotated[
            list[Annotated[StrictInt, Field(ge=0, le=6)]],
            Field(min_length=1, max_length=7),
        ]
        | None
    ) = None  # 0 = Sunday; null: every day

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        days = (self.first_day, self.last_day)
        if self.any_time and days != (None, None):
            raise ValueError("any_time has no days of its own")
        if not self.any_time and (self.first_day is None or self.last_day is None):
            raise ValueError("first_day and last_day are both needed")
        if self.first_day and self.last_day and self.first_day > self.last_day:
            raise ValueError("first_day must not be after last_day")
        if self.from_time and self.until_time and self.from_time >= self.until_time:
            raise ValueError("from_time must be before until_time")
        return self


class WaitlistFit(_Model):
    """The earliest free time that fits, and who is free."""

    staff_id: uuid.UUID
    starts_at: datetime
    ends_at: datetime


class CalledStretch(_Model):
    """A free stretch the customer was phoned about: no start inside it is shown."""

    starts_at: datetime
    ends_at: datetime


class WaitlistRow(_Model):
    """`fit` is null while nothing free fits. `appointment`: the earliest coming one of
    the same number and treatment, which the salon would move and not add to."""

    id: uuid.UUID
    customer_name: str
    phone: str
    service_id: uuid.UUID  # may be gone from the Brain: then nothing fits
    staff_id: uuid.UUID | None
    any_time: bool
    first_day: date
    last_day: date
    from_time: str | None
    until_time: str | None
    weekdays: list[int] | None
    called_at: datetime | None
    called: list[CalledStretch]
    created_at: datetime
    appointment: AppointmentView | None
    fit: WaitlistFit | None


class WaitlistView(_Model):
    """`on` is false while the list is turned off, and while the salon books in Google
    or its diary is paused: then nothing was looked at. `rows`: who fits a free time
    first, then who still waits; each part by what ends first."""

    on: bool
    rows: list[WaitlistRow]


class WaitlistCount(_Model):
    """`waiting` is everybody on the list, the ones in `fits` included."""

    waiting: int
    fits: int


class WaitlistAdded(_Model):
    """The request as stored. `replaced`: the same number already waited for the same
    treatment, and this one took its place."""

    row: WaitlistRow
    replaced: bool


class WaitlistCallRequest(_Model):
    """`starts_at` is the start that was shown; `called` false takes the mark of the
    stretch it is in back."""

    starts_at: Instant
    called: StrictBool


class WaitlistSwitchRequest(_Model):
    on: StrictBool
