"""The setup agent's session, its states and the owner's nones (T203 step 2, criteria 4
to 6), through HTTP and the services on a throwaway database.

The rule of the moves is `apps/api/tests/test_onboarding_states.py`; here, that the
route applies it and writes nothing when it refuses, and that two moves at once give
one. The wrong-business answer of every route is the tenant-isolation suite's."""

import asyncio
import json
import uuid
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from aibos_api.core.db import SessionFactory
from aibos_api.core.errors import AppError
from aibos_api.modules.audit.service import read_state_moves, record
from aibos_api.modules.brain.models import EntryKind
from aibos_api.modules.brain.nones import NoneTarget, read_nones
from aibos_api.modules.onboarding import sessions as onboarding_sessions
from aibos_api.modules.onboarding.chapters import (
    Chapter,
    may_move,
    state_of,
)
from aibos_api.modules.onboarding.states import OnboardingState
from aibos_api.modules.proposals import owner
from aibos_api.modules.proposals.entries import match_key
from aibos_api.modules.proposals.owner import NoneSaid

from tests.integration.test_brain import scope, sessions
from tests.integration.test_brain_routes import Json, Salon, http, refused, salon
from tests.integration.test_businesses import AuthUsers, Target, throwaway
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["http", "salon", "sessions", "throwaway"]

pytestmark = pytest.mark.anyio

DB_PREFIX = "t203s_"
SESSION = "/onboarding/session"
MOVE = "/onboarding/session/state"
SKIP = "/onboarding/session/skip"
SOURCES = "/onboarding/session/sources"
STATUS = "/onboarding-status"
STORED = [s for s in OnboardingState if s != OnboardingState.CREATED]
# The chapter a session put in a state by hand is in (T224): `discovery` starts at
# `business`.
CHAPTER_OF_STATE = {
    OnboardingState.SOURCES: Chapter.SOURCES,
    OnboardingState.DISCOVERY: Chapter.BUSINESS,
    OnboardingState.REVIEW: Chapter.REVIEW,
    OnboardingState.READY: Chapter.READY,
}


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    """A fresh database `t203s_*` with every migration applied; dropped at the end."""
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


def at(salon: Salon, state: OnboardingState, chapter: Chapter | None = None) -> None:
    """The salon's session, in `state` (and `chapter`, default the state's first),
    as `postgres` puts it there."""
    chapter = chapter or CHAPTER_OF_STATE[state]
    salon.target.sql(
        "insert into public.onboarding_sessions (business_id, state, chapter) "
        f"values ('{salon.id}', '{state.value}', '{chapter.value}')"
    )


def in_chapter(salon: Salon, chapter: Chapter) -> None:
    """The salon's session, in `chapter` and the state that goes with it."""
    at(salon, state_of(chapter), chapter)


def written(salon: Salon) -> Any:
    """All that a start or a move may write."""
    return salon.rows("onboarding_sessions"), salon.events()


def move(start: Chapter, to: Chapter, **riders: Any) -> Json:
    return {"from_chapter": start.value, "to_chapter": to.value, **riders}


# --- criterion 4: start and move ------------------------------------------------------


async def test_before_the_start_the_session_is_created_and_starting_twice_gives_one(
    salon: Salon,
) -> None:
    before = (await salon.call("GET", SESSION, ok=200)).json()
    assert before == {
        "state": "created",
        "chapter": "sources",
        "started_at": None,
        "has_sources": None,
        "skipped": [],
        "passed": [],
    }
    first = (await salon.call("POST", SESSION, ok=200)).json()
    second = (await salon.call("POST", SESSION, ok=200)).json()
    assert first == second == (await salon.call("GET", SESSION, ok=200)).json()
    assert first["state"] == "sources" and first["started_at"] is not None
    assert salon.events() == [("onboarding.started", {"state": "sources"})]


async def test_two_starts_at_once_make_one_session_and_one_event(salon: Salon) -> None:
    answers = await asyncio.gather(
        salon.call("POST", SESSION), salon.call("POST", SESSION)
    )
    assert [a.status_code for a in answers] == [200, 200]
    assert answers[0].json() == answers[1].json()
    assert len(salon.rows("onboarding_sessions")) == 1
    assert salon.events() == [("onboarding.started", {"state": "sources"})]


@pytest.mark.parametrize("start", list(Chapter), ids=str)
@pytest.mark.parametrize("to", list(Chapter), ids=str)
async def test_a_move_the_chapters_allow_applies_and_nothing_else_writes(
    salon: Salon, start: Chapter, to: Chapter
) -> None:
    """The rule is `chapters.may_move` (one state step forward, any step back, or
    between asking chapters); here that the route applies it, writes the chapter and
    the state together, and writes nothing when it refuses."""
    in_chapter(salon, start)
    before = written(salon)
    answer = await salon.call("POST", MOVE, move(start, to))
    if may_move(start, to):
        assert answer.status_code == 200, answer.text
        body = answer.json()
        assert (body["chapter"], body["state"]) == (to.value, state_of(to).value)
        assert (await salon.call("GET", SESSION, ok=200)).json() == body
        assert salon.events() == [
            (
                "onboarding.state_moved",
                {
                    "from": state_of(start).value,
                    "to": state_of(to).value,
                    "chapter": to.value,
                },
            )
        ]
        return
    assert refused(answer) == (409, "state_move_refused", [([], "not_allowed")])
    assert written(salon) == before


