"""The setup interview's turn on a throwaway database and a scripted model (T203 step
3, criteria 7, 8 and 9, and the routes).

The model is the scripted fake (`ScriptedLLM`) through the real runner, budget and
`llm_calls` sink: each turn takes two replies, the extraction then the question.
What is pinned: a fact the owner said is recorded as theirs, with the quote, one change
each (the week one change), and undoing it gives the Brain's bytes back; a fact not
said verbatim waits as an `interview` suggestion; a hedge records nothing; an answer
changes only what it states; every failure ends the turn with a code, keeps the
owner's message, writes nothing half way and logs no text; a repeated key asks no
model; one turn at a time; the coverage of the session steers the candidates."""

import asyncio
import json
import logging
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager
from decimal import Decimal
from typing import Any

import httpx
import pytest
from aibos_api.app import create_app
from aibos_api.core.db import SessionFactory, create_engine, create_session_factory
from aibos_api.core.errors import AppError
from aibos_api.modules.brain import writes
from aibos_api.modules.brain.catalog import salon_catalog
from aibos_api.modules.brain.models import EntryKind
from aibos_api.modules.brain.service import DuplicateEntry
from aibos_api.modules.llm import (
    AuthenticationFailed,
    Broken,
    Budget,
    BudgetExceeded,
    LLMError,
    LLMRequest,
    ProviderOverloaded,
    Reply,
    ScriptedLLM,
    SpendCap,
    scripted_reply,
)
from aibos_api.modules.onboarding import chapters
from aibos_api.modules.onboarding.events import InterviewRecorded
from aibos_api.modules.onboarding.interview import run_turn
from aibos_api.modules.onboarding.messages import (
    Ending,
    InterviewTurn,
    append_ending,
    begin_turn,
)
from aibos_api.modules.onboarding.prompts import (
    ASK_VERSION,
    EXTRACT_VERSION,
    TOPICS,
    PanelOut,
)
from aibos_api.modules.proposals import owner

from tests.integration.test_brain import scope, sessions
from tests.integration.test_brain_routes import Salon, http, refused, salon
from tests.integration.test_businesses import AuthUsers, Target, bearer, throwaway
from tests.integration.test_owner_changes import compiled
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["http", "salon", "sessions", "throwaway"]

pytestmark = pytest.mark.anyio

DB_PREFIX = "t203i_"
MESSAGES = "/onboarding/messages"
WEEK = "א׳–ה׳ 9–19, ו׳ 9–13"
DAYS = ("sunday", "monday", "tuesday", "wednesday", "thursday")
SECRET = "PRIVATE-EXCEPTION-TEXT"
BRAIN_TABLES = (
    "business_locations",
    "business_hours",
    "services",
    "employees",
    "policies",
    "faqs",
    "preferences",
)


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    """A fresh database `t203i_*` with every migration applied; dropped at the end."""
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


# --- what the scripted model says -----------------------------------------------------


def fact(kind: str, quote: str, **fields: str) -> dict[str, Any]:
    return {
        "kind": kind,
        "fields": [{"name": k, "value": v} for k, v in fields.items()],
        "quote": quote,
        "hedged": False,
    }


def extracted(
    facts: list[dict[str, Any]] | None = None,
    nones: list[dict[str, Any]] | None = None,
    dates: list[dict[str, Any]] | None = None,
    extras: list[dict[str, Any]] | None = None,
) -> Any:
    body = {
        "facts": facts or [],
        "nones": nones or [],
        "dates": dates or [],
        "extras": extras or [],
    }
    return scripted_reply(json.dumps(body, ensure_ascii=False))


def asked(
    asks: str = "location.city",
    text: str = "באיזו עיר נמצא הסלון?",
    panel: Any = None,
) -> Any:
    body = {"asks": asks, "text": text, "panel": panel}
    return scripted_reply(json.dumps(body, ensure_ascii=False))


PRICE = "תספורת נשים 120 ש״ח"
PRICE_FACT = fact(
    "service",
    "תספורת נשים 120",
    name="תספורת נשים",
    price_kind="fixed",
    price_amount="120",
)
WEEK_FACTS = [
    fact("hours", "א׳–ה׳ 9–19", weekday=d, opens_at="9", closes_at="19") for d in DAYS
] + [fact("hours", "ו׳ 9–13", weekday="friday", opens_at="9", closes_at="13")]
DEPOSIT_FACT = fact("policy", "אין מקדמה", topic="deposit", statement="אין מקדמה")
NO_SITE = {
    "kind": "location",
    "field": "website",
    "entry_name": None,
    "quote": "אין לנו אתר",
    "hedged": False,
}


def with_cap(kw: dict[str, Any]) -> dict[str, Any]:
    """A test's `daily_cap_usd=` as the turn's cap (`SpendCap`) over the default window:
    the turn takes the settings' cap and window, never a default of its own (T323); a
    test that gives none runs with no cap, said out loud."""
    made = dict(kw)
    cost = made.pop("daily_cap_usd", None)
    made["cap"] = made.get("cap", None if cost is None else SpendCap(cost, 86400))
    return made


class Rig:
    """One salon, its owner's scope, and the scripted model."""

    def __init__(self, salon: Salon, sessions: SessionFactory) -> None:
        self.salon, self.sessions = salon, sessions
        self.model = ScriptedLLM()

    def scope(self, user: uuid.UUID | None = None) -> Any:
        who = user or self.salon.user.id
        return lambda: scope(self.sessions, who)

    async def begin(self) -> None:
        """The setup, in `discovery`: started, and the sources step answered (nothing
        to read) as the owner's button does (T223). The interview asks nothing in
        `sources`, and its turn never writes `has_sources`."""
        state = self.salon.target.sql(
            "select state from public.onboarding_sessions "
            f"where business_id = '{self.salon.id}'"
        )
        if not state:
            await self.salon.call("POST", "/onboarding/session", ok=200)
        if state in ([], ["sources"]):
            body = {"has_sources": False}
            await self.salon.call("POST", "/onboarding/session/sources", body, ok=200)

    async def chapter(self, chapter: str, **columns: str) -> None:
        """Put the session in `chapter` (and the state that goes with it), as a move
        would: the interview asks what the chapter asks (T224)."""
        await self.begin()
        state = {"sources": "sources", "review": "review", "ready": "ready"}
        self.salon.target.sql(
            "update public.onboarding_sessions set "
            f"chapter = '{chapter}', state = '{state.get(chapter, 'discovery')}'"
            + "".join(f", {k} = {v}" for k, v in columns.items())
            + f" where business_id = '{self.salon.id}'"
        )

    async def turn(
        self, text: str, *script: Any, key: uuid.UUID | None = None, **kw: Any
    ) -> InterviewTurn:
        for item in script:
            self.model.add(item)
        await self.begin()
        return await run_turn(
            self.scope(),
            self.model,
            self.salon.id,
            key or uuid.uuid4(),
            text,
            **with_cap(kw),
        )

    def brain_rows(self) -> list[list[str]]:
        return [self.salon.rows(t) for t in BRAIN_TABLES]

    def proposals(self) -> list[dict[str, Any]]:
        return [
            json.loads(row)
            for row in self.salon.target.sql(
                "select json_build_object('source', source, 'status', status, 'kind', "
                "kind, 'change_id', change_id, 'quote', quote) from public.proposals "
                f"where business_id = '{self.salon.id}' order by created_at, id"
            )
        ]

    def messages(self) -> list[str]:
        return self.salon.target.sql(
            "select kind || '|' || coalesce(body, '') || '|' || "
            "coalesce(failure_code, '') from public.onboarding_messages "
            f"where business_id = '{self.salon.id}' order by seq"
        )


