"""The setup agent's suggestion of how the receptionist speaks, through HTTP on a
throwaway database and the scripted model (T211 step 1, criteria 4 to 8).

The pure checks of what the model returns are in
`apps/api/tests/test_preferences_suggest.py`; a wrong business is also the
tenant-isolation suite's. Here: what the route answers and writes, that the
suggestion is reviewed like any other (approve, edit and approve, reject), that every
failure writes nothing but the call's row, that a business has one press at a time
(429), and that a suggestion reads only its own business's interview and suggestions."""

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
import pytest
from aibos_api.app import create_app
from aibos_api.core.db import create_engine, create_session_factory
from aibos_api.modules.llm import (
    AuthenticationFailed,
    BudgetExceeded,
    LLMError,
    ProviderOverloaded,
    ProviderTimeout,
    ScriptedLLM,
    scripted_reply,
)
from aibos_api.modules.onboarding import preferences
from aibos_api.modules.onboarding.preferences import (
    DEFAULT_HANDOFF,
    DEFAULT_TOPICS,
    VERSION,
)

from tests.integration.test_brain import sessions
from tests.integration.test_brain_routes import Salon, refused
from tests.integration.test_businesses import AuthUsers, Target, bearer, throwaway
from tests.integration.test_suggestions import approve, waiting
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["sessions", "throwaway"]

pytestmark = pytest.mark.anyio

DB_PREFIX = "t211_"
ROUTE = "/onboarding/preferences-suggestion"
SECRET = "PRIVATE-OWNER-WORDS-4471"
CASUAL = "היי, אני דנה, מספרה קטנה בחיפה. תלונות תעבירו אליי"
TOURISTS = f"הרבה תיירים דוברי אנגלית. {SECRET}"
HANDOFF_QUOTE = "תלונות תעבירו אליי"
ENGLISH_QUOTE = "דוברי אנגלית"


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    """A fresh database `t211_*` with every migration applied; dropped at the end."""
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


# --- what the scripted model says -----------------------------------------------------


def answer(**given: Any) -> Any:
    body: dict[str, Any] = dict.fromkeys(
        (
            "tone",
            "reply_length",
            "greeting",
            "languages",
            "languages_quote",
            "topics_to_avoid",
            "topics_quote",
            "handoff_rules",
            "handoff_quote",
        )
    )
    return scripted_reply(json.dumps(body | given, ensure_ascii=False))


GOOD = {
    "tone": "חם וידידותי",
    "reply_length": "short",
    "greeting": "שלום, כאן המזכירה הדיגיטלית של מספרת דנה",
    "languages": ["he", "en"],
    "languages_quote": ENGLISH_QUOTE,
    "handoff_rules": "תלונות, או מי שמבקש את דנה",
    "handoff_quote": HANDOFF_QUOTE,
}


@asynccontextmanager
async def served(
    target: Target, model: ScriptedLLM | None
) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(target.settings, llm=model)
    engine = create_engine(target.settings)
    app.state.session_factory = create_session_factory(engine)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as http:
            yield http
    finally:
        await app.state.turn_runner.shutdown(0.1)
        await engine.dispose()


def interview(salon: Salon, *texts: str) -> None:
    """The owner's messages in the setup interview, answered."""
    salon.target.sql(
        "insert into public.onboarding_sessions (business_id) "
        f"values ('{salon.id}') on conflict do nothing"
    )
    for n, body in enumerate(texts, start=1):
        quoted = body.replace("'", "''")
        salon.target.sql(
            "insert into public.onboarding_messages (business_id, seq, turn, kind, "
            f"message_key, body) values ('{salon.id}', {2 * n - 1}, {n}, "
            f"'owner_message', gen_random_uuid(), '{quoted}')"
        )
        salon.target.sql(
            "insert into public.onboarding_messages (business_id, seq, turn, kind, "
            f"body, fallback) values ('{salon.id}', {2 * n}, {n}, 'reply', null, "
            "'empty')"
        )


async def press(salon: Salon, *, ok: int | None = 200) -> httpx.Response:
    return await salon.call("POST", ROUTE, ok=ok)


