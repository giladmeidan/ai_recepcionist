"""The setup interview's daily spend cap (T230), on a throwaway database and the
scripted model.

A business whose interview spend (`interview_extract` + `interview_ask` rows of
`llm_calls`, last 24 hours) has reached the cap gets `turn_failed` `budget_exhausted`
at the start of its next turn, with no model call. What is pinned: under the cap
nothing changes; what counts and what does not; failed and aborted turns count; a
re-send makes no call; concurrent sends (one claims, the rest 409) and the bound
`spent <= cap + the reservations of one turn`; one business's cap never touches
another's; the route uses the configured cap.

No test depends on the order of `llm_calls` rows (they are summed or counted)."""

import asyncio
import copy
import dataclasses
import uuid
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest
from aibos_api.modules.llm import ScriptedLLM, SpendCap, Usage, scripted_reply
from aibos_api.modules.llm.budget import request_reservation_usd
from sqlalchemy import text

from tests.integration.test_brain import sessions
from tests.integration.test_brain_routes import Salon, http, salon
from tests.integration.test_businesses import AuthUsers, Target, throwaway
from tests.integration.test_interview import (
    BRAIN_TABLES,
    MESSAGES,
    PRICE,
    PRICE_FACT,
    Heard,
    Rig,
    asked,
    extracted,
    parse,
    served,
)
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["http", "salon", "sessions", "throwaway"]

pytestmark = pytest.mark.anyio

DB_PREFIX = "t230i_"
CAP = Decimal("0.05")
EXTRACT = "interview_extract"
ASK = "interview_ask"


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


@pytest.fixture
def rig(salon: Salon, sessions: Any) -> Rig:
    return Rig(salon, sessions)


_INSERT = text(
    "insert into public.llm_calls (business_id, provider, requested_model, "
    "prompt_version, purpose, input_tokens, output_tokens, cache_read_tokens, "
    "cache_creation_tokens, cost_usd, latency_ms, outcome, provider_request_id) "
    "values (:b, 'scripted', 'claude-haiku-5-5', 'v', :purpose, 0, 0, 0, 0, :cost, "
    "1, 'ok', :tag)"
)


async def spend(
    rig: Rig, cost: Decimal | str, purpose: str = EXTRACT, *, tag: str | None = None
) -> str:
    """One `llm_calls` row of this business, inserted as its owner (RLS applies)."""
    tag = tag or uuid.uuid4().hex
    async with rig.scope()() as session:
        await session.execute(
            _INSERT,
            {"b": rig.salon.id, "purpose": purpose, "cost": Decimal(cost), "tag": tag},
        )
    return tag


def age(rig: Rig, tag: str, hours: int) -> None:
    """Make the row `hours` old (the harness's superuser SQL: the table is append-only
    for the application)."""
    rig.salon.target.sql(
        f"update public.llm_calls set created_at = now() - interval '{hours} hours' "
        f"where provider_request_id = '{tag}'"
    )


def through(salon: Salon, http: Any) -> Salon:
    """The same business and user, reached through another app's client."""
    same = copy.copy(salon)
    same.http = http
    return same


def spent(rig: Rig) -> Decimal:
    (total,) = rig.salon.target.sql(
        "select coalesce(sum(cost_usd), 0) from public.llm_calls "
        f"where business_id = '{rig.salon.id}'"
    )
    return Decimal(total)


def nothing_written(rig: Rig) -> None:
    assert rig.brain_rows() == [[] for _ in BRAIN_TABLES]
    assert rig.proposals() == [] and rig.salon.rows("brain_nones") == []


async def refused_turn(rig: Rig, *, key: uuid.UUID | None = None, **kw: Any) -> Any:
    """A turn at the cap: the fake is given nothing, and must be asked nothing."""
    turn = await rig.turn(PRICE, key=key, daily_cap_usd=CAP, **kw)
    assert rig.model.requests == []
    return turn


# --- criterion 1: under the cap a turn is unchanged -----------------------------------


async def test_under_the_cap_a_turn_replies_and_leaves_its_two_calls(rig: Rig) -> None:
    await spend(rig, CAP - Decimal("0.001"))
    turn = await rig.turn(PRICE, extracted([PRICE_FACT]), asked(), daily_cap_usd=CAP)
    assert (turn.state, len(turn.changes)) == ("replied", 1)
    assert len(rig.model.requests) == 2
    assert sorted(
        rig.salon.target.sql(
            "select purpose from public.llm_calls "
            f"where business_id = '{rig.salon.id}' and provider_request_id is null"
        )
    ) == [ASK, EXTRACT]


