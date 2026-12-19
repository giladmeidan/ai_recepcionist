"""The demo salon's logic (T101 step 4): `scripts/demo_salon.py`, as a real user, on a
throwaway database `t101d_*` (the Brain tables are not on the shared one yet).

The test user stands in for the demo account: the sign-in step is covered by the unit
tests (`apps/api/tests/test_demo_salon.py`), everything after it runs here exactly as
`make demo-salon` and `make demo-versions` run it: the user's session and the services,
nothing else. The data file's own rules are the unit tests'.
"""

import asyncio
import importlib.util
import os
import re
import subprocess
import sys
import uuid
from collections.abc import AsyncIterator, Iterator
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any, NoReturn

import httpx
import pytest
from aibos_api.core.db import SessionFactory, create_engine, create_session_factory
from aibos_api.core.settings import Settings
from aibos_api.modules.brain.models import EntryKind, ServiceData
from aibos_api.modules.brain.service import read_brain
from aibos_api.modules.identity.businesses import create_business
from aibos_api.modules.identity.service import UserContext, user_session_scope
from aibos_api.modules.proposals import review
from aibos_api.modules.proposals.owner import delete_entry, update_entry
from aibos_api.modules.snapshots.service import list_snapshots

from tests.integration.test_businesses import AuthUsers, Target, throwaway
from tests.support.migration_window import require_real_worker_role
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


@pytest.fixture(autouse=True)
def app_env_is_given() -> Iterator[None]:
    """The scripts publish only where `APP_ENV=local` was given (the `make` targets set
    it): say it here, whatever this machine's `.env` holds. Plain `os.environ`, not
    `monkeypatch`: a fixture that every test shares would otherwise be undone after the
    `throwaway` fixture's teardown, which a test that points `DOCKER_HOST` elsewhere
    must have undone first."""
    before = os.environ.get("APP_ENV")
    os.environ["APP_ENV"] = "local"
    try:
        yield
    finally:
        if before is None:
            os.environ.pop("APP_ENV", None)
        else:
            os.environ["APP_ENV"] = before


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
    tables = (*BRAIN_TABLES, "businesses", "snapshots", "audit_events", "proposals")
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