async def test_a_move_from_a_chapter_it_is_not_in_or_before_the_start_is_refused(
    salon: Salon,
) -> None:
    nothing = await salon.call("POST", MOVE, move(Chapter.SOURCES, Chapter.BUSINESS))
    assert refused(nothing) == (409, "state_move_refused", [([], "not_started")])
    in_chapter(salon, Chapter.REVIEW)
    before = written(salon)
    stale = await salon.call("POST", MOVE, move(Chapter.SOURCES, Chapter.BUSINESS))
    assert refused(stale) == (409, "state_move_refused", [([], "stale")])
    assert written(salon) == before


async def test_a_move_inside_discovery_is_stale_when_the_chapter_is_another(
    salon: Salon,
) -> None:
    """The state is `discovery` for both, but the move names the chapter it saw."""
    in_chapter(salon, Chapter.HOURS)
    before = written(salon)
    stale = await salon.call("POST", MOVE, move(Chapter.BUSINESS, Chapter.POLICIES))
    assert refused(stale) == (409, "state_move_refused", [([], "stale")])
    assert written(salon) == before


async def test_a_body_with_an_unknown_chapter_or_field_is_a_422(salon: Salon) -> None:
    in_chapter(salon, Chapter.BUSINESS)
    for body in (
        {"from_chapter": "business", "to_chapter": "launch"},
        {"from_chapter": "business", "to_chapter": "hours", "by": "model"},
        {"to_chapter": "hours"},
        # the old body: states, not chapters
        {"from_state": "discovery", "to_state": "review"},
        {"from_chapter": "business", "to_chapter": "hours", "requirement": "x.y"},
        {"from_chapter": "business", "to_chapter": "hours", "passing": "x"},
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


@pytest.mark.parametrize("second", [Chapter.SOURCES, Chapter.BUSINESS], ids=str)
async def test_two_moves_at_once_from_one_chapter_one_applies(
    salon: Salon, monkeypatch: pytest.MonkeyPatch, second: Chapter
) -> None:
    """The first is stopped after its UPDATE (the row is locked, not committed); the
    second is let go only once it is seen waiting for that row. Then exactly one
    applies, and the other is `stale` and writes nothing."""
    review = Chapter.REVIEW
    in_chapter(salon, review)
    entered, release = asyncio.Event(), asyncio.Event()

    async def gated(*args: Any, **kwargs: Any) -> None:
        await record(*args, **kwargs)
        if not entered.is_set():
            entered.set()
            await release.wait()

    monkeypatch.setattr(onboarding_sessions, "record", gated)
    one = asyncio.create_task(salon.call("POST", MOVE, move(review, Chapter.READY)))
    await asyncio.wait_for(entered.wait(), 5)
    two = asyncio.create_task(salon.call("POST", MOVE, move(review, second)))
    await wait_for_a_row_waiter(salon.target)
    release.set()
    first, other = await asyncio.wait_for(asyncio.gather(one, two), 10)
    assert first.status_code == 200, first.text
    assert refused(other) == (409, "state_move_refused", [([], "stale")])
    assert (await salon.call("GET", SESSION, ok=200)).json()["state"] == "ready"
    assert salon.events() == [
        (
            "onboarding.state_moved",
            {"from": "review", "to": "ready", "chapter": "ready"},
        )
    ]


# --- T223: the sources step's one action ---------------------------------------------

SOURCES_TO_DISCOVERY = (
    "onboarding.state_moved",
    {"from": "sources", "to": "discovery", "chapter": "business"},
)


@pytest.mark.parametrize("answer", [False, True], ids=["none", "has"])
async def test_the_sources_action_sets_has_sources_and_moves_to_discovery_once(
    salon: Salon, answer: bool
) -> None:
    await salon.call("POST", SESSION, ok=200)
    done = (await salon.call("POST", SOURCES, {"has_sources": answer}, ok=200)).json()
    assert (done["state"], done["chapter"], done["has_sources"]) == (
        "discovery",
        "business",
        answer,
    )
    assert (await salon.call("GET", SESSION, ok=200)).json() == done
    assert salon.events() == [
        ("onboarding.started", {"state": "sources"}),
        ("onboarding.sources_said", {"has_sources": answer}),
        SOURCES_TO_DISCOVERY,
    ]
    status = (await salon.call("GET", STATUS, ok=200)).json()
    assert (
        status["candidates"][0:1] != [] and "setup.sources" not in status["candidates"]
    )
    assert not [c for c in status["candidates"] if c.startswith("preferences.")]


async def test_an_answer_the_session_already_holds_writes_only_the_move(
    salon: Salon,
) -> None:
    at(salon, OnboardingState.SOURCES)
    salon.target.sql(
        "update public.onboarding_sessions set has_sources = true "
        f"where business_id = '{salon.id}'"
    )
    await salon.call("POST", SOURCES, {"has_sources": True}, ok=200)
    assert salon.events() == [SOURCES_TO_DISCOVERY]


@pytest.mark.parametrize(
    "state", [OnboardingState.DISCOVERY, OnboardingState.REVIEW, OnboardingState.READY]
)
async def test_the_sources_action_outside_sources_is_stale_and_writes_nothing(
    salon: Salon, state: OnboardingState
) -> None:
    at(salon, state)
    before = written(salon)
    answer = await salon.call("POST", SOURCES, {"has_sources": False})
    assert refused(answer) == (409, "state_move_refused", [([], "stale")])
    assert written(salon) == before


async def test_the_sources_action_before_the_start_is_not_started(
    salon: Salon,
) -> None:
    answer = await salon.call("POST", SOURCES, {"has_sources": False})
    assert refused(answer) == (409, "state_move_refused", [([], "not_started")])
    assert written(salon) == ([], [])


async def test_a_bad_sources_body_is_a_422_and_writes_nothing(salon: Salon) -> None:
    at(salon, OnboardingState.SOURCES)
    before = written(salon)
    for body in (
        {},
        {"has_sources": None},
        {"has_sources": "true"},
        {"has_sources": 1},
        {"has_sources": True, "to_state": "review"},
    ):
        answer = await salon.call("POST", SOURCES, body)
        assert answer.status_code == 422, body
    assert written(salon) == before


async def test_two_sources_answers_at_once_one_applies(
    salon: Salon, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Gated like the move race: the first answer is stopped after its first audit
    row (the row is locked, not committed); the second is let go only once it is seen
    waiting for that row. The first wins whole; the second is `stale` and writes
    nothing, so `has_sources` is the winner's and `sources_said` was written once."""
    at(salon, OnboardingState.SOURCES)
    entered, release = asyncio.Event(), asyncio.Event()

    async def gated(*args: Any, **kwargs: Any) -> None:
        await record(*args, **kwargs)
        if not entered.is_set():
            entered.set()
            await release.wait()

    monkeypatch.setattr(onboarding_sessions, "record", gated)
    one = asyncio.create_task(salon.call("POST", SOURCES, {"has_sources": True}))
    await asyncio.wait_for(entered.wait(), 5)
    two = asyncio.create_task(salon.call("POST", SOURCES, {"has_sources": False}))
    await wait_for_a_row_waiter(salon.target)
    release.set()
    first, other = await asyncio.wait_for(asyncio.gather(one, two), 10)
    assert first.status_code == 200, first.text
    assert refused(other) == (409, "state_move_refused", [([], "stale")])
    assert (await salon.call("GET", SESSION, ok=200)).json()["has_sources"] is True
    events = salon.events()
    assert [e for e in events if e[0] == "onboarding.sources_said"] == [
        ("onboarding.sources_said", {"has_sources": True})
    ]
    assert [e for e in events if e[0] == "onboarding.state_moved"] == [
        SOURCES_TO_DISCOVERY
    ]


@pytest.mark.parametrize("role", ["operator", "viewer"])
async def test_a_reader_cannot_answer_a_started_sources_step(
    http: httpx.AsyncClient, throwaway: Target, auth_users: AuthUsers, role: str
) -> None:
    """The 403 on a session that exists and is in `sources` (put there as `postgres`,
    as an owner's start leaves it): nothing moves, no row, no audit event."""
    reader = Salon(http, throwaway, auth_users[0], role)
    at(reader, OnboardingState.SOURCES)
    before = written(reader)
    answer = await reader.call("POST", SOURCES, {"has_sources": True})
    assert refused(answer) == (403, "forbidden", [])
    assert written(reader) == before
    assert (await reader.call("GET", SESSION, ok=200)).json()["state"] == "sources"


# --- step 4: "לא עכשיו" ------------------------------------------------------------


async def test_a_skip_is_kept_once_with_one_event_and_starts_the_setup(
    salon: Salon,
) -> None:
    street = {"requirement": "location.street"}
    first = (await salon.call("POST", SKIP, street, ok=200)).json()
    assert first["state"] == "sources" and first["skipped"] == ["location.street"]
    assert first["chapter"] == "sources" and first["passed"] == []
    again = (await salon.call("POST", SKIP, street, ok=200)).json()
    assert again == first
    city = (
        await salon.call("POST", SKIP, {"requirement": "location.city"}, ok=200)
    ).json()
    assert city["skipped"] == ["location.street", "location.city"]
    assert salon.events() == [
        ("onboarding.started", {"state": "sources"}),
        ("onboarding.skipped", {"requirement": "location.street"}),
        ("onboarding.skipped", {"requirement": "location.city"}),
    ]
    # Still missing: put off is not done.
    status = (await salon.call("GET", STATUS, ok=200)).json()
    assert {"location.street", "location.city"} <= {m["id"] for m in status["missing"]}


async def test_a_skip_of_what_is_not_a_requirement_is_a_422_and_writes_nothing(
    salon: Salon,
) -> None:
    for body in (
        {"requirement": "setup.sources"},
        {"requirement": "location.nowhere"},
        {"requirement": ""},
        {"requirement": "location.city", "by": "model"},
        {},
    ):
        answer = await salon.call("POST", SKIP, body)
        assert answer.status_code == 422, body
    assert written(salon) == ([], [])


async def test_the_status_names_what_the_agent_may_ask_in_the_step(
    salon: Salon,
) -> None:
    """Nothing before the start or on the sources step; in discovery all the step's
    candidates, ranked, a skipped one last, never `setup.sources` nor a `preferences.*`
    (T223); nothing in review, which asks nothing."""

    async def candidates() -> list[str]:
        found: list[str] = (await salon.call("GET", STATUS, ok=200)).json()[
            "candidates"
        ]
        return found

    assert await candidates() == []
    at(salon, OnboardingState.SOURCES)
    assert await candidates() == []
    await salon.call("POST", MOVE, move(Chapter.SOURCES, Chapter.BUSINESS), ok=200)
    first = await candidates()
    assert first[0] == "location.city" and len(first) > 3
    assert "setup.sources" not in first
    assert not [
        c for c in first if c.startswith("preferences.")
    ]  # the settings screen's
    await salon.call("POST", SKIP, {"requirement": "location.city"}, ok=200)
    # Put off: no longer this chapter's question; the status counts it in `later`.
    assert "location.city" not in await candidates()
    status = (await salon.call("GET", STATUS, ok=200)).json()
    counts = {
        c["chapter"]: (c["to_ask"], c["to_ask_critical"]) for c in status["chapters"]
    }
    assert counts["business"] == (5, 1) and counts["later"] == (1, 1)
    assert [c["chapter"] for c in status["chapters"]] == [
        "sources", "business", "hours", "services", "policies", "later", "review",
        "ready",
    ]  # fmt: skip
    assert (status["next_chapter"], status["previous_chapter"]) == ("hours", "sources")
    # The candidates are the chapter's: five in business, none in review.
    assert len(first) == 6 and all(c.startswith("location.") for c in first)
    step = move(Chapter.BUSINESS, Chapter.REVIEW)
    await salon.call("POST", MOVE, step, ok=200)
    assert await candidates() == []


# --- criterion 5: the owner said none -------------------------------------------------

WEBSITE = NoneTarget(kind=EntryKind.LOCATION, field="website")
NO_SITE = "אין לנו אתר"


async def say(
    sessions: SessionFactory, salon: Salon, target: NoneTarget, quote: str = NO_SITE
) -> NoneSaid:
    async with scope(sessions, salon.user.id) as session:
        return await owner.say_none(session, salon.id, target, quote)


async def refusal_of(sessions: SessionFactory, user: uuid.UUID, call: Any) -> Any:
    with pytest.raises(AppError) as refused_with:
        async with scope(sessions, user) as session:
            await call(session)
    error = refused_with.value
    return error.status_code, error.code, [d.type for d in error.details or []]


async def test_a_none_is_said_once_and_undone_through_the_owner_s_path_with_audit(
    salon: Salon, sessions: SessionFactory
) -> None:
    first = await say(sessions, salon, WEBSITE, "  אין לנו אתר  ")
    again = await say(sessions, salon, WEBSITE, "באמת אין")
    said = first.none
    assert (first.created, again.created) == (True, False)
    assert again.none == said and said.quote == NO_SITE  # trimmed, the first kept
    assert said.created_by == salon.user.id
    async with scope(sessions, salon.user.id) as session:
        assert await read_nones(session, salon.id) == [said]
    recorded = ("brain_none.recorded", {"kind": "location", "about": "field"})
    assert salon.events() == [recorded]
    async with scope(sessions, salon.user.id) as session:
        await owner.undo_none(session, salon.id, said.id)
    assert salon.rows("brain_nones") == []
    undone = ("brain_none.undone", {"kind": "location", "about": "field"})
    assert salon.events() == [recorded, undone]
    gone = await refusal_of(
        sessions, salon.user.id, lambda s: owner.undo_none(s, salon.id, said.id)
    )
    assert gone == (404, "not_found", [])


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
    missing = await refusal_of(
        sessions,
        salon.user.id,
        lambda s: owner.say_none(s, salon.id, nowhere, "אין משך קבוע"),
    )
    assert missing == (404, "not_found", [])
    said = await say(sessions, salon, one, "אין משך קבוע")
    assert said.none.entry_id == uuid.UUID(service) and said.created
    assert salon.events() == [
        ("brain_none.recorded", {"kind": "service", "about": "entry"})
    ]


async def test_a_blank_or_long_quote_is_a_422_and_writes_nothing(
    salon: Salon, sessions: SessionFactory
) -> None:
    for quote in ("", "   ", "א" * 2001, "a\x00b"):
        answer = await refusal_of(
            sessions,
            salon.user.id,
            lambda s, q=quote: owner.say_none(s, salon.id, WEBSITE, q),
        )
        assert answer == (422, "validation_error", ["invalid_quote"])
    assert salon.rows("brain_nones") == [] and salon.events() == []


async def test_a_none_where_the_brain_has_the_value_is_refused_and_writes_nothing(
    salon: Salon, sessions: SessionFactory
) -> None:
    salon.target.sql(
        "insert into public.business_locations (business_id, city, website) "
        f"values ('{salon.id}', 'חיפה', 'https://salon.example')"
    )
    salon.add_rows("employees", "name", "'דנה'", 1)
    salon.add_rows("services", "name, duration_minutes", "'פן', 30", 1)
    (service,) = salon.target.sql(
        f"select id from public.services where business_id = '{salon.id}'"
    )
    for target in (
        WEBSITE,
        NoneTarget(kind=EntryKind.EMPLOYEE),
        NoneTarget(kind=EntryKind.SERVICE, field="duration_minutes"),
        NoneTarget(
            kind=EntryKind.SERVICE,
            field="duration_minutes",
            entry_id=uuid.UUID(service),
        ),
    ):
        answer = await refusal_of(
            sessions,
            salon.user.id,
            lambda s, t=target: owner.say_none(s, salon.id, t, "אין"),
        )
        assert answer == (409, "none_refused", ["has_value"]), target
    assert salon.rows("brain_nones") == [] and salon.events() == []
    # What the Brain lacks can still be said: the location has no email.
    email = NoneTarget(kind=EntryKind.LOCATION, field="email")
    assert (await say(sessions, salon, email, "אין מייל")).created


async def test_another_business_gets_404_and_a_reading_role_403_for_a_none(
    http: httpx.AsyncClient,
    throwaway: Target,
    auth_users: AuthUsers,
    sessions: SessionFactory,
) -> None:
    mine = Salon(http, throwaway, auth_users[0], "owner")
    other = Salon(http, throwaway, auth_users[1], "owner")
    said = (await say(sessions, mine, WEBSITE)).none
    before = mine.rows("brain_nones"), mine.events()
    stranger = auth_users[1].id
    for call in (
        lambda s: owner.say_none(s, mine.id, WEBSITE, NO_SITE),
        lambda s: owner.undo_none(s, mine.id, said.id),
        # B's own business, A's none: what a random id gets.
        lambda s: owner.undo_none(s, other.id, said.id),
    ):
        assert await refusal_of(sessions, stranger, call) == (404, "not_found", [])
    for role in ("operator", "viewer"):
        reader = Salon(http, throwaway, auth_users[1], role)
        for call in (
            lambda s, b=reader.id: owner.say_none(s, b, WEBSITE, NO_SITE),
            lambda s, b=reader.id: owner.undo_none(s, b, uuid.uuid4()),
        ):
            answer = await refusal_of(sessions, stranger, call)
            assert answer == (403, "forbidden", [])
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
                ("service", "'price_kind'", "null"),
                ("service", "'price_amount'", "gen_random_uuid()"),
            )
        )
    }
    assert salon.target.sqlstates(cases) == dict.fromkeys(cases, "23514")
    assert salon.rows("brain_nones") == []