# --- criterion 2: at or over the cap --------------------------------------------------


@pytest.mark.parametrize("cost", [CAP, CAP + Decimal("0.2")], ids=["at", "over"])
async def test_at_or_over_the_cap_the_turn_fails_with_no_call_and_no_write(
    rig: Rig, cost: Decimal
) -> None:
    await spend(rig, cost, ASK)
    heard = Heard()
    turn = await refused_turn(rig, sink=heard)
    assert (turn.state, turn.failure_code, turn.reply) == (
        "failed",
        "budget_exhausted",
        None,
    )
    assert heard.order == [] and turn.owner_text == PRICE
    assert rig.messages() == [
        f"owner_message|{PRICE}|",
        "turn_failed||budget_exhausted",
    ]
    nothing_written(rig)
    view = (await rig.salon.call("GET", MESSAGES, ok=200)).json()
    assert [
        (t["state"], t["failure_code"], t["owner_text"]) for t in view["turns"]
    ] == [("failed", "budget_exhausted", PRICE)]
    assert view["running"] is False


# --- criterion 3: what counts ---------------------------------------------------------


async def test_only_this_business_s_interview_rows_of_the_last_day_count(
    rig: Rig, http: Any, throwaway: Target, auth_users: AuthUsers
) -> None:
    other = Rig(Salon(http, throwaway, auth_users[1], "owner"), rig.sessions)
    await spend(other, CAP + 1)  # another user's business: RLS hides it
    # A second business of THE SAME user: RLS lets this session see its rows, so only
    # the `business_id` filter of `spent_since` keeps them out of this business's sum.
    sibling = Rig(Salon(http, throwaway, rig.salon.user, "owner"), rig.sessions)
    await spend(sibling, CAP + 1)
    for purpose in ("receptionist_turn", "document_extract", "preferences_suggest"):
        await spend(rig, CAP + 1, purpose)  # not the interview's
    old = await spend(rig, CAP + 1, EXTRACT)
    age(rig, old, 25)  # too old
    turn = await rig.turn(PRICE, extracted([PRICE_FACT]), asked(), daily_cap_usd=CAP)
    assert turn.state == "replied" and len(rig.model.requests) == 2
    # Inside the day it counts, and the two purposes add up.
    rig.model = ScriptedLLM()
    inside = await spend(rig, "0.03", EXTRACT)
    age(rig, inside, 23)
    await spend(rig, "0.02", ASK)
    again = await refused_turn(rig)
    assert (again.state, again.failure_code) == ("failed", "budget_exhausted")


# --- criterion 4: failed and aborted turns count --------------------------------------


async def test_a_billed_then_refused_extraction_counts_toward_the_cap(rig: Rig) -> None:
    billed = Usage(input_tokens=0, output_tokens=int(CAP * 2_000_000))  # CAP USD
    first = await rig.turn(
        PRICE, scripted_reply("not json", usage=billed), daily_cap_usd=CAP
    )
    assert (first.state, first.failure_code) == ("failed", "model_invalid_output")
    assert spent(rig) == CAP
    rig.model = ScriptedLLM()
    second = await refused_turn(rig)
    assert (second.state, second.failure_code) == ("failed", "budget_exhausted")


async def test_a_turn_cut_by_its_deadline_is_booked_at_its_reservation(
    rig: Rig,
) -> None:
    script = rig.model._script
    send = script.send

    seen: list[Any] = []

    async def slow(request: Any, model: str) -> Any:
        seen.append(request)
        await asyncio.sleep(30)  # held far past the deadline: the cut lands mid-call
        return await send(request, model)

    script.send = slow  # type: ignore[method-assign]
    tiny = Decimal("0.001")  # under any reservation, over nothing spent
    first = await rig.turn(
        PRICE, extracted([PRICE_FACT]), daily_cap_usd=tiny, deadline_seconds=2
    )
    assert (first.state, first.failure_code) == ("failed", "turn_timeout")
    (row,) = rig.salon.target.sql(
        "select outcome || '|' || cost_usd from public.llm_calls "
        f"where business_id = '{rig.salon.id}'"
    )
    outcome, cost = row.split("|")
    assert outcome == "cancelled"
    assert Decimal(cost) == request_reservation_usd("claude-haiku-5-5", seen[0])
    assert Decimal(cost) >= tiny
    rig.model = ScriptedLLM()
    second = await rig.turn(PRICE, daily_cap_usd=tiny)
    assert (second.state, second.failure_code) == ("failed", "budget_exhausted")
    assert rig.model.requests == []


