"""The count of the gift for a regular customer (T373, points 4 to 9): tables of cases,
no database. The salon is in Israel and the gift comes on the 5th visit."""

import uuid
from dataclasses import replace
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from aibos_api.modules.diary.gift import (
    GiftAppointment,
    Refusal,
    Rule,
    count,
    press,
)
from aibos_api.modules.diary.models import AppointmentStatus

ZONE = ZoneInfo("Asia/Jerusalem")
TODAY = date(2027, 5, 20)
NOW = datetime(2027, 5, 20, 12, 0, tzinfo=ZONE)
SINCE = date(2027, 1, 1)
RULE = Rule(visits=5, since=SINCE)
GAL, NOA = "+972501111111", "+972502222222"
BOOKED = AppointmentStatus.BOOKED
CANCELLED = AppointmentStatus.CANCELLED
NO_SHOW = AppointmentStatus.NO_SHOW


def at(
    day: int | date,
    clock: str = "10:00",
    *,
    phone: str = GAL,
    status: AppointmentStatus = BOOKED,
    given: bool = False,
    minutes: int = 30,
) -> GiftAppointment:
    """An appointment `day` days from today (or on that date), at that local time.
    `given`: marked during it."""
    local = day if isinstance(day, date) else TODAY + timedelta(days=day)
    starts = datetime.combine(local, datetime.strptime(clock, "%H:%M").time(), ZONE)
    return GiftAppointment(
        id=uuid.uuid4(),
        phone=phone,
        starts_at=starts,
        ends_at=starts + timedelta(minutes=minutes),
        status=status,
        given_at=starts if given else None,
    )


def weekly(*days: int) -> list[GiftAppointment]:
    return [at(day) for day in days]


def seen(
    appointments: list[GiftAppointment],
    one: GiftAppointment,
    rule: Rule | None = RULE,
    now: datetime = NOW,
) -> tuple[int, bool, bool] | None:
    mark = count(appointments, rule, ZONE, now).marks.get(one.id)
    return None if mark is None else (mark.visit, mark.due, mark.given)


def test_the_fifth_visit_is_due_and_the_fourth_is_not() -> None:
    history = weekly(-28, -21, -14, -7, 0)
    assert seen(history, history[3]) == (4, False, False)
    assert seen(history, history[4]) == (5, True, False)


def test_a_gift_not_given_stays_due_and_the_number_shown_stops_at_the_rule() -> None:
    history = weekly(-35, -28, -21, -14, -7, 0)
    assert seen(history, history[4]) == (5, True, False)
    assert seen(history, history[5]) == (5, True, False)


def test_every_coming_appointment_shows_it_until_it_is_given() -> None:
    history = weekly(-28, -21, -14, -7, 3, 10)
    assert seen(history, history[4]) == (5, True, False)
    assert seen(history, history[5]) == (5, True, False)


def test_after_the_gift_the_next_visit_is_the_first() -> None:
    history = weekly(-35, -28, -21, -14)
    history += [at(-7, given=True), at(0)]
    assert seen(history, history[4]) == (5, False, True)
    assert seen(history, history[5]) == (1, False, False)


def test_a_gift_given_later_settles_an_earlier_day() -> None:
    history = weekly(-35, -28, -21, -14, -7)
    history.append(at(0, given=True))
    assert seen(history, history[4]) == (5, False, False)
    assert seen(history, history[5]) == (5, False, True)


@pytest.mark.parametrize("status", [CANCELLED, NO_SHOW])
def test_one_marked_away_later_lowers_the_later_counts_only(
    status: AppointmentStatus,
) -> None:
    history = [at(-28), at(-21, status=status), at(-14), at(-7), at(0)]
    assert seen(history, history[0]) == (1, False, False)
    assert seen(history, history[1]) is None
    assert seen(history, history[4]) == (4, False, False)


@pytest.mark.parametrize("status", [CANCELLED, NO_SHOW])
def test_a_mark_counts_only_while_its_appointment_is_booked(
    status: AppointmentStatus,
) -> None:
    history = weekly(-35, -28, -21, -14)
    history += [at(-7, status=status, given=True), at(0)]
    assert seen(history, history[5]) == (5, True, False)