# --- the backstops of the session and message tables ----------------------------------


async def test_the_skipped_list_holds_only_well_formed_catalog_ids(
    salon: Salon,
) -> None:
    def update(skipped: str) -> str:
        return (
            f"update public.onboarding_sessions set skipped = {skipped} "
            f"where business_id = '{salon.id}'"
        )

    at(salon, OnboardingState.DISCOVERY)
    refused_lists = {
        "empty_id": "array['']",
        "trailing_dot": "array['a.']",
        "no_group": "array['website']",
        "comma": "array['a.b,c.d']",
        "upper": "array['Location.city']",
        "null": "array[null]::text[]",
        "too_long": f"array['a.{'b' * 99}']",
        "two_dimensions": "array[array['a.b']]",
        "too_many": "array(select 'a.b' || g from generate_series(1, 101) g)",
    }
    found = salon.target.sqlstates({k: update(v) for k, v in refused_lists.items()})
    assert found == dict.fromkeys(refused_lists, "23514")
    allowed = {
        "none": "array[]::text[]",
        "two": "array['location.website', 'services.prices']",
        "longest": f"array['a.{'b' * 98}']",
    }
    assert salon.target.sqlstates(
        {k: update(v) for k, v in allowed.items()}
    ) == dict.fromkeys(allowed)


