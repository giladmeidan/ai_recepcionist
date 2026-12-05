"""The setup agent's session, its states and the owner's nones (T203 step 2, criteria 4
to 6), through HTTP and the services on a throwaway database.

The rule of the moves is `apps/api/tests/test_onboarding_states.py`; here, that the
route applies it and writes nothing when it refuses, and that two moves at once give
one. The wrong-business answer of every route is the tenant-isolation suite's."""

import asyncio
import uuid
from collections.abc import Iterator
from itertools import product
from typing import Any

import httpx
import pytest
from aibos_api.core.db import SessionFactory
from aibos_api.core.errors import AppError
from aibos_api.modules.audit.service import record
from aibos_api.modules.brain.models import EntryKind
from aibos_api.modules.brain.nones import NoneTarget, read_nones
from aibos_api.modules.onboarding import sessions as onboarding_sessions
from aibos_api.modules.onboarding.states import OnboardingState
from aibos_api.modules.proposals import owner

from tests.integration.test_brain import scope, sessions
from tests.integration.test_brain_routes import Json, Salon, http, refused, salon
from tests.integration.test_businesses import AuthUsers, Target, throwaway
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["http", "salon", "sessions", "throwaway"]

pytestmark = pytest.mark.anyio

DB_PREFIX = "t203s_"
SESSION = "/onboarding/session"
MOVE = "/onboarding/session/state"
STATUS = "/onboarding-status"
STORED = [s for s in OnboardingState if s != OnboardingState.CREATED]


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    """A fresh database `t203s_*` with every migration applied; dropped at the end."""
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


def at(salon: Salon, state: OnboardingState) -> None:
    """The salon's session, in `state`, as `postgres` puts it there."""
    salon.target.sql(
        "insert into public.onboarding_sessions (business_id, state) "
        f"values ('{salon.id}', '{state.value}')"
    )


def written(salon: Salon) -> Any:
    """All that a start or a move may write."""
    return salon.rows("onboarding_sessions"), salon.events()


def move(start: OnboardingState, to: OnboardingState) -> Json:
    return {"from_state": start.value, "to_state": to.value}


# --- criterion 4: start and move ------------------------------------------------------


async def test_before_the_start_the_session_is_created_and_starting_twice_gives_one(
    salon: Salon,
) -> None:
    before = (await salon.call("GET", SESSION, ok=200)).json()
    assert before == {
        "state": "created",
        "started_at": None,
        "has_sources": None,
        "skipped": [],
    }
    first = (await salon.call("POST", SESSION, ok=200)).json()
    second = (await salon.call("POST", SESSION, ok=200)).json()
    assert first == second == (await salon.call("GET", SESSION, ok=200)).json()
    assert first["state"] == "discovery" and first["started_at"] is not None
    assert salon.events() == [("onboarding.started", {"state": "discovery"})]


async def test_two_starts_at_once_make_one_session_and_one_event(salon: Salon) -> None:
    answers = await asyncio.gather(
        salon.call("POST", SESSION), salon.call("POST", SESSION)
    )
    assert [a.status_code for a in answers] == [200, 200]
    assert answers[0].json() == answers[1].json()
    assert len(salon.rows("onboarding_sessions")) == 1
    assert salon.events() == [("onboarding.started", {"state": "discovery"})]


@pytest.mark.parametrize(
    ("start", "to"), list(product(STORED, OnboardingState)), ids=str
)
async def test_one_step_forward_or_any_step_back_applies_and_nothing_else_writes(
    salon: Salon, start: OnboardingState, to: OnboardingState
) -> None:
    at(salon, start)
    order = list(OnboardingState)
    allowed = to != OnboardingState.CREATED and (
        order.index(to) == order.index(start) + 1
        or order.index(to) < order.index(start)
    )
    before = written(salon)
    answer = await salon.call("POST", MOVE, move(start, to))
    if allowed:
        assert answer.status_code == 200, answer.text
        assert answer.json()["state"] == to.value
        assert (await salon.call("GET", SESSION, ok=200)).json()["state"] == to.value
        assert salon.events() == [
            ("onboarding.state_moved", {"from": start.value, "to": to.value})
        ]
        return
    assert refused(answer) == (409, "state_move_refused", [([], "not_allowed")])
    assert written(salon) == before