@pytest.fixture
def rig(salon: Salon, sessions: SessionFactory) -> Rig:
    return Rig(salon, sessions)


# --- criterion 7: said, inferred, hedged; undo ----------------------------------------


async def test_what_the_owner_said_is_theirs_with_the_quote_and_each_undo_restores(
    rig: Rig,
) -> None:
    salon = rig.salon
    bytes_before: list[str] = []
    turns: list[InterviewTurn] = []
    for text, extraction in (
        (PRICE, extracted([PRICE_FACT])),
        (WEEK, extracted(WEEK_FACTS)),
        ("אין מקדמה", extracted([DEPOSIT_FACT])),
        (
            "אין לנו אתר",
            extracted(nones=[NO_SITE]),
        ),
    ):
        bytes_before.append(await compiled(salon, rig.sessions))
        turns.append(await rig.turn(text, extraction, asked()))
    assert [t.state for t in turns] == ["replied"] * 4, [t.failure_code for t in turns]
    price, _, deposit, website = turns
    # One change each, the week included; every row the owner's, with its words.
    assert [len({c.change_id for c in t.changes}) for t in turns] == [1, 1, 1, 0]
    assert [len(t.changes) for t in turns] == [1, 6, 1, 0]
    rows = rig.proposals()
    assert {(r["source"], r["status"]) for r in rows} == {("owner", "approved")}
    assert [r["quote"] for r in rows] == [
        "תספורת נשים 120",
        *["א׳–ה׳ 9–19"] * 5,
        "ו׳ 9–13",
        "אין מקדמה",
    ]
    (haircut,) = price.changes
    assert haircut.after is not None and haircut.quote == "תספורת נשים 120"
    assert (haircut.after["name"], haircut.after["price_amount"]) == (
        "תספורת נשים",
        "120.00",
    )
    assert haircut.after["source"] == "owner"
    (policy,) = deposit.changes
    assert policy.after is not None
    assert (policy.after["topic"], policy.after["statement"]) == (
        "deposit",
        "אין מקדמה",
    )
    (none,) = website.nones
    assert (none.kind, none.field, none.quote) == ("location", "website", "אין לנו אתר")
    # The reply says nothing of it: the echo is the rows (decision 3).
    assert price.reply == "באיזו עיר נמצא הסלון?"
    events = [e[0] for e in salon.events()]
    assert events.count("brain_entry.created") == 8
    # `has_sources` is the sources step's: the turn that says "no site" never writes it.
    assert (
        "brain_none.recorded" in events and events.count("onboarding.sources_said") == 1
    )
    assert salon.target.sql(
        f"select has_sources from public.onboarding_sessions "
        f"where business_id = '{salon.id}'"
    ) == ["f"]
    # Undo, newest first, over HTTP: each gives the bytes from before its turn.
    gone = await salon.call("POST", f"/brain/nones/{none.id}/undo")
    assert gone.status_code == 204, gone.text
    assert salon.rows("brain_nones") == []
    again = await salon.call("POST", f"/brain/nones/{none.id}/undo")
    assert refused(again) == (404, "not_found", [])
    for turn, before in zip(
        reversed(turns[:3]), reversed(bytes_before[:3]), strict=True
    ):
        change = turn.changes[0].change_id
        undone = await salon.call("POST", f"/brain/changes/{change}/undo")
        assert undone.status_code == 204, undone.text
        assert await compiled(salon, rig.sessions) == before
    assert rig.brain_rows() == [[] for _ in BRAIN_TABLES]
    # The chat reads what was recorded, and that it was undone, from the rows.
    view = (await salon.call("GET", MESSAGES, ok=200)).json()
    assert [t["state"] for t in view["turns"]] == ["replied"] * 4
    assert all(c["undone"] for t in view["turns"] for c in t["changes"])
    assert view["turns"][3]["nones"][0]["undone"] is True
    assert view["running"] is False


async def test_a_fact_not_said_verbatim_waits_and_a_hedge_records_nothing(
    rig: Rig,
) -> None:
    inferred = fact(
        "service",
        "תספורת נשים מאה עשרים",  # not the owner's words
        name="תספורת נשים",
        price_kind="fixed",
        price_amount="120",
    )
    one = await rig.turn(PRICE, extracted([inferred]), asked())
    assert one.state == "replied" and one.changes == [] and one.suggestions == 1
    (row,) = rig.proposals()
    assert (row["source"], row["status"], row["quote"]) == (
        "interview",
        "proposed",
        PRICE,  # the owner's whole message, never the model's words
    )
    assert rig.salon.rows("services") == []


async def test_a_hedge_records_nothing_not_even_a_suggestion(rig: Rig) -> None:
    """On a salon of its own (QA M1): the quote the model rewrote is not in the
    message, so the whole message is read, and its doubt drops the fact."""
    hedged = await rig.turn("נראה לי שתספורת 120", extracted([PRICE_FACT]), asked())
    assert hedged.state == "replied"
    assert (hedged.changes, hedged.nones, hedged.suggestions) == ([], [], 0)
    assert rig.proposals() == [] and rig.salon.rows("services") == []
    # What was not recorded is not told to the question: it never asks to repeat.
    assert "not recorded" not in str(rig.model.requests[-1].messages[0].content)


async def test_a_said_fact_that_is_not_a_whole_entry_yet_waits_as_a_suggestion(
    rig: Rig,
) -> None:
    """A phone before the city: valid, said, but the location needs a city."""
    phone = fact("location", "03-0000000", phone="03-0000000")
    turn = await rig.turn("הטלפון 03-0000000", extracted([phone]), asked())
    assert (turn.changes, turn.suggestions, turn.refused) == ([], 1, 0)
    assert rig.salon.rows("business_locations") == []


# --- criterion 8: an answer changes only what it states ---------------------------


async def test_a_stated_price_keeps_the_rest_and_a_stated_friday_keeps_sunday(
    rig: Rig,
) -> None:
    salon = rig.salon
    salon.target.sql(
        "insert into public.services (business_id, name, description, price_kind, "
        f"price_amount, duration_minutes) values ('{salon.id}', 'פן', 'כולל חפיפה', "
        "'fixed', 80, 45); insert into public.business_hours (business_id, weekday, "
        f"opens_at, closes_at, note) values ('{salon.id}', 0, '10:00', '18:00', "
        f"'חניה ברחוב'), ('{salon.id}', 5, '08:00', '12:00', 'ערב חג')"
    )
    price = fact("service", "פן 90", name="פן", price_kind="from", price_amount="90")
    friday = fact("hours", "ו׳ 9–13", weekday="friday", opens_at="9", closes_at="13")
    turn = await rig.turn("פן 90, ו׳ 9–13", extracted([price, friday]), asked())
    assert turn.state == "replied"
    brain = await salon.brain()
    (blow_dry,) = brain["services"]
    assert (blow_dry["price_kind"], blow_dry["price_amount"]) == ("from", "90.00")
    assert (blow_dry["description"], blow_dry["duration_minutes"]) == (
        "כולל חפיפה",
        45,
    )
    sunday, fri = brain["hours"]
    assert (sunday["opens_at"], sunday["closes_at"], sunday["note"]) == (
        "10:00",
        "18:00",
        "חניה ברחוב",
    )
    assert (fri["opens_at"], fri["closes_at"], fri["note"]) == (
        "09:00",
        "13:00",
        "ערב חג",
    )
    assert {c.kind for c in turn.changes} == {"service", "hours"}
    assert len({c.change_id for c in turn.changes}) == 2  # the week, the service


# --- criterion 9: failures ------------------------------------------------------------


