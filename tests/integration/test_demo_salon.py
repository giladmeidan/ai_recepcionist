"""The demo salon's logic (T101 step 4): `scripts/demo_salon.py`, as a real user, on a
throwaway database `t101d_*` (the Brain tables are not on the shared one yet).

The test user stands in for the demo account: the sign-in step is covered by the unit
tests (`apps/api/tests/test_demo_salon.py`), everything after it runs here exactly as
`make demo-salon` and `make demo-versions` run it: the user's session and the services,
nothing else. The data file's own rules are the unit tests'.
"""

import importlib.util
import sys
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import pytest
from aibos_api.core.db import SessionFactory, create_engine, create_session_factory
from aibos_api.modules.brain.service import read_brain
from aibos_api.modules.identity.businesses import create_business
from aibos_api.modules.identity.service import UserContext, user_session_scope
from aibos_api.modules.snapshots.service import list_snapshots

from tests.integration.test_businesses import AuthUsers, Target, throwaway
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["throwaway"]

pytestmark = pytest.mark.anyio

DB_PREFIX = "t101d_"
SCRIPT = Path(__file__).resolve().parents[2] / "scripts/demo_salon.py"
BRAIN_TABLES = (
    "business_locations",
    "business_hours",
    "services",
    "employees",
    "policies",
    "faqs",
    "preferences",
)


