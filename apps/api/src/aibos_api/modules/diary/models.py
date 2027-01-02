"""What the diary's routes take and return (T347). Sizes and shapes match the checks of
`supabase/migrations/20261230210000_diary.sql`, so a refusal is a clean 422."""

import uuid
from datetime import date, datetime
from enum import StrEnum
from itertools import pairwise
from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StrictStr,
    model_validator,
)

from aibos_api.modules.brain.models import (
    FIRST_DATE,
    LAST_DATE,
    Clock,
    block,
    line,
)
from aibos_api.modules.diary.phones import normalize_phone

SHIFTS_A_DAY = 2  # one break


class Mode(StrEnum):
    GOOGLE = "google"
    OWN = "own"


class Approval(StrEnum):
    NEVER = "never"
    FIRST_VISIT = "first_visit"
    ALWAYS = "always"


class AppointmentStatus(StrEnum):
    BOOKED = "booked"
    CANCELLED = "cancelled"
    NO_SHOW = "no_show"


class CustomerChange(StrEnum):
    """What the customer themself did to an appointment through the receptionist
    (T353). A change at the desk clears it."""

    MOVED = "moved"
    CANCELLED = "cancelled"


class Reason(StrEnum):
    """Why a time is not free for this person and treatment, apart from another
    appointment (which nobody can override)."""

    INACTIVE = "staff_inactive"
    SERVICE = "service_not_offered"
    HOURS = "outside_hours"
    TIME_OFF = "time_off"
    GAP = "gap"


class _Model(BaseModel):
    # A refused value may be a name or a phone: an error in a log must not carry it.
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


def _phone(value: str) -> str:
    number = normalize_phone(value)
    if number is None:
        raise ValueError("must be a phone number")
    return number


