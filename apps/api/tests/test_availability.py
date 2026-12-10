"""Availability (T301): a pure function, so every rule is one small case."""

from collections.abc import Iterator
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

import pytest
from aibos_api.modules.integrations.availability import (
    Interval,
    OpenDay,
    OpeningHours,
    free_slots,
    is_open_at,
    is_open_slot,
)
from aibos_api.modules.integrations.zones import business_zone

ZONE = business_zone("Asia/Jerusalem")
# Tuesday 2027-06-01 is a summer day (UTC+3), 06:00 UTC = 09:00 there.
TUESDAY = date(2027, 6, 1)
LONG_AGO = datetime(2027, 1, 1, tzinfo=UTC)
NINE_TO_FIVE = OpenDay(time(9, 0), time(17, 0))


def local(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute), tzinfo=ZONE)


def week(**days: OpenDay | None) -> OpeningHours:
    return OpeningHours(weekly=days, dated={})


def slots(
    hours: OpeningHours,
    *,
    duration: int | None = 60,
    busy: tuple[Interval, ...] = (),
    now: datetime = LONG_AGO,
    first: date = TUESDAY,
    last: date | None = None,
    step: int = 30,
) -> list[datetime]:
    return free_slots(
        hours=hours,
        busy=busy,
        duration_minutes=duration,
        zone=ZONE,
        now=now,
        first_day=first,
        last_day=last or first,
        step_minutes=step,
    )


def starts(found: list[datetime]) -> list[str]:
    return [item.astimezone(ZONE).strftime("%a %H:%M") for item in found]


def test_availability_hours_give_a_start_every_step_until_the_service_fits() -> None:
    found = slots(week(tuesday=NINE_TO_FIVE), duration=60)
    assert [item.strftime("%H:%M") for item in found] == [
        f"{h:02d}:{m:02d}" for h in range(9, 17) for m in (0, 30)
    ][:-1]  # 16:00 is the last start of an hour at a 17:00 close
    assert all(item.utcoffset() == timedelta(hours=3) for item in found)


def test_availability_a_longer_service_has_fewer_starts() -> None:
    found = slots(week(tuesday=NINE_TO_FIVE), duration=90)
    assert found[-1] == local(TUESDAY, 15, 30)


def test_availability_busy_time_takes_its_slots_away_and_its_edges_are_free() -> None:
    busy = (Interval(local(TUESDAY, 10), local(TUESDAY, 11)),)
    found = starts(slots(week(tuesday=NINE_TO_FIVE), busy=busy))
    # 09:30 runs into the busy hour; 09:00 ends as it starts; 11:00 starts as it ends.
    assert "Tue 09:00" in found
    assert "Tue 09:30" not in found
    assert "Tue 10:00" not in found
    assert "Tue 10:30" not in found
    assert "Tue 11:00" in found


def test_availability_busy_time_is_compared_as_an_instant_in_any_zone() -> None:
    busy = (
        Interval(
            datetime(2027, 6, 1, 7, 0, tzinfo=UTC),
            datetime(2027, 6, 1, 8, 0, tzinfo=UTC),
        ),
    )
    found = starts(slots(week(tuesday=NINE_TO_FIVE), busy=busy))  # 10:00-11:00 local
    assert "Tue 10:00" not in found and "Tue 11:00" in found


def test_availability_a_break_is_not_free() -> None:
    day = OpenDay(time(9), time(17), time(13), time(14))
    found = starts(slots(week(tuesday=day), duration=60))
    assert "Tue 12:00" in found  # ends as the break starts
    assert "Tue 12:30" not in found
    assert "Tue 13:00" not in found
    assert "Tue 13:30" not in found
    assert "Tue 14:00" in found


def test_availability_a_dated_day_wins_over_the_weekly_day() -> None:
    hours = OpeningHours(
        weekly={"tuesday": NINE_TO_FIVE},
        dated={TUESDAY: OpenDay(time(10), time(12))},
    )
    assert starts(slots(hours)) == ["Tue 10:00", "Tue 10:30", "Tue 11:00"]


def test_availability_a_dated_day_closes_or_opens_its_weekday() -> None:
    closed = OpeningHours(weekly={"tuesday": NINE_TO_FIVE}, dated={TUESDAY: None})
    assert slots(closed) == []
    opened = OpeningHours(weekly={"tuesday": None}, dated={TUESDAY: NINE_TO_FIVE})
    assert slots(opened)


def test_availability_a_day_nobody_described_is_not_open() -> None:
    assert slots(week(monday=NINE_TO_FIVE)) == []  # Tuesday is not a key
    assert slots(week(tuesday=None)) == []  # described as closed


def test_availability_a_service_with_no_duration_has_no_slots() -> None:
    assert slots(week(tuesday=NINE_TO_FIVE), duration=None) == []
    assert slots(week(tuesday=NINE_TO_FIVE), duration=0) == []


def test_availability_nothing_before_now_and_now_itself_counts() -> None:
    hours = week(tuesday=NINE_TO_FIVE)
    now = local(TUESDAY, 11, 15)
    found = starts(slots(hours, now=now))
    assert found[0] == "Tue 11:30"
    assert starts(slots(hours, now=local(TUESDAY, 11, 30)))[0] == "Tue 11:30"
    assert slots(hours, now=local(TUESDAY, 17)) == []


