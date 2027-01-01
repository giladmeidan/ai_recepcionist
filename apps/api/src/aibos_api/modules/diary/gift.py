"""A small gift for a regular customer (T373): the count, worked out on every read.
Pure: the caller reads the appointments and the rule, and gives the clock and the
salon's zone. Nothing is stored but the "given" mark on an appointment.

A VISIT is a phone number's local day (by the appointment's start, in the salon's zone)
that holds a `booked` appointment which has ended, on or after the first day that
counts.
So two appointments on one day are one visit, a move counts once, on its new day, and a
family on one phone is counted together. A mark counts only while its appointment is
`booked`, and only if it was made on the appointment's local day or later: "given" is
never pressed before the day, so an earlier mark is one that was moved on with it.
"""

import uuid
from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from zoneinfo import ZoneInfo

from aibos_api.modules.diary.models import AppointmentStatus


class Refusal(StrEnum):
    """Why a press is refused: the details of the route's `appointment_state`."""

    OFF = "gift_off"  # turned off, or the business is not on our diary
    NOT_DUE = "gift_not_due"
    NOT_STARTED = "not_started"


@dataclass(frozen=True)
class GiftAppointment:
    """What the count reads of an appointment. No name: it needs none."""

    id: uuid.UUID
    phone: str
    starts_at: datetime
    ends_at: datetime
    status: AppointmentStatus
    given_at: datetime | None  # when "given" was pressed, whether or not it counts


@dataclass(frozen=True)
class Rule:
    """The gift as the owner set it, while it is on."""

    visits: int
    since: date  # the first day that counts


@dataclass(frozen=True)
class Mark:
    """What one appointment shows, in the day and in its window."""

    visit: int  # 1 to the rule's number
    due: bool
    given: bool  # the gift was given on this day: undo is offered
    # Why "given" cannot be pressed now; None when it can, or was already pressed.
    refusal: Refusal | None


@dataclass(frozen=True)
class Count:
    marks: Mapping[uuid.UUID, Mark] = field(default_factory=dict)
    # Customers with a counted visit since their last gift.
    in_the_middle: int = 0
    # Customers with a due appointment today, of the phones `count` was given: the
    # listed ones on a day's read, not the whole business.
    due_today: int = 0


@dataclass(frozen=True)
class Press:
    refusal: Refusal | None = None
    # The appointments whose `gift_given_at` is to be set to now ("given") or cleared
    # (undo). Empty when refused, and when the press changes nothing.
    write: tuple[uuid.UUID, ...] = ()


def _day(one: GiftAppointment, zone: ZoneInfo) -> date:
    return one.starts_at.astimezone(zone).date()


def _marked(one: GiftAppointment, zone: ZoneInfo) -> bool:
    """Whether its "given" mark counts."""
    return (
        one.status is AppointmentStatus.BOOKED
        and one.given_at is not None
        and one.given_at.astimezone(zone).date() >= _day(one, zone)
    )


def visit_days(
    appointments: Iterable[GiftAppointment],
    zone: ZoneInfo,
    now: datetime,
    since: date | None = None,
) -> dict[str, list[date]]:
    """Each phone's visits, earliest first."""
    days: dict[str, set[date]] = {}
    for one in appointments:
        if one.status is not AppointmentStatus.BOOKED or one.ends_at > now:
            continue
        day = _day(one, zone)
        if since is None or day >= since:
            days.setdefault(one.phone, set()).add(day)
    return {phone: sorted(found) for phone, found in days.items()}


def _given_days(
    appointments: Iterable[GiftAppointment], zone: ZoneInfo
) -> dict[str, list[date]]:
    days: dict[str, set[date]] = {}
    for one in appointments:
        if _marked(one, zone):
            days.setdefault(one.phone, set()).add(_day(one, zone))
    return {phone: sorted(found) for phone, found in days.items()}


def _mark(
    day: date,
    today: date,
    visits: Sequence[date],
    gifts: Sequence[date],
    rule: Rule,
) -> Mark:
    before = bisect_left(gifts, day)  # the gifts before this day
    start = bisect_right(visits, gifts[before - 1]) if before else 0
    number = bisect_left(visits, day) - start + 1
    given = before < len(gifts) and gifts[before] == day
    due = number >= rule.visits and before == len(gifts)
    refusal = None
    if not given and not due:
        refusal = Refusal.NOT_DUE
    elif not given and day > today:
        refusal = Refusal.NOT_STARTED
    return Mark(min(number, rule.visits), due, given, refusal)


def count(
    appointments: Sequence[GiftAppointment],
    rule: Rule | None,
    zone: ZoneInfo,
    now: datetime,
) -> Count:
    """The marks by appointment id and the two numbers of customers. `appointments`
    holds every appointment of the phones it names, from `rule.since` on. None for
    `rule` (off, or not our diary) is nothing at all. A cancelled or no-show
    appointment, and one before `since`, has no mark."""
    if rule is None:
        return Count()
    visits = visit_days(appointments, zone, now, rule.since)
    gifts = _given_days(appointments, zone)
    today = now.astimezone(zone).date()
    marks: dict[uuid.UUID, Mark] = {}
    due_today: set[str] = set()
    for one in appointments:
        day = _day(one, zone)
        if one.status is not AppointmentStatus.BOOKED or day < rule.since:
            continue
        mark = _mark(
            day, today, visits.get(one.phone, ()), gifts.get(one.phone, ()), rule
        )
        marks[one.id] = mark
        if mark.due and day == today:
            due_today.add(one.phone)
    in_the_middle = sum(
        phone not in gifts or days[-1] > gifts[phone][-1]
        for phone, days in visits.items()
    )
    return Count(marks, in_the_middle, len(due_today))


def press(
    appointments: Sequence[GiftAppointment],
    rule: Rule | None,
    zone: ZoneInfo,
    now: datetime,
    appointment_id: uuid.UUID,
    *,
    given: bool,
) -> Press:
    """What a press of "given" (`given` True) or of undo (False) on one appointment
    does. The appointments of one phone on one day act as one. Who may press is the
    caller's to check."""
    if rule is None:
        return Press(Refusal.OFF)
    mark = count(appointments, rule, zone, now).marks.get(appointment_id)
    if mark is None:
        return Press(Refusal.NOT_DUE)
    if mark.given == given:
        return Press()  # a second press: the same answer
    if given:
        return Press(mark.refusal) if mark.refusal else Press(write=(appointment_id,))
    one = next(a for a in appointments if a.id == appointment_id)
    return Press(
        write=tuple(
            a.id
            for a in appointments
            if a.phone == one.phone
            and _marked(a, zone)
            and _day(a, zone) == _day(one, zone)
        )
    )
