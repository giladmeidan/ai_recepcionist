"""T347: when one person is free (pure), and a phone number as the desk types it."""

import random
from datetime import UTC, date, datetime, timedelta

import pytest
from aibos_api.modules.brain.models import HoursEntry, Source
from aibos_api.modules.diary.free import PersonDay, free_starts, opening_hours, reasons
from aibos_api.modules.diary.models import Reason, Shift, StaffRequest
from aibos_api.modules.diary.phones import normalize_phone
from aibos_api.modules.identity.businesses import business_zone
from aibos_api.modules.integrations.availability import Interval, free_slots
from aibos_api.modules.tools.validation import normalize_phone as tools_normalize_phone
from pydantic import ValidationError

ZONE = business_zone("Asia/Jerusalem")
SUNDAY = date(2027, 1, 10)
LONG_AGO = datetime(2026, 1, 1, tzinfo=UTC)
# Sunday 09:00-13:00 and 14:00-17:00.
SPLIT = [
    Shift(weekday=0, starts_at="09:00", ends_at="13:00"),
    Shift(weekday=0, starts_at="14:00", ends_at="17:00"),
]


def at(clock: str, day: date = SUNDAY) -> datetime:
    return datetime.combine(day, datetime.strptime(clock, "%H:%M").time(), tzinfo=ZONE)


def between(start: str, end: str) -> Interval:
    return Interval(at(start), at(end))


def dated(day: date, **fields: object) -> HoursEntry:
    return HoursEntry.model_validate(
        {
            "id": "00000000-0000-0000-0000-000000000001",
            "source": next(iter(Source)),
            "updated_at": LONG_AGO,
            "on_date": day,
            **fields,
        }
    )


def person(
    shifts: list[Shift] = SPLIT,
    *,
    business: tuple[HoursEntry, ...] = (),
    appointments: tuple[Interval, ...] = (),
    off: tuple[Interval, ...] = (),
) -> PersonDay:
    return PersonDay(opening_hours(shifts, business), appointments, off)


def starts(
    who: PersonDay,
    *,
    minutes: int = 60,
    gap: int = 0,
    step: int = 60,
    earliest: datetime = LONG_AGO,
    first: date = SUNDAY,
    last: date | None = None,
) -> list[str]:
    found = free_starts(
        who,
        duration_minutes=minutes,
        gap_minutes=gap,
        step_minutes=step,
        zone=ZONE,
        earliest=earliest,
        first_day=first,
        last_day=last or first,
    )
    return [f"{start:%H:%M}" for start in found]


def test_a_day_with_a_break_offers_only_whole_treatments_inside_a_shift() -> None:
    assert starts(person()) == [
        "09:00",
        "10:00",
        "11:00",
        "12:00",
        "14:00",
        "15:00",
        "16:00",
    ]
    assert starts(person(), minutes=120) == [
        "09:00",
        "10:00",
        "11:00",
        "14:00",
        "15:00",
    ]


def test_a_day_with_no_shift_is_not_worked() -> None:
    assert starts(person(), first=SUNDAY + timedelta(days=1)) == []


def test_an_appointment_takes_its_time_and_the_gap_on_both_sides() -> None:
    who = person(appointments=(between("11:00", "12:00"),))
    assert starts(who, step=30) == [
        "09:00",
        "09:30",
        "10:00",
        "12:00",
        "14:00",
        "14:30",
        "15:00",
        "15:30",
        "16:00",
    ]
    with_gap = starts(who, step=30, gap=10)
    assert "10:00" not in with_gap and "12:00" not in with_gap
    assert "09:30" in with_gap


def test_time_off_takes_its_time_and_no_gap() -> None:
    who = person(off=(between("11:00", "12:00"),))
    assert "10:00" in starts(who, gap=10) and "11:00" not in starts(who, gap=10)


def test_nothing_starts_before_the_earliest_time() -> None:
    assert starts(person(), earliest=at("14:30")) == ["15:00", "16:00"]


def test_a_date_the_business_closed_is_closed_for_everyone() -> None:
    assert starts(person(business=(dated(SUNDAY, is_closed=True),))) == []


def test_a_short_day_of_the_business_narrows_the_persons_hours() -> None:
    short = dated(SUNDAY, opens_at="10:00", closes_at="15:00")
    assert starts(person(business=(short,))) == ["10:00", "11:00", "12:00", "14:00"]


def test_a_dated_day_does_not_open_a_day_the_person_does_not_work() -> None:
    monday = SUNDAY + timedelta(days=1)
    open_day = dated(monday, opens_at="10:00", closes_at="15:00")
    assert starts(person(business=(open_day,)), first=monday) == []


def test_two_breaks_never_offer_a_time_inside_either() -> None:
    day = dated(
        SUNDAY,
        opens_at="08:00",
        closes_at="18:00",
        break_starts_at="10:00",
        break_ends_at="11:00",
    )
    who = person(business=(day,))
    assert starts(who) == ["09:00", "11:00", "12:00", "14:00", "15:00", "16:00"]
    assert broken(who, "15:00", "16:00") == []
    assert broken(who, "10:00", "11:00") == [Reason.HOURS]


