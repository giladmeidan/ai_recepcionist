"""The fake `CalendarPort` (overview section 4): an in-memory calendar with scripted
busy times, scripted failures and a refusal of an overlapping create. Every test uses
it; none reaches a network. The local demo calendar (`demo_calendar.py`) is this class
with busy times that follow today's date."""

from collections.abc import Awaitable, Callable, Collection, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from aibos_api.modules.integrations.calendar_list import (
    ListedEvent,
    check_window,
    in_window,
    is_kept,
    listing,
)
from aibos_api.modules.integrations.calendar_port import (
    MAX_DESCRIPTION_CHARS,
    MAX_SUMMARY_CHARS,
    BusyInterval,
    CalendarCapabilities,
    CalendarCode,
    CalendarError,
    CalendarEvent,
    EventState,
    valid_event_id,
)

__all__ = ["FakeCalendar"]

Hook = Callable[[str], Awaitable[None]]


@dataclass
class _Meta:
    """What the calendar knows of an event besides its fields (T331): the version, when
    it was made and last changed, and whether it is a series or an all-day event. For
    the switch's list (T354): the series it belongs to, whether it is marked free, and
    whether it is an invitation the owner declined."""

    version: int = 1
    created: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated: datetime | None = None
    recurring: bool = False
    all_day: bool = False
    series_id: str | None = None
    transparent: bool = False
    declined: bool = False

    def __post_init__(self) -> None:
        if self.updated is None:
            self.updated = self.created


@dataclass
class _Failure:
    code: CalendarCode
    after_effect: bool
    times: int


