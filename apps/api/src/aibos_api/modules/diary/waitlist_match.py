"""Who of the waiting list fits a free time (T394): pure. No I/O and no clock of its
own.

A request fits a start when somebody who does the treatment (the named person, if any)
is free for its length by the desk's rules, the start is `inside` what was asked for,
the customer was not phoned about it already, and it is not over an appointment of the
same number and treatment. Nothing about a match is stored.

The starts are `free.free_starts`' (a test holds them together over random diaries), but
not by calling it for each person and treatment: that takes 15 seconds for a full salon.
Everybody's free stretches are worked out once, and a request looks only for the
earliest step inside them.
"""

import uuid
from bisect import bisect_left, bisect_right
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, tzinfo

from aibos_api.modules.diary.free import PersonDay, busy_times
from aibos_api.modules.integrations.availability import Interval

_DAY = timedelta(days=1)
_INSTANT = timedelta(microseconds=1)


@dataclass(frozen=True, kw_only=True)
class Asked:
    """What one open request asks of a start."""

    id: uuid.UUID
    first_day: date
    last_day: date
    from_time: time | None  # a start is at or after it
    until_time: time | None  # and before this
    weekdays: frozenset[int] | None  # 0 = Sunday; None: every day
    any_time: bool


@dataclass(frozen=True, kw_only=True)
class Waiting(Asked):
    """One open request, for the matching. No name and no number: it needs neither."""

    service_id: uuid.UUID
    staff_id: uuid.UUID | None  # None: anybody
    called: Sequence[Interval]  # the stretches the customer was phoned about
    created_at: datetime


@dataclass(frozen=True)
class Coming:
    """The earliest coming appointment of the same number and treatment."""

    starts_at: datetime
    ends_at: datetime


@dataclass(frozen=True)
class Person:
    """An active person of the diary, with everything known of them over the days."""

    id: uuid.UUID
    service_ids: frozenset[uuid.UUID]
    known: PersonDay


@dataclass(frozen=True)
class Fit:
    staff_id: uuid.UUID
    starts_at: datetime
    ends_at: datetime


def weekday_of(day: date) -> int:
    """0 = Sunday, as everywhere in the diary."""
    return (day.weekday() + 1) % 7


def _on_day(one: Asked, day: date) -> bool:
    return one.first_day <= day <= one.last_day and (
        one.weekdays is None or weekday_of(day) in one.weekdays
    )


def inside(one: Asked, start: datetime, zone: tzinfo) -> bool:
    """Whether a start is in the days, weekdays and hours asked for."""
    local = start.astimezone(zone)
    at = local.time()
    return (
        _on_day(one, local.date())
        and (one.from_time is None or at >= one.from_time)
        and (one.until_time is None or at < one.until_time)
    )


def answers(one: Asked, start: datetime, zone: tzinfo, *, had: datetime | None) -> bool:
    """Whether a booking or a move to this start gives what was asked for, so that the
    request ends (`waitlist_end.py`). `had`: the start of the earliest coming
    appointment of the same number and treatment until then, the one that moved
    included. Who waits for any time and had one waits for something sooner."""
    return inside(one, start, zone) and not (
        one.any_time and had is not None and start >= had
    )


def is_open(one: Waiting, now: datetime, zone: tzinfo, *, started: bool) -> bool:
    """Whether the request still waits: until the midnight after its last day, and who
    waited for any time only until an appointment of theirs has `started` since."""
    return now.astimezone(zone).date() <= one.last_day and not (
        one.any_time and started
    )


def order_key(
    one: Waiting, there: Coming | None, zone: tzinfo
) -> tuple[date, datetime, uuid.UUID]:
    """What ends first is first, then who waits longest. Who waits for any time and has
    an appointment waits only until its day."""
    ends = one.last_day
    if one.any_time and there is not None:
        ends = min(ends, there.starts_at.astimezone(zone).date())
    return ends, one.created_at, one.id