def test_the_days_the_clocks_change() -> None:
    # Israel, 2027: forward on Friday 26 March at 02:00, back on Sunday 31 October at
    # 02:00.
    friday = date(2027, 3, 26)
    night = [Shift(weekday=5, starts_at="01:00", ends_at="05:00")]
    assert starts(person(night), first=friday) == ["01:00", "03:00", "04:00"]
    back = date(2027, 10, 31)
    night = [Shift(weekday=0, starts_at="00:00", ends_at="03:00")]
    found = free_starts(
        person(night),
        duration_minutes=60,
        gap_minutes=0,
        step_minutes=60,
        zone=ZONE,
        earliest=LONG_AGO,
        first_day=back,
        last_day=back,
    )
    instants = [start.astimezone(UTC) for start in found]
    assert instants == sorted(set(instants))
    assert instants[0] == datetime(2027, 10, 30, 21, tzinfo=UTC)
    # Nine o'clock on both sides of a change is nine on the wall.
    morning = [Shift(weekday=w, starts_at="09:00", ends_at="10:00") for w in range(7)]
    assert (
        starts(person(morning), first=friday, last=friday + timedelta(days=2))
        == ["09:00"] * 3
    )


def broken(who: PersonDay, start: str, end: str, gap: int = 0) -> list[Reason]:
    return reasons(who, start=at(start), end=at(end), gap_minutes=gap, zone=ZONE)


def test_the_reasons_a_time_is_refused_at_the_desk() -> None:
    who = person(
        appointments=(between("10:00", "11:00"),), off=(between("15:00", "16:00"),)
    )
    assert broken(who, "09:05", "09:50") == []  # not on the step: the desk may
    assert broken(who, "12:30", "13:30") == [Reason.HOURS]
    assert broken(who, "15:30", "16:30") == [Reason.TIME_OFF]
    assert broken(who, "11:00", "12:00", gap=10) == [Reason.GAP]
    assert broken(who, "16:30", "17:30", gap=10) == [Reason.HOURS]
    assert broken(who, "08:00", "15:30") == [Reason.HOURS, Reason.TIME_OFF, Reason.GAP]


@pytest.mark.parametrize(
    "hours",
    [
        [("09:00", "12:00"), ("11:00", "14:00")],
        [("09:00", "12:00"), ("12:00", "14:00")],
        [("08:00", "09:00"), ("10:00", "11:00"), ("12:00", "13:00")],
    ],
)
def test_a_day_is_at_most_two_shifts_with_a_break_between(
    hours: list[tuple[str, str]],
) -> None:
    with pytest.raises(ValidationError):
        StaffRequest(
            name="נועה",
            hours=[Shift(weekday=0, starts_at=a, ends_at=b) for a, b in hours],
        )


@pytest.mark.parametrize(
    "written",
    [
        "050-123-4567",
        "0501234567",
        "+972 50 123 4567",
        "+972(0)501234567",
        "00972501234567",
        "972501234567",
        "\u200e050\u2013123\u20114567",
        "03-1234567",
        "+1 212 555 0100",
        "05012345",
        "123",
        "",
        "call me",
        "050-12345678",
        "501234567",
    ],
)
def test_a_phone_reads_the_same_as_in_the_receptionists_tools(written: str) -> None:
    assert normalize_phone(written) == tools_normalize_phone(written)


def test_a_phone_is_stored_as_e164() -> None:
    assert normalize_phone("050-123-4567") == "+972501234567"


@pytest.mark.parametrize("day", [SUNDAY, date(2027, 3, 26), date(2027, 10, 31)])
def test_what_is_busy_is_cut_out_as_free_slots_itself_would(day: date) -> None:
    """The diary looks the busy times up in its own way (thousands of them must not be
    slow). Against the shared rules, over many overlapping, touching and nested times,
    on an ordinary day and on both changes of the clock."""
    pick = random.Random(7)
    week = [Shift(weekday=d, starts_at="00:00", ends_at="23:00") for d in range(7)]
    midnight = at("00:00", day).astimezone(UTC)
    for _ in range(40):
        times = [
            Interval(start, start + timedelta(minutes=pick.choice([1, 5, 45, 200])))
            for start in (
                midnight + timedelta(minutes=5 * pick.randrange(288))
                for _ in range(pick.randrange(12))
            )
        ]
        offs, visits = times[::2], times[1::2]
        (hours,) = opening_hours(week, ())
        expected = free_slots(
            hours=hours,
            busy=[
                *offs,
                *(
                    Interval(
                        v.start - timedelta(minutes=10), v.end + timedelta(minutes=10)
                    )
                    for v in visits
                ),
            ],
            duration_minutes=35,
            zone=ZONE,
            now=LONG_AGO,
            first_day=day,
            last_day=day,
            step_minutes=5,
        )
        found = free_starts(
            PersonDay([hours], visits, offs),
            duration_minutes=35,
            gap_minutes=10,
            step_minutes=5,
            zone=ZONE,
            earliest=LONG_AGO,
            first_day=day,
            last_day=day,
        )
        assert found == expected