async def test_a_turn_has_one_message_one_ending_and_a_key_once(
    salon: Salon,
) -> None:
    at(salon, OnboardingState.DISCOVERY)
    key = uuid.uuid4()

    def row(seq: int, turn: int, kind: str, more: str = "") -> str:
        columns, values = {
            "owner_message": ("message_key, body", f"'{key}', 'x'"),
            "reply": ("body", "'y'"),
            "turn_failed": ("failure_code", "'model_timeout'"),
        }[kind]
        if more:
            columns, values = more.split("|")
        return (
            "insert into public.onboarding_messages (business_id, seq, turn, kind, "
            f"{columns}) values ('{salon.id}', {seq}, {turn}, '{kind}', {values})"
        )

    first = {"message": row(1, 1, "owner_message"), "reply": row(2, 1, "reply")}
    assert salon.target.sqlstates(first) == dict.fromkeys(first)
    other_key = f"'{uuid.uuid4()}', 'x'"
    backstops = {
        "same_key": row(3, 2, "owner_message"),
        "second_message": row(3, 1, "owner_message", f"message_key, body|{other_key}"),
        "second_reply": row(3, 1, "reply"),
        "second_failure": row(3, 1, "turn_failed"),
    }
    assert salon.target.sqlstates(backstops) == dict.fromkeys(backstops, "23505")
    assert len(salon.rows("onboarding_messages")) == 2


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
    chose = await member.call("POST", SOURCES, {"has_sources": True})
    step = await member.call("POST", MOVE, move(Chapter.BUSINESS, Chapter.REVIEW))
    put_off = await member.call("POST", SKIP, {"requirement": "location.street"})
    if writes:
        answers = (start, chose, step, put_off)
        assert [a.status_code for a in answers] == [200] * 4
        return
    for answer in (start, chose, step, put_off):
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
        ("POST", MOVE, move(Chapter.SOURCES, Chapter.BUSINESS)),
        ("POST", SOURCES, {"has_sources": True}),
        ("POST", SKIP, {"requirement": "location.street"}),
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
    await say(sessions, salon, WEBSITE)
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
    assert after["critical_by_none"] == []  # the website is useful, not critical