def load_script() -> Any:
    spec = importlib.util.spec_from_file_location("demo_salon", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["demo_salon"] = module
    spec.loader.exec_module(module)
    return module


demo_salon: Any = load_script()
SERVICE = "תספורת אישה"


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


@pytest.fixture
async def sessions(throwaway: Target) -> AsyncIterator[SessionFactory]:
    engine = create_engine(throwaway.settings)
    try:
        yield create_session_factory(engine)
    finally:
        await engine.dispose()


def user_of(auth_users: AuthUsers, index: int = 0) -> UserContext:
    return UserContext(user_id=auth_users[index].id)


def state(target: Target) -> dict[str, int]:
    """Row counts of everything the commands write, for the whole database (the
    fixture empties it after each test)."""
    tables = (*BRAIN_TABLES, "businesses", "snapshots", "audit_events")
    return {t: int(target.sql(f"select count(*) from public.{t}")[0]) for t in tables}


async def live_price(sessions: SessionFactory, user: UserContext) -> str:
    business = await demo_salon.find_salon(sessions, user, "מספרת דנה")
    return str(
        demo_salon.price_text(
            await demo_salon.live_snapshot(sessions, user, business.id), SERVICE
        )
    )


async def versions_of(sessions: SessionFactory, user: UserContext) -> list[int]:
    business = await demo_salon.find_salon(sessions, user, "מספרת דנה")
    async with user_session_scope(sessions, user) as session:
        return [s.version for s in await list_snapshots(session, business.id)]


async def brain_price(sessions: SessionFactory, user: UserContext) -> str:
    business = await demo_salon.find_salon(sessions, user, "מספרת דנה")
    async with user_session_scope(sessions, user) as session:
        brain = await read_brain(session, business.id)
    return str(next(s for s in brain.services if s.name == SERVICE).price_amount)


async def test_the_salon_is_made_and_published_and_a_second_run_changes_nothing(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    user, demo = user_of(auth_users), demo_salon.load_demo()
    first = await demo_salon.seed_salon(sessions, user, demo)
    assert first.business_created and first.published
    assert first.counts.created == len(demo.entries) and first.counts.unchanged == 0
    assert first.live.version == 1
    assert {s.name for s in first.live.document.services} == {
        e.name for e in demo.entries if hasattr(e, "price_kind")
    }
    assert len(first.live.document.services) == 15
    assert first.live.document.business.name == "מספרת דנה"
    after_first = state(throwaway)
    assert after_first["services"] == 15 and after_first["snapshots"] == 1

    second = await demo_salon.seed_salon(sessions, user, demo)
    assert not second.business_created and not second.published
    assert second.counts.created == 0 and second.counts.unchanged == len(demo.entries)
    assert second.live.version == 1
    assert second.live.content_hash == first.live.content_hash
    assert state(throwaway) == after_first  # not a row, not an audit event more


async def test_a_run_that_stopped_part_way_is_finished_by_the_next(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    user, demo = user_of(auth_users), demo_salon.load_demo()
    await demo_salon.seed_salon(sessions, user, demo)
    full = state(throwaway)
    throwaway.sql("delete from public.faqs; delete from public.policies")
    cut = state(throwaway)
    assert cut["faqs"] == 0 and cut["policies"] == 0
    again = await demo_salon.seed_salon(sessions, user, demo)
    assert again.counts.created == full["faqs"] + full["policies"]
    assert again.published and again.live.version == 2
    assert {k: v for k, v in state(throwaway).items() if k in BRAIN_TABLES} == {
        k: v for k, v in full.items() if k in BRAIN_TABLES
    }


async def test_versions_raises_publishes_rolls_back_and_restores_and_can_repeat(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    user, demo = user_of(auth_users), demo_salon.load_demo()
    await demo_salon.seed_salon(sessions, user, demo)
    said: list[str] = []

    done = await demo_salon.run_versions(sessions, user, demo, said.append)
    assert not done.repaired
    assert (done.price_start, done.price_after_raise) == ("₪120", "₪140")
    assert done.price_after_rollback == "₪120"
    assert (done.start_version, done.raised_version, done.final_version) == (1, 2, 1)
    assert len(said) == 5 and said[2].startswith("3. Published version 2")
    assert await versions_of(sessions, user) == [2, 1]
    assert await live_price(sessions, user) == "₪120"
    assert await brain_price(sessions, user) == "120.00"  # the Brain is restored too

    again = await demo_salon.run_versions(sessions, user, demo, said.append)
    assert not again.repaired and again.final_version == 1
    assert await versions_of(sessions, user) == [3, 2, 1]  # numbers are never reused
    assert await live_price(sessions, user) == "₪120"
    assert await brain_price(sessions, user) == "120.00"


async def raise_price(
    sessions: SessionFactory, user: UserContext, demo: Any, *, publish_it: bool
) -> None:
    """What `versions` does first, and stops: the state a Ctrl-C leaves behind."""
    business = await demo_salon.find_salon(sessions, user, "מספרת דנה")
    base = demo.service(SERVICE)
    raised = type(base).model_validate(
        {**base.model_dump(), "price_amount": demo.price_change.new_price}
    )
    await demo_salon.set_service(sessions, user, business.id, raised)
    if publish_it:
        await demo_salon.publish_brain(sessions, user, business.id)


async def test_a_versions_run_stopped_after_raising_the_price_leaves_nothing_behind(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    user, demo = user_of(auth_users), demo_salon.load_demo()
    await demo_salon.seed_salon(sessions, user, demo)
    await raise_price(sessions, user, demo, publish_it=False)
    assert await brain_price(sessions, user) == "140.00"

    done = await demo_salon.run_versions(sessions, user, demo, lambda _: None)
    assert done.repaired and done.price_start == "₪120"
    assert await brain_price(sessions, user) == "120.00"
    assert await live_price(sessions, user) == "₪120"
    assert await versions_of(sessions, user) == [2, 1]  # v1 was still right


async def test_a_versions_run_stopped_after_publishing_the_raised_price_is_put_right(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    user, demo = user_of(auth_users), demo_salon.load_demo()
    await demo_salon.seed_salon(sessions, user, demo)
    await raise_price(sessions, user, demo, publish_it=True)
    assert await live_price(sessions, user) == "₪140"  # the customers would hear 140

    done = await demo_salon.run_versions(sessions, user, demo, lambda _: None)
    assert done.repaired and done.price_start == "₪120"
    # v2 stays in history; v3 is the repaired base, v4 the demo's own raise.
    assert await versions_of(sessions, user) == [4, 3, 2, 1]
    assert done.start_version == 3 and done.final_version == 3
    assert await live_price(sessions, user) == "₪120"
    assert await brain_price(sessions, user) == "120.00"


async def test_versions_without_a_salon_says_to_run_demo_salon(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    demo = demo_salon.load_demo()
    nobody = user_of(auth_users, 1)
    with pytest.raises(demo_salon.DemoError, match="make demo-salon"):
        await demo_salon.run_versions(sessions, nobody, demo, lambda _: None)

    # A salon that was made but never published is the same: nothing to roll back to.
    async with user_session_scope(sessions, nobody) as session:
        await create_business(session, nobody, demo.business)
    before = state(throwaway)
    with pytest.raises(demo_salon.DemoError, match="make demo-salon"):
        await demo_salon.run_versions(sessions, nobody, demo, lambda _: None)
    assert state(throwaway) == before  # and nothing was written on the way
