"""T394: who of the waiting list fits a free time (pure). The cases are on fixed days in
Israel; over random diaries the starts are `free_starts`' own, read through `inside`."""

import random
import uuid
from collections.abc import Iterable
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta

import pytest
from aibos_api.modules.brain.models import HoursEntry
from aibos_api.modules.diary.free import PersonDay, free_starts, opening_hours
from aibos_api.modules.diary.models import Shift
from aibos_api.modules.diary.waitlist_match import (
    Coming,
    Openings,
    Person,
    Waiting,
    answers,
    anybody_works,
    inside,
    is_open,
    order_key,
    weekday_of,
)
from aibos_api.modules.identity.businesses import business_zone
from aibos_api.modules.integrations.availability import Interval

ZONE = business_zone("Asia/Jerusalem")
SUNDAY = date(2027, 1, 10)
NOW = datetime(2027, 1, 10, 6, 0, tzinfo=UTC)  # Sunday, 08:00 in Israel
CUT, COLOR = uuid.UUID(int=1), uuid.UUID(int=2)
NOA, MAYA = uuid.UUID(int=10), uuid.UUID(int=11)
EVERY_DAY = [Shift(weekday=d, starts_at="09:00", ends_at="17:00") for d in range(7)]


def at(clock: str, day: date = SUNDAY) -> datetime:
    return datetime.combine(day, time.fromisoformat(clock), tzinfo=ZONE)


def in_days(days: int) -> date:
    return SUNDAY + timedelta(days=days)


def between(start: str, end: str, day: date = SUNDAY) -> Interval:
    return Interval(at(start, day), at(end, day))


def busy(*free: Interval, days: int = 35) -> list[Interval]:
    """Every working hour of every day taken but `free`."""
    found: list[Interval] = []
    for n in range(days):
        cursor, end = at("09:00", in_days(n)), at("17:00", in_days(n))
        for gap in sorted(free, key=lambda i: i.start):
            if cursor <= gap.start < end:
                found.append(Interval(cursor, gap.start))
                cursor = gap.end
        found.append(Interval(cursor, end))
    return [i for i in found if i.start < i.end]


def person(
    who: uuid.UUID = NOA,
    *free: Interval,
    shifts: list[Shift] = EVERY_DAY,
    services: frozenset[uuid.UUID] = frozenset({CUT}),
) -> Person:
    """Somebody whose whole month is taken but `free`; with none given, all free."""
    taken = busy(*free) if free else []
    return Person(who, services, PersonDay(opening_hours(shifts, []), taken, []))


def openings(
    *people: Person,
    now: datetime = NOW,
    step: int = 60,
    gap: int = 0,
    horizon: int = 30,
) -> Openings:
    today = now.astimezone(ZONE).date()
    return Openings(
        people,
        gap_minutes=gap,
        step_minutes=step,
        zone=ZONE,
        now=now,
        last_day=today + timedelta(days=horizon),
    )


def waiting(**fields: object) -> Waiting:
    return replace(
        Waiting(
            id=uuid.uuid4(),
            service_id=CUT,
            staff_id=None,
            any_time=False,
            first_day=SUNDAY,
            last_day=in_days(30),
            from_time=None,
            until_time=None,
            weekdays=None,
            called=(),
            created_at=NOW - timedelta(hours=1),
        ),
        **fields,  # type: ignore[arg-type]
    )


def first(
    found: Openings,
    one: Waiting,
    minutes: int | None = 60,
    there: Coming | None = None,
) -> tuple[str, uuid.UUID] | None:
    fit = found.first(one, minutes, there)
    return None if fit is None else (f"{fit.starts_at:%d %H:%M}", fit.staff_id)


def test_the_earliest_start_is_shown_with_its_person() -> None:
    noa = person(NOA, between("12:00", "13:00"))
    maya = person(MAYA, between("11:00", "13:00"))
    found = openings(noa, maya)
    assert first(found, waiting()) == ("10 11:00", MAYA)
    assert first(found, waiting(staff_id=NOA)) == ("10 12:00", NOA)
    # A tie: the diary's order, whoever it is.
    assert first(found, waiting(from_time=time(12))) == ("10 12:00", NOA)
    assert first(openings(maya, noa), waiting(from_time=time(12))) == (
        "10 12:00",
        MAYA,
    )


