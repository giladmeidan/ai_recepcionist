"""The setup agent's suggestion of how the receptionist speaks, through HTTP on a
throwaway database and the scripted model (T211 step 1, criteria 4 to 8).

The pure checks of what the model returns are in
`apps/api/tests/test_preferences_suggest.py`; a wrong business is also the
tenant-isolation suite's. Here: what the route answers and writes, that the
suggestion is reviewed like any other (approve, edit and approve, reject), that every
failure writes nothing but the call's row, that a business has one press at a time
(429), and that a suggestion reads only its own business's interview and suggestions."""

import asyncio
import copy
import dataclasses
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
    PreferencesOut,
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
    body: dict[str, Any] = dict.fromkeys(PreferencesOut.model_fields)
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


def a_press_is_running(salon: Salon) -> str:
    """A press of this business elsewhere: its place, as another copy would take it."""
    (place,) = salon.target.sql(
        "insert into private.limit_uses (kind, subject_id, expires_at) values "
        f"('preferences_suggest', '{salon.id}', now() + interval '120 seconds') "
        "returning id"
    )
    return place


def held(salon: Salon) -> bool:
    return salon.target.sql(
        "select count(*) from private.limit_uses "
        f"where kind = 'preferences_suggest' and subject_id = '{salon.id}'"
    ) != ["0"]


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


def offered(salon: Salon) -> list[dict[str, Any]]:
    """The suggestions (not the owner's own saves, which are rows of the same table)."""
    return [one for one in open_ones(salon) if one["source"] != "owner"]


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
            "replaces": [],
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
        assert not held(salon)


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
        running = a_press_is_running(salon)
        try:
            busy = await press(salon, ok=None)
            assert refused(busy) == (429, "preferences_suggest_busy", [])
            assert busy.headers["retry-after"] == preferences.RETRY_AFTER_SECONDS
            assert model.requests == [] and tables(salon) == before
            # The role is checked first: a reader is told 403, not that a press runs.
            viewer = Salon(http, throwaway, auth_users[1], "viewer")
            assert refused(await press(viewer, ok=None)) == (403, "forbidden", [])
        finally:
            salon.target.sql(f"delete from private.limit_uses where id = '{running}'")
        # Another business is not held up, and the slot is free again at once.
        other = Salon(http, throwaway, auth_users[0], "owner")
        interview(other, CASUAL)
        assert (await press(other)).json()["reason"] == "suggested"
        assert (await press(salon)).json()["reason"] == "suggested"
        assert not held(salon)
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
        assert not held(salon)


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


# === T227: the description, held fields, declined values ==============================

DESCRIPTION = (
    "אני רוצה מזכירה נעימה ומקצועית, שעונה בקצרה. אם לקוח מתלונן, שתעביר אותו אלינו."
)
SHORT = "שעונה בקצרה"
TONE_WORDS = "מזכירה נעימה ומקצועית"
COMPLAINT = "אם לקוח מתלונן, שתעביר אותו אלינו"
GREETING = "שלום, כאן המזכירה הדיגיטלית של מספרת דנה"
FROM_DESCRIPTION = {
    "tone_quote": TONE_WORDS,
    "tone": "נעימה ומקצועית",
    "reply_length_quote": SHORT,
    "reply_length": "short",
    "greeting": GREETING,
    "handoff_quote": COMPLAINT,
    "handoff_rules": "כשלקוח מתלונן",
}


async def describe(salon: Salon, text: str, *, ok: int | None = 200) -> httpx.Response:
    return await salon.call("POST", ROUTE, {"description": text}, ok=ok)


def decided(salon: Salon) -> list[str]:
    return salon.target.sql(
        "select status from public.proposals "
        f"where business_id = '{salon.id}' and kind = 'preferences' "
        "and status <> 'proposed' order by created_at, id"
    )