async def test_a_critical_requirement_done_by_a_none_is_listed_apart(
    salon: Salon, sessions: SessionFactory
) -> None:
    phone = NoneTarget(kind=EntryKind.LOCATION, field="phone")
    await say(sessions, salon, phone, "אין לנו טלפון, רק וואטסאפ")
    status = (await salon.call("GET", STATUS, ok=200)).json()
    assert status["critical_by_none"] == ["location.phone"]
    assert "location.phone" not in status["missing_critical"]
    assert status["done"] == 1  # it still counts (decision 10)


async def test_a_waiting_price_is_about_the_service_it_names(salon: Salon) -> None:
    """The suggestion names no entry id, only the service's key: the read finds the
    entry as an approval would, so `services.prices` waits instead of being asked."""
    salon.add_rows("services", "name", "'תספורת'", 1)
    asked = (await salon.call("GET", STATUS, ok=200)).json()
    assert {m["id"]: m["status"] for m in asked["missing"]}["services.prices"] == (
        "missing"
    )
    fields = {"name": "תספורת", "price_kind": "fixed", "price_amount": "120.00"}
    key = match_key(EntryKind.SERVICE, fields)
    salon.target.sql(
        "insert into public.proposals (business_id, kind, source, suggested, "
        f"match_key) values ('{salon.id}', 'service', 'website', "
        f"'{json.dumps(fields)}', '{key}')"
    )
    waiting = (await salon.call("GET", STATUS, ok=200)).json()
    statuses = {m["id"]: m["status"] for m in waiting["missing"]}
    assert statuses["services.prices"] == "waiting"
    assert "services.any" not in statuses  # the service itself is in the Brain