@pytest.mark.parametrize(
    ("fields", "shown"),
    [
        ({}, "10 10:00"),
        ({"first_day": in_days(1)}, "11 15:00"),
        ({"last_day": SUNDAY, "from_time": time(11)}, None),
        ({"weekdays": frozenset({2})}, "12 09:00"),  # Tuesday
        ({"weekdays": frozenset({0, 1}), "first_day": in_days(1)}, "11 15:00"),
        ({"from_time": time(10)}, "10 10:00"),  # at or after
        ({"from_time": time(10, 1)}, "11 15:00"),
        ({"until_time": time(10)}, "12 09:00"),  # before, not at
        ({"from_time": time(11), "until_time": time(15)}, None),
        ({"staff_id": MAYA}, None),
        ({"service_id": COLOR}, None),  # a deleted one, or one nobody here does
    ],
)
def test_a_request_is_held_to_what_was_asked(
    fields: dict[str, object], shown: str | None
) -> None:
    noa = person(
        NOA,
        between("10:00", "11:00"),
        between("15:00", "16:00", in_days(1)),
        between("09:00", "10:00", in_days(2)),
    )
    fit = first(openings(noa), waiting(**fields))
    assert (fit and fit[0]) == shown


def test_the_length_the_past_and_the_last_bookable_day_hold() -> None:
    noa = person(NOA, between("10:00", "11:00"), between("10:00", "12:00", in_days(5)))
    assert first(openings(noa), waiting(), 60) == ("10 10:00", NOA)
    assert first(openings(noa), waiting(), 61) == ("15 10:00", NOA)
    assert first(openings(noa), waiting(), None) is None  # no length
    # Ten minutes before it is shown, whatever the shortest notice; once gone, never.
    near = at("09:50")
    assert first(openings(noa, now=near), waiting()) == ("10 10:00", NOA)
    gone = at("10:01")
    assert first(openings(noa, now=gone), waiting()) == ("15 10:00", NOA)
    assert first(openings(noa, now=gone, horizon=4), waiting()) is None
    assert first(openings(noa, now=gone, horizon=5), waiting()) is not None


def test_the_gap_between_appointments_holds() -> None:
    noa = person(NOA, between("10:00", "11:00"), between("12:00", "14:30"))
    assert first(openings(noa, gap=15, step=15), waiting()) == ("10 12:15", NOA)


def test_an_appointment_there_already_bounds_what_fits() -> None:
    friday = in_days(5)
    there = Coming(at("12:00", friday), at("13:00", friday))
    everywhere = openings(person())
    later = openings(
        person(
            NOA,
            between("12:30", "15:00", friday),
            between("09:00", "10:00", in_days(6)),
        )
    )
    sooner = openings(person(NOA, between("10:00", "11:00", in_days(4))))
    any_time, chosen = waiting(any_time=True), waiting()
    assert first(sooner, any_time, 60, there) == ("14 10:00", NOA)
    assert first(later, any_time, 60, there) is None
    # A chosen range fits both sides of it, and never over it.
    assert first(later, chosen, 60, there) == ("15 13:00", NOA)
    last = waiting(any_time=True, first_day=friday)
    assert first(everywhere, last, 120, there) == ("15 09:00", NOA)
    assert first(
        everywhere, waiting(from_time=time(11), first_day=friday), 120, there
    ) == (
        "15 13:00",
        NOA,
    )