class FakeCalendar:
    """`events` holds what was created, by id. `calls` is the name of every operation
    started, in order (no times, no summaries). `before_call`, when given, is awaited at
    the start of every operation with its name: a test uses it to look at the world
    while a call is in flight (for instance, that no transaction is open)."""

    def __init__(
        self,
        *,
        busy: Iterable[BusyInterval] = (),
        capabilities: CalendarCapabilities | None = None,
        before_call: Hook | None = None,
    ) -> None:
        self._busy = list(busy)
        self._capabilities = capabilities or CalendarCapabilities(
            provider="demo", refuses_overlap=True
        )
        self.events: dict[str, CalendarEvent] = {}
        self._meta: dict[str, _Meta] = {}
        self.calls: list[str] = []
        self.before_call = before_call
        self._failures: dict[str, list[_Failure]] = {}

    @classmethod
    def for_simulation(
        cls, *, busy: Iterable[BusyInterval] = (), before_call: Hook | None = None
    ) -> "FakeCalendar":
        """The calendar a simulation makes for itself (T306 D8): in memory, refusing an
        overlap, marked `simulated`, so `create_booking` runs on it in a `simulation`
        chat and on no other."""
        return cls(
            busy=busy,
            before_call=before_call,
            capabilities=CalendarCapabilities(
                provider="simulation", refuses_overlap=True, simulated=True
            ),
        )

    @property
    def capabilities(self) -> CalendarCapabilities:
        return self._capabilities

    # --- scripting ---

    def add_busy(self, start: datetime, end: datetime) -> None:
        _require_range(start, end)
        self._busy.append(BusyInterval(start, end))

    def touch(
        self,
        event_id: str,
        *,
        summary: str | None = None,
        recurring: bool | None = None,
        all_day: bool | None = None,
        after: timedelta = timedelta(hours=1),
    ) -> None:
        """The owner changes an event: a new version, and `updated` reads `after` past
        its creation (an hour: far past any tolerance). A new
        summary replaces the event; `recurring` and `all_day` make it a series or an
        all-day event (which `read_event_state` then answers with no times)."""
        meta = self._meta.setdefault(event_id, _Meta())
        if summary is not None:
            old = self.events[event_id]
            self.events[event_id] = CalendarEvent(
                old.event_id, old.start, old.end, summary, old.description
            )
        if recurring is not None:
            meta.recurring = recurring
        if all_day is not None:
            meta.all_day = all_day
        meta.version += 1
        meta.updated = meta.created + after

    def add_event(
        self,
        event_id: str,
        start: datetime,
        end: datetime,
        *,
        summary: str = "",
        all_day: bool = False,
        series_id: str | None = None,
        transparent: bool = False,
        declined: bool = False,
    ) -> None:
        """An event the owner wrote (T354). `series_id` makes it one instance of a
        series; a `transparent` or a `declined` one takes no time. The
        scripted `busy` times have no id and are not listed: an event is."""
        _require_range(start, end)
        self.events[event_id] = CalendarEvent(event_id, start, end, summary)
        self._meta[event_id] = _Meta(
            recurring=series_id is not None,
            all_day=all_day,
            series_id=series_id,
            transparent=transparent,
            declined=declined,
        )

    def fail(
        self,
        operation: str,
        code: CalendarCode = CalendarCode.UNAVAILABLE,
        *,
        times: int = 1,
        after_effect: bool = False,
    ) -> None:
        """Make the next `times` calls of `operation` (`free_busy`, `create_event`,
        `get_event`, `read_event_state`, `delete_event` or `list_events`) raise `code`.
        With
        `after_effect` a `create_event` first stores the event, and a `delete_event`
        first removes it,
        and then fails: a timeout whose result the caller cannot know."""
        self._failures.setdefault(operation, []).append(
            _Failure(code, after_effect, times)
        )

    # --- the port ---

    async def free_busy(self, start: datetime, end: datetime) -> list[BusyInterval]:
        await self._begin("free_busy")
        _require_range(start, end)
        return sorted(
            (
                item
                for item in self._all_busy()
                if item.start < end and item.end > start
            ),
            key=lambda item: (item.start, item.end),
        )

    async def create_event(
        self,
        *,
        event_id: str,
        start: datetime,
        end: datetime,
        summary: str,
        description: str | None = None,
    ) -> CalendarEvent:
        failure = await self._begin("create_event")
        if (
            not valid_event_id(event_id)
            or len(summary) > MAX_SUMMARY_CHARS
            or len(description or "") > MAX_DESCRIPTION_CHARS
        ):
            raise CalendarError(CalendarCode.BAD_REQUEST)
        _require_range(start, end)
        if event_id in self.events:
            raise CalendarError(CalendarCode.DUPLICATE_ID)
        if failure is not None and not failure.after_effect:
            raise CalendarError(failure.code)
        if any(item.start < end and item.end > start for item in self._all_busy()):
            raise CalendarError(CalendarCode.SLOT_TAKEN)
        event = CalendarEvent(event_id, start, end, summary, description or "")
        self.events[event_id] = event
        self._meta[event_id] = _Meta()
        if failure is not None:
            raise CalendarError(failure.code)
        return event

    async def get_event(self, event_id: str) -> CalendarEvent | None:
        await self._begin("get_event")
        return self.events.get(event_id)

    async def read_event_state(self, event_id: str) -> EventState | None:
        await self._begin("read_event_state")
        event = self.events.get(event_id)
        if event is None:
            return None
        meta = self._meta.setdefault(event_id, _Meta())
        return EventState(
            event_id=event_id,
            version=str(meta.version),
            start=None if meta.all_day else event.start,
            end=None if meta.all_day else event.end,
            created=meta.created,
            updated=meta.updated,
            recurring=meta.recurring,
        )

    async def delete_event(self, event_id: str, *, version: str) -> bool:
        failure = await self._begin("delete_event")
        if not valid_event_id(event_id) or not version:
            raise CalendarError(CalendarCode.BAD_REQUEST)
        if failure is not None and not failure.after_effect:
            raise CalendarError(failure.code)
        if event_id in self.events and version != str(
            self._meta.setdefault(event_id, _Meta()).version
        ):
            raise CalendarError(CalendarCode.CHANGED)  # changed since it was read
        removed = self.events.pop(event_id, None) is not None
        self._meta.pop(event_id, None)
        if failure is not None:
            raise CalendarError(failure.code)
        return removed

    # --- the switch's list, beside the port (`calendar_list.py`) ---

    async def list_events(
        self, start: datetime, end: datetime, *, keep: Collection[str] = ()
    ) -> list[ListedEvent]:
        await self._begin("list_events")
        check_window(start, end)
        found = []
        for event in self.events.values():
            meta = self._meta.setdefault(event.event_id, _Meta())
            takes_none = meta.transparent or meta.declined
            if takes_none and not is_kept(event.event_id, meta.series_id, keep):
                continue
            listed = ListedEvent(
                event.event_id,
                event.start.astimezone(UTC),
                event.end.astimezone(UTC),
                all_day=meta.all_day,
                series_id=meta.series_id,
                version=str(meta.version),
                title=event.summary,
            )
            if in_window(listed, start, end):
                found.append(listed)
        return listing(found)

    # --- inside ---

    def _all_busy(self) -> list[BusyInterval]:
        return [
            *self._busy,
            *(
                BusyInterval(e.start, e.end)
                for e in self.events.values()
                if not self._meta.get(e.event_id, _Meta()).transparent
            ),
        ]

    async def _begin(self, operation: str) -> _Failure | None:
        """Record the call, let the hook look, and take the next scripted failure. A
        failure that is not `after_effect` is raised here, except for `create_event`,
        which raises it after the id checks so a duplicate is still a duplicate (and
        `delete_event`, so a bad id is still a bad id)."""
        self.calls.append(operation)
        if self.before_call is not None:
            await self.before_call(operation)
        queue = self._failures.get(operation)
        if not queue:
            return None
        failure = queue[0]
        failure.times -= 1
        if failure.times <= 0:
            queue.pop(0)
        if operation in ("create_event", "delete_event"):
            return failure
        raise CalendarError(failure.code)


def _require_range(start: datetime, end: datetime) -> None:
    if start.utcoffset() is None or end.utcoffset() is None or not start < end:
        raise CalendarError(CalendarCode.BAD_REQUEST)