def test_availability_the_step_is_on_the_wall_clock_not_on_the_opening_time() -> None:
    odd = OpenDay(time(9, 10), time(11, 0))
    assert starts(slots(week(tuesday=odd), duration=30, step=30)) == [
        "Tue 09:30",
        "Tue 10:00",
        "Tue 10:30",
    ]
    assert starts(slots(week(tuesday=odd), duration=30, step=15))[0] == "Tue 09:15"


def test_availability_a_range_runs_day_by_day() -> None:
    hours = week(
        tuesday=OpenDay(time(9), time(10)), wednesday=OpenDay(time(9), time(10))
    )
    found = starts(slots(hours, duration=30, last=TUESDAY + timedelta(days=2)))
    assert found == ["Tue 09:00", "Tue 09:30", "Wed 09:00", "Wed 09:30"]


def test_availability_a_range_of_more_than_14_days_or_a_bad_step_is_refused() -> None:
    hours = week(tuesday=NINE_TO_FIVE)
    assert slots(hours, last=TUESDAY + timedelta(days=13)) is not None
    with pytest.raises(ValueError):
        slots(hours, last=TUESDAY + timedelta(days=14))
    with pytest.raises(ValueError):
        slots(hours, first=TUESDAY, last=TUESDAY - timedelta(days=1))
    with pytest.raises(ValueError):
        slots(hours, step=7)


def test_availability_an_instant_without_a_zone_is_refused() -> None:
    hours = week(tuesday=NINE_TO_FIVE)
    with pytest.raises(ValueError):
        slots(hours, now=datetime(2027, 6, 1, 8, 0))
    with pytest.raises(ValueError):
        slots(
            hours, busy=(Interval(datetime(2027, 6, 1, 10), datetime(2027, 6, 1, 11)),)
        )


def test_availability_an_open_day_must_make_sense() -> None:
    with pytest.raises(ValueError):
        OpenDay(time(17), time(9))
    with pytest.raises(ValueError):
        OpenDay(time(9), time(17), time(13), None)
    with pytest.raises(ValueError):
        OpenDay(time(9), time(17), time(8), time(10))


def test_availability_is_open_slot_agrees_with_the_slots() -> None:
    hours = week(tuesday=NINE_TO_FIVE)
    kwargs: dict[str, Any] = {
        "hours": hours,
        "busy": (),
        "duration_minutes": 60,
        "zone": ZONE,
        "now": LONG_AGO,
    }
    assert is_open_slot(local(TUESDAY, 10), **kwargs)
    assert is_open_slot(local(TUESDAY, 10).astimezone(UTC), **kwargs)
    assert not is_open_slot(local(TUESDAY, 10, 15), **kwargs)  # not on the step
    assert not is_open_slot(local(TUESDAY, 16, 30), **kwargs)  # runs past closing
    assert not is_open_slot(local(TUESDAY + timedelta(days=1), 10), **kwargs)  # closed


# --- daylight saving of Asia/Jerusalem in 2027, the dates read from tzdata -------


def transitions(year: int) -> list[date]:
    """The local dates of `year` on which the zone's offset changes, found by looking at
    the rules of the `tzdata` package and not at a calendar written in this file."""
    found = []
    day = datetime(year, 1, 1, tzinfo=UTC)
    while day.year == year:
        nxt = day + timedelta(days=1)
        if day.astimezone(ZONE).utcoffset() != nxt.astimezone(ZONE).utcoffset():
            found.append(nxt.astimezone(ZONE).date())
        day = nxt
    return found


@pytest.fixture(scope="module")
def jerusalem_2027() -> Iterator[tuple[date, date]]:
    spring, autumn = transitions(2027)
    assert spring.month == 3 and autumn.month == 10
    yield spring, autumn


def utc_hours(found: list[datetime]) -> list[str]:
    return [item.astimezone(UTC).strftime("%m-%d %H:%M") for item in found]


def test_availability_dst_the_same_wall_clock_is_a_different_instant_after_the_change(
    jerusalem_2027: tuple[date, date],
) -> None:
    spring, autumn = jerusalem_2027
    hours = OpeningHours(
        weekly={},
        dated={
            d: OpenDay(time(9), time(10))
            for d in (
                spring - timedelta(days=1),
                spring + timedelta(days=1),
                autumn - timedelta(days=2),
                autumn + timedelta(days=1),
            )
        },
    )
    before = slots(hours, duration=60, first=spring - timedelta(days=1))
    after = slots(hours, duration=60, first=spring + timedelta(days=1))
    assert (before[0].utcoffset(), after[0].utcoffset()) == (
        timedelta(hours=2),
        timedelta(hours=3),
    )
    assert before[0].astimezone(UTC).hour == 7 and after[0].astimezone(UTC).hour == 6
    summer = slots(hours, duration=60, first=autumn - timedelta(days=2))
    winter = slots(hours, duration=60, first=autumn + timedelta(days=1))
    assert (summer[0].utcoffset(), winter[0].utcoffset()) == (
        timedelta(hours=3),
        timedelta(hours=2),
    )