async def test_the_demo_publish_skips_the_simulation_gate_on_a_local_stack_only(
    throwaway: Target,
    auth_users: AuthUsers,
    sessions: SessionFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T306 Q1: the demo scripts publish with no simulation run, and say so in the
    audit event; where `APP_ENV` is not `local` they refuse and write nothing."""
    user, demo = user_of(auth_users), demo_salon.load_demo()
    business = await demo_salon.seed_salon(sessions, user, demo)
    assert [
        r.split("|")[0]
        for r in throwaway.sql(
            "select payload ->> 'simulation' from public.audit_events "
            f"where business_id = '{business.business.id}' "
            "and action = 'snapshot.published'"
        )
    ] == ["skipped_local_tool"]
    await demo_salon.set_service(
        sessions, user, business.business.id, demo.service(SERVICE)
    )
    before = await versions_of(sessions, user)
    # Not local, or local only by default (nobody gave APP_ENV): refused, no write.
    here = throwaway.settings
    monkeypatch.delenv("APP_ENV")  # nobody gives it: the default "local" is not a yes
    for refused in (
        here.model_copy(update={"app_env": "production"}),
        Settings(database_url=here.database_url, supabase_url=here.supabase_url),
    ):
        with pytest.raises(demo_salon.DemoError, match="local stack only"):
            await demo_salon.publish_brain(
                sessions, user, business.business.id, settings=refused
            )
        assert await versions_of(sessions, user) == before
    assert (
        Settings(database_url=here.database_url, supabase_url=here.supabase_url).app_env
        == "local"
    )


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


async def service_row(sessions: SessionFactory, user: UserContext) -> dict[str, Any]:
    """The demo service as the Brain holds it now: every writable field."""
    business = await demo_salon.find_salon(sessions, user, "מספרת דנה")
    async with user_session_scope(sessions, user) as session:
        brain = await read_brain(session, business.id)
    found = next(s for s in brain.services if s.name == SERVICE)
    return {name: getattr(found, name) for name in ServiceData.model_fields}


async def edit_service(
    sessions: SessionFactory, user: UserContext, *, publish_it: bool, **fields: Any
) -> None:
    """The owner's own edit of the demo service, as T102's screen will make it."""
    business = await demo_salon.find_salon(sessions, user, "מספרת דנה")
    row = await service_row(sessions, user)
    brain_id = next(
        s.id
        for s in (await demo_salon.read_the_brain(sessions, user, business.id)).services
        if s.name == SERVICE
    )
    async with user_session_scope(sessions, user) as session:
        await update_entry(
            session,
            business.id,
            ServiceData.model_validate({**row, **fields}),
            brain_id,
        )
    if publish_it:
        await demo_salon.publish_brain(sessions, user, business.id)


async def test_demo_salon_puts_back_what_an_interrupted_versions_left_raised(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    user, demo = user_of(auth_users), demo_salon.load_demo()
    await demo_salon.seed_salon(sessions, user, demo)
    # Stopped after raising the price in the Brain: the live version is still right.
    await raise_price(sessions, user, demo, publish_it=False)
    said: list[str] = []
    done = await demo_salon.seed_salon(sessions, user, demo, said.append)
    assert done.repaired and not done.published and done.live.version == 1
    assert await brain_price(sessions, user) == "120.00"
    assert any("stopped half way" in line for line in said)
    # Stopped after publishing it: customers would hear 140. The salon is put right
    # again, and it is a new version (versions are never edited or reused).
    await raise_price(sessions, user, demo, publish_it=True)
    assert await live_price(sessions, user) == "₪140"
    done = await demo_salon.seed_salon(sessions, user, demo)
    assert done.repaired and done.published and done.live.version == 3
    assert await live_price(sessions, user) == "₪120"
    assert await brain_price(sessions, user) == "120.00"
    # Nothing to repair, nothing to publish: a plain second run.
    again = await demo_salon.seed_salon(sessions, user, demo)
    assert not again.repaired and not again.published and again.live.version == 3


async def test_a_salon_made_before_a_field_was_in_the_file_is_brought_up_to_it(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    """The salon of T101 had no price kind on "תוספות שיער" (T301 added it to the file):
    the release gates refused it. `demo-salon` fills what is empty, only in the file's
    own services, and never an edited value."""
    user, demo = user_of(auth_users), demo_salon.load_demo()
    await demo_salon.seed_salon(sessions, user, demo)
    name = "תוספות שיער"
    business = await demo_salon.find_salon(sessions, user, "מספרת דנה")

    async def row(service: str) -> dict[str, Any]:
        found = demo_salon.service_of(
            await demo_salon.read_the_brain(sessions, user, business.id), service
        )
        return {n: getattr(found, n) for n in ServiceData.model_fields}

    async def edit(service: str, **fields: Any) -> None:
        brain = await demo_salon.read_the_brain(sessions, user, business.id)
        entry_id = demo_salon.service_of(brain, service).id
        async with user_session_scope(sessions, user) as session:
            await update_entry(
                session,
                business.id,
                ServiceData.model_validate({**await row(service), **fields}),
                entry_id,
            )

    # An old salon: no price kind, no description; and an owner's own price and detail.
    await edit(name, price_kind=None, description=None)
    mine = "חצי יום"
    await edit("עיצוב גבות", description=mine, price_amount=Decimal(55))
    owner_row = await row("עיצוב גבות")
    stale = await row(name)
    assert stale["price_kind"] is None
    with pytest.raises(
        demo_salon.DemoError, match=r"critical_facts \(services.prices\)"
    ):
        await demo_salon.publish_brain(sessions, user, business.id)

    done = await demo_salon.seed_salon(sessions, user, demo)
    assert done.counts.completed == 1 and done.counts.created == 0
    assert done.published
    fixed = await row(name)
    assert fixed["price_kind"].value == "on_consultation"
    assert fixed["description"] == demo.service(name).description
    assert await row("עיצוב גבות") == owner_row  # the owner's edit is not touched

    again = await demo_salon.seed_salon(sessions, user, demo)
    assert again.counts.completed == 0 and not again.published


async def test_demo_salon_leaves_the_owners_own_edit_of_the_service_alone(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    user, demo = user_of(auth_users), demo_salon.load_demo()
    await demo_salon.seed_salon(sessions, user, demo)
    # Not the demo's raise: a different price, and the same price with another detail.
    for edit in (
        {"price_amount": Decimal(135)},
        {"price_amount": Decimal(140), "duration_minutes": 50},
        {"price_amount": Decimal(140), "description": "ידני"},
    ):
        await edit_service(sessions, user, publish_it=False, **edit)
        mine = await service_row(sessions, user)
        done = await demo_salon.seed_salon(sessions, user, demo)
        assert not done.repaired
        assert await service_row(sessions, user) == mine, edit


async def test_versions_starts_from_the_owners_own_value_and_puts_that_value_back(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    user, demo = user_of(auth_users), demo_salon.load_demo()
    await demo_salon.seed_salon(sessions, user, demo)
    await edit_service(
        sessions,
        user,
        publish_it=True,
        price_amount=Decimal(135),
        duration_minutes=50,
        description="תיאור של הבעלים",
    )  # version 2 is live
    mine = await service_row(sessions, user)
    said: list[str] = []
    done = await demo_salon.run_versions(sessions, user, demo, said.append)
    assert done.own_value and not done.repaired
    assert (done.price_start, done.price_after_raise) == ("₪135", "₪140")
    assert (done.price_after_rollback, done.start_version) == ("₪135", 2)
    assert any("not the file's" in line for line in said)
    # Every field is the owner's again, and the price in the file (120) never came back.
    assert await service_row(sessions, user) == mine
    assert await live_price(sessions, user) == "₪135"
    assert await versions_of(sessions, user) == [3, 2, 1]


@pytest.mark.parametrize("stopped", [None, "raised", "published"])
async def test_versions_leaves_a_service_from_a_suggestion_equal_to_the_live_version(
    throwaway: Target,
    auth_users: AuthUsers,
    sessions: SessionFactory,
    stopped: str | None,
) -> None:
    """T201 criterion 12: approved from the website, the service has that source in the
    Brain and in the live version. Putting the price back as an owner's save would leave
    them different, so it is undone; after a run that was killed part way too."""
    user, demo = user_of(auth_users), demo_salon.load_demo()
    await demo_salon.seed_salon(sessions, user, demo)
    throwaway.sql("update public.services set source = 'website'")
    business = await demo_salon.find_salon(sessions, user, "מספרת דנה")
    await demo_salon.publish_brain(sessions, user, business.id)  # version 2
    if stopped is not None:
        await raise_price(sessions, user, demo, publish_it=stopped == "published")
    done = await demo_salon.run_versions(sessions, user, demo, lambda _: None)
    assert done.repaired == (stopped is not None) and done.price_start == "₪120"
    live = await demo_salon.live_snapshot(sessions, user, business.id)
    brain = await demo_salon.read_the_brain(sessions, user, business.id)
    assert demo_salon.brain_hash(business, brain) == live.content_hash
    assert {s.source.value for s in live.document.services} == {"website"}


async def test_versions_keeps_a_kind_that_has_no_amount_and_a_from_price(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    user, demo = user_of(auth_users), demo_salon.load_demo()
    await demo_salon.seed_salon(sessions, user, demo)
    for kind, amount, start, raised in (
        ("on_consultation", None, "on consultation", "₪140"),  # only a fixed one can
        ("from", Decimal(90), "from ₪90", "from ₪140"),
        # A service with no price kind at all is not publishable any more (T307: the
        # critical-facts gate), so "not known" is no case here.
    ):
        await edit_service(
            sessions, user, publish_it=True, price_kind=kind, price_amount=amount
        )
        mine = await service_row(sessions, user)
        done = await demo_salon.run_versions(sessions, user, demo, lambda _: None)
        assert (done.price_start, done.price_after_raise) == (start, raised), kind
        assert done.price_after_rollback == start
        assert await service_row(sessions, user) == mine, kind  # kind and amount


async def test_versions_stops_without_writing_when_the_owner_has_unpublished_edits(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    """Its publish would put them live, however briefly."""
    user, demo = user_of(auth_users), demo_salon.load_demo()
    await demo_salon.seed_salon(sessions, user, demo)
    await edit_service(sessions, user, publish_it=False, duration_minutes=50)
    before = state(throwaway)
    with pytest.raises(demo_salon.DemoError, match="not published yet"):
        await demo_salon.run_versions(sessions, user, demo, lambda _: None)
    assert state(throwaway) == before  # no price raised, no version, no event
    assert await live_price(sessions, user) == "₪120"
    # Once they are published, the demo runs.
    business = await demo_salon.find_salon(sessions, user, "מספרת דנה")
    await demo_salon.publish_brain(sessions, user, business.id)
    done = await demo_salon.run_versions(sessions, user, demo, lambda _: None)
    assert done.final_version == 2 and not done.repaired


async def test_a_price_that_is_already_the_raised_one_but_not_the_demos_is_refused(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    """The edited salon whose run stopped after the raise: the service is no longer
    exactly the demo's raised state (its duration is the owner's), so it is the owner's,
    and the demo has nothing to raise. It says so and writes nothing."""
    user, demo = user_of(auth_users), demo_salon.load_demo()
    await demo_salon.seed_salon(sessions, user, demo)
    await edit_service(
        sessions, user, publish_it=True, duration_minutes=50, price_amount=Decimal(140)
    )
    before = state(throwaway)
    with pytest.raises(demo_salon.DemoError, match="already ₪140"):
        await demo_salon.run_versions(sessions, user, demo, lambda _: None)
    assert state(throwaway) == before


async def test_an_error_part_way_puts_the_live_version_and_the_price_back(
    throwaway: Target,
    auth_users: AuthUsers,
    sessions: SessionFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ctrl-C or an error after the raised version went live, on a salon the owner has
    edited: the live version goes back to the start and the owner's value with it."""
    user, demo = user_of(auth_users), demo_salon.load_demo()
    await demo_salon.seed_salon(sessions, user, demo)
    await edit_service(
        sessions,
        user,
        publish_it=True,
        price_amount=Decimal(135),
        duration_minutes=50,
    )
    mine = await service_row(sessions, user)
    real_rollback, calls = demo_salon.rollback, []

    async def fails_once(*args: Any, **kwargs: Any) -> Any:
        calls.append(args)
        if len(calls) == 1:
            raise RuntimeError("the database went away")
        return await real_rollback(*args, **kwargs)

    monkeypatch.setattr(demo_salon, "rollback", fails_once)
    with pytest.raises(RuntimeError, match="went away"):
        await demo_salon.run_versions(sessions, user, demo, lambda _: None)
    assert len(calls) == 2  # the second one was the clean-up
    assert await live_price(sessions, user) == "₪135"  # live is the start again
    assert await service_row(sessions, user) == mine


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


