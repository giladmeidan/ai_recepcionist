"""When one person is free: pure (T347). No I/O and no clock of its own.

The wall-clock and clock-change rules are `integrations.availability`'s, the same as on
Google: this file only builds its inputs for one person.

- The person's own weekly hours say when they work; the business's weekly hours are not
  read. A date the business described by itself (a holiday, a short day) narrows them:
  a closed date is closed for everyone.
- An appointment blocks its time and the gap on both sides of it. Time off blocks its
  time only.
- `now` is moved by the shortest notice, and no start is after the last bookable day.
"""

from bisect import bisect_left
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, tzinfo

from aibos_api.modules.brain.models import HoursEntry
from aibos_api.modules.diary.models import Reason, Shift
from aibos_api.modules.integrations.availability import (
    Interval,
    OpenDay,
    OpeningHours,
    free_slots,
)

__all__ = ["PersonDay", "busy_times", "free_starts", "opening_hours", "reasons"]

# The Brain and the diary: 0 = Sunday.
WEEKDAYS = (
    "sunday",
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
)
Part = tuple[time, time]


@dataclass(frozen=True)
class PersonDay:
    """What is known about one person over the days asked about. `hours` is one layer
    per part of a day (before the break, after it): a person's break and a different
    break of the business on one date make three."""

    hours: Sequence[OpeningHours]
    appointments: Sequence[Interval]
    time_off: Sequence[Interval]


def _clock(value: str) -> time:
    return time.fromisoformat(value)


def _part(parts: Sequence[Part], index: int) -> OpenDay | None:
    return OpenDay(*parts[index]) if index < len(parts) else None


def _common(a: Sequence[Part], b: Sequence[Part]) -> list[Part]:
    found = [
        (max(x[0], y[0]), min(x[1], y[1]))
        for x in a
        for y in b
        if max(x[0], y[0]) < min(x[1], y[1])
    ]
    return sorted(found)


def _parts_of(day: HoursEntry) -> list[Part]:
    if day.is_closed or day.opens_at is None or day.closes_at is None:
        return []
    opens, closes = _clock(day.opens_at), _clock(day.closes_at)
    if day.break_starts_at is None or day.break_ends_at is None:
        return [(opens, closes)]
    return [
        (opens, _clock(day.break_starts_at)),
        (_clock(day.break_ends_at), closes),
    ]


def opening_hours(
    shifts: Iterable[Shift], business_hours: Iterable[HoursEntry]
) -> list[OpeningHours]:
    """A person's week, narrowed on the dates the business described, as layers."""
    week: dict[int, list[Part]] = {}
    for shift in shifts:
        week.setdefault(shift.weekday, []).append(
            (_clock(shift.starts_at), _clock(shift.ends_at))
        )
    for parts in week.values():
        parts.sort()
    dated: dict[date, list[Part]] = {}
    for day in business_hours:
        if day.on_date is not None:
            weekday = (day.on_date.weekday() + 1) % 7
            dated[day.on_date] = _common(week.get(weekday, []), _parts_of(day))
    layers = max((len(parts) for parts in [*week.values(), *dated.values()]), default=0)
    return [
        OpeningHours(
            weekly={WEEKDAYS[day]: _part(parts, n) for day, parts in week.items()},
            dated={on: _part(parts, n) for on, parts in dated.items()},
        )
        for n in range(layers)
    ]


def _widened(intervals: Iterable[Interval], gap: timedelta) -> list[Interval]:
    return [Interval(i.start - gap, i.end + gap) for i in intervals]


def _merged(intervals: Iterable[Interval]) -> list[Interval]:
    """The same time in UTC with no overlap left, earliest first."""
    found: list[Interval] = []
    utc = (Interval(i.start.astimezone(UTC), i.end.astimezone(UTC)) for i in intervals)
    for item in sorted(utc, key=lambda i: i.start):
        if found and item.start <= found[-1].end:
            found[-1] = Interval(found[-1].start, max(found[-1].end, item.end))
        else:
            found.append(item)
    return found


def busy_times(person: PersonDay, gap_minutes: int) -> list[Interval]:
    """What takes the person's time, in UTC, with no overlap left, earliest first: each
    appointment with the gap on both sides of it, and the time off."""
    gap = timedelta(minutes=gap_minutes)
    return _merged([*_widened(person.appointments, gap), *person.time_off])


def free_starts(
    person: PersonDay,
    *,
    duration_minutes: int,
    gap_minutes: int,
    step_minutes: int,
    zone: tzinfo,
    earliest: datetime,
    first_day: date,
    last_day: date,
) -> list[datetime]:
    """The starts to offer. `earliest` is now plus the notice. What is busy is looked up
    here and not passed on: `free_slots` compares every start with every interval, and
    thousands of short times off would hold the process for seconds."""
    length = timedelta(minutes=duration_minutes)
    busy = busy_times(person, gap_minutes)
    starts = [i.start for i in busy]

    def is_free(start: datetime) -> bool:
        start = start.astimezone(UTC)  # on the wall clock, a sum is wrong at a change
        before = bisect_left(starts, start + length) - 1  # the last to start before end
        return before < 0 or busy[before].end <= start

    return sorted(
        start
        for hours in person.hours
        for start in free_slots(
            hours=hours,
            busy=[],
            duration_minutes=duration_minutes,
            zone=zone,
            now=earliest,
            first_day=first_day,
            last_day=last_day,
            step_minutes=step_minutes,
        )
        if is_free(start)
    )


def _overlaps(intervals: Iterable[Interval], start: datetime, end: datetime) -> bool:
    return any(i.start < end and i.end > start for i in intervals)


def reasons(
    person: PersonDay, *, start: datetime, end: datetime, gap_minutes: int, zone: tzinfo
) -> list[Reason]:
    """Why `[start, end)` is not a time by the rules, for a person who books by hand:
    empty when it is. The step, the notice and the last bookable day are rules for
    customers, not for the desk."""
    found: list[Reason] = []
    local = start.astimezone(zone)
    days = [hours.day(local.date()) for hours in person.hours]
    inside = any(
        datetime.combine(local.date(), opens, tzinfo=zone).timestamp()
        <= start.timestamp()
        and end.timestamp()
        <= datetime.combine(local.date(), closes, tzinfo=zone).timestamp()
        for day in days
        if day is not None
        for opens, closes in day.parts()
    )
    if not inside:
        found.append(Reason.HOURS)
    if _overlaps(person.time_off, start, end):
        found.append(Reason.TIME_OFF)
    if _overlaps(
        _widened(person.appointments, timedelta(minutes=gap_minutes)), start, end
    ):
        found.append(Reason.GAP)
    return found