def _does(person: Person, one: Waiting) -> bool:
    return one.service_id in person.service_ids and one.staff_id in (None, person.id)


def _instant(day: date, at: time, zone: tzinfo) -> datetime:
    return datetime.combine(day, at, tzinfo=zone).astimezone(UTC)


def _days(first: date, last: date) -> Iterator[date]:
    while first <= last:
        yield first
        first += _DAY


def anybody_works(
    people: Sequence[Person], one: Waiting, zone: tzinfo, now: datetime
) -> bool:
    """Whether somebody who does the treatment has working hours ahead on one of the
    days asked for. What takes their time does not count: it may open."""
    return any(
        _instant(day, closes, zone) > now
        for person in people
        if _does(person, one)
        for day in _days(one.first_day, one.last_day)
        if _on_day(one, day)
        for hours in person.known.hours
        if (open_day := hours.day(day)) is not None
        for _, closes in open_day.parts()
    )


@dataclass(frozen=True)
class _Grid:
    """The steps of one local day that exist, earliest first: on the wall and in UTC. A
    time that the clocks going back bring twice is its first."""

    wall: list[time]
    utc: list[datetime]


def _grid(day: date, step_minutes: int, zone: tzinfo) -> _Grid:
    wall: list[time] = []
    utc: list[datetime] = []
    for minute in range(0, 24 * 60, step_minutes):
        at = time(minute // 60, minute % 60)
        start = _instant(day, at, zone)
        if start.astimezone(zone).time() == at:  # not in the hour that is skipped
            wall.append(at)
            utc.append(start)
    return _Grid(wall, utc)


@dataclass(frozen=True)
class _Stretch:
    """Free time of one person in one working part of a day: its steps are `low` up to
    `high` of the day's grid, and a treatment ends by `end`."""

    low: int
    high: int
    end: datetime


class Openings:
    """Everybody's free time from `now` to `last_day`, worked out once. `people` are in
    the diary's order."""

    def __init__(
        self,
        people: Sequence[Person],
        *,
        gap_minutes: int,
        step_minutes: int,
        zone: tzinfo,
        now: datetime,
        last_day: date,
    ) -> None:
        self._people = people
        self._zone = zone
        self._now = now
        self._step = timedelta(minutes=step_minutes)
        self._first_day = now.astimezone(zone).date()
        self._last_day = last_day
        self._grids = {
            day: _grid(day, step_minutes, zone)
            for day in _days(self._first_day, last_day)
        }
        self._free = [self._stretches(person, gap_minutes) for person in people]
        self._runs: dict[tuple[int, date, timedelta], list[tuple[int, int]]] = {}

    def _stretches(
        self, person: Person, gap_minutes: int
    ) -> dict[date, list[_Stretch]]:
        busy = busy_times(person.known, gap_minutes)
        ends = [i.end for i in busy]
        found: dict[date, list[_Stretch]] = {}
        for day, grid in self._grids.items():
            for hours in person.known.hours:
                open_day = hours.day(day)
                for opens, closes in open_day.parts() if open_day else ():
                    first = bisect_left(grid.wall, opens)
                    high = bisect_left(grid.wall, closes)
                    cursor = _instant(day, opens, self._zone)
                    closing = _instant(day, closes, self._zone)
                    taken = bisect_right(ends, cursor)
                    while cursor < closing:
                        ahead = busy[taken] if taken < len(busy) else None
                        end = min(closing, ahead.start) if ahead else closing
                        low = max(first, bisect_left(grid.utc, cursor))
                        if low < high and grid.utc[low] < end:
                            found.setdefault(day, []).append(_Stretch(low, high, end))
                        if ahead is None:
                            break
                        cursor, taken = ahead.end, taken + 1
        return found

    def _runs_of(
        self, place: int, day: date, length: timedelta
    ) -> list[tuple[int, int]]:
        """The steps of a day that a treatment of this length can start at for one
        person, as (first, after the last), earliest first. Kept: many ask for the
        same, and a day nobody looks at is never worked out."""
        key = (place, day, length)
        if key not in self._runs:
            utc = self._grids[day].utc
            self._runs[key] = [
                (free.low, high)
                for free in self._free[place].get(day, ())
                if free.low
                < (high := min(free.high, bisect_right(utc, free.end - length)))
            ]
        return self._runs[key]

    def _window(
        self, one: Waiting, length: timedelta, there: Coming | None, grid: _Grid
    ) -> tuple[int, int]:
        """The steps of a day inside the hours asked for and, for who waits for any time
        and has an appointment, before it."""
        low = bisect_left(grid.wall, one.from_time) if one.from_time else 0
        high = (
            len(grid.wall)
            if one.until_time is None
            else bisect_left(grid.wall, one.until_time)
        )
        if one.any_time and there is not None:
            high = min(high, bisect_right(grid.utc, there.starts_at - length))
        return low, high

    def first(
        self, one: Waiting, duration_minutes: int | None, there: Coming | None
    ) -> Fit | None:
        """The earliest start that fits, and who is free; None: nothing does, or the
        treatment has no length."""
        if duration_minutes is None:
            return None
        length = timedelta(minutes=duration_minutes)
        places = [n for n, person in enumerate(self._people) if _does(person, one)]
        shut = [(called.start, called.end) for called in one.called]
        if there is not None:
            shut.append((there.starts_at - length + _INSTANT, there.ends_at))
        for day in _days(
            max(one.first_day, self._first_day), min(one.last_day, self._last_day)
        ):
            if not _on_day(one, day):
                continue
            grid = self._grids[day]
            low, high = self._window(one, length, there, grid)
            if day == self._first_day:
                low = max(low, bisect_left(grid.utc, self._now))
            best: tuple[int, int] | None = None
            for place in places:
                for first, after in self._runs_of(place, day, length):
                    if first >= high:
                        break
                    if after <= low:
                        continue
                    step = _past(grid.utc, max(first, low), shut)
                    if step < min(after, high):  # the person's earliest
                        if best is None or step < best[0]:
                            best = (step, place)
                        break
            if best is not None:
                start = grid.utc[best[0]]
                return Fit(
                    staff_id=self._people[best[1]].id,
                    starts_at=start.astimezone(self._zone),
                    ends_at=(start + length).astimezone(self._zone),
                )
        return None

    def stretch(
        self,
        one: Waiting,
        duration_minutes: int | None,
        there: Coming | None,
        start: datetime,
    ) -> Interval:
        """The whole free stretch `start` is in: what the starts of its day that fit
        take, as long as each free time touches the one before it, whoever is free.
        `start` counts as one of them also when it has passed or was taken meanwhile;
        then it may be alone."""
        length = (
            self._step
            if duration_minutes is None
            else timedelta(minutes=duration_minutes)
        )
        at = start.astimezone(UTC)
        day = start.astimezone(self._zone).date()
        free = [(at, at + length)]
        if day in self._grids and duration_minutes is not None:
            utc = self._grids[day].utc
            low, high = self._window(one, length, there, self._grids[day])
            for place, person in enumerate(self._people):
                if _does(person, one):
                    for first, after in self._runs_of(place, day, length):
                        first, after = max(first, low), min(after, high)
                        if first < after:  # one person, free all the while
                            free.append((utc[first], utc[after - 1] + length))
        free.sort()
        begin, end = free[0]
        for starts, ends in free[1:]:
            if starts <= end:
                end = max(end, ends)
            elif end > at:  # this is the one `start` is in
                break
            else:
                begin, end = starts, ends
        return Interval(begin.astimezone(self._zone), end.astimezone(self._zone))


def _past(
    utc: Sequence[datetime], step: int, shut: Sequence[tuple[datetime, datetime]]
) -> int:
    """The first step from `step` on whose start is in none of `shut`."""
    moved = True
    while moved and step < len(utc):
        moved = False
        for start, end in shut:
            if step < len(utc) and start <= utc[step] < end:
                step, moved = bisect_left(utc, end), True
    return step