# --- the two commands, end to end (review Q10) ----------------------------------------
# `main` as `make demo-salon` and `make demo-versions` run it: the safety check, the
# database probe, the sign-in, the logic and the printing. The stand-ins are Supabase
# Auth (an in-memory answer), the check of its token (the test user's id) and the
# database, which is the throwaway one.


class FakeAuth:
    """What Supabase Auth would answer, and what it was asked. `exists` is whether the
    demo account is there; a sign-up makes it."""

    def __init__(self, *, exists: bool) -> None:
        self.exists = exists
        self.paths: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.paths.append(request.url.path)
        if request.url.path.endswith("/token") and self.exists:
            return httpx.Response(200, json={"access_token": "token"})
        if request.url.path.endswith("/signup"):
            self.exists = True
            return httpx.Response(200, json={"access_token": "token"})
        return httpx.Response(400, json={"error_code": "invalid_credentials"})


class FakeVerifier:
    def __init__(self, user_id: Any) -> None:
        self.user_id = user_id

    def verify(self, token: str) -> Any:
        return SimpleNamespace(user_id=self.user_id, claims={})


async def run_command(
    command: str,
    target: Target,
    auth: FakeAuth,
    user_id: Any,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> tuple[int, str]:
    if command in ("salon", "demo"):
        # These commands open the billing trial's job scope: on the worker's login, and
        # as the real `aibos_job` (T043). A stand-in database has neither.
        require_real_worker_role()
    for name in demo_salon.CONNECTION_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "test-key")
    monkeypatch.setattr(
        demo_salon, "create_token_verifier", lambda _: FakeVerifier(user_id)
    )
    code = await asyncio.to_thread(
        demo_salon.main,
        [command],
        settings=target.settings,
        transport=httpx.MockTransport(auth),
    )
    return int(code), capsys.readouterr().out