@pytest.mark.parametrize(
    ("script", "code"),
    [
        ([scripted_reply("not json")], "model_invalid_output"),
        ([ProviderOverloaded("overloaded " + SECRET)], "model_overloaded"),
        ([AuthenticationFailed("no key " + SECRET)], "model_unavailable"),
        ([LLMError(SECRET)], "model_error"),
    ],
    ids=["invalid", "provider", "no_key", "error"],
)
async def test_a_failed_extraction_ends_with_a_code_and_keeps_the_message_no_text(
    rig: Rig, caplog: pytest.LogCaptureFixture, script: list[Any], code: str
) -> None:
    caplog.set_level(logging.DEBUG)
    heard = Heard()
    turn = await rig.turn(PRICE, *script, sink=heard)
    assert (turn.state, turn.failure_code, turn.reply) == ("failed", code, None)
    assert heard.order == []  # nothing was recorded: no `recorded` event (T224)
    assert rig.messages() == [f"owner_message|{PRICE}|", f"turn_failed||{code}"]
    logged = "\n".join(r.getMessage() + str(r.__dict__) for r in caplog.records)
    assert SECRET not in logged and PRICE not in logged
    assert rig.brain_rows() == [[] for _ in BRAIN_TABLES]
    # The interview is free again.
    after = await rig.turn("שלום", extracted(), asked())
    assert after.state == "replied"


class Heard:
    def __init__(self, probe: Callable[[], Any] | None = None) -> None:
        self.texts: list[str] = []
        self.counts: list[InterviewRecorded] = []
        self.order: list[str] = []  # "recorded" and "partial", as they came
        # What `probe` read at the moment `recorded` was called (the database then).
        self.probe = probe
        self.at_recorded: list[Any] = []

    async def partial(self, text: str) -> None:
        self.texts.append(text)
        self.order.append("partial")

    async def recorded(self, counts: InterviewRecorded) -> None:
        self.counts.append(counts)
        self.order.append("recorded")
        if self.probe is not None:
            self.at_recorded.append(self.probe())


@pytest.mark.parametrize(
    ("question", "code"),
    [
        (asked(text="תודה, קיבלנו את המחיר. באיזו עיר נמצא הסלון?"), "claims_a_record"),
        (asked(text="באיזו עיר אתם? ומה הטלפון?"), "two_questions"),
        (asked(text="   "), "empty"),
        (asked(text="תודה לכם."), "no_question"),  # the first eval run
        (scripted_reply('{"asks": "location.city"'), "model_invalid_output"),
        (ProviderOverloaded("overloaded " + SECRET), "model_overloaded"),
        (BudgetExceeded("budget " + SECRET), "budget_exhausted"),
        (Broken("מה הטלפון", ProviderOverloaded(SECRET)), "model_overloaded"),
    ],
    ids=["claim", "two", "empty", "none", "schema", "provider", "budget", "cut"],
)
async def test_a_refused_question_falls_back_and_keeps_the_answer(
    rig: Rig, caplog: pytest.LogCaptureFixture, question: Any, code: str
) -> None:
    """The answer is in, so the turn replies: no model text stored, none of a refused
    one streamed, `asked` the first candidate, and the fallback's code."""
    caplog.set_level(logging.DEBUG)
    heard = Heard()
    turn = await rig.turn(PRICE, extracted([PRICE_FACT]), question, sink=heard)
    assert (turn.state, turn.reply, turn.fallback) == ("replied", None, code)
    # The first candidate of the chapter: a price said in the business chapter is
    # recorded, but not followed up there (T224: the chapter keeps to itself).
    assert turn.asked == "location.city"
    assert turn.failure_code is None and len(turn.changes) == 1
    assert rig.salon.rows("services") != []
    assert rig.messages() == [f"owner_message|{PRICE}|", "reply||"]
    assert not any("קיבלנו" in t or t.count("?") > 1 for t in heard.texts)
    # The answer is in, so it was told once, whatever became of the question.
    assert [(r.changes, r.nones, r.suggestions) for r in heard.counts] == [(1, 0, 0)]
    logged = "\n".join(r.getMessage() + str(r.__dict__) for r in caplog.records)
    assert SECRET not in logged and PRICE not in logged and "קיבלנו" not in logged
    view = (await rig.salon.call("GET", MESSAGES, ok=200)).json()
    assert view["turns"][0]["fallback"] == code and view["turns"][0]["reply"] is None


async def test_a_question_past_the_deadline_falls_back_and_keeps_the_answer(
    rig: Rig,
) -> None:
    script = rig.model._script
    send = script.send

    async def slow(request: Any, model: str) -> Any:
        if request.purpose == "interview_ask":
            await asyncio.sleep(5)
        return await send(request, model)

    script.send = slow  # type: ignore[method-assign]
    turn = await rig.turn(PRICE, extracted([PRICE_FACT]), asked(), deadline_seconds=0.5)
    assert (turn.state, turn.fallback, turn.reply) == ("replied", "turn_timeout", None)
    assert len(turn.changes) == 1


async def test_the_deadline_and_the_budget_end_the_turn_with_their_codes(
    rig: Rig, salon: Salon
) -> None:
    late = await rig.turn(PRICE, extracted([PRICE_FACT]), asked(), deadline_seconds=0)
    assert (late.state, late.failure_code) == ("failed", "turn_timeout")
    rig.model = ScriptedLLM(
        [extracted([PRICE_FACT]), asked()], budget=Budget(Decimal("0.0000001"))
    )
    poor = await rig.turn(PRICE)
    assert (poor.state, poor.failure_code) == ("failed", "budget_exhausted")
    assert salon.rows("services") == []


