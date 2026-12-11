"""The local demo calendar (T301): the fake calendar with busy times that follow today.

For `make start` and the playground only, so the owner can book without connecting
Google (T303). The busy times come from `packages/domain-schemas/demo-calendar.json`,
as days from today and wall-clock times in the file's zone, so the demo has taken and
free times whatever day it is. The events booked in it live in memory, one calendar for
each business (`calendars.py`); after an API restart a business's calendar takes in that
business's own `bookings` rows on first use (`seed`).

WHEN IT IS ON. Only when the setting `CALENDAR_DEMO` is on AND `APP_ENV` was set to
`local` explicitly (the default is `local`, so a hosted deployment that never set it
must not pass). `Settings` refuses to load otherwise, so the API does not start: the
same rule as the worker's `WEBSITE_DEMO_SITES`. A real business never gets this
calendar by any other road: `build_demo_calendar` is the only constructor `app.py`
calls, and it returns `None` unless the setting is on.
"""

import json
import re
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, time, timedelta
from pathlib import Path

from aibos_api.core.settings import Settings
from aibos_api.modules.integrations.calendar_port import (
    BusyInterval,
    CalendarCapabilities,
    CalendarEvent,
)
from aibos_api.modules.integrations.fake_calendar import FakeCalendar
from aibos_api.modules.integrations.zones import business_zone

__all__ = ["DEMO_CALENDAR_FILE", "DemoCalendar", "build_demo_calendar"]

# integrations/ -> modules/ -> aibos_api/ -> src/ -> api/ -> apps/ -> repo root.
DEMO_CALENDAR_FILE = (
    Path(__file__).resolve().parents[6] / "packages/domain-schemas/demo-calendar.json"
)
_CLOCK = re.compile(r"([01]\d|2[0-3]):[0-5]\d")


class DemoCalendar(FakeCalendar):
    """Busy times from the file, relative to the day `clock` says it is in the file's
    zone, plus the events created through it."""

    def __init__(
        self,
        clock: Callable[[], datetime],
        *,
        path: Path = DEMO_CALENDAR_FILE,
    ) -> None:
        super().__init__(
            capabilities=CalendarCapabilities(provider="demo", refuses_overlap=True)
        )
        data = json.loads(path.read_text(encoding="utf-8"))
        self._zone = business_zone(data["time_zone"])
        self._rows = [
            (int(row["day"]), _clock(row["from"]), _clock(row["to"]))
            for row in data["busy"]
        ]
        self._clock = clock
        self.seeded = False

    def seed(self, events: Iterable[CalendarEvent]) -> None:
        """Take in the events the business's booking rows say exist (after a restart
        the memory is empty and the rows are not). Once."""
        for event in events:
            self.events.setdefault(event.event_id, event)
        self.seeded = True

    def _all_busy(self) -> list[BusyInterval]:
        today = self._clock().astimezone(self._zone).date()
        scripted = []
        for day, start, end in self._rows:
            on = today + timedelta(days=day)
            scripted.append(
                BusyInterval(
                    datetime.combine(on, start, tzinfo=self._zone).astimezone(UTC),
                    datetime.combine(on, end, tzinfo=self._zone).astimezone(UTC),
                )
            )
        return [*scripted, *super()._all_busy()]


def _clock(value: str) -> time:
    if _CLOCK.fullmatch(value) is None:
        raise ValueError("the demo calendar file has a time that is not HH:MM")
    return time(int(value[:2]), int(value[3:]))


def build_demo_calendar(
    settings: Settings, clock: Callable[[], datetime]
) -> DemoCalendar | None:
    """The demo calendar when `settings` turned it on, otherwise `None`: no calendar."""
    return DemoCalendar(clock) if settings.calendar_demo else None