async def test_a_description_makes_one_open_suggestion_marked_as_from_it(
    throwaway: Target, auth_users: AuthUsers, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    secret = "PRIVATE-DESCRIPTION-WORDS-5532"
    text = f"{DESCRIPTION} {secret}"
    model = ScriptedLLM([answer(**FROM_DESCRIPTION)])
    async with served(throwaway, model) as http:
        salon = Salon(http, throwaway, auth_users[0], "owner")
        # No interview at all: the description alone is enough. A word the interview
        # holds must never reach the call.
        interview(salon, f"הראיון {SECRET}")
        before = tables(salon)
        made = (await describe(salon, text)).json()
        assert made["reason"] == "suggested"
        assert made["replaces"] == []
        assert made["fields"] == [
            "tone",
            "reply_length",
            "greeting",
            "topics_to_avoid",
            "handoff_rules",
        ]
        (row,) = offered(salon)
        assert (row["source"], row["status"]) == ("interview", "proposed")
        suggested = row["suggested"]
        assert suggested["tone"] == "נעימה ומקצועית"
        assert suggested["reply_length"] == "short"
        assert suggested["handoff_rules"] == "כשלקוח מתלונן"
        assert row["quote"] == f"{TONE_WORDS}\n{SHORT}\n{COMPLAINT}"
        (code,) = salon.target.sql(
            f"select source_name from public.proposals where id = '{row['id']}'"
        )
        assert code == preferences.DESCRIPTION_SOURCE
        # The greeting had no quote of hers (the model made it up): the row says so,
        # in a fixed code the screen words as "the agent's guess" (review U3).
        (place,) = salon.target.sql(
            f"select source_place from public.proposals where id = '{row['id']}'"
        )
        assert place == "inferred:greeting"
        # Nothing else changed: the preferences row (none), no Brain change row.
        assert tables(salon)[0] == before[0]
        assert salon.target.sql(
            f"select count(*) from public.proposals where business_id = '{salon.id}' "
            "and source = 'owner'"
        ) == ["0"]
        # The call read the description and not the interview.
        body = str(model.requests[0].messages[0].content)
        assert "<owner_description>" in body and secret in body
        assert "<owner_messages>" not in body and SECRET not in body
        # The description is in no log record and in no row of `llm_calls`.
        assert secret not in logged(caplog)
        assert secret not in "".join(
            salon.target.sql(
                "select t::text from public.llm_calls t "
                f"where business_id = '{salon.id}'"
            )
        )
        # An interview press after it still works, and a plain press is unchanged.
        assert calls(salon) == [f"preferences_suggest:{VERSION}:ok"]


async def test_a_description_that_is_too_short_or_too_long_is_422_and_asks_nothing(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    model = ScriptedLLM([answer(tone="חם")])
    async with served(throwaway, model) as http:
        salon = Salon(http, throwaway, auth_users[0], "owner")
        interview(salon, CASUAL)
        before = tables(salon)
        for bad in (
            "",
            "   ",
            "א",
            " ב ",
            "ג" * 2001,
            " " + "ד" * 2001,
            "שתדבר בטון\x00 חברי",  # a control character (T227 review S1)
            "טון\x1b[31m חברי",
        ):
            one = await describe(salon, bad, ok=None)
            assert refused(one)[:2] == (422, "validation_error"), bad
            assert bad.strip() not in one.text or not bad.strip()
        other = await salon.call(
            "POST", ROUTE, {"description": "שלום", "x": 1}, ok=None
        )
        assert refused(other)[:2] == (422, "validation_error")
        assert model.requests == [] and calls(salon) == []
        assert tables(salon) == before and not held(salon)
        # An empty body is the interview's press, and the button is usable again.
        assert (await salon.call("POST", ROUTE, {}, ok=200)).json()["reason"] == (
            "suggested"
        )


async def test_a_description_proposes_a_held_field_with_its_words_and_writes_nothing(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    held_tone = "טון-מוחזק-ייחודי-4471"
    model = ScriptedLLM(
        [
            answer(
                tone_quote=TONE_WORDS,
                tone="נעימה ומקצועית",
                reply_length_quote=SHORT,
                reply_length="short",
            ),
            # Inferred (no quote) for a held tone and a held length: both refused.
            answer(tone="אחר", reply_length="detailed", greeting=GREETING),
        ]
    )
    async with served(throwaway, model) as http:
        salon = Salon(http, throwaway, auth_users[0], "owner")
        await salon.call(
            "PUT",
            "/brain/preferences",
            {"tone": held_tone, "reply_length": "balanced"},
            ok=200,
        )
        before = tables(salon)
        made = (await describe(salon, DESCRIPTION)).json()
        assert made["reason"] == "suggested"
        assert made["replaces"] == ["tone", "reply_length"]
        body = str(model.requests[0].messages[0].content)
        assert "<held>\ntone, reply_length\n</held>" in body and held_tone not in body
        (row,) = offered(salon)
        assert row["suggested"]["tone"] == "נעימה ומקצועית"
        # Nothing wrote the Brain: only the owner's approval does.
        assert tables(salon)[0] == before[0]
        assert (await salon.brain())["preferences"]["tone"] == held_tone
        # Both fields are now covered by the open suggestion: a second press neither
        # asks for them nor lists them as held.
        second = (await describe(salon, DESCRIPTION)).json()
        assert "tone" not in second["fields"]
        assert "reply_length" not in second["fields"]
        again = str(model.requests[1].messages[0].content)
        assert "<held>\n(none)\n</held>" in again
        assert "tone" not in again.split("<owner_description>")[0].split("<wanted>")[1]


async def test_a_held_field_without_words_or_with_its_own_value_is_refused_by_code(
    throwaway: Target, auth_users: AuthUsers, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    model = ScriptedLLM(
        [
            answer(tone="אחר", reply_length="detailed"),
            answer(tone_quote=TONE_WORDS, tone="רשמי"),
        ]
    )
    async with served(throwaway, model) as http:
        salon = Salon(http, throwaway, auth_users[0], "owner")
        await salon.call(
            "PUT",
            "/brain/preferences",
            {"tone": "רשמי", "reply_length": "balanced"},
            ok=200,
        )
        first = (await describe(salon, DESCRIPTION)).json()
        # Only the defaults of the free fields: the held ones were not touched.
        assert "tone" not in first["fields"] and "reply_length" not in first["fields"]
        assert first["replaces"] == []
        for row in offered(salon):
            assert "tone" not in row["suggested"]
        # Same value as held, even with a verified quote: nothing to change.
        second = (await describe(salon, DESCRIPTION)).json()
        assert second["replaces"] == [] and "tone" not in second["fields"]
        planned = logged(caplog)
        assert "'tone': 'held'" in planned and "'tone': 'same_as_held'" in planned


async def test_on_the_interview_path_a_held_field_is_never_proposed(
    throwaway: Target, auth_users: AuthUsers, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    model = ScriptedLLM(
        [answer(tone_quote=HANDOFF_QUOTE, tone="חם", reply_length="short")]
    )
    async with served(throwaway, model) as http:
        salon = Salon(http, throwaway, auth_users[0], "owner")
        interview(salon, CASUAL)
        await salon.call("PUT", "/brain/preferences", {"tone": "רשמי"}, ok=200)
        made = (await press(salon)).json()
        assert "tone" not in made["fields"] and made["replaces"] == []
        assert "'tone': 'held'" in logged(caplog)
        assert "<held>\n(none)\n</held>" in str(model.requests[0].messages[0].content)


async def commit(
    salon: Salon, proposal: str, *, keep: dict[str, Any], edited: dict[str, Any]
) -> None:
    """The screen's "save the decisions": approve with the stored preferences plus the
    chosen values (the T201 edit)."""
    shown = (await waiting(salon))[proposal]
    stored = (await salon.brain())["preferences"] or {}
    body = {
        k: stored.get(k)
        for k in (
            "tone",
            "reply_length",
            "greeting",
            "topics_to_avoid",
            "handoff_rules",
        )
    }
    body["languages"] = stored.get("languages") or ["he"]
    body.update(keep)
    body.update(edited)
    await approve(
        salon,
        proposal,
        (shown["before"] or {}).get("updated_at"),
        edited=("preferences", body),
        ok=204,
    )


async def test_a_partial_commit_is_one_change_with_the_chosen_values_only(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    model = ScriptedLLM([answer(**FROM_DESCRIPTION)])
    async with served(throwaway, model) as http:
        salon = Salon(http, throwaway, auth_users[0], "owner")
        made = (await describe(salon, DESCRIPTION)).json()
        before = tables(salon)
        # Approve tone, edit reply_length, reject greeting (left out of the body).
        await commit(
            salon,
            made["suggestion_id"],
            keep={"tone": "נעימה ומקצועית", "handoff_rules": "כשלקוח מתלונן"},
            edited={"reply_length": "balanced"},
        )
        saved = (await salon.brain())["preferences"]
        assert saved["source"] == "owner"
        assert (saved["tone"], saved["reply_length"], saved["greeting"]) == (
            "נעימה ומקצועית",
            "balanced",
            None,
        )
        assert decided(salon) == ["approved"]
        # One change: the suggestion row keeps what it said and holds the whole entry
        # before and after (T201). Approving a suggestion is not in the owner's undo
        # list (`review._last_changes` reads `source = 'owner'` rows), so there is no
        # undo to test here; the Brain row before the approval was empty.
        (row,) = offered(salon)
        assert row["status"] == "approved"
        assert row["suggested"]["greeting"] == GREETING  # what was suggested stays
        assert tables(salon)[0] != before[0]  # the Brain row exists now


async def test_a_value_the_owner_rejected_is_not_pushed_again_on_either_path(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    again = answer(**FROM_DESCRIPTION, topics_to_avoid=None)
    model = ScriptedLLM([answer(**FROM_DESCRIPTION), again, again, again])
    async with served(throwaway, model) as http:
        salon = Salon(http, throwaway, auth_users[0], "owner")
        interview(salon, CASUAL)
        first = (await describe(salon, DESCRIPTION)).json()
        assert first["reason"] == "suggested"
        await salon.call("POST", f"/proposals/{first['suggestion_id']}/reject", ok=204)
        assert decided(salon) == ["rejected"]
        # The description again: the same words, the same values: nothing is pushed.
        second = (await describe(salon, DESCRIPTION)).json()
        assert second["reason"] == "nothing_to_suggest" or second["fields"] == []
        # The interview path: a declined default and a declined inferred value too.
        third = (await press(salon)).json()
        assert "greeting" not in third["fields"]
        # The declined default never returns; the handoff default is another text than
        # the real handoff that was declined, so it may come.
        assert "topics_to_avoid" not in third["fields"]
        assert third["defaults"] == ["handoff_rules"]
        for row in offered(salon):
            if row["status"] == "proposed":
                assert row["suggested"].get("greeting") != GREETING


async def test_after_a_partial_commit_the_rejected_and_edited_values_stay_declined(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    new_words = "תשובות קצרות וקולעות בבקשה"
    first = answer(**FROM_DESCRIPTION)
    repeat = answer(reply_length_quote=SHORT, reply_length="short", greeting=GREETING)
    fresh = answer(reply_length_quote=new_words, reply_length="short")
    model = ScriptedLLM([first, repeat, repeat, fresh])
    async with served(throwaway, model) as http:
        salon = Salon(http, throwaway, auth_users[0], "owner")
        interview(salon, CASUAL)
        made = (await describe(salon, DESCRIPTION)).json()
        # Reject the greeting and edit reply_length (short -> balanced).
        await commit(
            salon,
            made["suggestion_id"],
            keep={"tone": "נעימה ומקצועית", "handoff_rules": "כשלקוח מתלונן"},
            edited={"reply_length": "balanced"},
        )
        # The same description again: the greeting and the declined "short" with the
        # same words are dropped, so nothing is left to suggest.
        again = (await describe(salon, DESCRIPTION)).json()
        assert "greeting" not in again["fields"]
        assert "reply_length" not in again["fields"]
        # The interview path: the greeting is declined, the length is held.
        interview_press = (await press(salon)).json()
        assert "greeting" not in interview_press["fields"]
        assert "reply_length" not in interview_press["fields"]
        assert [o["suggested"].get("greeting") for o in offered(salon)].count(
            GREETING
        ) == 1  # the committed one
        # New words for the same value: a new ask, so it may come again (replaces).
        text = f"{DESCRIPTION} {new_words}."
        third = (await describe(salon, text)).json()
        assert third["replaces"] == ["reply_length"]


async def test_the_declined_read_sees_only_its_own_business(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    """One owner, two salons: RLS shows her both, so only the `business_id` filter of
    the declined read keeps salon B's rejected greeting out of salon A's press."""
    one = answer(greeting=GREETING)
    model = ScriptedLLM([one, one, one])
    async with served(throwaway, model) as http:
        a = Salon(http, throwaway, auth_users[0], "owner")
        b = Salon(http, throwaway, auth_users[0], "owner")
        for salon in (a, b):
            interview(salon, CASUAL)
        made = (await press(b)).json()
        await b.call("POST", f"/proposals/{made['suggestion_id']}/reject", ok=204)
        # B declined its greeting; A never did, so A still gets it.
        mine = (await press(a)).json()
        assert "greeting" in mine["fields"]
        (row,) = [o for o in offered(a) if o["status"] == "proposed"]
        assert row["suggested"]["greeting"] == GREETING
        # And B is not offered it again.
        assert "greeting" not in (await press(b)).json()["fields"]


async def test_a_description_press_is_for_owners_and_administrators_only(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    model = ScriptedLLM([answer(**FROM_DESCRIPTION)])
    async with served(throwaway, model) as http:
        mine = Salon(http, throwaway, auth_users[0], "owner")
        for role in ("operator", "viewer"):
            reader = Salon(http, throwaway, auth_users[1], role)
            one = await reader.call(
                "POST", ROUTE, {"description": DESCRIPTION}, ok=None
            )
            assert refused(one) == (403, "forbidden", [])
            assert offered(reader) == []
        url = f"/v1/businesses/{mine.id}{ROUTE}"
        body = {"description": DESCRIPTION}
        stranger = await http.post(url, json=body, headers=bearer(auth_users[1]))
        assert refused(stranger) == (404, "not_found", [])
        assert refused(await http.post(url, json=body)) == (
            401,
            "unauthenticated",
            [],
        )
        assert model.requests == [] and offered(mine) == []
        # Business B's id from A's session: 404 and nothing written.
        other = Salon(http, throwaway, auth_users[1], "owner")
        crossed = await http.post(
            f"/v1/businesses/{other.id}{ROUTE}",
            json=body,
            headers=bearer(auth_users[0]),
        )
        assert refused(crossed) == (404, "not_found", [])
        assert offered(other) == [] and model.requests == []


# --- T227 fix pass: the review's repros -----------------------------------------------


async def test_the_same_ask_quoted_with_a_longer_slice_is_still_declined(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    """Reviewer major 1: the system stores the slice the model quoted the first time;
    the same description again, with a longer slice that holds it, is the same ask."""
    text = "אני רוצה מזכירה נעימה. תענה בקצרה ולא תישמע רובוטית."
    first = answer(reply_length_quote="תענה בקצרה", reply_length="short")
    longer = answer(
        reply_length_quote="תענה בקצרה ולא תישמע רובוטית", reply_length="short"
    )
    model = ScriptedLLM([first, longer, longer])
    async with served(throwaway, model) as http:
        salon = Salon(http, throwaway, auth_users[0], "owner")
        made = (await describe(salon, text)).json()
        assert "reply_length" in made["fields"]
        (row,) = offered(salon)
        assert row["quote"] == "תענה בקצרה"  # what the system stores
        await salon.call("POST", f"/proposals/{made['suggestion_id']}/reject", ok=204)
        again = (await describe(salon, text)).json()
        assert "reply_length" not in again["fields"]
        assert all(o["status"] == "rejected" for o in offered(salon))


async def test_a_whole_reject_leaves_the_brain_rows_exactly_as_they_were(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    held_tone = "רשמי"
    model = ScriptedLLM([answer(**FROM_DESCRIPTION)])
    async with served(throwaway, model) as http:
        salon = Salon(http, throwaway, auth_users[0], "owner")
        await salon.call("PUT", "/brain/preferences", {"tone": held_tone}, ok=200)
        made = (await describe(salon, DESCRIPTION)).json()
        assert made["replaces"] == ["tone"]
        before = tables(salon)
        owner_saves = (
            f"select count(*) from public.proposals where business_id = '{salon.id}' "
            "and source = 'owner'"
        )
        saves = salon.target.sql(owner_saves)
        await salon.call("POST", f"/proposals/{made['suggestion_id']}/reject", ok=204)
        assert [o["status"] for o in offered(salon)] == ["rejected"]
        # The preferences row (its bytes, `updated_at` too) and every other table, and
        # no new Brain change: the only owner row is her own earlier save.
        assert tables(salon)[0] == before[0] and tables(salon)[2:] == before[2:]
        assert (await salon.brain())["preferences"]["tone"] == held_tone
        assert salon.target.sql(owner_saves) == saves


async def test_a_suggestion_approved_as_suggested_declines_nothing(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    """Qa Q3: only what the owner left out or changed is declined. She approved the
    tone as suggested and changed it by hand later; the same description may suggest
    that tone again (a mutation that counts every approved field as declined fails)."""
    model = ScriptedLLM([answer(**FROM_DESCRIPTION), answer(**FROM_DESCRIPTION)])
    async with served(throwaway, model) as http:
        salon = Salon(http, throwaway, auth_users[0], "owner")
        made = (await describe(salon, DESCRIPTION)).json()
        before = (await waiting(salon))[made["suggestion_id"]]["before"]
        await approve(
            salon, made["suggestion_id"], before and before["updated_at"], ok=204
        )
        assert [o["status"] for o in offered(salon)] == ["approved"]
        saved = (await salon.brain())["preferences"]
        assert saved["tone"] == "נעימה ומקצועית"
        keep = {
            k: saved.get(k)
            for k in (
                "tone",
                "reply_length",
                "greeting",
                "topics_to_avoid",
                "handoff_rules",
                "languages",
            )
        }
        await salon.call("PUT", "/brain/preferences", keep | {"tone": "אחר"}, ok=200)
        again = (await describe(salon, DESCRIPTION)).json()
        assert again["reason"] == "suggested" and again["replaces"] == ["tone"]


async def test_a_partial_commit_that_saw_an_old_brain_is_refused_and_writes_nothing(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    """Qa Q1 / reviewer minor 3: the per-field commit lays the screen's snapshot over
    the Brain, so a stale `seen` is all that keeps it from overwriting what another tab
    saved meanwhile."""
    model = ScriptedLLM([answer(**FROM_DESCRIPTION)])
    async with served(throwaway, model) as http:
        salon = Salon(http, throwaway, auth_users[0], "owner")
        await salon.call(
            "PUT", "/brain/preferences", {"topics_to_avoid": "פוליטיקה"}, ok=200
        )
        made = (await describe(salon, DESCRIPTION)).json()
        shown = (await waiting(salon))[made["suggestion_id"]]
        seen = shown["before"]["updated_at"]
        stored = (await salon.brain())["preferences"]
        # Another tab saves the topics after this screen was drawn.
        await salon.call(
            "PUT", "/brain/preferences", {"topics_to_avoid": "דת ופוליטיקה"}, ok=200
        )
        before = tables(salon)
        body = {
            "tone": "נעימה ומקצועית",
            "reply_length": "balanced",
            "greeting": None,
            "topics_to_avoid": stored["topics_to_avoid"],
            "handoff_rules": "כשלקוח מתלונן",
            "languages": ["he"],
        }
        stale = await approve(
            salon, made["suggestion_id"], seen, edited=("preferences", body)
        )
        assert refused(stale) == (409, "proposal_changed", [])
        assert tables(salon) == before
        assert (await salon.brain())["preferences"]["topics_to_avoid"] == (
            "דת ופוליטיקה"
        )
        assert [o["status"] for o in offered(salon)] == ["proposed"]  # still waiting


async def test_a_failed_description_press_logs_codes_never_the_description(
    throwaway: Target, auth_users: AuthUsers, caplog: pytest.LogCaptureFixture
) -> None:
    """Qa Q4: the provider's error carries the owner's words; neither the log nor the
    answer may."""
    secret = "PRIVATE-DESCRIPTION-WORDS-9917"
    text = f"{DESCRIPTION} {secret}"
    caplog.set_level(logging.DEBUG)
    model = ScriptedLLM([ProviderTimeout(f"slow {text}")])
    async with served(throwaway, model) as http:
        salon = Salon(http, throwaway, auth_users[0], "owner")
        failed = await describe(salon, text, ok=None)
        assert refused(failed) == (502, "model_failed", [(["model"], "model_timeout")])
        assert secret not in failed.text
        assert secret not in logged(caplog) and DESCRIPTION not in logged(caplog)
        assert "'code': 'model_timeout'" in logged(caplog)
        assert offered(salon) == []
        assert secret not in "".join(
            salon.target.sql(
                "select t::text from public.llm_calls t "
                f"where business_id = '{salon.id}'"
            )
        )


# --- T323: the business's cap on the suggestion ---------------------------------------


def spend_row(
    salon: Salon,
    cost: str,
    *,
    purpose: str = preferences.PURPOSE,
    age: str = "1 minute",
) -> None:
    """One `llm_calls` row of the business, written as the database owner."""
    salon.target.sql(
        "insert into public.llm_calls (business_id, provider, requested_model, "
        "prompt_version, purpose, input_tokens, output_tokens, cache_read_tokens, "
        "cache_creation_tokens, cost_usd, latency_ms, outcome, created_at) values "
        f"('{salon.id}', 'scripted', 'claude-haiku-5-5', 'v', '{purpose}', 0, 0, 0, 0, "
        f"{cost}, 1, 'ok', now() - interval '{age}')"
    )


def through(salon: Salon, http: httpx.AsyncClient) -> Salon:
    """The same business and user, reached through another app's client."""
    same = copy.copy(salon)
    same.http = http
    return same


def capped(target: Target, cap: float, **more: Any) -> Target:
    return dataclasses.replace(
        target,
        settings=target.settings.model_copy(
            update={"preferences_daily_cap_usd": cap, **more}
        ),
    )


async def test_a_business_at_its_suggestion_cap_gets_a_502_with_no_call_and_no_write(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    """Criterion 2 (preferences): 502 `model_failed`, type `budget_exhausted`, nothing
    asked and no suggestion row; the boundary is `>=`; just under it the press runs."""
    model = ScriptedLLM([answer(**GOOD)])
    async with served(capped(throwaway, 0.05), model) as http:
        salon = Salon(http, throwaway, auth_users[0], "owner")
        interview(salon, CASUAL, TOURISTS)
        spend_row(salon, "0.05")
        before = tables(salon)
        refused_press = await press(salon, ok=None)
        assert refused(refused_press) == (
            502,
            "model_failed",
            [(["model"], "budget_exhausted")],
        )
        assert model.requests == [] and tables(salon) == before
        assert offered(salon) == []
        assert len(calls(salon)) == 1  # the seeded row only: nothing was asked
        # The button works again once the spend leaves the window (a cap of 0.06).
    async with served(capped(throwaway, 0.06), model) as http:
        salon = through(salon, http)
        assert (await press(salon)).status_code == 200  # 0.05 < 0.06
        assert len(model.requests) == 1 and len(offered(salon)) == 1
    # A cap of 0 refuses every press that needs a model (another business: this one
    # has its suggestion now, and a press with nothing to ask needs no model).
    zero = ScriptedLLM([answer(**GOOD)])
    async with served(capped(throwaway, 0), zero) as http:
        salon = Salon(http, throwaway, auth_users[1], "owner")
        interview(salon, CASUAL, TOURISTS)
        again = await press(salon, ok=None)
        assert refused(again)[2] == [(["model"], "budget_exhausted")]
        assert zero.requests == []
        # A press that asks no model is free: no interview, nothing to ask.
        quiet = Salon(http, throwaway, auth_users[1], "owner")
        assert (await press(quiet)).json()["reason"] == "no_interview"


async def test_the_suggestion_cap_counts_only_its_own_path_business_and_window(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    """Criterion 3: another purpose, another business of the same account and a row past
    the window do not count; a shorter window (the setting) forgets what a longer one
    counts."""
    model = ScriptedLLM([answer(**GOOD), answer(**GOOD)])
    async with served(capped(throwaway, 0.05), model) as http:
        salon = Salon(http, throwaway, auth_users[0], "owner")
        sibling = Salon(http, throwaway, auth_users[0], "owner")
        interview(salon, CASUAL, TOURISTS)
        spend_row(salon, "1.00", purpose="interview_ask")
        spend_row(salon, "1.00", purpose="document_extract")
        spend_row(sibling, "1.00")
        spend_row(salon, "1.00", age="25 hours")
        assert (await press(salon)).status_code == 200
        assert len(model.requests) == 1
        # Another business, with 0.06 spent two hours ago: inside the day's window.
        late = Salon(http, throwaway, auth_users[1], "owner")
        interview(late, CASUAL, TOURISTS)
        spend_row(late, "0.06", age="2 hours")
        refused_press = await press(late, ok=None)
        assert refused(refused_press)[2] == [(["model"], "budget_exhausted")]
        assert len(model.requests) == 1
    async with served(
        capped(throwaway, 0.05, llm_spend_window_seconds=3600), model
    ) as http:
        assert (await press(through(late, http))).status_code == 200
        assert len(model.requests) == 2