# --- criterion 5: re-sending ----------------------------------------------------------


async def test_a_re_sent_message_returns_the_stored_failure_and_a_new_key_a_new_one(
    rig: Rig,
) -> None:
    await spend(rig, CAP)
    key = uuid.uuid4()
    first = await refused_turn(rig, key=key)
    again = await refused_turn(rig, key=key)
    assert again.turn == first.turn and again.failure_code == "budget_exhausted"
    fresh = await refused_turn(rig, key=uuid.uuid4())
    assert (fresh.turn, fresh.failure_code) == (first.turn + 1, "budget_exhausted")
    assert rig.messages() == [
        f"owner_message|{PRICE}|",
        "turn_failed||budget_exhausted",
        f"owner_message|{PRICE}|",
        "turn_failed||budget_exhausted",
    ]


# --- criterion 8: the setting ---------------------------------------------------------


async def test_a_cap_of_zero_refuses_every_turn(rig: Rig) -> None:
    turn = await rig.turn(PRICE, daily_cap_usd=Decimal(0))
    assert (turn.state, turn.failure_code) == ("failed", "budget_exhausted")
    assert rig.model.requests == [] and spent(rig) == 0


async def test_the_route_uses_the_configured_cap_not_the_default(
    throwaway: Target, rig: Rig
) -> None:
    await spend(rig, "0.03")
    body = {"message_key": str(uuid.uuid4()), "text": PRICE}
    small = dataclasses.replace(
        throwaway,
        settings=throwaway.settings.model_copy(update={"setup_daily_cap_usd": 0.02}),
    )
    model = ScriptedLLM()
    async with served(small, model) as app:
        app.release.set()  # a route that ignored the cap would not hang on the hold
        mine = through(rig.salon, app.http)
        await mine.call("POST", "/onboarding/session", ok=200)
        await mine.call(
            "POST", "/onboarding/session/sources", {"has_sources": False}, ok=200
        )
        answer = await asyncio.wait_for(mine.call("POST", MESSAGES, body, ok=200), 10)
        events = parse(answer.text)
        # One `failed`: no `recorded`, no `partial`.
        assert [name for name, _ in events] == ["failed"]
        assert events[0][1]["turn"]["failure_code"] == "budget_exhausted"
        assert model.requests == []
        # Re-sending the same key gives the stored failed turn, still no model call.
        again = parse((await mine.call("POST", MESSAGES, body, ok=200)).text)
        assert [name for name, _ in again] == ["failed"]
        assert again[0][1]["turn"] == events[0][1]["turn"]
        assert model.requests == []
        view = (await mine.call("GET", MESSAGES, ok=200)).json()
        assert [t["failure_code"] for t in view["turns"]] == ["budget_exhausted"]
    # The default (0.50) lets the same spend through.
    model = ScriptedLLM([extracted(), asked()])
    async with served(throwaway, model) as app:
        app.release.set()
        mine = through(rig.salon, app.http)
        later = {"message_key": str(uuid.uuid4()), "text": PRICE}
        answer = await mine.call("POST", MESSAGES, later, ok=200)
        assert parse(answer.text)[-1][0] == "done"
        assert len(model.requests) == 2


# --- criterion 6: concurrency and the bound -------------------------------------------


async def test_concurrent_sends_one_claims_and_the_spend_stays_within_the_bound(
    throwaway: Target, rig: Rig
) -> None:
    near = Decimal("0.0001")
    await spend(rig, CAP - near)
    # The extraction costs more than what is left under the cap.
    over = Usage(input_tokens=0, output_tokens=int(near * 2 * 2_000_000))
    model = ScriptedLLM([scripted_reply(extracted_text(), usage=over), asked()])
    capped = dataclasses.replace(
        throwaway,
        settings=throwaway.settings.model_copy(
            update={"setup_daily_cap_usd": float(CAP)}
        ),
    )
    async with served(capped, model) as app:
        mine = through(rig.salon, app.http)
        await mine.call("POST", "/onboarding/session", ok=200)
        await mine.call(
            "POST", "/onboarding/session/sources", {"has_sources": False}, ok=200
        )
        busy: list[Any] = []
        all_busy = asyncio.Event()

        async def send() -> Any:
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
            asyncio.gather(send(), send(), send(), send(), release()), 30
        )
    sends = results[:4]
    assert sorted(r.status_code for r in sends) == [200, 409, 409, 409]
    assert {r.json()["error"]["code"] for r in busy} == {"turn_in_progress"}
    assert len(model.requests) == 2  # exactly one turn went to the model
    assert rig.messages().count(f"owner_message|{PRICE}|") == 1
    bound = sum(request_reservation_usd("claude-haiku-5-5", r) for r in model.requests)
    assert CAP < spent(rig) <= CAP + bound
    # The next send is refused, with no new call.
    model2 = ScriptedLLM()
    async with served(capped, model2) as app:
        app.release.set()
        mine = through(rig.salon, app.http)
        body = {"message_key": str(uuid.uuid4()), "text": PRICE}
        events = parse((await mine.call("POST", MESSAGES, body, ok=200)).text)
    assert [n for n, _ in events] == ["failed"]
    assert events[0][1]["turn"]["failure_code"] == "budget_exhausted"
    assert model2.requests == []