def test_a_call_marks_the_whole_stretch_and_another_time_still_counts() -> None:
    noa = person(NOA, between("10:00", "12:00"), between("15:00", "16:00"))
    maya = person(MAYA, between("11:30", "13:00"))
    found = openings(noa, maya, step=30)
    one = waiting()
    # 10:00 to 11:00 by Noa, 11:30 and 12:00 by Maya: one stretch, whoever is free.
    marked = found.stretch(one, 60, None, at("10:00"))
    assert marked == between("10:00", "13:00")
    called = waiting(called=(marked,))
    assert first(found, called) == ("10 15:00", NOA)
    again = found.stretch(called, 60, None, at("15:00"))
    both = waiting(called=(marked, again))
    assert first(found, both) is None
    # The hour beside a marked one opens: another time.
    wider = openings(person(NOA, between("14:00", "16:00")), step=30)
    assert first(wider, waiting(called=(again,))) == ("10 14:00", NOA)


def test_an_appointment_between_two_free_times_parts_the_stretch() -> None:
    """Treatments shorter than the step: two starts one step apart may not touch."""
    split = between("09:00", "10:15"), between("10:30", "12:00")
    noa = openings(person(NOA, *split), step=30)
    marked = noa.stretch(waiting(), 15, None, at("10:00"))
    assert marked == between("09:00", "10:15")
    assert noa.stretch(waiting(), 15, None, at("10:30")) == between("10:30", "11:45")
    assert first(noa, waiting(called=(marked,)), 15) == ("10 10:30", NOA)
    # Somebody else is free across it: one stretch again.
    both = openings(
        person(NOA, *split), person(MAYA, between("10:00", "11:00")), step=30
    )
    assert both.stretch(waiting(), 15, None, at("10:00")) == between("09:00", "11:45")


def test_a_stretch_is_marked_also_when_the_time_has_gone() -> None:
    nothing = openings(person(NOA, between("15:00", "16:00", in_days(3))))
    assert nothing.stretch(waiting(), 60, None, at("10:00")) == between(
        "10:00", "11:00"
    )
    # The shown start passed during the call: the rest of its stretch goes with it.
    noa = person(NOA, between("10:00", "12:00"))
    during = openings(noa, now=at("10:02"), step=15)
    assert during.stretch(waiting(), 60, None, at("10:00")) == between("10:00", "12:00")
    # The treatment was deleted meanwhile, so nobody knows its length.
    assert nothing.stretch(waiting(), None, None, at("10:00")) == between(
        "10:00", "11:00"
    )


@pytest.mark.parametrize(
    ("change", "shown", "marked"),
    [
        # Clocks go forward on Friday 26 March 2027: 02:00 is 03:00.
        (date(2027, 3, 26), ["00:00", "01:00", "03:00"], "04:00"),
        # Clocks go back on Sunday 31 October 2027: 01:00 is there twice, shown once,
        # and the person is free all the night.
        (date(2027, 10, 31), ["00:00", "01:00", "02:00", "03:00"], "04:00"),
    ],
)
def test_on_the_two_clock_changes(change: date, shown: list[str], marked: str) -> None:
    nights = [Shift(weekday=d, starts_at="00:00", ends_at="04:00") for d in range(7)]
    noa = person(shifts=nights)
    now = at("23:30", change - timedelta(days=1))
    found = openings(noa, now=now)
    seen: list[str] = []
    for hour in range(5):
        one = waiting(
            first_day=change,
            last_day=change,
            from_time=time(hour),
            until_time=time(hour, 30),
        )
        fit = found.first(one, 60, None)
        if fit is not None:
            seen.append(f"{fit.starts_at:%H:%M}")
    assert seen == shown
    whole = waiting(first_day=change, last_day=change)
    stretch = found.stretch(whole, 60, None, at("00:00", change))
    assert f"{stretch.end.astimezone(ZONE):%H:%M}" == marked


def utc(found: Iterable[datetime]) -> list[datetime]:
    """On the wall clock a sum is wrong at a change."""
    return [start.astimezone(UTC) for start in found]