def _in_range(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise ValueError("must have an offset")
    # The Brain's own bounds: outside them a conversion to another offset can overflow.
    if not FIRST_DATE <= value.date() <= LAST_DATE:
        raise ValueError("must be between 2020 and 2100")
    return value


Instant = Annotated[datetime, AfterValidator(_in_range)]
Day = Annotated[date, Field(ge=FIRST_DATE, le=LAST_DATE)]
Phone = Annotated[StrictStr, Field(max_length=40), AfterValidator(_phone)]
Template = Annotated[StrictStr, Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")]


class Rules(_Model):
    """The booking rules an owner sets. The defaults are what a business with no row
    has."""

    template: Template | None = None
    min_notice_minutes: Annotated[StrictInt, Field(ge=0, le=10080)] = 120
    horizon_days: Annotated[StrictInt, Field(ge=1, le=180)] = 30
    gap_minutes: Annotated[StrictInt, Field(ge=0, le=120)] = 0
    step_minutes: Annotated[
        StrictInt, Field(json_schema_extra={"enum": [5, 10, 15, 20, 30, 60]})
    ] = 15
    cancel_until_minutes: Annotated[StrictInt, Field(ge=0, le=20160)] = 1440
    customer_picks_staff: StrictBool = True
    approval: Approval = Approval.NEVER
    questions: Annotated[
        list[Annotated[StrictStr, line(200)]], Field(max_length=3)
    ] = []

    @model_validator(mode="after")
    def _step(self) -> Self:
        if self.step_minutes not in (5, 10, 15, 20, 30, 60):
            raise ValueError("step_minutes must be 5, 10, 15, 20, 30 or 60")
        return self


class DiarySettings(Rules):
    """`paused_at`: since when nothing in our diary can be booked or changed, because
    its appointments are being copied back to Google (T354); None: no pause.
    `waitlist`: the salon keeps a waiting list (T394). Neither is a rule: saving the
    rules, or a template, changes neither."""

    mode: Mode = Mode.GOOGLE
    paused_at: datetime | None = None
    waitlist: bool = False


class Shift(_Model):
    """Working time on a weekday (0 = Sunday), wall-clock in the business's zone."""

    weekday: Annotated[StrictInt, Field(ge=0, le=6)]
    starts_at: Clock
    ends_at: Clock

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if not self.starts_at < self.ends_at:
            raise ValueError("starts_at must be before ends_at")
        return self


class StaffRequest(_Model):
    """A person as the form saves them, whole: the treatments and the hours replace what
    was there."""

    name: Annotated[StrictStr, line(120)]
    is_active: StrictBool = True
    employee_id: uuid.UUID | None = None
    # No cap of its own: each is a treatment of the Brain, once.
    service_ids: list[uuid.UUID] = []
    hours: Annotated[list[Shift], Field(max_length=7 * SHIFTS_A_DAY)] = []

    @model_validator(mode="after")
    def _week(self) -> Self:
        if len(set(self.service_ids)) != len(self.service_ids):
            raise ValueError("a treatment is listed twice")
        by_day: dict[int, list[Shift]] = {}
        for shift in self.hours:
            by_day.setdefault(shift.weekday, []).append(shift)
        for shifts in by_day.values():
            if len(shifts) > SHIFTS_A_DAY:
                raise ValueError("a day has at most one break")
            shifts.sort(key=lambda s: s.starts_at)
            if any(b.starts_at <= a.ends_at for a, b in pairwise(shifts)):
                raise ValueError("two shifts of one day must have a break between them")
        return self


class StaffView(_Model):
    id: uuid.UUID
    name: str
    is_active: bool
    employee_id: uuid.UUID | None
    service_ids: list[uuid.UUID]
    hours: list[Shift]
    # Booked appointments that have not ended: what a screen says before making the
    # person inactive.
    upcoming_appointments: int


class StaffList(_Model):
    staff: list[StaffView]


class TimeRange(_Model):
    starts_at: Instant
    ends_at: Instant

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if not self.starts_at < self.ends_at:
            raise ValueError("starts_at must be before ends_at")
        if (self.ends_at - self.starts_at).days >= 366:
            raise ValueError("the time off is too long")
        return self


class TimeOffRequest(TimeRange):
    """`staff_id` null: everyone."""

    staff_id: uuid.UUID | None = None


class TimeOffView(_Model):
    id: uuid.UUID
    staff_id: uuid.UUID | None
    starts_at: datetime
    ends_at: datetime


class TimeOffList(_Model):
    time_off: list[TimeOffView]


class AppointmentAnswer(_Model):
    """One of the salon's own questions (`Rules.questions`) with the customer's words
    to it, or null: not answered. Stored together on the appointment (T352). The sizes
    fit the column's check."""

    question: Annotated[StrictStr, line(200)]
    answer: Annotated[StrictStr, block(300)] | None


class AppointmentView(_Model):
    id: uuid.UUID
    staff_id: uuid.UUID
    service_id: uuid.UUID
    service_name: str
    starts_at: datetime
    ends_at: datetime
    customer_name: str
    phone: str
    status: AppointmentStatus
    # Empty for one that was made by hand, or where the salon asks nothing.
    answers: list[AppointmentAnswer]
    # Null: the customer did not change it, or the desk has since.
    customer_change: CustomerChange | None


class GiftMarkView(_Model):
    """What one appointment shows of the gift (T373). `refusal` says why "given" cannot
    be pressed now; null when it can, or was already pressed."""

    visit: int  # 1 to the rule's number
    due: bool
    given: bool  # the gift was given on this day: undo is offered
    refusal: Literal["gift_not_due", "not_started"] | None


class GiftDay(_Model):
    """The gift beside the appointments, by appointment id (T373). A cancelled or
    no-show one, and one before the first day that counts, has no mark."""

    visits: int
    gift: str
    marks: dict[uuid.UUID, GiftMarkView]
    # Customers of the listed phones with a due appointment today: read it of a range
    # that holds today.
    due_today: int


class AppointmentList(_Model):
    # Null: the gift is off, or the business is not on our diary.
    gift: GiftDay | None = None
    appointments: list[AppointmentView]


class GiftRuleRequest(_Model):
    """The gift as the page saves it (T373): the number and the words stay while off."""

    visits: Annotated[StrictInt, Field(ge=3, le=10)]
    gift: Annotated[StrictStr, line(60)]
    on: StrictBool


class GiftRuleView(_Model):
    """`visits` and `gift` are null until first saved; `since` is the first day that
    counts, null while off."""

    visits: int | None
    gift: str | None
    on: bool
    since: date | None
    # Customers with a counted visit since their last gift; 0 while off.
    in_the_middle: int


class GiftPressRequest(_Model):
    """False takes "given" back."""

    given: StrictBool


class GiftWindow(_Model):
    """One appointment's gift after a press."""

    visits: int
    gift: str
    mark: GiftMarkView


class GiftReplayRow(_Model):
    visits: int  # the number of visits tried
    gifts: int  # what it would have given in the last 91 days


class GiftTermsView(_Model):
    """The terms suggested by code from the salon's own history (T373, points 11 and
    12). With `little_data` no AI is offered."""

    suggested: int
    little_data: bool
    under_a_year: bool
    gap_days: int | None
    returning: int
    recent_visits: int  # in the last 91 days
    replay: list[GiftReplayRow]  # 3 to 10 visits


class GiftSuggestRequest(_Model):
    language: Literal["he", "en"]  # the page's


class SuggestedGift(_Model):
    visits: int
    gift: str


class GiftSuggestionAnswer(_Model):
    """Null: the AI did not suggest this time. Nothing was saved."""

    suggestion: SuggestedGift | None


class TimeOffAdded(_Model):
    """The time off, and the booked appointments inside it. None of them was moved."""

    time_off: TimeOffView
    affected: list[AppointmentView]


class AppointmentRequest(_Model):
    """`request_key` is made by the caller once per form: the same key and details again
    return the appointment it made; other details under it are refused.
    `duration_minutes` is needed when the treatment has no length. `outside_rules`
    books a time that is not free by the rules (hours, time off, gap); a time that holds
    another appointment is refused whatever it says. `waitlist_id`: saved from a row of
    the waiting list (T394). The request it names ends with this booking; if it is gone,
    nothing is booked (`waitlist_gone`)."""

    request_key: uuid.UUID
    staff_id: uuid.UUID
    service_id: uuid.UUID
    starts_at: Instant
    duration_minutes: Annotated[StrictInt, Field(ge=5, le=1440)] | None = None
    customer_name: Annotated[StrictStr, line(100)]
    phone: Phone
    outside_rules: StrictBool = False
    waitlist_id: uuid.UUID | None = None


class MoveRequest(_Model):
    """The length does not change. No `staff_id`: the same person. `waitlist_id`: as in
    `AppointmentRequest`."""

    starts_at: Instant
    staff_id: uuid.UUID | None = None
    outside_rules: StrictBool = False
    waitlist_id: uuid.UUID | None = None


class CustomerBooking(_Model):
    """What a customer's yes books (T352). Never a request body: code builds it.
    `request_key` is made by code from the booking, so the same yes again is the same
    appointment. The treatment's length and name are not here: they are the published
    version's (`customer.Treatment`)."""

    request_key: uuid.UUID
    staff_id: uuid.UUID
    starts_at: Instant
    customer_name: Annotated[StrictStr, line(100)]
    phone: Phone
    answers: Annotated[list[AppointmentAnswer], Field(max_length=3)] = []


class NoShowRequest(_Model):
    """False takes a mark back."""

    no_show: StrictBool


class StaffFreeTimes(_Model):
    staff_id: uuid.UUID
    starts: list[datetime]


class FreeTimes(_Model):
    """Per active person who does the treatment, the starts that are free, earliest
    first, in the business's zone."""

    service_id: uuid.UUID
    duration_minutes: int | None
    staff: list[StaffFreeTimes]