def test_availability_dst_a_day_when_clocks_go_forward_has_no_start_in_the_gap(
    jerusalem_2027: tuple[date, date],
) -> None:
    spring, _ = jerusalem_2027
    # Open 00:00 to 05:00 by the wall clock: the hour 02:00-03:00 does not exist.
    hours = OpeningHours(weekly={}, dated={spring: OpenDay(time(0), time(5))})
    found = slots(hours, duration=60, first=spring)
    assert [item.strftime("%H:%M") for item in found] == [
        "00:00",
        "00:30",
        "01:00",
        "01:30",
        "03:00",
        "03:30",
        "04:00",
    ]
    # 01:30 (UTC+2) ends at 03:30 on the wall clock: an hour of real time, not two.
    assert found[3].astimezone(UTC) + timedelta(minutes=60) == local(
        spring, 3, 30
    ).astimezone(UTC)


def test_availability_dst_a_busy_hour_is_an_instant_across_the_gap(
    jerusalem_2027: tuple[date, date],
) -> None:
    spring, _ = jerusalem_2027
    hours = OpeningHours(weekly={}, dated={spring: OpenDay(time(0), time(5))})
    busy = (Interval(local(spring, 3, 0), local(spring, 4, 0)),)
    found = [
        item.strftime("%H:%M")
        for item in slots(hours, duration=60, first=spring, busy=busy)
    ]
    # 01:30 now runs to 03:30 real time, into the busy hour; 04:00 starts as it ends.
    assert found == ["00:00", "00:30", "01:00", "04:00"]


def test_availability_dst_a_day_when_clocks_go_back_counts_its_extra_hour(
    jerusalem_2027: tuple[date, date],
) -> None:
    _, autumn = jerusalem_2027
    hours = OpeningHours(weekly={}, dated={autumn: OpenDay(time(0), time(5))})
    found = slots(hours, duration=60, first=autumn)
    # A repeated wall-clock time is offered once, at its first time; the last start is
    # 04:00, an hour before the close, and the offsets change on the way.
    assert [item.strftime("%H:%M") for item in found] == [
        f"{h:02d}:{m:02d}" for h in range(5) for m in (0, 30)
    ][:-1]
    assert found[0].utcoffset() == timedelta(hours=3)
    assert found[-1].utcoffset() == timedelta(hours=2)
    # The day is 6 hours long in real time, not 5: 5h30 fits from 00:00 and 00:30 only.
    long = slots(hours, duration=330, first=autumn)
    assert [item.strftime("%H:%M") for item in long] == ["00:00", "00:30"]
    assert [
        item.strftime("%H:%M") for item in slots(hours, duration=331, first=autumn)
    ] == ["00:00"]
    assert slots(hours, duration=361, first=autumn) == []


# --- is the business open at an instant (the `message_only` rule) -------------------


def test_availability_is_open_at_follows_the_hours_the_break_and_the_edges() -> None:
    hours = week(
        tuesday=OpenDay(time(9, 0), time(17, 0), time(12, 0), time(13, 0)),
        wednesday=None,
    )

    def at(day: date, hour: int, minute: int = 0) -> bool:
        return is_open_at(hours=hours, zone=ZONE, now=local(day, hour, minute))

    assert at(TUESDAY, 9)  # the opening time itself is open
    assert at(TUESDAY, 11, 59)
    assert not at(TUESDAY, 12)  # a break is closed, from its first minute
    assert at(TUESDAY, 13)
    assert at(TUESDAY, 16, 59)
    assert not at(TUESDAY, 17)  # the closing time is not
    assert not at(TUESDAY, 8, 59)
    assert not at(TUESDAY + timedelta(days=1), 10)  # a closed day
    assert not at(TUESDAY + timedelta(days=3), 10)  # thursday: nobody described it


def test_availability_is_open_at_reads_the_local_day_not_the_utc_day() -> None:
    hours = week(tuesday=OpenDay(time(0, 0), time(1, 0)))
    # 00:30 on Tuesday in Jerusalem (UTC+3) is still Monday 21:30 in UTC.
    assert is_open_at(hours=hours, zone=ZONE, now=local(TUESDAY, 0, 30).astimezone(UTC))
    assert not is_open_at(hours=hours, zone=ZONE, now=local(TUESDAY, 1, 30))


def test_availability_is_open_at_a_dated_day_wins_and_a_naive_instant_is_refused() -> (
    None
):
    hours = OpeningHours(
        weekly={"tuesday": NINE_TO_FIVE},
        dated={TUESDAY: OpenDay(time(10, 0), time(11, 0))},
    )
    assert not is_open_at(hours=hours, zone=ZONE, now=local(TUESDAY, 9, 30))
    assert is_open_at(hours=hours, zone=ZONE, now=local(TUESDAY, 10, 30))
    with pytest.raises(ValueError):
        is_open_at(hours=hours, zone=ZONE, now=datetime(2027, 6, 1, 10, 30))
