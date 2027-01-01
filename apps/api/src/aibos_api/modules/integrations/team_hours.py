"""Who of a business's team works when, as the simulation asks it (T385).

Here, beside `calendar_port.py`, because `simulation` may not import `diary`, which
knows it: `diary/team_hours.py` implements the port and `app.py` hands it over."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.integrations.availability import Interval

__all__ = ["PersonHours", "TeamHoursPort"]


@dataclass(frozen=True)
class PersonHours:
    """One active person: the services they do, the parts of the week they work
    (weekday as `date.weekday()`, wall-clock in the business's zone), and the time off
    that touches the days asked about. Appointments are not here: a simulation's
    calendar is empty."""

    service_ids: frozenset[uuid.UUID]
    shifts: tuple[tuple[int, time, time], ...]
    off: tuple[Interval, ...] = ()

    def can_take(
        self, service_id: uuid.UUID, start: datetime, length: timedelta
    ) -> bool:
        """Does this person do the service and work from `start` (aware, in the
        business's zone) until it ends?"""
        end = start + length
        return (
            service_id in self.service_ids
            and end.date() == start.date()
            and any(
                day == start.weekday()
                and opens <= start.time()
                and end.time() <= closes
                for day, opens, closes in self.shifts
            )
            and not any(o.start < end and start < o.end for o in self.off)
        )


class TeamHoursPort(Protocol):
    async def team_hours(
        self,
        session: AsyncSession,
        business_id: uuid.UUID,
        *,
        now: datetime,
        last_day: date,
    ) -> Sequence[PersonHours] | None:
        """The active team from `now` to the end of `last_day`, or None when the
        business does not book in our own diary: nothing typed says who works when. In
        the caller's session, whose membership the caller has checked."""
        ...