def test_over_random_diaries_the_starts_are_free_starts_own() -> None:
    """The stretches are worked out once for everybody; `free_starts` for each person
    and treatment is the truth they are held to."""
    rng = random.Random(394)
    matched = 0
    for _ in range(60):
        begin = rng.choice([SUNDAY, date(2027, 3, 20), date(2027, 10, 25)])
        now = at("00:00", begin) + timedelta(minutes=rng.randrange(0, 2880))
        today = now.astimezone(ZONE).date()
        step, gap = rng.choice([5, 10, 15, 20, 30, 60]), rng.choice([0, 0, 10, 25])
        people = []
        for n in range(rng.randrange(1, 4)):
            shifts = []
            for day in rng.sample(range(7), rng.randrange(1, 8)):
                cut = sorted(rng.sample(range(0, 1440, 5), 4))
                for a, b in ((cut[0], cut[1]), (cut[2], cut[3])):
                    shifts.append(
                        Shift(
                            weekday=day,
                            starts_at=f"{a // 60:02}:{a % 60:02}",
                            ends_at=f"{b // 60:02}:{b % 60:02}",
                        )
                    )
            held = [
                Interval(start, start + timedelta(minutes=rng.randrange(5, 400)))
                for start in (
                    now + timedelta(minutes=rng.randrange(-2000, 14 * 1440))
                    for _ in range(rng.randrange(0, 40))
                )
            ]
            half = len(held) // 2
            people.append(
                Person(
                    uuid.UUID(int=100 + n),
                    frozenset({CUT}) if rng.random() < 0.8 else frozenset({COLOR}),
                    PersonDay(opening_hours(shifts, []), held[:half], held[half:]),
                )
            )
        minutes, horizon = rng.choice([5, 30, 45, 60, 135]), rng.randrange(1, 14)
        found = openings(*people, now=now, step=step, gap=gap, horizon=horizon)
        for _ in range(20):
            hours = sorted(rng.sample(range(0, 1440, 5), 2))
            soon = now + timedelta(minutes=rng.randrange(1, 9000))
            there = rng.choice([None, Coming(soon, soon + timedelta(minutes=50))])
            one = waiting(
                staff_id=rng.choice([None, None, people[0].id]),
                any_time=rng.random() < 0.5,
                first_day=today + timedelta(days=rng.randrange(0, 4)),
                last_day=today + timedelta(days=rng.randrange(4, 13)),
                from_time=rng.choice([None, time(hours[0] // 60, hours[0] % 60)]),
                until_time=rng.choice([None, time(hours[1] // 60, hours[1] % 60)]),
                weekdays=rng.choice([None, frozenset(rng.sample(range(7), 3))]),
                called=tuple(
                    Interval(start, start + timedelta(minutes=rng.randrange(5, 900)))
                    for start in (
                        now + timedelta(minutes=rng.randrange(0, 9000))
                        for _ in range(rng.randrange(0, 3))
                    )
                ),
            )
            length = timedelta(minutes=minutes)
            expected: list[tuple[datetime, int]] = []
            for n, who in enumerate(people):
                if CUT not in who.service_ids or one.staff_id not in (None, who.id):
                    continue
                expected += [
                    (start, n)
                    for start in utc(
                        free_starts(
                            who.known,
                            duration_minutes=minutes,
                            gap_minutes=gap,
                            step_minutes=step,
                            zone=ZONE,
                            earliest=now,
                            first_day=today,
                            last_day=today + timedelta(days=horizon),
                        )
                    )
                    if inside(one, start, ZONE)
                    and not any(c.start <= start < c.end for c in one.called)
                    and (
                        there is None
                        or start + length <= there.starts_at
                        or (start >= there.ends_at and not one.any_time)
                    )
                ]
            fit = found.first(one, minutes, there)
            best = min(expected, default=None)
            shown = fit and (*utc([fit.starts_at, fit.ends_at]), fit.staff_id)
            assert shown == (best and (best[0], best[0] + length, people[best[1]].id))
            matched += fit is not None
    assert 200 < matched < 1100  # it tried both answers


def test_inside_is_the_days_the_weekdays_and_the_hours() -> None:
    one = waiting(
        first_day=in_days(1),
        last_day=in_days(8),
        weekdays=frozenset({1}),
        from_time=time(16),
        until_time=time(18),
    )
    assert inside(one, at("16:00", in_days(1)), ZONE)
    assert inside(one, at("17:59", in_days(8)).astimezone(UTC), ZONE)
    for outside in (
        at("15:59", in_days(1)),
        at("18:00", in_days(1)),
        at("16:00", in_days(2)),
        at("16:00", in_days(15)),
    ):
        assert not inside(one, outside, ZONE)
    assert [weekday_of(in_days(n)) for n in range(7)] == list(range(7))


def test_who_waits_for_any_time_waits_for_something_sooner_than_what_they_have() -> (
    None
):
    any_time, chosen = waiting(any_time=True), waiting()
    friday = at("12:00", in_days(5))
    for start, had, ends in (
        (friday, None, True),
        (at("11:00", in_days(5)), friday, True),
        (friday, friday, False),  # the same hour with another person
        (at("12:00", in_days(7)), friday, False),
        (at("12:00", in_days(31)), None, False),  # not in the days at all
    ):
        assert answers(any_time, start, ZONE, had=had) is ends
        assert answers(chosen, start, ZONE, had=had) is (
            start < at("12:00", in_days(31))
        )


def test_when_a_request_is_over() -> None:
    later = NOW + timedelta(days=1)
    one = waiting(last_day=SUNDAY)
    assert is_open(one, at("23:59"), ZONE, started=False)
    assert not is_open(one, at("00:00", in_days(1)), ZONE, started=False)
    # An appointment of hers came meanwhile: only who waited for anything is done.
    assert not is_open(waiting(any_time=True), later, ZONE, started=True)
    assert is_open(waiting(), later, ZONE, started=True)


def test_the_order_is_the_day_it_ends_then_who_waits_longest() -> None:
    friday = Coming(at("12:00", in_days(5)), at("13:00", in_days(5)))
    month = waiting(any_time=True, created_at=NOW - timedelta(days=9))
    older = waiting(last_day=in_days(6), created_at=NOW - timedelta(days=3))
    newer = waiting(last_day=in_days(6), created_at=NOW - timedelta(days=2))
    booked = waiting(any_time=True, created_at=NOW)
    rows = [(month, None), (newer, None), (booked, friday), (older, friday)]
    rows.sort(key=lambda row: order_key(row[0], row[1], ZONE))
    assert [row[0] for row in rows] == [booked, older, newer, month]


def test_whether_anybody_works_on_the_days_asked_for() -> None:
    sundays = [Shift(weekday=0, starts_at="09:00", ends_at="17:00")]
    noa, maya = person(NOA, shifts=sundays), person(MAYA, services=frozenset({COLOR}))

    def works(now: datetime = NOW, **fields: object) -> bool:
        return anybody_works([noa, maya], waiting(**fields), ZONE, now)

    assert works(last_day=SUNDAY)
    assert not works(last_day=SUNDAY, now=at("17:00"))  # the day is over
    assert not works(first_day=in_days(1), last_day=in_days(6))
    assert works(first_day=in_days(1), last_day=in_days(7))
    assert not works(weekdays=frozenset({1, 2}))
    assert not works(staff_id=MAYA)
    assert works(service_id=COLOR, first_day=in_days(1))


def test_the_dates_the_business_described_hold() -> None:
    """A dated day replaces the week's: closed, or with shorter hours."""

    def dated(day: date, **fields: object) -> HoursEntry:
        return HoursEntry.model_validate(
            {
                "id": uuid.uuid4(),
                "updated_at": NOW,
                "source": "owner",
                "on_date": day,
                **fields,
            }
        )

    described = [
        dated(SUNDAY, is_closed=True),
        dated(in_days(1), opens_at="13:00", closes_at="14:00"),
    ]
    noa = replace(
        person(), known=PersonDay(opening_hours(EVERY_DAY, described), [], [])
    )
    assert first(openings(noa), waiting()) == ("11 13:00", NOA)
    assert first(openings(noa), waiting(from_time=time(14))) == ("12 14:00", NOA)
    assert not anybody_works([noa], waiting(last_day=SUNDAY), ZONE, NOW)
    monday = waiting(first_day=in_days(1), last_day=in_days(1))
    assert anybody_works([noa], monday, ZONE, at("13:59", in_days(1)))
    assert not anybody_works([noa], monday, ZONE, at("14:00", in_days(1)))