def extracted_text() -> str:
    return '{"facts": [], "nones": [], "dates": [], "extras": []}'


# --- criterion 7: tenant isolation ----------------------------------------------------


async def test_one_business_at_its_cap_does_not_block_another_sending_at_once(
    throwaway: Target, rig: Rig, auth_users: AuthUsers
) -> None:
    await spend(rig, CAP)
    capped = dataclasses.replace(
        throwaway,
        settings=throwaway.settings.model_copy(
            update={"setup_daily_cap_usd": float(CAP)}
        ),
    )
    model = ScriptedLLM([extracted(), asked()])  # only B's turn may take them
    async with served(capped, model) as app:
        app.release.set()
        a = through(rig.salon, app.http)
        b = Salon(app.http, throwaway, auth_users[1], "owner")
        # C: another business of A's own user. A's spend is visible to C's session
        # (same member), so only the `business_id` filter keeps C under its cap.
        c = Salon(app.http, throwaway, rig.salon.user, "owner")
        for one in (a, b, c):
            await one.call("POST", "/onboarding/session", ok=200)
            await one.call(
                "POST", "/onboarding/session/sources", {"has_sources": False}, ok=200
            )

        async def send(one: Salon) -> list[tuple[str, dict[str, Any]]]:
            body = {"message_key": str(uuid.uuid4()), "text": PRICE}
            return parse((await one.call("POST", MESSAGES, body, ok=200)).text)

        events_a, events_b = await asyncio.wait_for(
            asyncio.gather(send(a), send(b)), 30
        )
        assert len(model.requests) == 2
        # C's turn is sent after, so the scripted replies are not shared by two turns.
        model.add(extracted())
        model.add(asked())
        events_c = await asyncio.wait_for(send(c), 30)
    assert [n for n, _ in events_a] == ["failed"]
    assert events_a[0][1]["turn"]["failure_code"] == "budget_exhausted"
    assert events_b[-1][0] == "done"
    assert events_c[-1][0] == "done"
    assert len(model.requests) == 4


# --- T323: the window is the spend window setting -------------------------------------


async def test_the_window_of_the_cap_is_the_setting_not_24_hours(
    throwaway: Target, rig: Rig
) -> None:
    """A row two hours old counts in a 24-hour window and not in a one-hour one, in the
    turn itself and through the route (`LLM_SPEND_WINDOW_SECONDS`)."""
    tag = await spend(rig, "0.06", ASK)
    age(rig, tag, 2)
    inside = await rig.turn(PRICE, cap=SpendCap(CAP, 86400))
    assert (inside.state, inside.failure_code) == ("failed", "budget_exhausted")
    assert rig.model.requests == []
    short = await rig.turn(
        PRICE, extracted([PRICE_FACT]), asked(), cap=SpendCap(CAP, 3600)
    )
    assert short.state == "replied" and len(rig.model.requests) == 2
    # The route reads the window from its settings.
    small = dataclasses.replace(
        throwaway,
        settings=throwaway.settings.model_copy(
            update={
                "setup_daily_cap_usd": float(CAP),
                "llm_spend_window_seconds": 10800,
            }
        ),
    )
    model = ScriptedLLM()
    async with served(small, model) as app:
        app.release.set()
        mine = through(rig.salon, app.http)
        body = {"message_key": str(uuid.uuid4()), "text": PRICE}
        events = parse((await mine.call("POST", MESSAGES, body, ok=200)).text)
        assert [name for name, _ in events] == ["failed"]  # 2 hours old, 3-hour window
        assert events[0][1]["turn"]["failure_code"] == "budget_exhausted"
        assert model.requests == []