async def test_a_move_from_a_state_it_is_not_in_or_before_the_start_is_refused(
    salon: Salon,
) -> None:
    D, S, R = (OnboardingState(s) for s in ("discovery", "sources", "review"))
    nothing = await salon.call("POST", MOVE, move(D, S))
    assert refused(nothing) == (409, "state_move_refused", [([], "not_started")])
    at(salon, R)
    before = written(salon)
    stale = await salon.call("POST", MOVE, move(D, S))
    assert refused(stale) == (409, "state_move_refused", [([], "stale")])
    assert written(salon) == before


async def test_a_body_with_an_unknown_state_or_field_is_a_422(salon: Salon) -> None:
    at(salon, OnboardingState.DISCOVERY)
    for body in (
        {"from_state": "discovery", "to_state": "launch"},
        {"from_state": "discovery", "to_state": "sources", "by": "model"},
        {"to_state": "sources"},
    ):
        answer = await salon.call("POST", MOVE, body)
        assert answer.status_code == 422, body


async def wait_for_a_row_waiter(target: Target) -> None:
    """Return once some session of this database waits for a lock. A row lock is a
    wait on the other transaction's id, which `pg_locks` lists with no database, so
    the sessions are read instead."""
    waiting = (
        "select count(*) from pg_stat_activity "
        "where datname = current_database() and wait_event_type = 'Lock'"
    )
    for _ in range(200):
        if (await asyncio.to_thread(target.sql, waiting)) != ["0"]:
            return
        await asyncio.sleep(0.05)
    raise AssertionError("no move is waiting for the row")


@pytest.mark.parametrize(
    "second", [OnboardingState.PREFERENCES, OnboardingState.DISCOVERY], ids=str
)
async def test_two_moves_at_once_from_one_state_one_applies(
    salon: Salon, monkeypatch: pytest.MonkeyPatch, second: OnboardingState
) -> None:
    """The first is stopped after its UPDATE (the row is locked, not committed); the
    second is let go only once it is seen waiting for that row. Then exactly one
    applies, and the other is `stale` and writes nothing."""
    review = OnboardingState.REVIEW
    at(salon, review)
    entered, release = asyncio.Event(), asyncio.Event()

    async def gated(*args: Any, **kwargs: Any) -> None:
        await record(*args, **kwargs)
        if not entered.is_set():
            entered.set()
            await release.wait()

    monkeypatch.setattr(onboarding_sessions, "record", gated)
    one = asyncio.create_task(
        salon.call("POST", MOVE, move(review, OnboardingState.PREFERENCES))
    )
    await asyncio.wait_for(entered.wait(), 5)
    two = asyncio.create_task(salon.call("POST", MOVE, move(review, second)))
    await wait_for_a_row_waiter(salon.target)
    release.set()
    first, other = await asyncio.wait_for(asyncio.gather(one, two), 10)
    assert first.status_code == 200, first.text
    assert refused(other) == (409, "state_move_refused", [([], "stale")])
    assert (await salon.call("GET", SESSION, ok=200)).json()["state"] == "preferences"
    assert salon.events() == [
        ("onboarding.state_moved", {"from": "review", "to": "preferences"})
    ]


# --- criterion 5: the owner said none -------------------------------------------------

WEBSITE = NoneTarget(kind=EntryKind.LOCATION, field="website")


