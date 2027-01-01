"""`make demo-gift` (T373, criterion 20) end to end on a throwaway database, as `main`
runs it: the safety check and the sign-in (an in-memory Auth), the demo salon made by
`demo_salon`, and then the diary's own services. What the count and the terms do with
rows is `test_diary_gift.py`'s."""

import asyncio
import importlib
import sys
from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest
from aibos_api.core.db import create_engine, create_session_factory
from aibos_api.modules.diary.appointments import list_appointments
from aibos_api.modules.diary.gift_desk import day_marks, read_terms
from aibos_api.modules.identity.service import UserContext, user_session_scope

from tests.integration.test_businesses import AuthUsers, Target, throwaway
from tests.integration.test_demo_salon import FakeAuth, FakeVerifier, app_env_is_given
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["app_env_is_given", "throwaway"]

pytestmark = pytest.mark.anyio

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
demo_gift: Any = importlib.import_module("demo_gift")
demo_salon: Any = demo_gift.demo_salon  # the one the script holds

ZONE = ZoneInfo("Asia/Jerusalem")
NOW = datetime(2027, 1, 10, 8, 0, tzinfo=ZONE)


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    with throwaway_database(
        "t373g_", MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


async def test_it_makes_a_gift_due_today_and_one_in_the_middle_and_only_once(
    throwaway: Target,
    auth_users: AuthUsers,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    for name in demo_salon.CONNECTION_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "test-key")
    user = UserContext(user_id=auth_users[0].id, claims={"sub": str(auth_users[0].id)})
    monkeypatch.setattr(
        demo_salon, "create_token_verifier", lambda _: FakeVerifier(auth_users[0].id)
    )
    engine = create_engine(throwaway.settings)
    factory = create_session_factory(engine)

    async def run(now: datetime) -> str:
        code = await asyncio.to_thread(
            demo_gift.main,
            [],
            settings=throwaway.settings,
            transport=httpx.MockTransport(FakeAuth(exists=True)),
            now=now,
        )
        out = capsys.readouterr().out
        assert code == 0, out
        return out

    async def today(now: datetime) -> tuple[list[tuple[int, bool]], Any]:
        """The marks of today's appointments, by time, and the suggested terms."""
        start = datetime.combine(now.date(), datetime.min.time(), ZONE)
        async with user_session_scope(factory, user) as session:
            listed = await list_appointments(
                session, business, start, start + timedelta(days=1)
            )
            gift = await day_marks(session, business, listed, now)
            terms = await read_terms(session, business, now)
        assert gift is not None
        marks = [gift.marks[one.id] for one in listed]
        return [(m.visit, m.due) for m in marks], terms

    def state() -> list[str]:
        return throwaway.sql(
            "select (select count(*) from public.diary_appointments) || '|' || "
            "(select count(*) from public.diary_staff) || '|' || "
            "(select count(*) from public.audit_events) || '|' || "
            "(select max(updated_at)::text from public.diary_settings) || '|' || "
            "(select max(updated_at)::text from public.diary_appointments)"
        )

    def counts() -> tuple[int, int]:
        (row,) = throwaway.sql(
            "select count(*) || ' ' || count(gift_given_at) "
            "from public.diary_appointments"
        )
        appointments, given = row.split()
        return int(appointments), int(given)

    try:
        seeded = await demo_salon.seed_salon(factory, user, demo_salon.load_demo())
        business = seeded.business.id
        out = await run(NOW)
        assert "a gift is due" in out and "visit 3 of 5" in out
        marks, terms = await today(NOW)
        assert marks == [(5, True), (3, False)]
        assert (terms.little_data, terms.suggested) == (False, 5)
        appointments, given = counts()
        # Enough invented history, and most who reached the number already had theirs.
        assert appointments > 150 and given > 10

        before = state()
        assert "Nothing was written" in await run(NOW + timedelta(hours=3))
        assert state() == before

        # Another day: today's two are added, the history is not.
        later = NOW + timedelta(days=1)
        await run(later)
        assert counts() == (appointments + 2, given)
        marks, _ = await today(later)
        assert marks[0] == (5, True) and not marks[1][1]
    finally:
        await engine.dispose()