# --- T224: what rides on a move -------------------------------------------------------


def passed_events(salon: Salon) -> list[Any]:
    return [e for e in salon.events() if e[0] == "onboarding.passed"]


async def test_a_move_passes_the_optional_questions_in_one_transaction(
    salon: Salon,
) -> None:
    in_chapter(salon, Chapter.POLICIES)
    salon.target.sql(
        "update public.onboarding_sessions set skipped = "
        "array['policies.pets', 'location.city'] "
        f"where business_id = '{salon.id}'"
    )
    body = move(
        Chapter.POLICIES,
        Chapter.REVIEW,
        passing=["policies.pets", "policies.walk_ins", "policies.pets"],
    )
    done = (await salon.call("POST", MOVE, body, ok=200)).json()
    # out of `skipped`, into `passed` once each, in order; the other put-off stays
    assert (done["skipped"], done["passed"]) == (
        ["location.city"],
        ["policies.pets", "policies.walk_ins"],
    )
    assert (done["state"], done["chapter"]) == ("review", "review")
    assert salon.events() == [
        (
            "onboarding.passed",
            {"requirement": "policies.pets"},
        ),
        ("onboarding.passed", {"requirement": "policies.walk_ins"}),
        (
            "onboarding.state_moved",
            {"from": "discovery", "to": "review", "chapter": "review"},
        ),
    ]
    # still missing, never asked: not a candidate in any chapter, not even `later`
    status = (await salon.call("GET", STATUS, ok=200)).json()
    assert "policies.pets" in {m["id"] for m in status["missing"]}
    back = move(Chapter.REVIEW, Chapter.LATER)
    await salon.call("POST", MOVE, back, ok=200)
    ask = (await salon.call("GET", STATUS, ok=200)).json()["candidates"]
    assert ask == ["location.city"]


async def test_a_move_that_is_refused_passes_nothing_even_with_ids_that_could_be_passed(
    salon: Salon,
) -> None:
    """T224 criterion 9: passing rides on the move, so a move the API refuses (a tab
    that is behind: `stale`; a jump: `not_allowed`) takes nothing out of `skipped` and
    passes nothing."""
    in_chapter(salon, Chapter.POLICIES)
    salon.target.sql(
        "update public.onboarding_sessions set skipped = array['policies.pets'] "
        f"where business_id = '{salon.id}'"
    )
    before = written(salon)
    stale = await salon.call(
        "POST",
        MOVE,
        move(Chapter.BUSINESS, Chapter.REVIEW, passing=["location.street"]),
    )
    assert refused(stale) == (409, "state_move_refused", [([], "stale")])
    jump = await salon.call(
        "POST",
        MOVE,
        move(
            Chapter.POLICIES,
            Chapter.READY,
            passing=["policies.pets", "policies.walk_ins"],
        ),
    )
    assert refused(jump) == (409, "state_move_refused", [([], "not_allowed")])
    assert written(salon) == before


@pytest.mark.parametrize(
    "passing",
    [
        ["policies.cancellation"],  # critical
        ["preferences.greeting"],  # settings
        ["hours.sunday"],  # another chapter's
        ["policies.pets", "policies.deposit"],  # one bad one spoils the move
    ],
    ids=["critical", "settings", "other_chapter", "mixed"],
)
async def test_passing_what_may_not_be_passed_is_a_422_and_writes_nothing(
    salon: Salon, passing: list[str]
) -> None:
    in_chapter(salon, Chapter.POLICIES)
    before = written(salon)
    answer = await salon.call(
        "POST", MOVE, move(Chapter.POLICIES, Chapter.REVIEW, passing=passing)
    )
    assert answer.status_code == 422, answer.text
    assert written(salon) == before