async def test_a_none_is_said_once_and_undone_through_the_owner_s_path_with_audit(
    salon: Salon, sessions: SessionFactory
) -> None:
    async with scope(sessions, salon.user.id) as session:
        said = await owner.say_none(session, salon.id, WEBSITE, "אין לנו אתר")
    async with scope(sessions, salon.user.id) as session:
        again = await owner.say_none(session, salon.id, WEBSITE, "באמת אין")
        assert await read_nones(session, salon.id) == [said]
    assert again == said and said.quote == "אין לנו אתר"
    assert said.created_by == salon.user.id
    recorded = ("brain_none.recorded", {"kind": "location", "about": "field"})
    assert salon.events() == [recorded]
    async with scope(sessions, salon.user.id) as session:
        await owner.undo_none(session, salon.id, said.id)
    assert salon.rows("brain_nones") == []
    undone = ("brain_none.undone", {"kind": "location", "about": "field"})
    assert salon.events() == [recorded, undone]
    with pytest.raises(AppError) as gone:
        async with scope(sessions, salon.user.id) as session:
            await owner.undo_none(session, salon.id, said.id)
    assert (gone.value.status_code, gone.value.code) == (404, "not_found")


async def test_a_none_about_one_entry_needs_that_entry_in_the_business(
    salon: Salon, sessions: SessionFactory
) -> None:
    salon.add_rows("services", "name", "'תספורת'", 1)
    (service,) = salon.target.sql(
        f"select id from public.services where business_id = '{salon.id}'"
    )
    one = NoneTarget(
        kind=EntryKind.SERVICE, field="duration_minutes", entry_id=uuid.UUID(service)
    )
    nowhere = NoneTarget(
        kind=EntryKind.SERVICE, field="duration_minutes", entry_id=uuid.uuid4()
    )
    with pytest.raises(AppError) as missing:
        async with scope(sessions, salon.user.id) as session:
            await owner.say_none(session, salon.id, nowhere)
    assert missing.value.status_code == 404
    async with scope(sessions, salon.user.id) as session:
        said = await owner.say_none(session, salon.id, one)
    assert said.entry_id == uuid.UUID(service) and said.quote is None
    assert salon.events() == [
        ("brain_none.recorded", {"kind": "service", "about": "entry"})
    ]


async def test_another_business_gets_404_and_a_reading_role_403_for_a_none(
    http: httpx.AsyncClient,
    throwaway: Target,
    auth_users: AuthUsers,
    sessions: SessionFactory,
) -> None:
    mine = Salon(http, throwaway, auth_users[0], "owner")
    other = Salon(http, throwaway, auth_users[1], "owner")
    async with scope(sessions, mine.user.id) as session:
        said = await owner.say_none(session, mine.id, WEBSITE)
    before = mine.rows("brain_nones"), mine.events()
    stranger = auth_users[1].id
    for call in (
        lambda s: owner.say_none(s, mine.id, WEBSITE),
        lambda s: owner.undo_none(s, mine.id, said.id),
        # B's own business, A's none: what a random id gets.
        lambda s: owner.undo_none(s, other.id, said.id),
    ):
        with pytest.raises(AppError) as refusal:
            async with scope(sessions, stranger) as session:
                await call(session)
        assert (refusal.value.status_code, refusal.value.code) == (404, "not_found")
    for role in ("operator", "viewer"):
        reader = Salon(http, throwaway, auth_users[1], role)
        for call in (
            lambda s, b=reader.id: owner.say_none(s, b, WEBSITE),
            lambda s, b=reader.id: owner.undo_none(s, b, uuid.uuid4()),
        ):
            with pytest.raises(AppError) as refusal:
                async with scope(sessions, stranger) as session:
                    await call(session)
            assert (refusal.value.status_code, refusal.value.code) == (
                403,
                "forbidden",
            )
        assert reader.rows("brain_nones") == [] and reader.events() == []
    assert (mine.rows("brain_nones"), mine.events()) == before


