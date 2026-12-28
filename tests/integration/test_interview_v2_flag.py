"""The flag, the two paths over one session, and the daily cap with v2 (T233 step 5,
criteria 13 and 14, design 4.7, 9.4, 10.3).

What is pinned: each path reads what the other wrote (a reply with no question, a reply
with `asked`, a `chapter_done`, a stored chapter), over the route as well as in the
core; the flag is read once when a turn is claimed, so a turn in flight finishes on the
path it began and the next claim reads it again; a v2 turn over the cap stops before any
model call; v1 and v2 calls add up toward ONE cap (they share the purposes); and
concurrent sends with the flag on stay within `cap + the reservations of one turn`."""

import asyncio
import dataclasses
import json
import uuid
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest
from aibos_api.core.db import SessionFactory
from aibos_api.modules.llm import ScriptedLLM, Usage, scripted_reply
from aibos_api.modules.llm.budget import request_reservation_usd
from aibos_api.modules.onboarding.prompts import (
    ASK_VERSION,
    EXTRACT_V9_VERSION,
    EXTRACT_VERSION,
    REPLY_V2_VERSION,
)

from tests.integration.test_brain import sessions
from tests.integration.test_brain_routes import Salon, http, salon
from tests.integration.test_businesses import AuthUsers, Target, throwaway
from tests.integration.test_interview import (
    MESSAGES,
    PRICE,
    PRICE_FACT,
    Rig,
    asked,
    extracted,
    parse,
    served,
)
from tests.integration.test_interview_v2 import (
    CITY,
    PHONE,
    QUESTIONS,
    V2Rig,
    replied,
    says,
    text_of,
    with_set_aside,
)
from tests.integration.test_setup_spend_cap import (
    CAP,
    EXTRACT,
    nothing_written,
    spend,
    spent,
    through,
)
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["http", "salon", "sessions", "throwaway"]

pytestmark = pytest.mark.anyio

DB_PREFIX = "t233h_"
ASK = "interview_ask"
V1 = [f"interview_extract:{EXTRACT_VERSION}", f"interview_ask:{ASK_VERSION}"]
V2 = [f"interview_extract:{EXTRACT_V9_VERSION}", f"interview_ask:{REPLY_V2_VERSION}"]


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


@pytest.fixture
def rig(salon: Salon, sessions: SessionFactory) -> V2Rig:
    return V2Rig(salon, sessions)


def versions(rig: Rig) -> list[str]:
    """`purpose:prompt_version` of every call of the business, oldest first."""
    return rig.salon.target.sql(
        "select purpose || ':' || prompt_version from public.llm_calls "
        f"where business_id = '{rig.salon.id}' order by created_at, id"
    )


def with_flag(target: Target, on: bool, **more: Any) -> Target:
    update = {"setup_agent_v2": on, **more}
    return dataclasses.replace(
        target, settings=target.settings.model_copy(update=update)
    )


async def get_view(salon: Salon) -> dict[str, Any]:
    found: dict[str, Any] = (await salon.call("GET", MESSAGES, ok=200)).json()
    return found


async def start(salon: Salon) -> None:
    await salon.call("POST", "/onboarding/session", ok=200)
    await salon.call(
        "POST", "/onboarding/session/sources", {"has_sources": False}, ok=200
    )


async def send(salon: Salon, text: str = PRICE) -> list[tuple[str, dict[str, Any]]]:
    body = {"message_key": str(uuid.uuid4()), "text": text}
    return parse((await salon.call("POST", MESSAGES, body, ok=200)).text)


# --- criterion 13: each path reads what the other wrote -------------------------------


async def test_v1_reads_a_v2_reply_with_no_question_and_asks_the_first_candidate(
    rig: V2Rig,
) -> None:
    thanks = await rig.turn("תודה", extracted(), says("בשמחה."))
    assert (thanks.reply, thanks.asked) == ("בשמחה.", None)
    # The standing question is still the first candidate, with the catalog's own words.
    view = await get_view(rig.salon)
    assert view["open_question"]["requirement"] == CITY
    assert view["open_question"]["text"] is None
    # v1's turn on top of it: the same question, asked as it always was.
    turn = await Rig.turn(rig, "שלום", extracted(), asked(CITY, QUESTIONS[0]))
    assert (turn.state, turn.reply, turn.asked, turn.fallback) == (
        "replied",
        QUESTIONS[0],
        CITY,
        None,
    )
    assert "(a question about " in text_of(rig.model.requests[2])
    assert [t["state"] for t in (await get_view(rig.salon))["turns"]] == ["replied"] * 2
    assert versions(rig) == [*V2, *V1]