async def test_a_requirement_opens_in_its_chapter_out_of_skipped_and_passed_first(
    salon: Salon,
) -> None:
    in_chapter(salon, Chapter.READY)
    salon.target.sql(
        "update public.onboarding_sessions set skipped = array['policies.pets'], "
        f"passed = array['policies.walk_ins'] where business_id = '{salon.id}'"
    )
    # "להשלמה": the last chapter back to the one that asks it, the requirement first.
    body = move(Chapter.READY, Chapter.POLICIES, requirement="policies.walk_ins")
    done = (await salon.call("POST", MOVE, body, ok=200)).json()
    assert (done["state"], done["chapter"]) == ("discovery", "policies")
    assert (done["skipped"], done["passed"]) == (["policies.pets"], [])
    assert salon.events() == [
        (
            "onboarding.state_moved",
            {
                "from": "ready",
                "to": "discovery",
                "chapter": "policies",
                "requirement": "policies.walk_ins",
            },
        )
    ]
    status = (await salon.call("GET", STATUS, ok=200)).json()
    assert status["candidates"][0] == "policies.walk_ins"
    assert status["candidates"][1:3] == [
        "policies.cancellation",
        "policies.late_arrival",
    ]
    # moves list: the last one opened it, so the view says which chapter
    view = (await salon.call("GET", "/onboarding/messages", ok=200)).json()
    assert [m["chapter"] for m in view["moves"]] == ["policies"]
    assert view["open_question"]["requirement"] == "policies.walk_ins"
    # Once it is put off again it is no longer first.
    await salon.call("POST", SKIP, {"requirement": "policies.walk_ins"}, ok=200)
    status = (await salon.call("GET", STATUS, ok=200)).json()
    assert "policies.walk_ins" not in status["candidates"]


async def test_the_same_chapter_moves_only_with_a_requirement(salon: Salon) -> None:
    in_chapter(salon, Chapter.POLICIES)
    plain = await salon.call("POST", MOVE, move(Chapter.POLICIES, Chapter.POLICIES))
    assert refused(plain) == (409, "state_move_refused", [([], "not_allowed")])
    opened = move(Chapter.POLICIES, Chapter.POLICIES, requirement="policies.pets")
    await salon.call("POST", MOVE, opened, ok=200)


async def test_the_status_names_the_requirement_a_move_opened_while_it_is_first(
    salon: Salon,
) -> None:
    """T224 review R1: the screen can tell, after a reload, what "להשלמה" opened: the
    status says `focus` while it is the first question of the chapter, and not after
    the owner puts it off or leaves."""
    in_chapter(salon, Chapter.POLICIES)
    before = (await salon.call("GET", STATUS, ok=200)).json()
    assert before["focus"] is None
    opened = move(Chapter.POLICIES, Chapter.POLICIES, requirement="policies.pets")
    await salon.call("POST", MOVE, opened, ok=200)
    status = (await salon.call("GET", STATUS, ok=200)).json()
    assert (status["focus"], status["candidates"][0]) == ("policies.pets",) * 2
    await salon.call("POST", SKIP, {"requirement": "policies.pets"}, ok=200)
    assert (await salon.call("GET", STATUS, ok=200)).json()["focus"] is None


@pytest.mark.parametrize(
    ("to", "requirement"),
    [
        (Chapter.HOURS, "policies.pets"),  # not that chapter's
        (Chapter.POLICIES, "preferences.tone"),  # settings
        (Chapter.LATER, "policies.pets"),  # `later` asks no one requirement
        (Chapter.REVIEW, "policies.pets"),  # review asks nothing
    ],
    ids=["other_chapter", "settings", "later", "review"],
)
async def test_a_requirement_outside_the_chapter_moved_to_is_a_422_and_writes_nothing(
    salon: Salon, to: Chapter, requirement: str
) -> None:
    in_chapter(salon, Chapter.BUSINESS)
    before = written(salon)
    answer = await salon.call(
        "POST", MOVE, move(Chapter.BUSINESS, to, requirement=requirement)
    )
    assert answer.status_code == 422, answer.text
    assert written(salon) == before


async def test_skipping_what_was_passed_writes_nothing(salon: Salon) -> None:
    in_chapter(salon, Chapter.POLICIES)
    await salon.call(
        "POST",
        MOVE,
        move(Chapter.POLICIES, Chapter.REVIEW, passing=["policies.pets"]),
        ok=200,
    )
    before = written(salon)
    again = await salon.call("POST", SKIP, {"requirement": "policies.pets"}, ok=200)
    assert again.json()["skipped"] == []
    assert written(salon) == before


@pytest.mark.parametrize("role", ["operator", "viewer"])
async def test_a_reader_cannot_pass_or_open_anything(
    http: httpx.AsyncClient, throwaway: Target, auth_users: AuthUsers, role: str
) -> None:
    reader = Salon(http, throwaway, auth_users[0], role)
    in_chapter(reader, Chapter.POLICIES)
    before = written(reader)
    for rider in ({"passing": ["policies.pets"]}, {"requirement": "policies.pets"}):
        answer = await reader.call(
            "POST", MOVE, move(Chapter.POLICIES, Chapter.POLICIES, **rider)
        )
        assert refused(answer) == (403, "forbidden", [])
    assert written(reader) == before