async def test_a_write_that_fails_half_way_writes_nothing(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The price is written, then the none fails with a bug: the one transaction rolls
    back, so neither is kept, and the turn ends with a code."""

    async def broken(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError(SECRET)

    monkeypatch.setattr(owner, "say_none", broken)
    before = rig.brain_rows(), rig.proposals(), rig.salon.events()
    turn = await rig.turn(
        f"{PRICE}. אין לנו אתר", extracted([PRICE_FACT], [NO_SITE]), asked()
    )
    assert (turn.state, turn.failure_code) == ("failed", "internal_error")
    assert (turn.changes, turn.nones) == ([], [])
    assert (rig.brain_rows(), rig.proposals()) == before[:2]
    assert [e[0] for e in rig.salon.events()] == [
        "onboarding.started",
        "onboarding.sources_said",
        "onboarding.state_moved",
    ]


async def test_a_refused_fact_is_counted_and_the_turn_still_replies(rig: Rig) -> None:
    bad = fact("policy", "ביטול", topic="refund_everything", statement="ביטול")
    late = fact("hours", "בשני", weekday="monday", opens_at="25:00")
    turn = await rig.turn("ביטול. בשני", extracted([bad, late, DEPOSIT_FACT]), asked())
    assert turn.state == "replied" and turn.refused >= 1
    assert turn.changes == [] and rig.salon.rows("policies") == []


async def test_recorded_comes_once_after_the_write_and_before_the_first_partial(
    rig: Rig,
) -> None:
    """T224: the counts the page shows as "רשמתי N פרטים", the same as the ending's."""
    heard = Heard(probe=lambda: rig.salon.rows("services"))
    turn = await rig.turn(
        PRICE + ". אין לנו אתר",
        extracted([PRICE_FACT], [NO_SITE]),
        asked(text="באיזו עיר נמצא הסלון?"),
        sink=heard,
    )
    assert turn.state == "replied"
    assert len(heard.counts) == 1
    (counts,) = heard.counts
    assert counts.changes == len(turn.changes) == 1
    assert counts.nones == len(turn.nones) and counts.refused == turn.refused
    assert counts.suggestions == turn.suggestions
    assert heard.order[0] == "recorded" and "partial" in heard.order
    assert heard.order.count("recorded") == 1
    # Told after the commit: the rows were there at the moment of the call, not only
    # after the turn.
    assert len(heard.at_recorded) == 1 and heard.at_recorded[0] != []


async def test_nothing_is_recorded_to_the_page_when_the_write_fails_or_is_late(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T224 (review Q1): the count comes only from a write that committed. A write that
    breaks, and one that is past the turn's time, tell the page nothing."""

    async def broken(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError(SECRET)

    with monkeypatch.context() as patch:
        patch.setattr(owner, "say_none", broken)
        heard = Heard()
        failed = await rig.turn(
            f"{PRICE}. אין לנו אתר",
            extracted([PRICE_FACT], [NO_SITE]),
            asked(),
            sink=heard,
        )
    assert failed.state == "failed"
    assert (heard.counts, heard.order) == ([], [])
    late_heard = Heard()
    late = await rig.turn(
        "עוד", extracted([PRICE_FACT]), asked(), deadline_seconds=0, sink=late_heard
    )
    assert late.state == "failed"
    assert (late_heard.counts, late_heard.order) == ([], [])


async def test_a_turn_that_records_nothing_still_says_so_once(rig: Rig) -> None:
    heard = Heard()
    await rig.turn("שלום", extracted(), asked(), sink=heard)
    assert [(r.changes, r.nones, r.suggestions, r.refused) for r in heard.counts] == [
        (0, 0, 0, 0)
    ]
    assert heard.order[0] == "recorded"


async def test_a_pick_outside_the_candidates_falls_back_to_the_first(rig: Rig) -> None:
    """Code m1: the model's words are never shown under another requirement's id."""
    heard = Heard()
    turn = await rig.turn(
        "היי", extracted(), asked(asks="policies.pets", text="יש חיות?"), sink=heard
    )
    assert (turn.reply, turn.fallback) == (None, "off_list")
    assert turn.asked == "location.city"
    assert heard.texts == []
    asked_request = rig.model.requests[-1]
    body = asked_request.messages[0].content
    assert isinstance(body, str) and "- location.city:" in body


async def test_a_repeated_key_returns_the_stored_turn_and_asks_no_model(
    rig: Rig,
) -> None:
    key = uuid.uuid4()
    first = await rig.turn(PRICE, extracted([PRICE_FACT]), asked(), key=key)
    calls = len(rig.model.requests)
    again = await rig.turn(PRICE, key=key)
    assert again == first and len(rig.model.requests) == calls


async def test_a_turn_has_the_time_it_ended_and_the_turns_are_in_that_order(
    rig: Rig,
) -> None:
    """T207: the setup chat puts a document's reading among the turns by time, so a
    turn says when it ended (a stored one; one made up in memory after a failure has
    none)."""
    await rig.turn(PRICE, extracted([PRICE_FACT]), asked())
    await rig.turn("עוד", extracted(), asked())
    turns = (await rig.salon.call("GET", MESSAGES, ok=200)).json()["turns"]
    times = [turn["at"] for turn in turns]
    assert len(times) == 2 and all(times)
    assert times == sorted(times)


async def test_a_reply_keeps_the_accepted_panel_and_the_code_and_a_page_reads_it_back(
    rig: Rig,
) -> None:
    """T225 step 1: the ending stores the panel code accepted (and why something was
    dropped) on the reply row; the turn as stored, and the chat as a page reads it, have
    the panel; a reply with none has none; nothing but the code of a drop is stored."""
    await rig.begin()
    panel = PanelOut(kind="multi", extra_options=["פייפאל"])
    ends = []
    for text, ending in (
        (
            "אחד",
            Ending(
                body="איך משלמים?",
                asked="policies.payment_methods",
                panel=panel,
                panel_dropped="option_dropped",
            ),
        ),
        ("שניים", Ending(body="עיר?", asked="location.city")),
        ("שלושה", Ending(fallback="off_list", asked="location.city")),
    ):
        async with rig.scope()() as session:
            begun = await begin_turn(session, rig.salon.id, uuid.uuid4(), text)
        ends.append(await append_ending(rig.scope(), begun, ending))
    assert [t.panel for t in ends] == [panel, None, None]
    view = (await rig.salon.call("GET", MESSAGES, ok=200)).json()
    assert [t["panel"] for t in view["turns"]] == [
        {"kind": "multi", "extra_options": ["פייפאל"]},
        None,
        None,
    ]
    assert rig.salon.target.sql(
        "select coalesce(panel_dropped, '-') from public.onboarding_messages "
        f"where business_id = '{rig.salon.id}' and kind = 'reply' order by seq"
    ) == ["option_dropped", "-", "-"]


async def test_one_turn_at_a_time(rig: Rig) -> None:
    async with rig.scope()() as session:
        await begin_turn(session, rig.salon.id, uuid.uuid4(), PRICE)
    with pytest.raises(AppError) as busy:
        async with rig.scope()() as session:
            await begin_turn(session, rig.salon.id, uuid.uuid4(), "עוד")
    assert (busy.value.status_code, busy.value.code) == (409, "turn_in_progress")
    assert len(rig.messages()) == 1


# --- the coverage steers the question (the qa note of step 1) -------------------------


def candidates_sent(rig: Rig) -> list[str]:
    body = rig.model.requests[-1].messages[0].content
    assert isinstance(body, str)
    block = body.split("<candidates>\n")[1].split("\n</candidates>")[0]
    return [line[2:].split(":")[0] for line in block.splitlines()]


async def test_the_candidates_are_the_chapters_and_a_skipped_one_is_not_among_them(
    rig: Rig,
) -> None:
    salon = rig.salon
    await rig.turn("היי", extracted(), asked())
    business = candidates_sent(rig)
    assert business[0] == "location.city"
    assert all(c.startswith("location.") for c in business)  # only the chapter's
    assert "setup.sources" not in business
    # A website or files change the order of the chapters, not the questions in one.
    salon.target.sql(
        "update public.onboarding_sessions set has_sources = true, "
        f"skipped = array['location.city'] where business_id = '{salon.id}'"
    )
    await rig.turn("אוקיי", extracted(), asked())
    held = candidates_sent(rig)
    assert held[0] == "location.phone" and "location.city" not in held
    # Put off: asked again only in `later`.
    await rig.chapter("later")
    await rig.turn("עוד", extracted(), asked())
    assert candidates_sent(rig) == ["location.city"]


async def test_a_service_just_named_is_followed_up_with_its_price(rig: Rig) -> None:
    """The first eval run asked Sunday's hours after an add-on was named without a
    price: the group the answer touched now comes first."""
    await rig.chapter("services")
    await rig.turn("היי", extracted(), asked(asks="services.any", text="מה אתם עושים?"))
    assert candidates_sent(rig)[0] == "services.any"
    mask = fact("service", "תוספת של מסכה לשיער", name="מסכה לשיער")
    turn = await rig.turn(
        "יש לנו גם תוספת של מסכה לשיער אחרי הצבע",
        extracted([mask]),
        asked(asks="services.prices", text="כמה עולה המסכה לשיער?"),
    )
    assert len(turn.changes) == 1
    assert candidates_sent(rig)[:2] == ["services.prices", "services.durations"]
    assert turn.asked == "services.prices"


async def test_a_chapter_with_nothing_left_makes_no_ask_call_and_no_text(
    rig: Rig,
) -> None:
    """D3 (T224): the answer is recorded, the reply has no text and the fallback
    `chapter_done`, and the model is asked once (the extraction), never a question."""
    await rig.chapter("review")
    heard = Heard()
    turn = await rig.turn("שלום", extracted(), sink=heard)
    assert (turn.state, turn.reply, turn.asked) == ("replied", None, None)
    assert turn.fallback == "chapter_done"
    assert [r.purpose for r in rig.model.requests] == ["interview_extract"]
    assert heard.texts == [] and heard.order == ["recorded"]
    assert rig.messages() == ["owner_message|שלום|", "reply||"]


async def test_the_last_question_of_a_chapter_is_the_only_candidate_then_none_is_asked(
    rig: Rig,
) -> None:
    await rig.chapter("business", skipped="array[]::text[]")
    rig.salon.target.sql(
        "insert into public.business_locations (business_id, city, phone, street, "
        "website, email, source) values "
        f"('{rig.salon.id}', 'חיפה', '04-0000000', 'הרצל 1', 'https://a.example', "
        "'a@a.example', 'owner')"
    )
    first = await rig.turn(
        "היי", extracted(), asked(asks="location.arrival_notes", text="איך מגיעים?")
    )
    assert candidates_sent(rig) == ["location.arrival_notes"]  # one left gives one
    assert first.asked == "location.arrival_notes"
    notes = fact("location", "חניה ברחוב", arrival_notes="חניה ברחוב")
    done = await rig.turn("חניה ברחוב", extracted([notes]))
    assert (done.reply, done.asked, done.fallback) == (None, None, "chapter_done")
    assert len(rig.model.requests) == 3  # two extractions and the one question


# --- answer panels (T225 criteria 4 and 5) --------------------------------------------

PAYMENT = "policies.payment_methods"


async def ask_only(rig: Rig, requirement: str) -> None:
    """The chapter of `requirement`, with every other requirement of it put off: it is
    the one candidate, so the model's question is about it."""
    chapter = chapters.chapter_of(requirement)
    assert chapter is not None
    others = [
        r.id
        for r in salon_catalog().requirements
        if r.id != requirement and chapters.chapter_of(r.id) == chapter
    ]
    await rig.chapter(
        chapter.value, skipped="array[" + ",".join(f"'{r}'" for r in others) + "]"
    )


def panel_row(rig: Rig) -> list[str]:
    """The newest reply row's stored panel and drop code."""
    return rig.salon.target.sql(
        "select coalesce(panel::text, '-') || '|' || coalesce(panel_dropped, '-') "
        f"from public.onboarding_messages where business_id = '{rig.salon.id}' "
        "and kind = 'reply' order by seq desc limit 1"
    )


def multi(*extras: str, kind: str = "multi") -> dict[str, Any]:
    return {"kind": kind, "extra_options": list(extras)}


async def test_the_accepted_panel_is_stored_sent_in_done_and_drawn_from_the_row(
    rig: Rig, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    await ask_only(rig, PAYMENT)
    turn = await rig.turn(
        "היי",
        extracted(),
        asked(
            PAYMENT, "איך משלמים?", multi("פייפאל", "פרסם עכשיו", "ביט 50", "אפל פיי")
        ),
    )
    assert turn.state == "replied" and turn.reply == "איך משלמים?"
    assert turn.panel is not None
    assert (turn.panel.kind, turn.panel.extra_options) == (
        "multi",
        ["פייפאל", "אפל פיי"],
    )
    assert panel_row(rig) == [
        '{"kind": "multi", "extra_options": ["פייפאל", "אפל פיי"]}|option_dropped'
    ]
    view = (await rig.salon.call("GET", MESSAGES, ok=200)).json()
    assert view["turns"][0]["panel"] == {
        "kind": "multi",
        "extra_options": ["פייפאל", "אפל פיי"],
    }
    open_panel = view["open_question"]["panel"]
    assert open_panel["kind"] == "multi"
    assert open_panel["extra_options"] == ["פייפאל", "אפל פיי"]
    assert [o["id"] for o in open_panel["options"]] == [
        "cash",
        "credit",
        "bit",
        "paybox",
        "transfer",
    ]
    # The log says the code, the requirement and how many went; never an option.
    logged = [r for r in caplog.records if "panel" in r.getMessage()]
    assert len(logged) == 1
    fields = logged[0].__dict__["fields"]
    assert (fields["code"], fields["requirement"], fields["count"]) == (
        "option_dropped",
        PAYMENT,
        2,
    )
    everything = "\n".join(r.getMessage() + str(r.__dict__) for r in caplog.records)
    assert not any(w in everything for w in ("פייפאל", "פרסם עכשיו", "אפל פיי"))


@pytest.mark.parametrize(
    ("asks", "panel", "code"),
    [
        ("location.city", multi(kind="choice"), "no_panel"),
        (PAYMENT, multi(kind="choice"), "wrong_kind"),
        ("policies.deposit", multi("ביט"), "wrong_kind"),
        ("policies.deposit", multi("ביט", kind="choice_detail"), "extras_not_allowed"),
    ],
    ids=["no_panel_for_city", "wrong_kind", "wrong_kind_first", "extras_not_allowed"],
)
async def test_a_panel_code_refuses_is_dropped_with_its_code_and_the_question_stays(
    rig: Rig, asks: str, panel: dict[str, Any], code: str
) -> None:
    await ask_only(rig, asks)
    turn = await rig.turn("היי", extracted(), asked(asks, "מה?", panel))
    assert turn.state == "replied" and turn.reply == "מה?"
    assert turn.panel is None and turn.fallback is None
    assert panel_row(rig) == [f"-|{code}"]


BAD_SHAPES: dict[str, Any] = {
    "extra_options_missing": {"kind": "multi"},
    "extra_options_null": {"kind": "multi", "extra_options": None},
    "extra_options_a_string": {"kind": "multi", "extra_options": "ביט"},
    "an_extra_a_number": {"kind": "multi", "extra_options": [1]},
    "kind_a_number": {"kind": 3, "extra_options": []},
    "an_extra_key": {"kind": "multi", "extra_options": [], "label": "x"},
    "a_string": "multi",
    "a_list": ["multi"],
    "empty": {},
}


@pytest.mark.parametrize("shape", list(BAD_SHAPES.values()), ids=list(BAD_SHAPES))
async def test_a_panel_of_the_wrong_shape_loses_only_the_panel_with_the_code_malformed(
    rig: Rig, shape: Any
) -> None:
    """Spec 5.2: a bad panel never fails the whole output; the question stays."""
    await ask_only(rig, PAYMENT)
    turn = await rig.turn("היי", extracted(), asked(PAYMENT, "איך משלמים?", shape))
    assert turn.state == "replied" and turn.reply == "איך משלמים?"
    assert turn.panel is None and turn.fallback is None and turn.asked == PAYMENT
    assert panel_row(rig) == ["-|malformed"]
    assert (await open_question(rig))["text"] == "איך משלמים?"
    assert (await open_question(rig))["panel"] is None


async def test_a_panel_the_model_turned_off_is_none_with_no_code_and_none_is_drawn(
    rig: Rig,
) -> None:
    await ask_only(rig, PAYMENT)
    turn = await rig.turn("היי", extracted(), asked(PAYMENT, "איך משלמים?", None))
    assert turn.panel is None
    assert panel_row(rig) == ["-|-"]
    assert await open_question(rig) == {
        "requirement": PAYMENT,
        "text": "איך משלמים?",
        "panel": None,
    }


async def test_the_kind_is_taken_without_regard_to_case_and_stored_as_the_catalog_s(
    rig: Rig,
) -> None:
    await ask_only(rig, PAYMENT)
    turn = await rig.turn(
        "היי", extracted(), asked(PAYMENT, "איך משלמים?", multi(kind="MULTI"))
    )
    assert turn.panel is not None and turn.panel.kind == "multi"
    assert panel_row(rig) == ['{"kind": "multi", "extra_options": []}|-']


async def test_a_fallback_stores_no_panel_and_its_question_has_the_catalog_s(
    rig: Rig,
) -> None:
    await ask_only(rig, PAYMENT)
    two = asked(PAYMENT, "איך משלמים? ומתי?", multi("פייפאל"))
    turn = await rig.turn("היי", extracted(), two)
    assert (turn.fallback, turn.asked, turn.panel) == ("two_questions", PAYMENT, None)
    assert panel_row(rig) == ["-|-"]
    found = await open_question(rig)
    assert (found["requirement"], found["text"]) == (PAYMENT, None)
    assert found["panel"]["kind"] == "multi" and found["panel"]["extra_options"] == []


async def test_a_question_after_a_skip_has_the_catalog_s_panel_of_the_new_first(
    rig: Rig,
) -> None:
    await rig.chapter(
        "policies", skipped="array['policies.late_arrival', 'policies.no_show']"
    )
    await rig.turn("היי", extracted(), asked("policies.cancellation", "ביטול?", None))
    skip = {"requirement": "policies.cancellation"}
    await rig.salon.call("POST", "/onboarding/session/skip", skip, ok=200)
    found = await open_question(rig)
    assert (found["requirement"], found["text"]) == ("policies.deposit", None)
    assert found["panel"]["kind"] == "choice_detail"
    assert [o["id"] for o in found["panel"]["options"]] == ["none", "some"]


async def test_the_hours_panel_is_the_week_the_brain_holds(rig: Rig) -> None:
    await rig.chapter("hours")
    rig.salon.target.sql(
        "insert into public.business_hours (business_id, weekday, is_closed, "
        "opens_at, closes_at, source) values "
        f"('{rig.salon.id}', 0, false, '09:00', '19:00', 'owner'), "
        f"('{rig.salon.id}', 5, true, null, null, 'owner')"
    )
    panel = (await open_question(rig))["panel"]
    assert panel["kind"] == "week" and panel["options"] == []
    states = [(r["weekday"], r["state"]) for r in panel["week"]]
    assert states == [
        (0, "open"),
        (1, "unset"),
        (2, "unset"),
        (3, "unset"),
        (4, "unset"),
        (5, "closed"),
        (6, "unset"),
    ]
    assert (panel["week"][0]["opens_at"], panel["week"][0]["closes_at"]) == (
        "09:00",
        "19:00",
    )


async def test_a_chapter_with_nothing_left_has_no_open_question_and_no_panel(
    rig: Rig,
) -> None:
    await rig.chapter("review")
    turn = await rig.turn("שלום", extracted())
    assert (turn.fallback, turn.panel) == ("chapter_done", None)
    assert panel_row(rig) == ["-|-"]
    assert await open_question(rig) is None


# --- the routes -----------------------------------------------------------------------


def parse(body: str) -> list[tuple[str, dict[str, Any]]]:
    found = []
    for chunk in body.split("\n\n"):
        lines = dict(line.split(": ", 1) for line in chunk.splitlines() if ": " in line)
        if "event" in lines:
            found.append((lines["event"], json.loads(lines["data"])))
    return found


async def test_a_turn_over_http_streams_and_every_role_gets_its_answer(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    model = ScriptedLLM(
        [extracted([PRICE_FACT]), asked(text="תודה! באיזו עיר נמצא הסלון?")]
    )
    app = create_app(throwaway.settings, llm=model)
    engine = create_engine(throwaway.settings)
    app.state.session_factory = create_session_factory(engine)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as http:
            mine = Salon(http, throwaway, auth_users[0], "owner")
            await mine.call("POST", "/onboarding/session", ok=200)
            sources = {"has_sources": False}
            await mine.call("POST", "/onboarding/session/sources", sources, ok=200)
            body = {"message_key": str(uuid.uuid4()), "text": PRICE}
            answer = await mine.call("POST", MESSAGES, body, ok=200)
            events = parse(answer.text)
            assert events[-1][0] == "done"
            assert events[-1][1]["turn"]["changes"][0]["quote"] == "תספורת נשים 120"
            kinds = [e for e, _ in events]
            assert kinds[0] == "recorded" and kinds.count("recorded") == 1
            assert events[0][1]["changes"] == 1
            assert events[0][1] == {
                "type": "recorded",
                "changes": 1,
                "nones": 0,
                "suggestions": 0,
                "refused": 0,
            }
            assert all(e == "partial" for e in kinds[1:-1]) and kinds[1:-1]
            assert events[-2][1]["text"] == "תודה! באיזו עיר נמצא הסלון?"
            view = (await mine.call("GET", MESSAGES, ok=200)).json()
            assert view["turns"][0]["reply"] == "תודה! באיזו עיר נמצא הסלון?"
            again = await mine.call("POST", MESSAGES, body, ok=200)
            assert parse(again.text) == [events[-1]]  # the stored turn, no model
            for role in ("operator", "viewer"):
                reader = Salon(http, throwaway, auth_users[1], role)
                send = await reader.call(
                    "POST", MESSAGES, {"message_key": str(uuid.uuid4()), "text": "x"}
                )
                assert refused(send) == (403, "forbidden", [])
                assert (await reader.call("GET", MESSAGES, ok=200)).json() == {
                    "turns": [],
                    "running": False,
                    "open_question": None,  # not started: the sources step asks nothing
                    "moves": [],
                }
            url = f"/v1/businesses/{mine.id}{MESSAGES}"
            stranger = await http.post(url, json=body, headers=bearer(auth_users[1]))
            assert refused(stranger) == (404, "not_found", [])
            signed_out = await http.get(url)
            assert refused(signed_out) == (401, "unauthenticated", [])
            for bad in (
                {"message_key": str(uuid.uuid4()), "text": "  "},
                {"text": "x"},
            ):
                assert (await mine.call("POST", MESSAGES, bad)).status_code == 422
    finally:
        await engine.dispose()


async def test_done_carries_the_accepted_panel_and_a_replay_holds_the_same(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    model = ScriptedLLM(
        [extracted(), asked(PAYMENT, "איך משלמים?", multi("צ׳קים", "פרסם עכשיו"))]
    )
    app = create_app(throwaway.settings, llm=model)
    engine = create_engine(throwaway.settings)
    sessions = create_session_factory(engine)
    app.state.session_factory = sessions
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as http:
            mine = Salon(http, throwaway, auth_users[0], "owner")
            await ask_only(Rig(mine, sessions), PAYMENT)
            body = {"message_key": str(uuid.uuid4()), "text": "היי"}
            events = parse((await mine.call("POST", MESSAGES, body, ok=200)).text)
            assert events[-1][0] == "done"
            expected = {"kind": "multi", "extra_options": ["צ׳קים"]}
            assert events[-1][1]["turn"]["panel"] == expected
            again = parse((await mine.call("POST", MESSAGES, body, ok=200)).text)
            assert again == [events[-1]]
            view = (await mine.call("GET", MESSAGES, ok=200)).json()
            assert view["turns"][0]["panel"] == expected
    finally:
        await engine.dispose()


async def test_with_no_model_the_send_is_503_and_nothing_is_stored(
    http: httpx.AsyncClient, salon: Salon
) -> None:
    body = {"message_key": str(uuid.uuid4()), "text": PRICE}
    answer = await salon.call("POST", MESSAGES, body)
    assert refused(answer) == (503, "model_unavailable", [])
    assert salon.rows("onboarding_messages") == []


async def test_a_reply_has_its_text_or_a_fallback_and_only_a_reply_has_one(
    rig: Rig,
) -> None:
    salon = rig.salon
    salon.target.sql(
        "insert into public.onboarding_sessions (business_id) "
        f"values ('{salon.id}'); insert into public.onboarding_messages "
        "(business_id, seq, turn, kind, message_key, body) values "
        f"('{salon.id}', 1, 1, 'owner_message', gen_random_uuid(), 'x')"
    )

    def row(kind: str, columns: str, values: str) -> str:
        return (
            "insert into public.onboarding_messages (business_id, seq, turn, kind, "
            f"{columns}) values ('{salon.id}', 2, 1, '{kind}', {values})"
        )

    refused = {
        "neither": row("reply", "asked", "'location.city'"),
        "both": row("reply", "body, fallback", "'y', 'empty'"),
        "on_a_failure": row(
            "turn_failed", "failure_code, fallback", "'model_error', 'empty'"
        ),
        "bad_code": row("reply", "fallback", "'Not A Code'"),
    }
    assert salon.target.sqlstates(refused) == dict.fromkeys(refused, "23514")
    allowed = {"fallback": row("reply", "fallback", "'claims_a_record'")}
    assert salon.target.sqlstates(allowed) == dict.fromkeys(allowed)


# --- the end review: the open question (code M1) ------------------------------------


def last_question_sent(rig: Rig) -> str:
    """The `<last_question>` of the newest extraction the model was sent."""
    extract = [r for r in rig.model.requests if r.purpose == "interview_extract"][-1]
    body = extract.messages[0].content
    assert isinstance(body, str)
    return body.split("<last_question>\n")[1].split("\n</last_question>")[0]


async def open_question(rig: Rig) -> Any:
    return (await rig.salon.call("GET", MESSAGES, ok=200)).json()["open_question"]


async def test_a_bare_answer_is_read_against_the_first_candidate_and_never_sets_sources(
    rig: Rig,
) -> None:
    await rig.begin()
    assert await open_question(rig) == {
        "requirement": "location.city",
        "text": None,
        "panel": None,
    }
    turn = await rig.turn("כן", extracted(), asked())
    assert turn.state == "replied"
    assert TOPICS["location.city"] in last_question_sent(rig)
    # T223: the sources step's answer ("אין לי", false) stands; a turn writes nothing
    # about it again.
    assert rig.salon.target.sql(
        "select has_sources from public.onboarding_sessions "
        f"where business_id = '{rig.salon.id}'"
    ) == ["f"]
    assert [e[0] for e in rig.salon.events()].count("onboarding.sources_said") == 1


async def test_after_a_fallback_the_answer_is_read_against_its_requirement(
    rig: Rig,
) -> None:
    two = asked(text="באיזו עיר? ומה הטלפון?")
    first = await rig.turn("אין לנו אתר", extracted(), two)
    assert (first.fallback, first.asked) == ("two_questions", "location.city")
    assert await open_question(rig) == {
        "requirement": "location.city",
        "text": None,
        "panel": None,
    }
    await rig.turn("חיפה", extracted(), asked())
    assert last_question_sent(rig) == f"(a question about {TOPICS['location.city']})"


async def test_after_not_now_the_next_answer_is_read_against_the_first_candidate(
    rig: Rig,
) -> None:
    await rig.turn("אין לנו אתר", extracted(), asked())
    city = {
        "requirement": "location.city",
        "text": "באיזו עיר נמצא הסלון?",
        "panel": None,
    }
    assert await open_question(rig) == city
    await rig.turn("רגע", extracted(), asked())
    assert last_question_sent(rig) == "באיזו עיר נמצא הסלון?"
    skip = {"requirement": "location.city"}
    await rig.salon.call("POST", "/onboarding/session/skip", skip, ok=200)
    assert await open_question(rig) == {
        "requirement": "location.phone",
        "text": None,
        "panel": None,
    }
    await rig.turn("03-0000000", extracted(), asked())
    assert last_question_sent(rig) == f"(a question about {TOPICS['location.phone']})"


async def test_after_a_chapter_move_the_question_is_the_chapters_first(
    rig: Rig,
) -> None:
    await rig.turn("אין לנו אתר", extracted(), asked())
    state = "/onboarding/session/state"
    forward = {"from_chapter": "business", "to_chapter": "sources"}
    await rig.salon.call("POST", state, forward, ok=200)
    assert await open_question(rig) is None  # nothing is asked in this chapter
    back = {"from_chapter": "sources", "to_chapter": "business"}
    await rig.salon.call("POST", state, back, ok=200)
    assert await open_question(rig) == {
        "requirement": "location.city",
        "text": None,
        "panel": None,
    }
    await rig.turn("חיפה", extracted(), asked())
    assert last_question_sent(rig) == f"(a question about {TOPICS['location.city']})"
    # The moves are in the view, oldest first, with the chapter each went to.
    view = (await rig.salon.call("GET", MESSAGES, ok=200)).json()
    assert [m["chapter"] for m in view["moves"]] == ["business", "sources", "business"]


# --- the end review: a dead turn (QA M2), the write and the deadline (code m2) -------


async def test_a_stale_open_turn_is_closed_interrupted_and_the_next_send_proceeds(
    rig: Rig,
) -> None:
    async with rig.scope()() as session:
        await begin_turn(session, rig.salon.id, uuid.uuid4(), "ראשון")
    rig.salon.target.sql(
        "update public.onboarding_messages set created_at = now() - interval "
        f"'121 seconds' where business_id = '{rig.salon.id}'"
    )
    view = (await rig.salon.call("GET", MESSAGES, ok=200)).json()
    assert (view["running"], view["turns"][0]["failure_code"]) == (
        False,
        "interrupted",
    )
    turn = await rig.turn(PRICE, extracted([PRICE_FACT]), asked())
    assert (turn.turn, turn.state, len(turn.changes)) == (2, "replied", 1)
    assert rig.messages() == [
        "owner_message|ראשון|",
        "turn_failed||interrupted",
        f"owner_message|{PRICE}|",
        "reply|באיזו עיר נמצא הסלון?|",
    ]


async def test_a_turn_closed_between_its_claim_and_its_write_writes_nothing(
    rig: Rig,
) -> None:
    """The model answers after the turn was closed (it outlived the 120 s, and the next
    send closed it): the write finds the ending under the lock and writes nothing."""
    script = rig.model._script
    send = script.send

    async def late(request: Any, model: str) -> Any:
        reply = await send(request, model)
        if request.purpose == "interview_extract":
            async with rig.scope()() as session:
                await begin_turn(
                    session, rig.salon.id, uuid.uuid4(), "עוד", stale_seconds=0
                )
        return reply

    script.send = late  # type: ignore[method-assign]
    turn = await rig.turn(PRICE, extracted([PRICE_FACT]), asked())
    assert (turn.state, turn.failure_code, turn.changes) == (
        "failed",
        "interrupted",
        [],
    )
    assert rig.salon.rows("services") == [] and rig.proposals() == []
    assert rig.messages() == [
        f"owner_message|{PRICE}|",
        "turn_failed||interrupted",
        "owner_message|עוד|",
    ]


async def test_the_deadline_never_cuts_the_write_so_the_turn_lists_what_it_wrote(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Code m2: the deadline passes while the write commits (here: just after). The
    ending lists what the database holds."""
    slow = False

    @asynccontextmanager
    async def scope_() -> AsyncIterator[Any]:
        async with rig.scope()() as session:
            yield session
        if slow:
            await asyncio.sleep(1)

    real = owner.say_facts

    async def say_facts(*args: Any, **kwargs: Any) -> Any:
        nonlocal slow
        slow = True
        return await real(*args, **kwargs)

    monkeypatch.setattr(owner, "say_facts", say_facts)
    rig.model.add(extracted([PRICE_FACT]))
    rig.model.add(asked())
    turn = await run_turn(
        scope_,
        rig.model,
        rig.salon.id,
        uuid.uuid4(),
        PRICE,
        deadline_seconds=0.5,
        cap=None,
    )
    assert (turn.state, turn.failure_code) == ("failed", "turn_timeout")
    assert len(turn.changes) == 1 and len(rig.salon.rows("services")) == 1


# --- the end review: refused writes, merges and undo (QA minors 1, 2) ---------------


async def test_a_full_list_and_an_ambiguous_name_are_refused_and_counted(
    rig: Rig,
) -> None:
    salon = rig.salon
    salon.add_rows("services", "name", "'שירות ' || g", 198)
    salon.target.sql(
        "insert into public.services (business_id, name) values "
        f"('{salon.id}', 'Color'), ('{salon.id}', 'color')"
    )
    new = fact("service", "פן 90", name="פן", price_kind="fixed", price_amount="90")
    same = fact(
        "service", "COLOR 90", name="COLOR", price_kind="fixed", price_amount="90"
    )
    before = salon.rows("services")
    turn = await rig.turn("פן 90, COLOR 90", extracted([new, same]), asked())
    assert (turn.state, turn.refused, turn.changes, turn.suggestions) == (
        "replied",
        2,
        [],
        0,
    )
    assert salon.rows("services") == before and rig.proposals() == []


async def test_a_change_refused_half_way_writes_none_of_its_facts(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The fourth day of the week takes a key another writer took: the week is one
    savepoint, so no day of it is kept, and all six are counted."""
    real = writes.insert_entry
    calls = 0

    async def insert_entry(*args: Any, **kwargs: Any) -> Any:
        nonlocal calls
        calls += 1
        if calls == 4:
            raise DuplicateEntry(EntryKind.HOURS, "weekday")
        return await real(*args, **kwargs)

    monkeypatch.setattr(owner, "insert_entry", insert_entry)
    turn = await rig.turn(WEEK, extracted(WEEK_FACTS), asked())
    assert (turn.state, turn.refused, turn.changes) == ("replied", 6, [])
    assert rig.salon.rows("business_hours") == [] and rig.proposals() == []
    assert "brain_entry.created" not in [e[0] for e in rig.salon.events()]


async def test_undoing_a_merged_price_gives_back_the_old_one_and_another_policy_stays(
    rig: Rig,
) -> None:
    salon = rig.salon
    salon.target.sql(
        "insert into public.services (business_id, name, description, price_kind, "
        f"price_amount) values ('{salon.id}', 'פן', 'כולל חפיפה', 'fixed', 80); "
        "insert into public.policies (business_id, topic, statement) values "
        f"('{salon.id}', 'cancellation', 'ביטול עד יום לפני')"
    )
    before = await compiled(salon, rig.sessions)
    price = fact("service", "פן מ-90", name="פן", price_kind="from", price_amount="90")
    turn = await rig.turn(
        "פן מ-90. אין מקדמה", extracted([price, DEPOSIT_FACT]), asked()
    )
    brain = await salon.brain()
    (blow_dry,) = brain["services"]
    assert (blow_dry["price_kind"], blow_dry["price_amount"]) == ("from", "90.00")
    assert {p["topic"] for p in brain["policies"]} == {"cancellation", "deposit"}
    for change in {c.change_id for c in turn.changes}:
        await salon.call("POST", f"/brain/changes/{change}/undo", ok=204)
    assert await compiled(salon, rig.sessions) == before
    brain = await salon.brain()
    (blow_dry,) = brain["services"]
    assert (blow_dry["price_kind"], blow_dry["price_amount"]) == ("fixed", "80.00")
    assert blow_dry["description"] == "כולל חפיפה"
    assert [p["topic"] for p in brain["policies"]] == ["cancellation"]


async def test_each_turn_writes_its_two_llm_calls(rig: Rig) -> None:
    await rig.turn(PRICE, extracted([PRICE_FACT]), asked())
    assert rig.salon.target.sql(
        "select purpose || ':' || prompt_version || ':' || outcome "
        f"from public.llm_calls where business_id = '{rig.salon.id}' "
        "order by created_at"
    ) == [
        f"interview_extract:{EXTRACT_VERSION}:ok",
        f"interview_ask:{ASK_VERSION}:ok",
    ]


# --- the end review: the send route over HTTP (QA minors 3, 5) -----------------------


class Served:
    """The app with a scripted model held at the extraction until released."""

    def __init__(self, app: Any, http: httpx.AsyncClient, model: ScriptedLLM) -> None:
        self.app, self.http, self.model = app, http, model
        self.entered, self.release = asyncio.Event(), asyncio.Event()
        script = model._script
        send = script.send

        async def held(request: LLMRequest, model: str) -> Reply:
            if request.purpose == "interview_extract":
                self.entered.set()
                await self.release.wait()
            return await send(request, model)

        script.send = held  # type: ignore[method-assign]


@asynccontextmanager
async def served(target: Target, model: ScriptedLLM) -> AsyncIterator[Served]:
    app = create_app(target.settings, llm=model)
    engine = create_engine(target.settings)
    app.state.session_factory = create_session_factory(engine)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as http:
            yield Served(app, http, model)
    finally:
        await app.state.turn_runner.shutdown(0.1)
        await engine.dispose()


def taken(salon: Salon) -> list[str]:
    """The kinds of the places this salon holds."""
    return salon.target.sql(
        f"select kind from private.limit_uses where subject_id = '{salon.id}'"
    )


async def test_two_sends_at_once_one_409_and_every_refusal_gives_its_slot_back(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    model = ScriptedLLM([extracted([PRICE_FACT]), asked()])
    async with served(throwaway, model) as app:
        mine = Salon(app.http, throwaway, auth_users[0], "owner")
        await mine.call("POST", "/onboarding/session", ok=200)
        sources = {"has_sources": False}
        await mine.call("POST", "/onboarding/session/sources", sources, ok=200)
        runner = app.app.state.turn_runner
        key = str(uuid.uuid4())
        first = asyncio.create_task(
            mine.call("POST", MESSAGES, {"message_key": key, "text": PRICE})
        )
        await asyncio.wait_for(app.entered.wait(), 10)
        assert runner._held == 1 and taken(mine) == ["turn"]
        other = {"message_key": str(uuid.uuid4()), "text": "עוד"}
        busy = await mine.call("POST", MESSAGES, other)
        assert refused(busy) == (409, "turn_in_progress", [])
        retried = await mine.call("POST", MESSAGES, {"message_key": key, "text": PRICE})
        assert refused(retried) == (409, "turn_in_progress", [])
        # The limits are read before the claim: 422, not the 409 of the running turn.
        for text in ("x" * 2001, "a\x07b"):
            bad = {"message_key": str(uuid.uuid4()), "text": text}
            assert (await mine.call("POST", MESSAGES, bad)).status_code == 422
        surrogate = await app.http.post(
            f"/v1/businesses/{mine.id}{MESSAGES}",
            content=f'{{"message_key": "{uuid.uuid4()}", "text": "a\\ud800b"}}',
            headers={**bearer(auth_users[0]), "content-type": "application/json"},
        )
        assert surrogate.status_code == 422, surrogate.text
        reader = Salon(app.http, throwaway, auth_users[1], "viewer")
        forbidden = await reader.call("POST", MESSAGES, other)
        assert refused(forbidden) == (403, "forbidden", [])
        assert runner._held == 1  # only the running turn holds one
        assert taken(mine) == ["turn"]  # and this salon one place
        app.release.set()
        answered = await asyncio.wait_for(first, 10)
        assert parse(answered.text)[-1][0] == "done"
        for _ in range(100):
            if runner.running == 0:
                break
            await asyncio.sleep(0.02)
        assert runner._held == 0 and runner.running == 0
        assert taken(mine) == []
        assert len(model.requests) == 2  # the refused sends asked no model