def open_ones(salon: Salon) -> list[dict[str, Any]]:
    return [
        json.loads(row)
        for row in salon.target.sql(
            "select json_build_object('id', id, 'source', source, 'status', status, "
            "'quote', quote, 'suggested', suggested) from public.proposals "
            f"where business_id = '{salon.id}' and kind = 'preferences' "
            "order by created_at, id"
        )
    ]


def logged(caplog: pytest.LogCaptureFixture) -> str:
    """Everything the log holds: each record's message AND its structured fields (what
    `caplog.text` leaves out)."""
    return "\n".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)


def tables(salon: Salon) -> list[list[str]]:
    return [
        salon.rows(t)
        for t in ("preferences", "proposals", "business_locations", "services")
    ]


def calls(salon: Salon) -> list[str]:
    return salon.target.sql(
        "select purpose || ':' || prompt_version || ':' || outcome "
        f"from public.llm_calls where business_id = '{salon.id}' order by created_at"
    )


# --- criterion 4: the suggestion and the three actions --------------------------------


async def test_the_button_makes_one_open_interview_suggestion_the_owner_reviews(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    model = ScriptedLLM([answer(**GOOD), answer(**GOOD), answer(**GOOD)])
    async with served(throwaway, model) as http:
        salon = Salon(http, throwaway, auth_users[0], "owner")
        interview(salon, CASUAL, TOURISTS)
        brain_before = await salon.brain()
        made = (await press(salon)).json()
        assert made["reason"] == "suggested"
        assert made["fields"] == [
            "tone",
            "reply_length",
            "greeting",
            "languages",
            "topics_to_avoid",
            "handoff_rules",
        ]
        # topics were not said: the fixed default, marked as one.
        assert made["defaults"] == ["topics_to_avoid"]
        (row,) = open_ones(salon)
        assert (row["source"], row["status"], row["id"]) == (
            "interview",
            "proposed",
            made["suggestion_id"],
        )
        assert row["suggested"]["topics_to_avoid"] == DEFAULT_TOPICS
        # The quote: the owner's verified words, never the model's.
        assert row["quote"] == f"{ENGLISH_QUOTE}\n{HANDOFF_QUOTE}"
        assert await salon.brain() == brain_before  # nothing was written to the Brain
        assert calls(salon) == [f"preferences_suggest:{VERSION}:ok"]
        # It is listed with the others; approving it writes the Brain as the interview.
        shown = (await waiting(salon))[made["suggestion_id"]]
        assert shown["kind"] == "preferences"
        await approve(
            salon,
            made["suggestion_id"],
            (shown["before"] or {}).get("updated_at"),
            ok=204,
        )
        saved = (await salon.brain())["preferences"]
        assert saved["source"] == "interview"
        assert saved["handoff_rules"] == GOOD["handoff_rules"]
        assert saved["languages"] == ["he", "en"]

        # Rejecting changes nothing in the Brain; edit and approve is the owner's.
        other = Salon(http, throwaway, auth_users[0], "owner")
        interview(other, CASUAL)
        again = (await press(other)).json()
        await other.call("POST", f"/proposals/{again['suggestion_id']}/reject")
        assert (await other.brain())["preferences"] is None
        assert open_ones(other)[0]["status"] == "rejected"

        third = Salon(http, throwaway, auth_users[0], "owner")
        interview(third, CASUAL)
        edited = (await press(third)).json()
        shown = (await waiting(third))[edited["suggestion_id"]]
        body = {"tone": "רשמי", "languages": ["he"], "reply_length": "balanced"}
        await approve(
            third,
            edited["suggestion_id"],
            (shown["before"] or {}).get("updated_at"),
            edited=("preferences", body),
            ok=204,
        )
        mine = (await third.brain())["preferences"]
        assert (mine["source"], mine["tone"], mine["greeting"]) == (
            "owner",
            "רשמי",
            None,
        )
        assert open_ones(third)[0]["status"] == "approved"


async def test_nothing_the_owner_said_gives_the_fixed_defaults_and_no_quote(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    model = ScriptedLLM([answer(tone="קליל")])
    async with served(throwaway, model) as http:
        salon = Salon(http, throwaway, auth_users[0], "owner")
        interview(salon, "היי, מספרה קטנה")
        made = (await press(salon)).json()
        assert made["defaults"] == ["topics_to_avoid", "handoff_rules"]
        (row,) = open_ones(salon)
        assert row["quote"] is None
        assert row["suggested"] == {
            "tone": "קליל",
            "topics_to_avoid": DEFAULT_TOPICS,
            "handoff_rules": DEFAULT_HANDOFF,
        }


async def test_a_field_the_brain_has_or_a_suggestion_covers_is_not_asked_again(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    model = ScriptedLLM(
        [answer(**GOOD), answer(tone="אחר", greeting="שלום, מזכירה דיגיטלית")]
    )
    async with served(throwaway, model) as http:
        salon = Salon(http, throwaway, auth_users[0], "owner")
        interview(salon, CASUAL, TOURISTS)
        await salon.call("PUT", "/brain/preferences", {"tone": "רשמי"}, ok=200)
        first = (await press(salon)).json()
        assert "tone" not in first["fields"]
        wanted = str(model._script.requests[0].messages[0].content)
        assert "<wanted>\nreply_length, greeting, languages" in wanted
        # Everything now filled or covered: no model, nothing written.
        second = (await press(salon)).json()
        assert second == {
            "reason": "all_set",
            "suggestion_id": None,
            "fields": [],
            "defaults": [],
        }
        assert len(model._script.requests) == 1
        assert [o["source"] for o in open_ones(salon) if o["status"] == "proposed"] == [
            "interview"
        ]


# --- criterion 6: no call -------------------------------------------------------------


async def test_without_an_interview_no_model_is_asked_and_nothing_is_written(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    model = ScriptedLLM()
    async with served(throwaway, model) as http:
        salon = Salon(http, throwaway, auth_users[0], "owner")
        before = tables(salon)
        made = (await press(salon)).json()
        assert made["reason"] == "no_interview"
        assert (made["suggestion_id"], made["fields"]) == (None, [])
        assert tables(salon) == before
        assert model._script.requests == [] and calls(salon) == []
    # With no model wired at all, "nothing to ask" still answers.
    async with served(throwaway, None) as bare:
        again = Salon(bare, throwaway, auth_users[0], "owner")
        assert (await press(again)).json()["reason"] == "no_interview"


async def test_what_the_model_leaves_nothing_usable_of_is_no_row(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    bad = {
        "reply_length": "huge",
        "greeting": "התקשרו 050-9999999",
        "languages": ["en"],
        "languages_quote": ENGLISH_QUOTE,
    }
    model = ScriptedLLM([answer(**bad)])
    async with served(throwaway, model) as http:
        salon = Salon(http, throwaway, auth_users[0], "owner")
        interview(salon, CASUAL, TOURISTS)
        await salon.call(
            "PUT", "/brain/preferences", {"tone": "חם", "languages": ["he"]}, ok=200
        )
        # Left: the greeting, reply length and English are refused; topics and handoff
        # fall to the fixed defaults.
        made = (await press(salon)).json()
        assert made["fields"] == ["topics_to_avoid", "handoff_rules"]
        assert made["defaults"] == ["topics_to_avoid", "handoff_rules"]


# --- criterion 7: failures write nothing ----------------------------------------------


@pytest.mark.parametrize(
    ("item", "code"),
    [
        # The errors' own text holds the owner's words, as a real SDK error can echo
        # the request: it must reach neither the answer nor the log (review Q3).
        (ProviderOverloaded(f"busy {SECRET}"), "model_overloaded"),
        (ProviderTimeout(f"slow {SECRET}"), "model_timeout"),
        (AuthenticationFailed(f"no key {SECRET}"), "model_unavailable"),
        (BudgetExceeded(f"over {SECRET}"), "budget_exhausted"),
        (LLMError(f"odd {SECRET}"), "model_error"),
        (scripted_reply("this is not json"), "model_invalid_output"),
    ],
)
async def test_a_failed_call_writes_nothing_but_its_row_and_the_button_works_again(
    throwaway: Target,
    auth_users: AuthUsers,
    caplog: pytest.LogCaptureFixture,
    item: Any,
    code: str,
) -> None:
    model = ScriptedLLM([item, answer(tone="קליל")])
    caplog.set_level(logging.DEBUG)
    async with served(throwaway, model) as http:
        salon = Salon(http, throwaway, auth_users[0], "owner")
        interview(salon, CASUAL, TOURISTS)
        before = tables(salon)
        failed = await press(salon, ok=None)
        assert refused(failed) == (
            502,
            "model_failed",
            [(["model"], code)],
        )
        assert tables(salon) == before
        assert len(calls(salon)) == 1 and calls(salon)[0].startswith(
            f"preferences_suggest:{VERSION}:"
        )
        assert not calls(salon)[0].endswith(":ok")
        assert SECRET not in logged(caplog) and CASUAL not in logged(caplog)
        assert f"'code': '{code}'" in logged(caplog) or code == "model_invalid_output"
        assert SECRET not in failed.text
        again = (await press(salon)).json()
        assert again["reason"] == "suggested"
        assert len(open_ones(salon)) == 1


async def test_a_call_that_never_answers_is_stopped_by_the_backstop(
    throwaway: Target,
    auth_users: AuthUsers,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The port may write neither a row nor a log line when the wait itself is cut: the
    route's own 60 s limit (made short here) answers `model_timeout` and logs a code."""
    model = ScriptedLLM([answer(tone="קליל")])

    async def never(request: Any, model_name: str) -> Any:
        await asyncio.sleep(30)

    monkeypatch.setattr(model._script, "send", never)
    monkeypatch.setattr(preferences, "CALL_SECONDS", 0.05)
    caplog.set_level(logging.DEBUG)
    async with served(throwaway, model) as http:
        salon = Salon(http, throwaway, auth_users[0], "owner")
        interview(salon, f"{CASUAL} {SECRET}")
        before = tables(salon)
        slow = await press(salon, ok=None)
        assert refused(slow) == (502, "model_failed", [(["model"], "model_timeout")])
        assert tables(salon) == before
        assert "'code': 'model_timeout'" in logged(caplog)
        assert SECRET not in logged(caplog)
        assert not preferences.GATE.held(salon.id)


async def test_with_no_model_and_something_to_ask_the_answer_is_503(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    async with served(throwaway, None) as http:
        salon = Salon(http, throwaway, auth_users[0], "owner")
        interview(salon, CASUAL)
        before = tables(salon)
        gone = await press(salon, ok=None)
        assert refused(gone) == (503, "model_unavailable", [])
        assert tables(salon) == before


async def test_a_business_has_one_press_at_a_time_a_second_gets_429(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    model = ScriptedLLM([answer(tone="חם"), answer(tone="רשמי")])
    async with served(throwaway, model) as http:
        salon = Salon(http, throwaway, auth_users[0], "owner")
        interview(salon, CASUAL)
        before = tables(salon)
        preferences.GATE.enter(salon.id)  # a press of this business is running
        try:
            busy = await press(salon, ok=None)
            assert refused(busy) == (429, "preferences_suggest_busy", [])
            assert busy.headers["retry-after"] == preferences.RETRY_AFTER_SECONDS
            assert model.requests == [] and tables(salon) == before
            # The role is checked first: a reader is told 403, not that a press runs.
            viewer = Salon(http, throwaway, auth_users[1], "viewer")
            assert refused(await press(viewer, ok=None)) == (403, "forbidden", [])
        finally:
            preferences.GATE.leave(salon.id)
        # Another business is not held up, and the slot is free again at once.
        other = Salon(http, throwaway, auth_users[0], "owner")
        interview(other, CASUAL)
        assert (await press(other)).json()["reason"] == "suggested"
        assert (await press(salon)).json()["reason"] == "suggested"
        assert not preferences.GATE.held(salon.id)
        assert len(open_ones(salon)) == 1


async def test_two_presses_at_once_leave_one_open_suggestion_per_field(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    model = ScriptedLLM(
        [
            answer(tone="חם", greeting="שלום, כאן המזכירה הדיגיטלית א"),
            answer(tone="רשמי", greeting="שלום, כאן המזכירה הדיגיטלית ב"),
        ]
    )
    async with served(throwaway, model) as http:
        salon = Salon(http, throwaway, auth_users[0], "owner")
        interview(salon, CASUAL)
        one, two = await asyncio.gather(
            salon.call("POST", ROUTE, ok=None), salon.call("POST", ROUTE, ok=None)
        )
        # Which of the two is refused is timing; one open suggestion is not.
        assert {one.status_code, two.status_code} <= {200, 429}
        (only,) = open_ones(salon)
        assert only["status"] == "proposed"
        assert not preferences.GATE.held(salon.id)


# --- one user, two salons: a suggestion reads only its own business (review Q1) -------


async def test_a_suggestion_reads_only_its_own_businesss_interview_and_suggestions(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    """RLS shows the owner EVERY salon she belongs to, so only the `business_id` filter
    of the reads keeps salon B's words out of salon A's suggestion."""
    marker = "SALON-B-MARKER-8812"
    model = ScriptedLLM([answer(tone="חם")])
    async with served(throwaway, model) as http:
        a = Salon(http, throwaway, auth_users[0], "owner")
        b = Salon(http, throwaway, auth_users[0], "owner")
        interview(b, f"{CASUAL} {marker}", TOURISTS)
        # A has no interview: B's words must not make one.
        assert (await press(a)).json()["reason"] == "no_interview"
        assert model.requests == [] and open_ones(a) == []
        # B holds an open suggestion for every field: A's own are still all wanted.
        b.target.sql(
            "insert into public.proposals (business_id, kind, status, source, "
            "suggested, quote) "
            f"values ('{b.id}', 'preferences', 'proposed', 'interview', "
            '\'{"tone": "x", "reply_length": "short", "greeting": "y", '
            '"languages": ["he", "en"], "topics_to_avoid": "z", '
            '"handoff_rules": "w"}\', null)'
        )
        interview(a, "היי, מספרה קטנה")
        made = (await press(a)).json()
        assert made["reason"] == "suggested"
        body = str(model.requests[0].messages[0].content)
        assert marker not in body and "דוברי אנגלית" not in body
        assert "<wanted>\ntone, reply_length, greeting, languages, " in body
        (row,) = open_ones(a)
        assert row["suggested"]["tone"] == "חם"


# --- criterion 8: roles ---------------------------------------------------------------


async def test_only_an_owner_or_an_administrator_asks_a_stranger_gets_404(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    model = ScriptedLLM([answer(tone="חם")])
    async with served(throwaway, model) as http:
        mine = Salon(http, throwaway, auth_users[0], "owner")
        interview(mine, CASUAL)
        for role in ("operator", "viewer"):
            reader = Salon(http, throwaway, auth_users[1], role)
            interview(reader, CASUAL)
            assert refused(await press(reader, ok=None)) == (403, "forbidden", [])
            assert open_ones(reader) == []
        url = f"/v1/businesses/{mine.id}{ROUTE}"
        stranger = await http.post(url, headers=bearer(auth_users[1]))
        assert refused(stranger) == (404, "not_found", [])
        signed_out = await http.post(url)
        assert refused(signed_out) == (401, "unauthenticated", [])
        assert model._script.requests == [] and open_ones(mine) == []
        admin = Salon(http, throwaway, auth_users[1], "administrator")
        interview(admin, CASUAL)
        assert (await press(admin)).json()["reason"] == "suggested"


# --- the fixed default texts, for the screen to mark them by --------------------------


async def test_any_member_reads_the_two_default_texts_a_stranger_gets_404(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    async with served(throwaway, ScriptedLLM()) as http:
        mine = Salon(http, throwaway, auth_users[0], "owner")
        want = {"handoff_rules": DEFAULT_HANDOFF, "topics_to_avoid": DEFAULT_TOPICS}
        assert (await mine.call("GET", ROUTE)).json() == want
        viewer = Salon(http, throwaway, auth_users[1], "viewer")
        assert (await viewer.call("GET", ROUTE)).json() == want
        url = f"/v1/businesses/{mine.id}{ROUTE}"
        stranger = await http.get(url, headers=bearer(auth_users[1]))
        assert refused(stranger) == (404, "not_found", [])
        assert refused(await http.get(url)) == (401, "unauthenticated", [])