async def test_the_moves_a_view_lists_are_this_businesses_only_with_codes_only(
    http: httpx.AsyncClient,
    throwaway: Target,
    auth_users: AuthUsers,
    sessions: SessionFactory,
) -> None:
    """T224: `InterviewView.moves` reads the audit events through the member's session
    (Row-Level Security): the chapter of each `state_moved`, never its other keys; an
    event of before chapters names the chapter its state is (`discovery`: none)."""
    mine = Salon(http, throwaway, auth_users[0], "owner")
    other = Salon(http, throwaway, auth_users[1], "owner")
    for each in (mine, other):
        in_chapter(each, Chapter.SOURCES)
    await mine.call("POST", MOVE, move(Chapter.SOURCES, Chapter.BUSINESS), ok=200)
    await mine.call("POST", MOVE, move(Chapter.BUSINESS, Chapter.POLICIES), ok=200)
    await other.call("POST", MOVE, move(Chapter.SOURCES, Chapter.BUSINESS), ok=200)
    # an event as T223 wrote it (no chapter), and one the migration wrote
    for to, extra in (("discovery", ""), ("review", ", 'migration', true")):
        mine.target.sql(
            "insert into public.audit_events (business_id, actor_user_id, action, "
            "target_type, target_id, payload) values "
            f"('{mine.id}', null, 'onboarding.state_moved', 'onboarding_session', "
            f"'{mine.id}', jsonb_build_object('from', 'x', 'to', '{to}'{extra}))"
        )
    view = (await mine.call("GET", "/onboarding/messages", ok=200)).json()
    assert [m["chapter"] for m in view["moves"]] == [
        "business",
        "policies",
        None,  # a legacy move into discovery does not say which chapter
        "review",
    ]
    assert all(set(m) == {"at", "chapter"} for m in view["moves"])
    theirs = (await other.call("GET", "/onboarding/messages", ok=200)).json()
    assert [m["chapter"] for m in theirs["moves"]] == ["business"]
    # Row-Level Security decides: a stranger (the other owner) reads none of mine.
    async with scope(sessions, other.user.id) as stranger:
        assert await read_state_moves(stranger, mine.id) == []
    # a payload that is not a code (an event written by hand) is read as no chapter
    mine.target.sql(
        "insert into public.audit_events (business_id, actor_user_id, action, "
        "target_type, target_id, payload) values "
        f"('{mine.id}', null, 'onboarding.state_moved', 'onboarding_session', "
        f"'{mine.id}', jsonb_build_object('chapter', 'Not A Code!', "
        "'requirement', 'Bad Id!'))"
    )
    async with scope(sessions, mine.user.id) as member:
        last = (await read_state_moves(member, mine.id))[-1]
    assert (last.chapter, last.requirement) == (None, None)


async def test_a_view_lists_the_last_two_hundred_moves_only(
    http: httpx.AsyncClient,
    throwaway: Target,
    auth_users: AuthUsers,
    sessions: SessionFactory,
) -> None:
    """The read is capped (T224 review S2): the newest 200, oldest first."""
    salon = Salon(http, throwaway, auth_users[0], "owner")
    in_chapter(salon, Chapter.BUSINESS)
    salon.target.sql(
        "insert into public.audit_events (business_id, actor_user_id, action, "
        "target_type, target_id, payload, created_at) "
        f"select '{salon.id}', null, 'onboarding.state_moved', 'onboarding_session', "
        f"'{salon.id}', jsonb_build_object('chapter', 'hours'), "
        "now() - make_interval(secs => 300 - g) from generate_series(1, 250) g"
    )
    async with scope(sessions, salon.user.id) as member:
        moves = await read_state_moves(member, salon.id)
    assert len(moves) == 200
    assert [m.at for m in moves] == sorted(m.at for m in moves)


async def test_passing_rides_only_on_a_move_forward(salon: Salon) -> None:
    """T224 review R2/Q3: passing is for "ממשיכים", which goes forward. A move back, or
    one that stays in the chapter (opening a requirement), refuses it: a 422, nothing
    written, also when the same id is the requirement being opened."""
    in_chapter(salon, Chapter.POLICIES)
    before = written(salon)
    for body in (
        move(Chapter.POLICIES, Chapter.BUSINESS, passing=["policies.pets"]),
        move(
            Chapter.POLICIES,
            Chapter.POLICIES,
            requirement="policies.pets",
            passing=["policies.pets"],
        ),
    ):
        answer = await salon.call("POST", MOVE, body)
        assert answer.status_code == 422, answer.text
    # staying with no requirement to open is no move at all
    stays = move(Chapter.POLICIES, Chapter.POLICIES, passing=["policies.pets"])
    assert refused(await salon.call("POST", MOVE, stays)) == (
        409,
        "state_move_refused",
        [([], "not_allowed")],
    )
    assert written(salon) == before


async def test_passing_what_is_already_answered_passes_nothing_of_it(
    salon: Salon,
) -> None:
    """A tab that is behind sends an id answered meanwhile: it is left out (under the
    row lock), the rest is passed, and one `onboarding.passed` is written for it."""
    in_chapter(salon, Chapter.POLICIES)
    await salon.call(
        "PUT",
        "/brain/policies",
        {"policies": [{"topic": "walk_ins", "statement": "ללא תור"}]},
        ok=200,
    )
    body = move(
        Chapter.POLICIES,
        Chapter.REVIEW,
        passing=["policies.walk_ins", "policies.pets"],
    )
    done = (await salon.call("POST", MOVE, body, ok=200)).json()
    assert done["passed"] == ["policies.pets"]
    passed_events = [e for e in salon.events() if e[0] == "onboarding.passed"]
    assert passed_events == [("onboarding.passed", {"requirement": "policies.pets"})]