async def test_the_table_refuses_a_none_that_coverage_could_not_read(
    salon: Salon,
) -> None:
    """The service's `NoneTarget` refuses these first; the table refuses them for every
    role, `postgres` included."""
    cases = {
        f"{kind}_{n}": (
            "insert into public.brain_nones (business_id, kind, field, entry_id) "
            f"values ('{salon.id}', '{kind}', {field}, {entry})"
        )
        for n, (kind, field, entry) in enumerate(
            (
                ("hours", "'note'", "null"),
                ("policy", "null", "null"),
                ("location", "null", "null"),
                ("preferences", "'tone'", "gen_random_uuid()"),
                ("service", "null", "gen_random_uuid()"),
                ("service", "'Price'", "null"),
            )
        )
    }
    assert salon.target.sqlstates(cases) == dict.fromkeys(cases, "23514")
    assert salon.rows("brain_nones") == []


# --- criterion 6: what every role reads -----------------------------------------------


@pytest.mark.parametrize("role", ["owner", "administrator", "operator", "viewer"])
async def test_every_member_reads_and_only_owner_and_administrator_start_or_move(
    http: httpx.AsyncClient, throwaway: Target, auth_users: AuthUsers, role: str
) -> None:
    member = Salon(http, throwaway, auth_users[0], role)
    session = (await member.call("GET", SESSION, ok=200)).json()
    assert session["state"] == "created"
    status = (await member.call("GET", STATUS, ok=200)).json()
    assert status["percent"] == 0 and status["done"] == 0
    writes = role in ("owner", "administrator")
    start = await member.call("POST", SESSION)
    step = await member.call(
        "POST", MOVE, move(OnboardingState.DISCOVERY, OnboardingState.SOURCES)
    )
    if writes:
        assert (start.status_code, step.status_code) == (200, 200)
        return
    for answer in (start, step):
        assert refused(answer) == (403, "forbidden", [])
    assert written(member) == ([], [])


async def test_a_stranger_gets_404_and_a_caller_signed_out_401(
    http: httpx.AsyncClient, throwaway: Target, auth_users: AuthUsers
) -> None:
    mine = Salon(http, throwaway, auth_users[0], "owner")
    stranger = Salon(http, throwaway, auth_users[1], "owner")
    calls = [
        ("GET", SESSION, None),
        ("POST", SESSION, None),
        ("POST", MOVE, move(OnboardingState.DISCOVERY, OnboardingState.SOURCES)),
        ("GET", STATUS, None),
    ]
    for method, path, body in calls:
        url = f"/v1/businesses/{mine.id}{path}"
        foreign = await http.request(
            method, url, json=body, headers=stranger_headers(stranger)
        )
        assert refused(foreign) == (404, "not_found", []), (method, path)
        signed_out = await http.request(method, url, json=body)
        assert refused(signed_out) == (401, "unauthenticated", []), (method, path)
    assert written(mine) == ([], [])


def stranger_headers(stranger: Salon) -> dict[str, str]:
    return {"Authorization": f"Bearer {stranger.user.token}"}


async def test_the_status_counts_a_none_and_shows_a_waiting_suggestion(
    salon: Salon, sessions: SessionFactory
) -> None:
    """Readiness is answered or none over what applies; a waiting suggestion stays in
    `missing` as `waiting`; a hidden requirement names what it waits for."""
    empty = (await salon.call("GET", STATUS, ok=200)).json()
    missing = {m["id"]: m for m in empty["missing"]}
    assert "location.website" in missing and empty["done"] == 0
    assert missing["services.prices"]["blocked_by"] == ["services.any"]
    assert "location.city" in empty["missing_critical"]
    async with scope(sessions, salon.user.id) as session:
        await owner.say_none(session, salon.id, WEBSITE)
    salon.target.sql(
        "insert into public.proposals (business_id, kind, source, suggested, "
        f"match_key) values ('{salon.id}', 'location', 'website', "
        """'{"city": "חיפה"}', null)"""
    )
    after = (await salon.call("GET", STATUS, ok=200)).json()
    now = {m["id"]: m for m in after["missing"]}
    assert "location.website" not in now
    assert now["location.city"]["status"] == "waiting"
    assert "location.city" in after["missing_critical"]  # not in the Brain yet
    assert after["done"] == empty["done"] + 1 and after["total"] == empty["total"]
    business = next(g for g in after["groups"] if g["group"] == "business")
    assert business["done"] == 1
