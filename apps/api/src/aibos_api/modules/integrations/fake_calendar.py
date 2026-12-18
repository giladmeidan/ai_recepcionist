"""The fake `CalendarPort` (overview section 4): an in-memory calendar with scripted
busy times, scripted failures and a refusal of an overlapping create. Every test uses
it; none reaches a network. The local demo calendar (`demo_calendar.py`) is this class
with busy times that follow today's date."""

from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from datetime import datetime

from aibos_api.modules.integrations.calendar_port import (
    MAX_DESCRIPTION_CHARS,
    MAX_SUMMARY_CHARS,
    BusyInterval,
    CalendarCapabilities,
    CalendarCode,
    CalendarError,
    CalendarEvent,
    valid_event_id,
)

__all__ = ["FakeCalendar"]

Hook = Callable[[str], Awaitable[None]]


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

    def fail(
        self,
        operation: str,
        code: CalendarCode = CalendarCode.UNAVAILABLE,
        *,
        times: int = 1,
        after_effect: bool = False,
    ) -> None:
        """Make the next `times` calls of `operation` (`free_busy`, `create_event`,
        `get_event` or `delete_event`) raise `code`. With `after_effect` a
        `create_event` first stores the event, and a `delete_event` first removes it,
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
        if failure is not None:
            raise CalendarError(failure.code)
        return event

    async def get_event(self, event_id: str) -> CalendarEvent | None:
        await self._begin("get_event")
        return self.events.get(event_id)

    async def delete_event(self, event_id: str) -> bool:
        failure = await self._begin("delete_event")
        if not valid_event_id(event_id):
            raise CalendarError(CalendarCode.BAD_REQUEST)
        if failure is not None and not failure.after_effect:
            raise CalendarError(failure.code)
        removed = self.events.pop(event_id, None) is not None
        if failure is not None:
            raise CalendarError(failure.code)
        return removed

    # --- inside ---

    def _all_busy(self) -> list[BusyInterval]:
        return [
            *self._busy,
            *(BusyInterval(e.start, e.end) for e in self.events.values()),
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
