"""The team's working hours for the simulation (T385), behind
`integrations.team_hours.TeamHoursPort`: the diary's staff, their week and their time
off, read in the caller's session. No appointment and no name leaves here."""

import uuid
from collections.abc import Sequence
from datetime import date, datetime, time, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.diary.models import Mode
from aibos_api.modules.diary.staff import staff_rows, time_off_rows
from aibos_api.modules.diary.store import read_mode
from aibos_api.modules.integrations.availability import Interval
from aibos_api.modules.integrations.team_hours import PersonHours

__all__ = ["DiaryTeamHours"]


class DiaryTeamHours:
    async def team_hours(
        self,
        session: AsyncSession,
        business_id: uuid.UUID,
        *,
        now: datetime,
        last_day: date,
    ) -> Sequence[PersonHours] | None:
        if await read_mode(session, business_id) is not Mode.OWN:
            return None
        # A day more on the far side: the day ends later in some zones than in UTC.
        end = now + timedelta(days=(last_day - now.date()).days + 2)
        off = await time_off_rows(session, business_id, now, end)
        return [
            PersonHours(
                frozenset(person.service_ids),
                tuple(
                    (
                        # The diary's week starts on Sunday, `date.weekday()` on Monday.
                        (shift.weekday + 6) % 7,
                        time.fromisoformat(shift.starts_at),
                        time.fromisoformat(shift.ends_at),
                    )
                    for shift in person.hours
                ),
                tuple(
                    Interval(t.starts_at, t.ends_at)
                    for t in off
                    if t.staff_id in (None, person.id)
                ),
            )
            for person in await staff_rows(session, business_id, now)
            if person.is_active
        ]
