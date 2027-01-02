"""The list of what is ahead in a business's calendar, and the move of one event, for
the switch between it and our own diary and for nothing else (T354).

BESIDE `CalendarPort`, NOT PART OF IT. The receptionist, her tools and her prompts see
`CalendarPort` and never this: a chat must not learn the owner's events.
`GoogleCalendar` and `FakeCalendar` answer it too (`EventLister`); the caller is the
switch. `GoogleCalendar` also moves an event (`EventMover`): on the way back to Google
an appointment that was moved in our diary keeps its event and its id.

WHAT IS LISTED: every event that takes time and overlaps [`start`, `end`), earliest
first. Left out: cancelled events; events marked free (`transparent`) and invitations
the owner declined, unless the caller names them in `keep` (an event our own booking
made still stands when the owner marks it free); and events of no length. A series comes
as its instances, each at its own time, with the series' id in `series_id`. An all-day
event runs from midnight to midnight in the business's zone, its end exclusive. Times
are in UTC.

AN INSTANCE'S ID IS ONLY A NAME. It is not an id `CalendarPort` accepts
(`valid_event_id`): `get_event` would answer None for it.

ALL OR NOTHING. A window over `MAX_LIST_DAYS` or more than `MAX_LIST_EVENTS` events is
`ListTooLarge`; a page that fails is a `CalendarError`. Never a shorter list. Events
after `end` are outside the question, not cut: the caller says how far it looked. The
switch's own limits are settings (`diary_switch_days`, `diary_switch_events`), and these
two are their tops.

A TITLE IS SHOWN AND THROWN AWAY. It is the owner's text and may hold a customer's name
and phone (diary migration, decision 7): never stored, logged or audited, and left out
of `ListedEvent`'s repr.
"""

from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Protocol

from aibos_api.modules.integrations.calendar_port import (
    CalendarCode,
    CalendarError,
    EventState,
)

__all__ = [
    "MAX_LIST_DAYS",
    "MAX_LIST_EVENTS",
    "EventLister",
    "EventMover",
    "ListLimit",
    "ListTooLarge",
    "ListedEvent",
    "check_window",
    "in_window",
    "is_kept",
    "listing",
]

# The tops of `diary_switch_days` and `diary_switch_events` (a test holds them equal).
MAX_LIST_DAYS = 366
MAX_LIST_EVENTS = 500


class ListLimit(StrEnum):
    DAYS = "too_many_days"
    EVENTS = "too_many_events"


class ListTooLarge(Exception):
    """More than one list may hold. The message is the code; nothing was listed."""

    def __init__(self, code: ListLimit) -> None:
        super().__init__(code.value)
        self.code = code


@dataclass(frozen=True)
class ListedEvent:
    """Two lists are equal when nothing changed between them: `version` is the
    calendar's own (`""` when unknown). `created` and `updated` are too (None when
    unknown), and say nothing that the version does not."""

    event_id: str
    start: datetime
    end: datetime
    all_day: bool = False
    series_id: str | None = None
    version: str = ""
    title: str = field(default="", repr=False)
    created: datetime | None = field(default=None, compare=False)
    updated: datetime | None = field(default=None, compare=False)


class EventLister(Protocol):
    async def list_events(
        self, start: datetime, end: datetime, *, keep: Collection[str] = ()
    ) -> list[ListedEvent]:
        """The events ahead (see the module docstring). `keep`: event or series ids
        listed even when marked free. Raises `ListTooLarge` or `CalendarError`."""
        ...


class EventMover(Protocol):
    async def move_event(
        self, event_id: str, *, start: datetime, end: datetime, version: str
    ) -> EventState:
        """Give the event these times IF it is still at `version`, sending no notice to
        anyone and changing nothing else of it; the event as the calendar has it then.
        Raises `CalendarError`: `CHANGED` when it is no longer at `version` and
        `NOT_FOUND` when it is gone (nothing was written), `BAD_REQUEST`, `TIMEOUT` or
        `UNAVAILABLE` (unknown: read it back)."""
        ...


def check_window(start: datetime, end: datetime) -> None:
    """Refuse a window no list is read for, before any call."""
    if start.utcoffset() is None or end.utcoffset() is None or not start < end:
        raise CalendarError(CalendarCode.BAD_REQUEST)
    if end - start > timedelta(days=MAX_LIST_DAYS):
        raise ListTooLarge(ListLimit.DAYS)


def in_window(event: ListedEvent, start: datetime, end: datetime) -> bool:
    """Does it take time inside [`start`, `end`)?"""
    return event.start < event.end and event.start < end and event.end > start


def is_kept(event_id: str, series_id: str | None, keep: Collection[str]) -> bool:
    return event_id in keep or (series_id is not None and series_id in keep)


def listing(found: list[ListedEvent]) -> list[ListedEvent]:
    """The events earliest first, or `ListTooLarge`."""
    if len(found) > MAX_LIST_EVENTS:
        raise ListTooLarge(ListLimit.EVENTS)
    return sorted(found, key=lambda e: (e.start, e.end, e.event_id))