async def test_v2_reads_v1_rows_a_reply_with_asked_a_chapter_done_and_a_stored_chapter(
    rig: V2Rig,
) -> None:
    await Rig.turn(rig, PRICE, extracted([PRICE_FACT]), asked(CITY, QUESTIONS[0]))
    await rig.chapter("review")
    done = await Rig.turn(rig, "שלום", extracted())
    assert (done.reply, done.fallback) == (None, "chapter_done")
    await rig.chapter("business")
    turn = await rig.turn("אנחנו בבאר שבע", extracted(), replied(QUESTIONS[1], PHONE))
    assert (turn.state, turn.reply, turn.asked) == ("replied", QUESTIONS[1], PHONE)
    # The window shows each v1 row as it is: the question's words, and no question.
    window = text_of(rig.model.requests[-1])
    assert f"agent: {QUESTIONS[0]}" in window and "agent: (no question)" in window
    # The chapter the owner is in is untouched by a v2 turn.
    assert rig.salon.target.sql(
        f"select chapter from public.onboarding_sessions "
        f"where business_id = '{rig.salon.id}'"
    ) == ["business"]
    view = await get_view(rig.salon)
    assert [t["state"] for t in view["turns"]] == ["replied"] * 3
    assert view["turns"][1]["fallback"] == "chapter_done"
    assert versions(rig)[-2:] == V2


async def test_the_flag_flipped_between_two_turns_of_one_session_runs_each_turn_on_its_own_path(  # noqa: E501
    throwaway: Target, rig: V2Rig
) -> None:
    model = ScriptedLLM(
        [
            extracted(),
            asked(CITY, QUESTIONS[0]),
            with_set_aside(extracted()),
            replied(QUESTIONS[1], PHONE),
            extracted(),
            asked(CITY, QUESTIONS[2]),
        ]
    )
    async with served(with_flag(throwaway, False), model) as app:
        app.release.set()
        mine = through(rig.salon, app.http)
        await start(mine)
        first = await send(mine, "שלום")
        assert versions(rig) == V1 and first[-1][0] == "done"
        # On: the next claim reads the setting again; no reload, no new process.
        flip(app, True)
        second = await send(mine, "אנחנו בבאר שבע")
        assert second[-1][0] == "done" and versions(rig) == [*V1, *V2]
        assert len((await get_view(mine))["turns"]) == 2
        flip(app, False)
        third = await send(mine, "ועוד משהו")
        assert third[-1][0] == "done" and versions(rig) == [*V1, *V2, *V1]
        turns = (await get_view(mine))["turns"]
        assert [t["state"] for t in turns] == ["replied"] * 3
        assert [t["reply"] for t in turns] == QUESTIONS[0:3]


def flip(app: Any, on: bool) -> None:
    state = app.app.state
    state.settings = state.settings.model_copy(update={"setup_agent_v2": on})


async def test_a_turn_in_flight_finishes_on_the_path_it_began(
    throwaway: Target, rig: V2Rig
) -> None:
    model = ScriptedLLM(
        [
            extracted(),
            asked(CITY, QUESTIONS[0]),
            with_set_aside(extracted()),
            replied(QUESTIONS[1], PHONE),
        ]
    )
    async with served(with_flag(throwaway, False), model) as app:
        mine = through(rig.salon, app.http)
        await start(mine)
        body = {"message_key": str(uuid.uuid4()), "text": "שלום"}
        running = asyncio.create_task(mine.call("POST", MESSAGES, body, ok=200))
        await asyncio.wait_for(app.entered.wait(), 10)  # held at its extraction
        flip(app, True)  # the owner's process changes its setting mid-turn
        app.release.set()
        answer = await asyncio.wait_for(running, 10)
        events = parse(answer.text)
        # The turn began on v1: its question is v1's, and so are both of its calls.
        assert events[-1][0] == "done" and versions(rig) == V1
        assert events[-1][1]["turn"]["reply"] == QUESTIONS[0]
        # The next claim reads the new value.
        again = await send(mine, "אנחנו בבאר שבע")
        assert again[-1][0] == "done" and versions(rig) == [*V1, *V2]
        assert again[-1][1]["turn"]["reply"] == QUESTIONS[1]


