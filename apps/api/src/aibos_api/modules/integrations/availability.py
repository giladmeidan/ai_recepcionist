"""Availability: which starts a customer can be offered. A pure function (T301).

Opening hours, minus the calendar's busy times, for a service of a given length, in the
business's own zone. No I/O, no clock of its own (`now` is an argument), no database and
no snapshot type: the caller turns the pinned snapshot's hours into `OpeningHours`.

THE RULES (decisions of the brief, Q3 and ADR-014):
- A date that has a dated day uses it and ignores the weekly day (a dated closed day is
  closed). Otherwise the weekly day is used. A weekday nobody described is not open:
  unknown is never "open".
- A break is not free. A slot lies wholly inside one of the day's open parts.
- A service with no duration (or one that is not positive) has no slots.
- A start is on a fixed step of the local wall clock (default 30 minutes: 09:00, 09:30,
  ...), counted from local midnight and not from the opening time, so every day of a
  business has the same grid and a start can be checked with `is_open_slot`.
- A start is never before `now`.
- Busy times are half-open: a busy time that ends when a slot starts does not block it.

TIME. Every instant is timezone-aware and compared in UTC; the zone is only used to
read the opening hours as wall-clock times. Zones come from `business_zone` (the
`tzdata` package, never the machine). On the day clocks go forward, a wall-clock time
that does not exist is not a start, and an opening or closing time that falls in the gap
means the same instant as the wall clock after the jump; on the day clocks go back, a
wall-clock time that happens twice means its first time. A slot's length is real time:
a 60-minute service that starts at 01:30 just before the clocks go back ends 60 minutes
later by the clock on the wall, which may read "01:30" again.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, tzinfo

__all__ = [
    "MAX_RANGE_DAYS",
    "STEP_MINUTES",
    "Interval",
    "OpenDay",
    "OpeningHours",
    "free_slots",
    "is_open_at",
    "is_open_slot",
]

MAX_RANGE_DAYS = 14
STEP_MINUTES = 30
_WEEKDAYS = (
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
)


@dataclass(frozen=True)
class Interval:
    """Busy time from `start` (inclusive) to `end` (exclusive). Both are aware."""

    start: datetime
    end: datetime


@dataclass(frozen=True)
class OpenDay:
    """One open day in wall-clock times, with an optional break inside it."""

    opens_at: time
    closes_at: time
    break_starts_at: time | None = None
    break_ends_at: time | None = None

    def __post_init__(self) -> None:
        if not self.opens_at < self.closes_at:
            raise ValueError("opens_at must be before closes_at")
        if (self.break_starts_at is None) != (self.break_ends_at is None):
            raise ValueError("a break needs both its start and its end")
        if (
            self.break_starts_at is not None
            and self.break_ends_at is not None
            and not self.opens_at
            < self.break_starts_at
            < self.break_ends_at
            < self.closes_at
        ):
            raise ValueError("the break must lie strictly inside the opening hours")

    def parts(self) -> list[tuple[time, time]]:
        if self.break_starts_at is None or self.break_ends_at is None:
            return [(self.opens_at, self.closes_at)]
        return [
            (self.opens_at, self.break_starts_at),
            (self.break_ends_at, self.closes_at),
        ]


@dataclass(frozen=True)
class OpeningHours:
    """`weekly` is keyed by lower-case English weekday name; a weekday that is not a
    key was not described, and a key whose value is `None` is a closed day. `dated` is
    keyed by date and wins over `weekly`; `None` is a closed date."""

    weekly: Mapping[str, OpenDay | None]
    dated: Mapping[date, OpenDay | None]

    def day(self, on: date) -> OpenDay | None:
        if on in self.dated:
            return self.dated[on]
        return self.weekly.get(_WEEKDAYS[on.weekday()])


def _instant(on: date, at: time, zone: tzinfo) -> datetime:
    """The UTC instant of a wall-clock time. A time in the gap is the same instant as
    the wall clock after the jump; a time that happens twice is its first."""
    return datetime.combine(on, at, tzinfo=zone).astimezone(UTC)


def _exists(on: date, at: time, zone: tzinfo) -> bool:
    """Is this wall-clock time a time on that day (not in the gap of the clocks going
    forward)?"""
    wall = datetime.combine(on, at)
    return (
        wall.replace(tzinfo=zone).astimezone(UTC).astimezone(zone).replace(tzinfo=None)
        == wall
    )


def _grid(step: int) -> list[time]:
    return [time(minute // 60, minute % 60) for minute in range(0, 24 * 60, step)]


def _check_aware(value: datetime, name: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")


def free_slots(
    *,
    hours: OpeningHours,
    busy: Iterable[Interval],
    duration_minutes: int | None,
    zone: tzinfo,
    now: datetime,
    first_day: date,
    last_day: date,
    step_minutes: int = STEP_MINUTES,
) -> list[datetime]:
    """Every start a customer can be offered from `first_day` to `last_day` (local
    dates, both included), earliest first, as aware datetimes in `zone`. Empty for a
    service with no usable duration. At most `MAX_RANGE_DAYS` days; `step_minutes`
    divides 24 hours."""
    _check_aware(now, "now")
    if last_day < first_day:
        raise ValueError("last_day is before first_day")
    if (last_day - first_day).days + 1 > MAX_RANGE_DAYS:
        raise ValueError("the range is too long")
    if step_minutes <= 0 or (24 * 60) % step_minutes:
        raise ValueError("the step must divide a day")
    if duration_minutes is None or duration_minutes <= 0:
        return []
    length = timedelta(minutes=duration_minutes)
    intervals = list(busy)
    for item in intervals:
        _check_aware(item.start, "busy start")
        _check_aware(item.end, "busy end")
    blocked = [
        (_utc(item.start), _utc(item.end))
        for item in intervals
        if _utc(item.start) < _utc(item.end)
    ]
    now_utc = _utc(now)
    grid = _grid(step_minutes)
    found: list[datetime] = []
    on = first_day
    while on <= last_day:
        day = hours.day(on)
        for opens, closes in day.parts() if day is not None else []:
            part_start = _instant(on, opens, zone)
            part_end = _instant(on, closes, zone)
            for at in grid:
                if at < opens or at >= closes or not _exists(on, at, zone):
                    continue
                start = _instant(on, at, zone)
                end = start + length
                if start < part_start or end > part_end or start < now_utc:
                    continue
                if any(b_start < end and b_end > start for b_start, b_end in blocked):
                    continue
                found.append(start.astimezone(zone))
        on += timedelta(days=1)
    return sorted(set(found))


def is_open_slot(
    start: datetime,
    *,
    hours: OpeningHours,
    busy: Iterable[Interval],
    duration_minutes: int | None,
    zone: tzinfo,
    now: datetime,
    step_minutes: int = STEP_MINUTES,
) -> bool:
    """Is `start` one of the starts `free_slots` offers for its own local date? The
    check `create_booking` makes against a fresh free/busy read."""
    _check_aware(start, "start")
    local_day = start.astimezone(zone).date()
    return _utc(start) in {
        _utc(slot)
        for slot in free_slots(
            hours=hours,
            busy=busy,
            duration_minutes=duration_minutes,
            zone=zone,
            now=now,
            first_day=local_day,
            last_day=local_day,
            step_minutes=step_minutes,
        )
    }


def is_open_at(*, hours: OpeningHours, zone: tzinfo, now: datetime) -> bool:
    """Is the business open at the instant `now`? The same days and breaks as
    `free_slots` (a dated day wins, a day nobody described is closed, a break is
    closed; the opening time is open and the closing time is not), read in `zone`.
    This is the `message_only` rule: code decides "now", never the model."""
    _check_aware(now, "now")
    instant = _utc(now)
    on = now.astimezone(zone).date()
    day = hours.day(on)
    if day is None:
        return False
    return any(
        _instant(on, opens, zone) <= instant < _instant(on, closes, zone)
        for opens, closes in day.parts()
    )


def _utc(value: datetime) -> datetime:
    return value.astimezone(UTC)
