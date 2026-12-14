"""The chapters stay on the screen and the server does not hold the agent to them
(T237, criteria 4 to 6; ScriptedLLM, real DB). Step 2: the open question. A question the
agent asked in another chapter stands, for the screen (with the flag on) and for the
next extract's `<last_question>`; with the flag off the screen shows the chapter's own
first question as it always did; a "לא עכשיו", a move or an answer ends it."""

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from aibos_api.core.db import SessionFactory
from aibos_api.modules.brain.catalog import salon_catalog
from aibos_api.modules.onboarding import agent, context
from aibos_api.modules.onboarding.messages import Ending, append_ending, begin_turn

from tests.integration.test_brain import sessions
from tests.integration.test_brain_routes import Salon, http, salon
from tests.integration.test_businesses import AuthUsers, Target, throwaway
from tests.integration.test_interview import fact, served
from tests.integration.test_interview_v2 import (
    V2Rig,
    replied,
    reply_requests,
    text_of,
)
from tests.integration.test_interview_v2_flag import get_view, with_flag
from tests.integration.test_interview_v2_set_aside import ex
from tests.integration.test_setup_spend_cap import through
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["http", "salon", "sessions", "throwaway"]

pytestmark = pytest.mark.anyio

DB_PREFIX = "t237c_"
SATURDAY = "hours.saturday"
CANCELLATION = "policies.cancellation"
ASK_SATURDAY = "ומה שעות הפתיחה בשבת?"


@pytest.fixture(autouse=True)
def the_first_refusal_is_final(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(agent, "RETRY_MIN_SECONDS", 1e9)


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


@pytest.fixture
def rig(salon: Salon, sessions: SessionFactory) -> V2Rig:
    return V2Rig(salon, sessions)


async def stored_ask(rig: V2Rig, owner: str = "היי") -> int:
    """A turn in `policies` whose reply, as the v2 agent stores it, asks another
    chapter's requirement (the model's words, `asked` set)."""
    await rig.chapter("policies")
    async with rig.scope()() as session:
        begun = await begin_turn(session, rig.salon.id, uuid.uuid4(), owner)
    await append_ending(rig.scope(), begun, Ending(body=ASK_SATURDAY, asked=SATURDAY))
    return begun.turn


# --- criterion 4: going back ----------------------------------------------------------


async def test_with_the_flag_on_a_question_of_another_chapter_stands_on_the_screen(
    throwaway: Target, rig: V2Rig
) -> None:
    await stored_ask(rig)
    async with served(with_flag(throwaway, True), rig.model) as app:
        view = await get_view(through(rig.salon, app.http))
    question = view["open_question"]
    assert (question["requirement"], question["text"]) == (SATURDAY, ASK_SATURDAY)
    assert question["panel"] is None or question["panel"]["kind"] == "week"


async def test_with_the_flag_off_the_screen_shows_the_chapters_own_first_question(
    rig: V2Rig,
) -> None:
    await stored_ask(rig)
    question = (await get_view(rig.salon))["open_question"]
    assert (question["requirement"], question["text"]) == (CANCELLATION, None)


async def test_the_next_extract_names_the_topic_and_a_bare_no_is_read_against_it(
    rig: V2Rig,
) -> None:
    await stored_ask(rig)
    await rig.turn("לא", ex(), replied("בסדר. ומה מדיניות הביטול?", CANCELLATION))
    (extract,) = [r for r in rig.model.requests if r.purpose == "interview_extract"]
    body = text_of(extract)
    topic = context.question_about(salon_catalog(), SATURDAY)
    assert f"<last_question>\n{topic}: {ASK_SATURDAY}\n" in body
    assert "<recent_turns>" not in body  # a bare answer: the question only
    assert rig.nothing_written()
    assert len(reply_requests(rig)) == 1


async def test_it_stands_until_it_is_answered(rig: V2Rig) -> None:
    await stored_ask(rig)
    await rig.turn(
        "בשבת 9–13", ex([_closed_saturday()]), replied("ועוד?", CANCELLATION)
    )
    question = (await get_view(rig.salon))["open_question"]
    assert question["requirement"] == CANCELLATION  # the answer is in: the chapter's


def _closed_saturday() -> dict[str, Any]:
    return fact("hours", "בשבת 9–13", weekday="saturday", opens_at="9", closes_at="13")


async def test_after_a_not_now_it_no_longer_stands(
    throwaway: Target, rig: V2Rig
) -> None:
    await stored_ask(rig)
    async with served(with_flag(throwaway, True), rig.model) as app:
        mine = through(rig.salon, app.http)
        await mine.call(
            "POST", "/onboarding/session/skip", {"requirement": SATURDAY}, ok=200
        )
        question = (await get_view(mine))["open_question"]
    assert (question["requirement"], question["text"]) == (CANCELLATION, None)


async def test_after_anything_the_owner_changed_since_the_reply_it_no_longer_stands(
    throwaway: Target, rig: V2Rig
) -> None:
    await stored_ask(rig)
    async with served(with_flag(throwaway, True), rig.model) as app:
        mine = through(rig.salon, app.http)
        # putting off another requirement changes the session after the reply
        await mine.call(
            "POST", "/onboarding/session/skip", {"requirement": "policies.pets"}, ok=200
        )
        question = (await get_view(mine))["open_question"]
    assert (question["requirement"], question["text"]) == (CANCELLATION, None)


async def test_after_a_move_it_no_longer_stands(throwaway: Target, rig: V2Rig) -> None:
    await stored_ask(rig)
    async with served(with_flag(throwaway, True), rig.model) as app:
        mine = through(rig.salon, app.http)
        move = {"from_chapter": "policies", "to_chapter": "services"}
        await mine.call("POST", "/onboarding/session/state", move, ok=200)
        question = (await get_view(mine))["open_question"]
    assert question["requirement"] == "services.any" and question["text"] is None


async def test_a_put_off_question_is_not_a_candidate_outside_later(
    throwaway: Target, rig: V2Rig
) -> None:
    """R1: the reply's question stands only while it is a v2 candidate; a requirement
    put off BEFORE the reply (so the session did not change after it) is none."""
    await rig.chapter("policies", skipped=f"array['{SATURDAY}']")
    async with rig.scope()() as session:
        begun = await begin_turn(session, rig.salon.id, uuid.uuid4(), "היי")
    await append_ending(rig.scope(), begun, Ending(body=ASK_SATURDAY, asked=SATURDAY))
    async with served(with_flag(throwaway, True), rig.model) as app:
        question = (await get_view(through(rig.salon, app.http)))["open_question"]
    assert question["requirement"] == CANCELLATION