# --- criterion 14: the cap ------------------------------------------------------------


async def test_a_v2_turn_over_the_daily_cap_stops_before_the_extract_call(
    rig: V2Rig,
) -> None:
    await spend(rig, CAP, ASK)
    turn = await rig.turn(PRICE, daily_cap_usd=CAP)
    assert rig.model.requests == []  # zero requests
    assert (turn.state, turn.failure_code, turn.reply) == (
        "failed",
        "budget_exhausted",
        None,
    )
    assert rig.messages() == [
        f"owner_message|{PRICE}|",
        "turn_failed||budget_exhausted",
    ]
    nothing_written(rig)


def billed(body: dict[str, Any], dollars: str) -> Any:
    """A scripted reply that cost `dollars` (Haiku's 0.50 USD per million output)."""
    tokens = int(Decimal(dollars) * 2_000_000)
    return scripted_reply(
        json.dumps(body, ensure_ascii=False),
        usage=Usage(input_tokens=0, output_tokens=tokens),
    )


async def test_v1_and_v2_calls_sum_toward_one_daily_cap(rig: V2Rig) -> None:
    v1_ask = {"asks": CITY, "text": QUESTIONS[0], "panel": None}
    v2_extract: dict[str, Any] = {
        "facts": [],
        "nones": [],
        "set_aside": [],
        "like_days": [],
    }
    # Each flow alone is under the cap (0.03 of 0.05) at the start of its turn ...
    first = await Rig.turn(
        rig, "שלום", extracted(), billed(v1_ask, "0.03"), daily_cap_usd=CAP
    )
    assert first.state == "replied"
    second = await rig.turn(
        "תודה", billed(v2_extract, "0.03"), says("בשמחה."), daily_cap_usd=CAP
    )
    assert second.state == "replied"
    # ... and together they are over it: the one cap counts both.
    assert spent(rig) >= CAP
    seen = len(rig.model.requests)
    third = await rig.turn("עוד משהו", daily_cap_usd=CAP)
    assert (third.state, third.failure_code) == ("failed", "budget_exhausted")
    assert len(rig.model.requests) == seen
    # What counted: the two purposes, whichever prompt version made the call.
    assert versions(rig) == [*V1, *V2]


async def test_concurrent_v2_sends_one_claims_and_the_spend_stays_within_the_bound(
    throwaway: Target, rig: V2Rig
) -> None:
    near = Decimal("0.0001")
    await spend(rig, CAP - near, EXTRACT)
    over = Usage(input_tokens=0, output_tokens=int(near * 2 * 2_000_000))
    model = ScriptedLLM(
        [
            scripted_reply(
                '{"facts": [], "nones": [], "set_aside": [], "like_days": []}',
                usage=over,
            ),
            replied(QUESTIONS[0]),
        ]
    )
    capped = with_flag(throwaway, True, setup_daily_cap_usd=float(CAP))
    async with served(capped, model) as app:
        mine = through(rig.salon, app.http)
        await start(mine)
        busy: list[Any] = []
        all_busy = asyncio.Event()

        async def go() -> Any:
            body = {"message_key": str(uuid.uuid4()), "text": PRICE}
            response = await mine.call("POST", MESSAGES, body)
            if response.status_code == 409:
                busy.append(response)
                if len(busy) == 3:
                    all_busy.set()
            return response

        async def release() -> None:
            await asyncio.wait_for(all_busy.wait(), 10)
            app.release.set()

        results = await asyncio.wait_for(
            asyncio.gather(go(), go(), go(), go(), release()), 30
        )
    assert sorted(r.status_code for r in results[:4]) == [200, 409, 409, 409]
    assert len(model.requests) == 2  # exactly one turn went to the model
    assert [r.purpose for r in model.requests] == ["interview_extract", ASK]
    assert versions(rig)[-2:] == V2
    bound = sum(request_reservation_usd("claude-haiku-5-5", r) for r in model.requests)
    assert CAP < spent(rig) <= CAP + bound
    # The next send is refused with no new call.
    model2 = ScriptedLLM()
    async with served(capped, model2) as app:
        app.release.set()
        mine = through(rig.salon, app.http)
        events = await send(mine)
    assert [n for n, _ in events] == ["failed"]
    assert events[0][1]["turn"]["failure_code"] == "budget_exhausted"
    assert model2.requests == []