async def test_make_demo_salon_prints_the_sign_in_the_live_version_and_the_salon(
    throwaway: Target,
    auth_users: AuthUsers,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    demo = demo_salon.load_demo()
    auth = FakeAuth(exists=False)  # a first run: the account is made
    code, out = await run_command(
        "salon", throwaway, auth, auth_users[0].id, monkeypatch, capsys
    )
    assert code == 0, out
    assert auth.paths == ["/auth/v1/token", "/auth/v1/signup"]
    # The sign-in details of the local web app.
    for line in (
        demo_salon.DEMO_EMAIL,
        demo_salon.DEMO_PASSWORD,
        demo_salon.WEB_ADDRESS,
    ):
        assert line in out
    assert f"Done. Added {len(demo.entries)} entries (0 were already there)." in out
    assert "The live version is 1." in out
    # The salon, in Hebrew as it is stored (not reversed), each on its own line.
    assert "Name:      מספרת דנה" in out
    policy = next(e for e in demo.entries if type(e).__name__ == "PolicyData")
    faq = next(e for e in demo.entries if type(e).__name__ == "FaqData")
    for hebrew in (policy.statement, faq.question, faq.answer):
        assert f"      {hebrew}\n" in out
    # What the salon does not know says so: a service priced by consultation, and a
    # policy left out.
    assert re.search(r"תוספות שיער +price on consultation", out)
    assert "Refunds: not in the salon; the receptionist says it does not know." in out
    assert re.search(r"תספורת אישה +price ₪120,", out)
    assert state(throwaway)["snapshots"] == 1
    # The salon has its billing trial, and the command says so (T452).
    assert demo_salon.TRIAL_LINES["started"] in out
    assert throwaway.sql("select status from public.billing_subscriptions") == [
        "trialing"
    ]

    # A second run: the account is there, nothing changes, the same version is live.
    before = state(throwaway)
    again = FakeAuth(exists=True)
    code, out = await run_command(
        "salon", throwaway, again, auth_users[0].id, monkeypatch, capsys
    )
    assert code == 0 and again.paths == ["/auth/v1/token"]
    assert "Everything was already in place. Nothing was changed." in out
    assert "The live version is 1." in out
    assert state(throwaway) == before
    assert demo_salon.TRIAL_LINES["kept"] in out
    assert throwaway.sql("select status from public.billing_subscriptions") == [
        "trialing"
    ]


async def test_make_demo_versions_prints_each_step_and_never_signs_up(
    throwaway: Target,
    auth_users: AuthUsers,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # No demo account: it says to run demo-salon, asked once and made nothing.
    nobody = FakeAuth(exists=False)
    code, out = await run_command(
        "versions", throwaway, nobody, auth_users[0].id, monkeypatch, capsys
    )
    assert code == 1 and "make demo-salon" in out
    assert nobody.paths == ["/auth/v1/token"]  # never /signup
    assert not nobody.exists and state(throwaway)["businesses"] == 0
    # An account but no salon: the same words, and nothing written.
    account = FakeAuth(exists=True)
    code, out = await run_command(
        "versions", throwaway, account, auth_users[0].id, monkeypatch, capsys
    )
    assert (
        code == 1 and "make demo-salon" in out and account.paths == ["/auth/v1/token"]
    )
    assert state(throwaway)["businesses"] == 0

    # With the salon: the five steps in plain words, then the closing lines.
    await run_command(
        "salon", throwaway, FakeAuth(exists=True), auth_users[0].id, monkeypatch, capsys
    )
    auth = FakeAuth(exists=True)
    code, out = await run_command(
        "versions", throwaway, auth, auth_users[0].id, monkeypatch, capsys
    )
    assert code == 0, out
    assert auth.paths == ["/auth/v1/token"]
    steps = [
        line for line in out.splitlines() if line[:2] in {"1.", "2.", "3.", "4.", "5."}
    ]
    assert [line[:2] for line in steps] == ["1.", "2.", "3.", "4.", "5."]
    assert "1. Live is version 1. תספורת אישה: ₪120." in steps[0]
    assert "Raised the price in the Brain to ₪140" in steps[1]
    assert "3. Published version 2. Live now says: ₪140." in steps[2]
    assert "4. Rolled back to version 1. Live now says: ₪120." in steps[3]
    assert "Done. Version 1 is live again and the Brain is back to ₪120." in out
    assert "Version 2 stays in the history" in out
    assert await versions_of_target(throwaway) == [2, 1]
    # Repeated: the same story, a new version number, the same ending.
    code, out = await run_command(
        "versions",
        throwaway,
        FakeAuth(exists=True),
        auth_users[0].id,
        monkeypatch,
        capsys,
    )
    assert code == 0 and "3. Published version 3. Live now says: ₪140." in out
    assert "Done. Version 1 is live again" in out


async def versions_of_target(target: Target) -> list[int]:
    return [
        int(v)
        for v in target.sql(
            "select version from public.snapshots order by version desc"
        )
    ]


# --- make demo ------------------------------------------------------------------------
# One command for the owner's own session: no live version, it makes and publishes the
# salon; a live version, it writes nothing at all (the owner's deletions and unpublished
# edits are theirs) and says whether the Brain has changes that are not live.


async def run_demo(
    sessions: SessionFactory, user: UserContext, said: list[str] | None = None
) -> Any:
    say = said.append if said is not None else (lambda _: None)
    return await demo_salon.run_demo(sessions, user, demo_salon.load_demo(), say)


async def test_demo_without_a_live_version_makes_and_publishes_the_salon(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    user = user_of(auth_users)
    outcome = await run_demo(sessions, user)
    assert outcome.seeded is not None and outcome.seeded.business_created
    assert outcome.live.version == 1 and not outcome.unpublished
    assert state(throwaway)["snapshots"] == 1 and state(throwaway)["services"] == 15


async def test_demo_with_a_live_version_writes_nothing_and_keeps_what_the_owner_deleted(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    user, demo = user_of(auth_users), demo_salon.load_demo()
    await demo_salon.seed_salon(sessions, user, demo)
    business = await demo_salon.find_salon(sessions, user, "מספרת דנה")
    # The owner deletes a service and publishes: version 2 has 14 services.
    brain = await demo_salon.read_the_brain(sessions, user, business.id)
    async with user_session_scope(sessions, user) as session:
        await delete_entry(
            session, business.id, EntryKind.SERVICE, brain.services[0].id
        )
    await demo_salon.publish_brain(sessions, user, business.id)
    before = state(throwaway)
    assert before["services"] == 14

    said: list[str] = []
    outcome = await run_demo(sessions, user, said)
    assert outcome.seeded is None and not outcome.unpublished
    assert outcome.live.version == 2
    assert state(throwaway) == before  # not a row, not a version, not an audit event
    assert await versions_of(sessions, user) == [2, 1]
    assert not any("Publishing" in line for line in said)


async def test_demo_and_salon_write_nothing_with_suggestions_open(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    """T201 criterion 12. Open: one for the demo's own service, one for a new one."""
    user, demo = user_of(auth_users), demo_salon.load_demo()
    await demo_salon.seed_salon(sessions, user, demo)
    for name in (SERVICE, "חדש"):
        throwaway.sql(
            "insert into public.proposals (business_id, kind, source, suggested) "
            "select id, 'service', 'website', jsonb_build_object('name', "
            f"'{name}', 'duration_minutes', 5) from public.businesses"
        )
    rows = "select md5(p::text) from public.proposals p order by 1"
    before = (state(throwaway), throwaway.sql(rows))
    for _ in range(2):
        assert not (await run_demo(sessions, user)).unpublished
        again = await demo_salon.seed_salon(sessions, user, demo)
        assert not again.repaired and not again.published
    assert (state(throwaway), throwaway.sql(rows)) == before


async def test_demo_keeps_unpublished_edits_and_says_so(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    user, demo = user_of(auth_users), demo_salon.load_demo()
    await demo_salon.seed_salon(sessions, user, demo)
    await edit_service(sessions, user, publish_it=False, duration_minutes=50)
    before = state(throwaway)
    outcome = await run_demo(sessions, user)
    assert outcome.seeded is None and outcome.unpublished
    assert outcome.live.version == 1  # the edit did not go live
    assert state(throwaway) == before
    assert (await service_row(sessions, user))["duration_minutes"] == 50


async def test_make_demo_prints_the_sign_in_the_next_step_and_the_playground(
    throwaway: Target,
    auth_users: AuthUsers,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    sessions: SessionFactory,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(demo_salon, "ENV_FILE", tmp_path / "no.env")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    auth = FakeAuth(exists=False)
    code, out = await run_command(
        "demo", throwaway, auth, auth_users[0].id, monkeypatch, capsys
    )
    assert code == 0, out
    business_id = throwaway.sql("select id from public.businesses")[0]
    assert f"{demo_salon.WEB_ADDRESS}/businesses/{business_id}/playground" in out
    for line in (demo_salon.DEMO_EMAIL, demo_salon.DEMO_PASSWORD, "make start"):
        assert line in out
    assert "docs/runbooks/demo-phase-1.md" in out
    assert "ANTHROPIC_API_KEY is NOT set" in out  # and it says where to put it
    assert state(throwaway)["snapshots"] == 1
    assert demo_salon.TRIAL_LINES["started"] in out  # `make demo` makes the trial too

    # A second run, now with a key: nothing is written, the key is never printed.
    before = state(throwaway)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sentinel-key-value")
    code, out = await run_command(
        "demo", throwaway, FakeAuth(exists=True), auth_users[0].id, monkeypatch, capsys
    )
    assert code == 0 and state(throwaway) == before
    assert "ANTHROPIC_API_KEY is set" in out and "sentinel-key-value" not in out
    assert "already live" in out and "unpublished" not in out.lower()
    assert demo_salon.TRIAL_LINES["kept"] in out
    assert len(throwaway.sql("select id from public.billing_subscriptions")) == 1

    # An edit that is not published: kept, and said first.
    await edit_service(
        sessions, user_of(auth_users), publish_it=False, duration_minutes=50
    )
    before = state(throwaway)
    code, out = await run_command(
        "demo", throwaway, FakeAuth(exists=True), auth_users[0].id, monkeypatch, capsys
    )
    assert code == 0 and state(throwaway) == before
    assert "not published" in out and "kept" in out


# --- make demo-proposals --------------------------------------------------------------
# T201: the sample suggestions go in as the demo user, through `suggest`. Which case is
# what it claims is `apps/api/tests/test_demo_suggestions.py`; here, what the command
# writes, and what it leaves alone.


def brain_bytes(target: Target) -> list[str]:
    """Every row of the Brain and of the versions, whole (an edit would show)."""
    return [
        target.sql(
            f"select coalesce(md5(string_agg(x::text, '|' order by x::text)), '') "
            f"from public.{table} x"
        )[0]
        for table in (*BRAIN_TABLES, "snapshots", "active_snapshots")
    ]


def proposal_id(target: Target, name: str) -> uuid.UUID:
    return uuid.UUID(
        target.sql(
            "select id from public.proposals where status = 'proposed' "
            f"and suggested->>'name' = '{name}'"
        )[0]
    )


async def test_make_demo_proposals_without_a_salon_says_to_run_demo_salon(
    throwaway: Target,
    auth_users: AuthUsers,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    nobody = FakeAuth(exists=False)
    code, out = await run_command(
        "proposals", throwaway, nobody, auth_users[0].id, monkeypatch, capsys
    )
    assert code == 1 and "make demo-salon" in out
    assert nobody.paths == ["/auth/v1/token"] and not nobody.exists  # never /signup
    # An account but no salon: the same words, and nothing written.
    account = FakeAuth(exists=True)
    code, out = await run_command(
        "proposals", throwaway, account, auth_users[0].id, monkeypatch, capsys
    )
    assert code == 1 and "make demo-salon" in out
    assert state(throwaway) == dict.fromkeys(state(throwaway), 0)


async def test_make_demo_proposals_adds_suggestions_and_changes_nothing_else(
    throwaway: Target,
    auth_users: AuthUsers,
    sessions: SessionFactory,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    user, demo = user_of(auth_users), demo_salon.load_demo()
    auth = FakeAuth(exists=True)
    await run_command("salon", throwaway, auth, user.user_id, monkeypatch, capsys)
    business = await demo_salon.find_salon(sessions, user, "מספרת דנה")
    before, brain = state(throwaway), brain_bytes(throwaway)

    code, out = await run_command(
        "proposals", throwaway, auth, user.user_id, monkeypatch, capsys
    )
    assert code == 0, out
    assert "Added 15 suggestions." in out
    assert "Already waiting, left as they are: 0" in out
    assert "Already in the Brain, skipped: 0" in out
    assert "Nothing in the Brain was changed and nothing was published." in out
    assert f"{demo_salon.WEB_ADDRESS}/businesses/{business.id}/details" in out
    assert demo_salon.DEMO_EMAIL in out
    after = state(throwaway)
    assert after == {
        **before,
        "proposals": before["proposals"] + 15,  # the salon's own saves are rows too
        "audit_events": before["audit_events"] + 15,
    }
    assert brain_bytes(throwaway) == brain  # not a row edited, not a version made

    # What the owner will see: four to decide alone (a replaced price, two sources that
    # differ, a near name), the rest may go together.
    async with user_session_scope(sessions, user) as session:
        view = await review.read_proposals(session, business.id)
    alone = [w for w in view.waiting if w.blocks or w.disagrees_with]
    assert len(view.waiting) == 15 and len(alone) == 4

    # Again: nothing is doubled, nothing is written.
    code, out = await run_command(
        "proposals", throwaway, auth, user.user_id, monkeypatch, capsys
    )
    assert code == 0 and "Added 0 suggestions." in out
    assert "Already waiting, left as they are: 15" in out
    assert state(throwaway) == after

    # Criterion 12, with the real fifteen open: `make demo` writes nothing, twice.
    for _ in range(2):
        assert not (await run_demo(sessions, user)).unpublished
    assert state(throwaway) == after and brain_bytes(throwaway) == brain

    # T307, criterion 10: the fifteen include a website price that replaces the live
    # one, so a publish is refused and names the gate and the requirement. Nothing is
    # written, not even for a Brain that is the live version.
    shown = await demo_salon.live_snapshot(sessions, user, business.id)
    with pytest.raises(demo_salon.DemoError) as refused:
        await demo_salon.publish_brain(sessions, user, business.id)
    assert "critical_conflicts (services.prices)" in str(refused.value)
    assert state(throwaway) == after and brain_bytes(throwaway) == brain
    # So does `make demo-salon` (its publish step), though it would create no version.
    with pytest.raises(demo_salon.DemoError, match="critical_conflicts"):
        await demo_salon.seed_salon(sessions, user, demo)
    assert state(throwaway) == after and brain_bytes(throwaway) == brain
    # `make demo-versions` stops the same way and leaves the salon as it found it.
    with pytest.raises(demo_salon.DemoError, match="critical_conflicts"):
        await demo_salon.run_versions(sessions, user, demo, lambda _: None)
    live = await demo_salon.live_snapshot(sessions, user, business.id)
    now = await demo_salon.read_the_brain(sessions, user, business.id)
    assert live.content_hash == shown.content_hash
    assert demo_salon.brain_hash(business, now) == live.content_hash
    assert await versions_of(sessions, user) == [1]
    assert throwaway.sql(
        "select count(*) from public.proposals where status = 'proposed'"
    ) == ["15"]


async def test_make_demo_proposals_skips_what_the_brain_has_and_what_was_rejected(
    throwaway: Target,
    auth_users: AuthUsers,
    sessions: SessionFactory,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    user = user_of(auth_users)
    auth = FakeAuth(exists=True)
    await run_command("salon", throwaway, auth, user.user_id, monkeypatch, capsys)
    business = await demo_salon.find_salon(sessions, user, "מספרת דנה")
    await run_command("proposals", throwaway, auth, user.user_id, monkeypatch, capsys)

    rejected = proposal_id(throwaway, "חפיפה וסירוק")
    approved = proposal_id(throwaway, "קיצוץ קצוות")
    async with user_session_scope(sessions, user) as session:
        await review.reject(session, business.id, rejected)
    async with user_session_scope(sessions, user) as session:
        await review.approve(session, business.id, approved, None)

    code, out = await run_command(
        "proposals", throwaway, auth, user.user_id, monkeypatch, capsys
    )
    assert code == 0, out
    assert "Added 0 suggestions." in out  # the rejected one stays out (T206)
    assert "You rejected them before, not suggested again: 1" in out
    assert "Already waiting, left as they are: 13" in out
    assert "Already in the Brain, skipped: 1" in out  # the approved one
    statuses = throwaway.sql(
        "select status || ' ' || count(*) from public.proposals "
        "where source = 'website' or source = 'file' group by status order by status"
    )
    assert statuses == ["approved 1", "proposed 13", "rejected 1"]


# --- make demo-brain ------------------------------------------------------------------
# T212: the Phase 2 demo's own account. The start-over removes that one account and its
# businesses through the evals' `run_evals.remove_accounts`; here its SQL runs on the
# throwaway database (never the shared one: the shared stack may hold the owner's real
# `demo-brain` account), whose stubbed `auth.users` gets an `email` column.

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
BRAIN_EMAIL = "demo-brain@example.com"
PHASE_1_EMAIL = "demo-salon@example.com"


def load_named_script(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


demo_brain: Any = load_named_script("demo_brain")


@pytest.fixture
def run_evals(monkeypatch: pytest.MonkeyPatch) -> Any:
    """`run_evals` as the script's removal imports it (by name, from `scripts/`)."""
    monkeypatch.syspath_prepend(str(SCRIPTS))
    return importlib.import_module("run_evals")


def accounts_and_businesses(target: Target) -> tuple[int, int]:
    return (
        int(target.sql("select count(*) from auth.users")[0]),
        int(target.sql("select count(*) from public.businesses")[0]),
    )


async def run_brain(
    args: list[str],
    target: Target,
    auth: FakeAuth,
    user_id: Any,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    **hooks: Any,
) -> tuple[int, str]:
    for name in demo_salon.CONNECTION_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "test-key")
    monkeypatch.setattr(
        demo_salon, "create_token_verifier", lambda _: FakeVerifier(user_id)
    )
    code = await asyncio.to_thread(
        demo_brain.main,
        args,
        settings=target.settings,
        transport=httpx.MockTransport(auth),
        **hooks,
    )
    return int(code), capsys.readouterr().out


async def test_make_demo_brain_makes_reuses_refuses_and_starts_over(
    throwaway: Target,
    auth_users: AuthUsers,
    sessions: SessionFactory,
    run_evals: Any,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    brain_user, phase_1_user = user_of(auth_users, 0), user_of(auth_users, 1)
    monkeypatch.setattr(demo_salon, "ENV_FILE", tmp_path / "no.env")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sentinel-key-value")
    # The real removal SQL, on the throwaway database.
    monkeypatch.setattr(run_evals, "admin_sql", throwaway.sql)
    throwaway.sql("alter table auth.users add column if not exists email text")
    throwaway.sql(
        f"update auth.users set email = '{BRAIN_EMAIL}' "
        f"where id = '{brain_user.user_id}';"
        f"update auth.users set email = '{PHASE_1_EMAIL}' "
        f"where id = '{phase_1_user.user_id}'"
    )
    try:
        # The Phase 1 demo salon, which must come through every run below.
        await demo_salon.seed_salon(sessions, phase_1_user, demo_salon.load_demo())
        phase_1_before = (accounts_and_businesses(throwaway), brain_bytes(throwaway))
        assert phase_1_before[0] == (2, 1)
        auth = FakeAuth(exists=False)
        outputs: list[str] = []

        # 1. No account: it is made; the sign-in and what to type are printed.
        code, out = await run_brain(
            [], throwaway, auth, brain_user.user_id, monkeypatch, capsys
        )
        outputs.append(out)
        assert code == 0, out
        assert auth.paths == ["/auth/v1/token", "/auth/v1/token", "/auth/v1/signup"]
        for line in (
            demo_brain.DEMO_EMAIL,
            demo_brain.DEMO_PASSWORD,
            demo_salon.WEB_ADDRESS,
            "make start",
            "dana-salon.example",
            str(SCRIPTS.parent / "packages/eval-datasets/samples/dana-price-list.txt"),
            "docs/runbooks/demo-phase-2.md",
            "ANTHROPIC_API_KEY is set",
            "has no business yet",
        ):
            assert line in out
        assert accounts_and_businesses(throwaway) == (2, 1)  # nothing written

        # 2. An account with no business: it only prints.
        again = FakeAuth(exists=True)
        code, out = await run_brain(
            [], throwaway, again, brain_user.user_id, monkeypatch, capsys
        )
        outputs.append(out)
        assert code == 0 and again.paths == ["/auth/v1/token"]
        assert "Nothing to do" in out and accounts_and_businesses(throwaway) == (2, 1)

        # 3. With a business: nothing is written, and the way to start over is said.
        async with user_session_scope(sessions, brain_user) as session:
            await create_business(session, brain_user, demo_salon.load_demo().business)
        assert accounts_and_businesses(throwaway) == (2, 2)
        removed: list[str] = []
        code, out = await run_brain(
            [],
            throwaway,
            FakeAuth(exists=True),
            brain_user.user_id,
            monkeypatch,
            capsys,
            remove=lambda: removed.append("called"),
        )
        outputs.append(out)
        # Exit 1: the demo cannot start from an empty list (a wrapper must see it).
        assert code == 1 and removed == []
        assert "already has 1 business" in out and "make demo-brain FRESH=1" in out
        assert accounts_and_businesses(throwaway) == (2, 2)

        # 4. FRESH=1: this one account and its business go, then the account is made
        # again; the Phase 1 account, its salon and its Brain are the same.
        fresh_auth = FakeAuth(exists=True)

        def remove() -> None:
            demo_brain.remove_account()
            fresh_auth.exists = False  # Auth's side of the same removal

        code, out = await run_brain(
            ["--fresh"],
            throwaway,
            fresh_auth,
            brain_user.user_id,
            monkeypatch,
            capsys,
            remove=remove,
            docker_check=lambda: None,
        )
        outputs.append(out)
        assert code == 0, out
        assert fresh_auth.paths == [
            "/auth/v1/token",
            "/auth/v1/token",
            "/auth/v1/signup",
        ]
        assert "has no business yet" in out
        assert accounts_and_businesses(throwaway) == (
            1,
            1,
        )  # one account, one salon less
        assert throwaway.sql("select email from auth.users") == [PHASE_1_EMAIL]
        assert (accounts_and_businesses(throwaway)[1], brain_bytes(throwaway)) == (
            phase_1_before[0][1],
            phase_1_before[1],
        )
        # The key is a yes or a no, never a value, in every run.
        assert all("sentinel-key-value" not in text for text in outputs)
    finally:
        # The throwaway database outlives this test: put its user rows back.
        throwaway.sql(
            f"insert into auth.users (id) values ('{brain_user.user_id}') "
            "on conflict do nothing"
        )
        throwaway.sql("update auth.users set email = null")


@pytest.mark.parametrize("fresh", [False, True])
def test_make_demo_brain_refuses_a_stack_that_is_not_local_and_removes_nothing(
    fresh: bool,
    throwaway: Target,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def never(*_: Any, **__: Any) -> None:
        raise AssertionError("something was reached after the refusal")

    def refuse_to_answer(request: httpx.Request) -> httpx.Response:
        raise AssertionError("something was sent after the refusal")

    monkeypatch.setattr(demo_brain, "create_engine", never)
    monkeypatch.setattr(demo_salon, "publishable_key", never)
    remote = throwaway.settings.model_copy(
        update={"supabase_url": "https://abcd.supabase.co"}
    )
    code = demo_brain.main(
        ["--fresh"] if fresh else [],
        settings=remote,
        transport=httpx.MockTransport(refuse_to_answer),
        remove=never,
        docker_check=never,
    )
    out = capsys.readouterr().out
    assert code == 2 and "Nothing was done" in out
    assert demo_brain.DEMO_PASSWORD not in out


def test_make_demo_brain_fresh_refuses_a_docker_that_is_not_this_computers(
    throwaway: Target,
    run_evals: Any,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def never(*_: Any, **__: Any) -> NoReturn:
        raise AssertionError("something was reached after the refusal")

    monkeypatch.setenv("DOCKER_HOST", "tcp://10.0.0.5:2375")
    monkeypatch.setattr(run_evals, "admin_sql", never)
    for name in demo_salon.CONNECTION_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    code = demo_brain.main(
        ["--fresh"],
        settings=throwaway.settings,
        transport=httpx.MockTransport(never),
        remove=never,
    )
    out = capsys.readouterr().out
    assert code == 2 and "DOCKER_HOST" in out and "Nothing was done" in out


async def test_make_demo_brain_fresh_checks_the_tables_before_it_removes_anything(
    throwaway: Target,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """T212 review Q6: the order is the tables check, then the removal."""

    async def no_tables(_: Any) -> None:
        raise demo_salon.DemoError("The Brain tables are not on this database.")

    def never() -> None:
        raise AssertionError("the account was removed before the tables were checked")

    for name in demo_salon.CONNECTION_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(demo_salon, "check_database", no_tables)
    code = await asyncio.to_thread(
        demo_brain.main,
        ["--fresh"],
        settings=throwaway.settings,
        transport=httpx.MockTransport(lambda r: httpx.Response(500)),
        remove=never,
        docker_check=lambda: None,
    )
    out = capsys.readouterr().out
    assert code == 1 and "tables are not on this database" in out


async def test_make_demo_brain_fresh_that_cannot_remove_stops_and_signs_nothing_up(
    throwaway: Target,
    run_evals: Any,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def cannot(_: str) -> list[str]:
        raise run_evals.EvalError("Could not remove the throwaway account.")

    monkeypatch.setattr(run_evals, "admin_sql", cannot)
    auth = FakeAuth(exists=True)
    code, out = await run_brain(
        ["--fresh"],
        throwaway,
        auth,
        uuid.uuid4(),
        monkeypatch,
        capsys,
        docker_check=lambda: None,
    )
    assert code == 1 and "Could not remove the demo-brain account" in out
    assert "Nothing else was changed" in out
    assert auth.paths == []  # no sign-in, no sign-up: it stopped at the removal


@pytest.mark.parametrize(
    ("args", "fresh"),
    [
        ("", False),
        ("FRESH=1", True),
        ("FRESH=", False),
        ("FRESH=0", False),
        ("FRESH=yes", False),
    ],
)
def test_make_demo_brain_passes_fresh_only_for_fresh_one(
    args: str, fresh: bool
) -> None:
    root = SCRIPTS.parent
    done = subprocess.run(
        ["make", "-n", "demo-brain", *args.split()],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    )
    command = [x for x in done.stdout.splitlines() if "demo_brain.py" in x]
    assert len(command) == 1
    assert command[0].rstrip().endswith("--fresh") == fresh