def moved(one: GiftAppointment, days: int) -> GiftAppointment:
    return replace(
        one,
        starts_at=one.starts_at + timedelta(days=days),
        ends_at=one.ends_at + timedelta(days=days),
    )


def test_a_marked_appointment_moved_to_a_later_day_is_not_given() -> None:
    marked = moved(at(0, given=True), 28)  # "given" today, then moved four weeks on
    four = weekly(-28, -21, -14, -7)
    next_week, later = at(7), at(21)
    history = [*four, next_week, later, marked]
    assert seen(history, next_week) == (5, True, False)
    assert seen(history, marked) == (5, True, False)
    # once the ones before it have happened, they count and stay due
    then = NOW + timedelta(days=28)
    assert seen(history, next_week, now=then) == (5, True, False)
    assert seen(history, marked, now=then) == (5, True, False)
    assert count(history, RULE, ZONE, then).due_today == 1
    result = press(history, RULE, ZONE, then, marked.id, given=True)
    assert (result.refusal, result.write) == (None, (marked.id,))  # written again


def test_a_marked_appointment_moved_to_an_earlier_day_keeps_its_mark() -> None:
    marked = moved(at(0, given=True), -1)
    history = [*weekly(-29, -22, -15, -8), marked]
    assert seen(history, marked) == (5, False, True)


def test_the_day_of_the_press_is_the_salons_day() -> None:
    # 00:30 local on the appointment's day is still the day before in UTC.
    one = replace(
        at(0, "00:30"), given_at=datetime(2027, 5, 19, 21, 30, tzinfo=ZoneInfo("UTC"))
    )
    assert seen([*weekly(-28, -21, -14, -7), one], one) == (5, False, True)


def test_two_appointments_of_one_phone_on_one_day_are_one_visit() -> None:
    # Two names on one number are one phone, so one count.
    history = [*weekly(-21, -14), at(-7, "09:00"), at(-7, "17:00"), at(0)]
    assert seen(history, history[-1]) == (4, False, False)


def test_two_phones_are_two_counts() -> None:
    history = [*weekly(-28, -21, -14, -7), at(0), at(0, phone=NOA)]
    assert seen(history, history[-1]) == (1, False, False)
    assert seen(history, history[-2]) == (5, True, False)


def test_the_day_is_the_salons_day_around_midnight_and_the_clock_change() -> None:
    now = datetime(2027, 4, 20, 12, 0, tzinfo=ZONE)
    # 2027-03-26: Israel's clock moves forward. 00:30 is still the 25th in UTC.
    one_day = [at(date(2027, 3, 26), "00:30"), at(date(2027, 3, 26), "22:00")]
    after = at(date(2027, 4, 1))
    assert seen([*one_day, after], after, now=now) == (2, False, False)
    two_days = [at(date(2027, 3, 26), "23:30"), at(date(2027, 3, 27), "00:30")]
    assert seen([*two_days, after], after, now=now) == (3, False, False)


def test_only_an_ended_visit_on_or_after_the_first_day_counts() -> None:
    before = at(date(2026, 12, 31))
    first = at(SINCE)
    running = at(0, "11:45")  # ends 12:15
    later = at(7)
    history = [before, first, running, later]
    assert seen(history, before) is None
    assert seen(history, later) == (2, False, False)
    ended = datetime(2027, 5, 20, 12, 15, tzinfo=ZONE)
    assert seen(history, later, now=ended) == (3, False, False)


def test_a_new_number_applies_at_once_and_on_again_starts_from_zero() -> None:
    history = weekly(-21, -14, -7, 0)
    assert seen(history, history[3]) == (4, False, False)
    assert seen(history, history[3], Rule(4, SINCE)) == (4, True, False)
    assert seen(history, history[3], Rule(5, TODAY)) == (1, False, False)


def test_off_there_are_no_marks_and_nobody_in_the_middle() -> None:
    result = count(weekly(-28, -21, -14, -7, 0), None, ZONE, NOW)
    assert (result.marks, result.in_the_middle, result.due_today) == ({}, 0, 0)


def test_who_is_in_the_middle_has_a_counted_visit_since_their_last_gift() -> None:
    history = [
        at(-7),  # GAL: one visit
        at(-14, phone=NOA),
        at(-7, phone=NOA, given=True),  # given: starts again
        at(-7, phone="+972503333333", given=True),
        at(0, "09:00", phone="+972503333333"),  # one since the gift
        at(3, phone="+972504444444"),  # only coming
        at(-7, phone="+972505555555", status=NO_SHOW),
    ]
    assert count(history, RULE, ZONE, NOW).in_the_middle == 2


def test_the_customers_due_today_are_counted_once_each() -> None:
    history = [
        *weekly(-28, -21, -14, -7),
        at(0, "09:00"),
        at(0, "17:00"),
        at(0, phone=NOA),
        at(1),  # due too, but not today
    ]
    assert count(history, RULE, ZONE, NOW).due_today == 1


# --- the press ------------------------------------------------------------------------


def pressed(
    history: list[GiftAppointment],
    one: GiftAppointment,
    *,
    given: bool = True,
    rule: Rule | None = RULE,
) -> tuple[Refusal | None, tuple[uuid.UUID, ...]]:
    result = press(history, rule, ZONE, NOW, one.id, given=given)
    return result.refusal, result.write


def test_given_marks_the_one_pressed_from_the_start_of_its_day() -> None:
    history = [*weekly(-28, -21, -14, -7), at(0, "18:00")]
    assert pressed(history, history[4]) == (None, (history[4].id,))
    assert count(history, RULE, ZONE, NOW).marks[history[4].id].refusal is None


@pytest.mark.parametrize(
    ("days", "index", "refusal"),
    [
        ((-21, -14, -7, 0), 3, Refusal.NOT_DUE),
        ((-28, -21, -14, -7, 1), 4, Refusal.NOT_STARTED),
        ((-14, -7, 1), 2, Refusal.NOT_DUE),
    ],
)
def test_given_is_refused_when_not_due_or_not_yet(
    days: tuple[int, ...], index: int, refusal: Refusal
) -> None:
    history = weekly(*days)
    assert pressed(history, history[index]) == (refusal, ())
    assert count(history, RULE, ZONE, NOW).marks[history[index].id].refusal == refusal


@pytest.mark.parametrize("given", [True, False])
def test_a_press_is_refused_off_and_on_one_that_shows_nothing(given: bool) -> None:
    history = [*weekly(-28, -21, -14, -7), at(0, status=CANCELLED, given=True)]
    one = history[-1]
    assert pressed(history, one, given=given) == (Refusal.NOT_DUE, ())
    assert pressed(history, history[0], given=given, rule=None) == (Refusal.OFF, ())


def test_a_second_press_changes_nothing_on_either_appointment_of_the_day() -> None:
    history = [*weekly(-28, -21, -14, -7), at(0, "09:00", given=True), at(0, "17:00")]
    assert seen(history, history[4]) == seen(history, history[5]) == (5, False, True)
    assert pressed(history, history[4]) == (None, ())
    assert pressed(history, history[5]) == (None, ())


def test_undo_clears_the_day_from_either_and_a_second_undo_changes_nothing() -> None:
    marked = at(0, "09:00", given=True)
    other = at(0, "17:00")
    history = [*weekly(-28, -21, -14, -7), marked, other]
    assert pressed(history, other, given=False) == (None, (marked.id,))
    plain = weekly(-28, -21, -14, -7, 0)
    assert pressed(plain, plain[4], given=False) == (None, ())


def test_undo_writes_only_the_marks_of_that_phone_and_day() -> None:
    older = at(-40, given=True)  # the same phone's gift before
    theirs = at(0, phone=NOA, given=True)  # another phone, the same day
    gone = at(0, "08:00", status=NO_SHOW, given=True)
    marked = at(0, "09:00", given=True)
    history = [older, *weekly(-28, -21, -14, -7), theirs, gone, marked]
    assert pressed(history, marked, given=False) == (None, (marked.id,))
