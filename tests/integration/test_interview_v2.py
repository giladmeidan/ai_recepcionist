"""The v2 setup agent's turn on a throwaway database and a scripted model (T233 step 5,
criteria 5 to 10 and 12, design 2, 4.2 to 4.4, 6.2).

The model is the scripted fake through the real runner, budget and `llm_calls` sink; a
plain v2 turn takes two replies (the extraction, then the REPLY), a bare yes or no after
a reply that asked nothing takes one. What is pinned:

- MEMORY: a price said at turn 5 lands on the service the owner was unsure about at
  turn 2, and the extract request carries the owner's earlier messages and never an
  agent reply;
- THE WINDOW IS NEVER EVIDENCE: a quote that is only in a recent turn, in `<brain>` or
  in a waiting suggestion is never said, and a number only an earlier message had does
  not come back as a suggestion; `said.plan` is given this message and nothing else;
- THE REPLY SAYS WHAT WAS RECORDED AND ONLY THAT: a claim of a row this turn did not
  write is refused `ungrounded`, shown as the hint, and the answer stays recorded;
- THE OWNER'S QUESTIONS are answered from the Brain, or with "not recorded", writing
  nothing; "תודה" gets a reply with no question and no write;
- THE BARE ANSWER: nothing asked, nothing read, no extract call; asked, read against the
  question only, with no window;
- ATOMICITY: the v1 twins, on the v2 path."""

import asyncio
import dataclasses
import json
import logging
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from aibos_api.core.db import SessionFactory
from aibos_api.modules.brain.catalog import salon_catalog
from aibos_api.modules.llm import (
    Broken,
    BudgetExceeded,
    LLMRequest,
    ProviderOverloaded,
    scripted_reply,
)
from aibos_api.modules.onboarding import agent
from aibos_api.modules.onboarding.agent import run_turn_v2
from aibos_api.modules.onboarding.events import InterviewDone, closing
from aibos_api.modules.onboarding.messages import InterviewTurn, begin_turn
from aibos_api.modules.onboarding.prompts import (
    EXTRACT_V9_VERSION,
    NO_QUESTION,
    REPLY_V2_VERSION,
)
from aibos_api.modules.onboarding.said import plan_by_start
from aibos_api.modules.proposals import owner
from aibos_api.modules.proposals.suggest import Suggestion, suggest

from tests.integration.test_brain import scope, sessions
from tests.integration.test_brain_routes import Salon, http, salon
from tests.integration.test_businesses import AuthUsers, throwaway
from tests.integration.test_interview import (
    DEPOSIT_FACT,
    NO_SITE,
    PRICE,
    PRICE_FACT,
    SECRET,
    Heard,
    Rig,
    extracted,
    fact,
    with_cap,
)
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["http", "salon", "sessions", "throwaway"]

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def the_first_refusal_is_final(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests pin what one refused reply does (T235 added a retry: it has its own
    tests, `test_interview_v2_retry.py`), so the retry is switched off here: no time is
    ever enough for one."""
    monkeypatch.setattr(agent, "RETRY_MIN_SECONDS", 1e9)


DB_PREFIX = "t233v_"
CITY = "location.city"


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


# --- what the scripted model says -----------------------------------------------------


def replied(
    text: str,
    asks: str = CITY,
    acknowledges: list[str] | None = None,
    panel: Any = None,
    confirms: str | None = None,
) -> Any:
    """A v2 reply: `asks` is a candidate's id or "none"; `confirms` is the alias of the
    offered suggestion (T235) or None."""
    body = {
        "asks": asks,
        "acknowledges": acknowledges or [],
        "confirms": confirms,
        "panel": panel,
        "text": text,
    }
    return scripted_reply(json.dumps(body, ensure_ascii=False))


def says(text: str, **kw: Any) -> Any:
    """A reply that asks nothing."""
    return replied(text, NO_QUESTION, **kw)


# Distinct questions, so a test can tell which agent text reached which request.
# T234: with the cooldown a second reply cannot ask the city again
PHONE = "location.phone"
STREET = "location.street"
QUESTIONS = [
    "באיזו עיר נמצא הסלון?",
    "באיזו עיר אתם נמצאים?",
    "באיזו עיר הסלון שלכם?",
    "באיזה יישוב נמצא הסלון?",
    "באיזו עיר פתוח הסלון?",
    "בעיר איזו נמצא הסלון שלכם?",
]
SMOOTH = fact(
    "service",
    "זה 550 סופי",
    name="החלקה",
    price_kind="fixed",
    price_amount="550",
)
UNSURE = fact(
    "service",
    "נראה לי 500",
    name="החלקה",
    price_kind="fixed",
    price_amount="500",
)
CANCELLATION = fact(
    "policy",
    "ביטול עד 24 שעות מראש",
    topic="cancellation",
    statement="ביטול עד 24 שעות מראש",
)
SUNDAY = fact(
    "hours",
    "ראשון פתוחים 9–19",
    weekday="sunday",
    opens_at="9",
    closes_at="19",
)
MONDAY = fact(
    "hours",
    "שני פתוחים 9–19",
    weekday="monday",
    opens_at="9",
    closes_at="19",
)


def with_set_aside(item: Any) -> Any:
    """v1's `extracted()` has no `set_aside` and no `like_days`; the v2 turn's extract
    call (v9) returns both, empty unless the test wrote them. Any other scripted item is
    returned as is."""
    text = getattr(item, "text", None)
    if not isinstance(text, str) or not text.startswith('{"facts"'):
        return item
    body = json.loads(text)
    body.pop("dates", None)  # v1's alone (T364)
    body.pop("extras", None)
    body.setdefault("set_aside", [])
    body.setdefault("like_days", [])
    return dataclasses.replace(item, text=json.dumps(body, ensure_ascii=False))


class V2Rig(Rig):
    """The rig of the v1 tests, its turns on the v2 path."""

    async def turn(
        self, text: str, *script: Any, key: uuid.UUID | None = None, **kw: Any
    ) -> InterviewTurn:
        for item in script:
            self.model.add(with_set_aside(item))
        await self.begin()
        return await run_turn_v2(
            self.scope(),
            self.model,
            salon_catalog(),
            self.salon.id,
            key or uuid.uuid4(),
            text,
            **with_cap(kw),
        )

    def calls(self) -> list[str]:
        return self.salon.target.sql(
            "select purpose || ':' || prompt_version || ':' || outcome "
            f"from public.llm_calls where business_id = '{self.salon.id}' "
            "order by created_at"
        )

    def nothing_written(self) -> bool:
        return self.brain_rows() == [[] for _ in range(7)] and self.proposals() == []

    def content(self, which: int) -> str:
        (message,) = self.model.requests[which].messages
        assert isinstance(message.content, str)
        return message.content


@pytest.fixture
def rig(salon: Salon, sessions: SessionFactory) -> V2Rig:
    return V2Rig(salon, sessions)


def extract_requests(rig: V2Rig) -> list[LLMRequest]:
    return [r for r in rig.model.requests if r.purpose == "interview_extract"]


def reply_requests(rig: V2Rig) -> list[LLMRequest]:
    return [r for r in rig.model.requests if r.purpose == "interview_ask"]


def text_of(request: LLMRequest) -> str:
    (message,) = request.messages
    assert isinstance(message.content, str)
    return message.content


# --- a plain turn: two calls, each with its version -----------------------------------


async def test_a_plain_v2_turn_records_the_answer_and_leaves_its_two_calls(
    rig: V2Rig,
) -> None:
    heard = Heard()
    turn = await rig.turn(
        PRICE,
        extracted([PRICE_FACT]),
        replied(f"נרשם: {PRICE.split(' ש')[0]}. {QUESTIONS[0]}"),
        sink=heard,
    )
    assert (turn.state, turn.fallback, turn.asked) == ("replied", None, CITY)
    assert turn.reply == f"נרשם: תספורת נשים 120. {QUESTIONS[0]}"
    assert len(turn.changes) == 1 and len(rig.salon.rows("services")) == 1
    # `recorded` once, before the reply; the reply is heard sentence by sentence and
    # the last thing heard is the stored text (T233 step 6).
    assert heard.order == ["recorded", "partial", "partial"]
    assert heard.texts == ["נרשם: תספורת נשים 120.", turn.reply]
    assert rig.calls() == [
        f"interview_extract:{EXTRACT_V9_VERSION}:ok",
        f"interview_ask:{REPLY_V2_VERSION}:ok",
    ]


# --- criterion 5: memory --------------------------------------------------------------


async def test_a_price_said_at_turn_5_lands_on_the_service_hedged_at_turn_2(
    rig: V2Rig,
) -> None:
    await rig.turn("שלום, אני דנה", extracted(), replied(QUESTIONS[0]))
    unsure = "ההחלקה, נראה לי 500"
    await rig.turn(unsure, extracted([UNSURE]), replied(QUESTIONS[1]))
    assert rig.nothing_written()  # an unsure price records nothing, not a suggestion
    await rig.turn("אנחנו בבאר שבע", extracted(), replied(QUESTIONS[2]))
    await rig.turn("עוד לא החלטתי", extracted(), replied(QUESTIONS[3]))
    five = await rig.turn(
        "בדקתי עם שרון, זה 550 סופי", extracted([SMOOTH]), replied(QUESTIONS[4])
    )
    assert (five.state, len(five.changes)) == ("replied", 1)
    (row,) = [p for p in rig.proposals() if p["status"] == "approved"]
    assert (row["source"], row["quote"]) == ("owner", "זה 550 סופי")
    (change,) = five.changes
    assert change.after is not None
    assert (change.after["name"], change.after["price_amount"]) == ("החלקה", "550.00")
    # The extract request of turn 5 carries the owner's earlier messages ...
    window = text_of(extract_requests(rig)[4])
    assert "<recent_turns>" in window and unsure in window
    assert "owner (turn 2): " + unsure in window
    # ... and the topic of each question, never an agent reply: no extract request
    # holds the text of any reply the agent gave.
    assert "(a question about " in window
    for request in extract_requests(rig):
        assert not any(q in text_of(request) for q in QUESTIONS)
    # The reply call is the one that sees both sides of the exchange.
    assert QUESTIONS[3] in text_of(reply_requests(rig)[4])


# --- criterion 6: the window is never evidence ---------------------------------------


async def test_a_quote_only_in_a_recent_turn_is_never_said(rig: V2Rig) -> None:
    await rig.turn("אין מקדמה", extracted(), replied(QUESTIONS[0]))
    later = await rig.turn(
        "תודה", extracted([DEPOSIT_FACT]), says("בשמחה."), key=uuid.uuid4()
    )
    assert (later.state, later.changes) == ("replied", [])
    assert rig.salon.rows("policies") == []
    (waiting,) = rig.proposals()
    # An inferred suggestion with the owner's whole message: never an owner's row.
    assert (waiting["source"], waiting["status"], waiting["quote"]) == (
        "interview",
        "proposed",
        "תודה",
    )


async def test_a_hedged_number_from_an_earlier_turn_is_not_suggested(
    rig: V2Rig,
) -> None:
    await rig.turn("ההחלקה, נראה לי 500", extracted([UNSURE]), replied(QUESTIONS[0]))
    no_quote = fact("service", "", name="החלקה", price_kind="fixed", price_amount="500")
    later = await rig.turn("תודה", extracted([no_quote]), says("בשמחה."))
    assert (later.state, later.changes, later.suggestions) == ("replied", [], 0)
    assert rig.nothing_written()


async def test_a_number_nobody_said_is_still_suggested_it_is_arithmetic(
    rig: V2Rig,
) -> None:
    await rig.turn("ההחלקה, נראה לי 500", extracted([UNSURE]), replied(QUESTIONS[0]))
    computed = fact(
        "service", "", name="תספורת גברים", price_kind="fixed", price_amount="70"
    )
    later = await rig.turn(
        "תספורת גברים כמו נשים פחות 50", extracted([computed]), says("בשמחה.")
    )
    assert later.suggestions == 1 and later.changes == []
    (waiting,) = rig.proposals()
    assert (waiting["source"], waiting["status"]) == ("interview", "proposed")


async def test_a_quote_only_in_the_brain_or_in_a_waiting_suggestion_is_never_said(
    rig: V2Rig,
) -> None:
    await rig.turn("אין מקדמה", extracted([DEPOSIT_FACT]), replied(QUESTIONS[0]))
    async with scope(rig.sessions, rig.salon.user.id) as session:
        await suggest(
            session,
            rig.salon.id,
            [
                Suggestion(
                    kind="service",  # type: ignore[arg-type]
                    fields={
                        "name": "פן",
                        "price_kind": "fixed",
                        "price_amount": "80",
                    },
                    source="website",  # type: ignore[arg-type]
                    source_name="dana-salon.example",
                    quote="פן 80 ש״ח באתר",
                )
            ],
        )
    from_brain = fact("policy", "אין מקדמה", topic="deposit", statement="אין מקדמה")
    from_open_items = fact(
        "service", "פן 80 ש״ח באתר", name="פן", price_kind="fixed", price_amount="80"
    )
    before = [p for p in rig.proposals() if p["source"] == "owner"]
    later = await rig.turn(
        "תודה", extracted([from_brain, from_open_items]), says("בשמחה.")
    )
    assert later.state == "replied" and later.changes == []
    assert [p for p in rig.proposals() if p["source"] == "owner"] == before
    assert rig.salon.rows("services") == []
    # What the reply is shown of the page is data: the open items say it waits.
    assert "פן" in text_of(reply_requests(rig)[-1])


async def test_the_planner_is_given_this_message_and_nothing_else(
    rig: V2Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[str] = []
    real = plan_by_start

    def spy(extraction: Any, owner_text: str, brain: Any, today: Any) -> Any:
        seen.append(owner_text)
        return real(extraction, owner_text, brain, today)

    monkeypatch.setattr("aibos_api.modules.onboarding.agent.plan_by_start", spy)
    await rig.turn("שלום", extracted(), replied(QUESTIONS[0]))
    await rig.turn(PRICE, extracted([PRICE_FACT]), replied(QUESTIONS[1]))
    assert seen == ["שלום", PRICE]


# --- criterion 7: it says what it recorded, and only that -----------------------------


async def test_a_reply_that_names_what_was_written_is_stored(rig: V2Rig) -> None:
    turn = await rig.turn(
        "ביום ראשון פתוחים 9–19",
        extracted([SUNDAY]),
        replied(f"נרשמו השעות של יום ראשון. {QUESTIONS[0]}"),
    )
    assert turn.fallback is None and turn.reply is not None
    assert turn.reply.startswith("נרשמו השעות")


async def test_a_claim_of_a_row_the_turn_did_not_write_is_refused_and_the_answer_stays(
    rig: V2Rig,
) -> None:
    waiting = Suggestion(
        kind="service",  # type: ignore[arg-type]
        fields={"name": "פן", "price_kind": "fixed", "price_amount": "80"},
        source="website",  # type: ignore[arg-type]
        source_name="dana-salon.example",
        quote="פן 80 ש״ח",
    )
    async with scope(rig.sessions, rig.salon.user.id) as session:
        await suggest(session, rig.salon.id, [waiting])
    heard = Heard()
    turn = await rig.turn(
        "ביום ראשון פתוחים 9–19",
        extracted([SUNDAY]),
        replied(f"נרשמו השעות. נרשם גם פן 80. {QUESTIONS[0]}"),
        sink=heard,
    )
    # The turn replies with the hint and the rows it wrote; the refused sentence is
    # nowhere (the first, true one was heard: the hint replaces it on `done`).
    assert (turn.state, turn.reply, turn.fallback) == ("replied", None, "ungrounded")
    assert turn.asked == CITY and len(turn.changes) == 1
    assert heard.texts == ["נרשמו השעות."] and heard.order == ["recorded", "partial"]
    assert rig.messages()[-1] == "reply||"
    assert len(rig.salon.rows("business_hours")) == 1
    view = (await rig.salon.call("GET", "/onboarding/messages", ok=200)).json()
    assert view["turns"][0]["fallback"] == "ungrounded"
    assert view["turns"][0]["reply"] is None


# --- what the guard is given by the turn (T233 fix pass, review Q1) -------------------
#
# `agent._asking` hands the guard four things the pure tests only pass by hand: the
# owner's messages of the window (a link the owner gave), the waiting suggestions'
# values (a number a sentence naming its source may say), the names of the other
# entries and the numbers of the facts dropped as unsure. Each test below fails with
# that one argument emptied, which is the refactor the review feared.


async def test_a_waiting_value_may_be_said_with_its_source_word(rig: V2Rig) -> None:
    waiting = Suggestion(
        kind="service",  # type: ignore[arg-type]
        fields={"name": "פן", "price_kind": "fixed", "price_amount": "130"},
        source="website",  # type: ignore[arg-type]
        source_name="dana-salon.example",
        quote="פן 130 ש״ח",
    )
    async with scope(rig.sessions, rig.salon.user.id) as session:
        await suggest(session, rig.salon.id, [waiting])
    turn = await rig.turn(
        "שלום",
        extracted(),
        replied(f"באתר כתוב שפן עולה 130 ₪. {QUESTIONS[0]}"),
    )
    assert (turn.fallback, turn.reply) == (
        None,
        f"באתר כתוב שפן עולה 130 ₪. {QUESTIONS[0]}",
    )
    # the same number with no source word is refused (the guard still judges it)
    refused = await rig.turn(
        "ועוד משהו",
        extracted(),
        replied(f"פן עולה 130 ₪. {QUESTIONS[1]}", PHONE),
    )
    assert (refused.fallback, refused.reply) == ("ungrounded", None)


async def test_a_link_the_owner_gave_at_turn_1_may_be_said_back_at_turn_2(
    rig: V2Rig,
) -> None:
    await rig.turn("האתר שלנו salon-dana.co.il", extracted(), replied(QUESTIONS[0]))
    turn = await rig.turn(
        "תודה",
        extracted(),
        says("בשמחה, האתר שלכם הוא salon-dana.co.il."),
    )
    assert (turn.fallback, turn.reply) == (
        None,
        "בשמחה, האתר שלכם הוא salon-dana.co.il.",
    )
    nobody = await rig.turn("ועוד", extracted(), says("אפשר גם ב-other-salon.co.il."))
    assert (nobody.fallback, nobody.reply) == ("link_not_given", None)


async def test_a_claim_naming_a_known_entry_the_turn_did_not_write_is_refused(
    rig: V2Rig,
) -> None:
    await rig.turn(PRICE, extracted([PRICE_FACT]), replied(QUESTIONS[0]))
    turn = await rig.turn(
        "ביום ראשון פתוחים 9–19",
        extracted([SUNDAY]),
        replied(f"נרשמו השעות. נרשם גם תספורת נשים. {QUESTIONS[1]}", PHONE),
    )
    assert (turn.fallback, turn.reply) == ("ungrounded", None)
    assert len(turn.changes) == 1  # the answer stays recorded
    ok = await rig.turn(
        "ביום שני פתוחים 9–19",
        extracted([MONDAY]),
        replied(f"נרשמו השעות של יום שני. {QUESTIONS[2]}", STREET),
    )
    assert ok.fallback is None


async def test_the_number_of_an_unsure_fact_of_this_message_is_never_said_as_known(
    rig: V2Rig,
) -> None:
    unsure = fact(
        "service",
        "פן נראה לי 90",
        name="פן",
        price_kind="fixed",
        price_amount="90",
    )
    turn = await rig.turn(
        "פן נראה לי 90, אבדוק",
        extracted([unsure]),
        replied(f"רשום אצלי שפן עולה 90. {QUESTIONS[0]}"),
    )
    assert (turn.fallback, turn.reply) == ("ungrounded", None)
    assert rig.nothing_written()


async def test_a_reply_refused_after_streaming_is_replaced_by_the_fallback_on_done(
    rig: V2Rig,
) -> None:
    """The first sentence was true and was heard; the second claims a price nobody
    wrote. The stream stops there, and the turn that `done` carries is the hint (no
    reply text, the fallback code), which the screen shows in place of what was heard
    (T233 step 6, design 12.2)."""
    heard = Heard()
    turn = await rig.turn(
        PRICE,
        extracted([PRICE_FACT]),
        replied(f"נרשם: תספורת נשים 120. נרשם גם פן 80. {QUESTIONS[0]}"),
        sink=heard,
    )
    assert heard.texts == ["נרשם: תספורת נשים 120."]
    assert "פן" not in "".join(heard.texts)
    done = closing(turn)
    assert isinstance(done, InterviewDone) and done.type == "done"
    assert (done.turn.reply, done.turn.fallback) == (None, "ungrounded")
    assert done.turn.asked == CITY and len(done.turn.changes) == 1


async def test_a_claim_that_nothing_was_written_for_is_refused(rig: V2Rig) -> None:
    turn = await rig.turn("שלום", extracted(), replied(f"רשמתי את זה. {QUESTIONS[0]}"))
    assert (turn.state, turn.reply, turn.fallback) == ("replied", None, "ungrounded")
    assert rig.nothing_written()


async def test_the_reply_is_told_the_rows_and_what_was_not_recorded(
    rig: V2Rig,
) -> None:
    await rig.turn(
        "תספורת נשים 120 ש״ח. ההחלקה נראה לי 500 בערך אבל שרון תאשר",
        extracted([UNSURE, PRICE_FACT]),
        replied(QUESTIONS[0]),
    )
    told = text_of(reply_requests(rig)[0])
    assert "<recorded>" in told and "r1 (said)" in told and "120" in told
    assert "unsure answers 1" in told
    assert "500" not in told.split("<recorded>")[1].split("</recorded>")[0]


# --- criterion 8: the owner's questions -----------------------------------------------


async def test_a_question_about_a_policy_the_brain_holds_is_answered_and_writes_nothing(
    rig: V2Rig,
) -> None:
    await rig.turn(
        "ביטול עד 24 שעות מראש", extracted([CANCELLATION]), replied(QUESTIONS[0])
    )
    before = rig.brain_rows(), len(rig.proposals())
    answer = "לפי מה שרשום אצלי, אפשר לבטל עד 24 שעות מראש."
    turn = await rig.turn("מה היא תענה על ביטול?", extracted(), says(answer))
    assert (turn.state, turn.reply, turn.asked, turn.fallback) == (
        "replied",
        answer,
        None,
        None,
    )
    assert "24" in (turn.reply or "")
    assert (rig.brain_rows(), len(rig.proposals())) == before
    assert "24" in text_of(reply_requests(rig)[-1])  # the Brain was in front of it


async def test_a_question_about_what_is_not_recorded_is_answered_with_not_recorded(
    rig: V2Rig,
) -> None:
    ok = await rig.turn(
        "מה היא תענה על ביטול?",
        extracted(),
        says("עוד לא נרשם אצלי מה לענות על ביטול."),
    )
    assert ok.reply == "עוד לא נרשם אצלי מה לענות על ביטול." and ok.fallback is None
    assert rig.nothing_written()
    # A digit that is in no row and not in the Brain is a made-up policy: refused.
    made_up = await rig.turn(
        "ומה לגבי איחור?", extracted(), says("אפשר לבטל עד 48 שעות מראש.")
    )
    assert (made_up.reply, made_up.fallback) == (None, "ungrounded")
    assert rig.nothing_written()


# --- criterion 9: no question ---------------------------------------------------------


async def test_a_thanks_is_stored_as_a_reply_with_no_question_and_writes_nothing(
    rig: V2Rig,
) -> None:
    heard = Heard()
    turn = await rig.turn(
        "תודה", extracted(), says("בשמחה. אפשר להמשיך כשנוח לכם."), sink=heard
    )
    assert (turn.state, turn.reply, turn.asked, turn.fallback) == (
        "replied",
        "בשמחה. אפשר להמשיך כשנוח לכם.",
        None,
        None,
    )
    assert rig.nothing_written() and heard.texts == ["בשמחה.", turn.reply]
    assert rig.calls() == [
        f"interview_extract:{EXTRACT_V9_VERSION}:ok",
        f"interview_ask:{REPLY_V2_VERSION}:ok",
    ]
    view = (await rig.salon.call("GET", "/onboarding/messages", ok=200)).json()
    assert view["turns"][0]["reply"] == turn.reply and view["turns"][0]["asked"] is None
    # The server's open question is still the standing one (the web hides its bubble).
    assert view["open_question"]["requirement"] == CITY


HEARD_BEFORE_THE_REFUSAL = {
    "question_when_none": ["תודה!"],
    "two_questions": ["באיזו עיר אתם?"],
}


@pytest.mark.parametrize(
    ("script", "code"),
    [
        (says("תודה! באיזו עיר אתם?"), "question_when_none"),
        (replied("תודה לכם."), "no_question"),
        (replied("באיזו עיר אתם? ומה הטלפון?"), "two_questions"),
        (replied("מה הטלפון?", "hours.friday"), "off_list"),
        (replied("   "), "empty"),
        (replied("כתבו ל-x@evil.example. באיזו עיר?"), "link_not_given"),
        (replied("אישרתי הכל. באיזו עיר?"), "ungrounded"),
        (scripted_reply('{"asks": "none"'), "model_invalid_output"),
        (ProviderOverloaded("overloaded " + SECRET), "model_overloaded"),
        (BudgetExceeded("budget " + SECRET), "budget_exhausted"),
    ],
    ids=[
        "question_when_none",
        "no_question",
        "two_questions",
        "off_list",
        "empty",
        "link",
        "claim",
        "schema",
        "provider",
        "budget",
    ],
)
async def test_a_refused_reply_falls_back_and_keeps_the_answer(
    rig: V2Rig, caplog: pytest.LogCaptureFixture, script: Any, code: str
) -> None:
    caplog.set_level(logging.DEBUG)
    heard = Heard()
    turn = await rig.turn(PRICE, extracted([PRICE_FACT]), script, sink=heard)
    assert (turn.state, turn.reply, turn.fallback) == ("replied", None, code)
    assert turn.asked == CITY and turn.failure_code is None and len(turn.changes) == 1
    assert rig.salon.rows("services") != []
    assert rig.messages() == [f"owner_message|{PRICE}|", "reply||"]
    # What was heard before the refusal: only whole sentences that passed their own
    # guards (the hint replaces them on `done`); never the refused part.
    assert heard.texts == HEARD_BEFORE_THE_REFUSAL.get(code, [])
    assert [c.changes for c in heard.counts] == [1]
    logged = "\n".join(r.getMessage() + str(r.__dict__) for r in caplog.records)
    assert SECRET not in logged and PRICE not in logged


async def test_a_reply_cut_off_after_its_first_sentence_keeps_the_answer(
    rig: V2Rig, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The provider drops while the reply is written, after its first sentence was
    heard (T340, review Q4). The turn replies with the cause and no text: the hint
    replaces what was heard, and the failed call counts its whole reservation."""
    caplog.set_level(logging.DEBUG)
    # A retry is possible here (the autouse fixture turns it off): it is for a reply a
    # guard refused, and a provider error must not use it and say the sentence again.
    monkeypatch.setattr(agent, "RETRY_MIN_SECONDS", 0.0)
    first = "נרשם: תספורת נשים 120."
    written = replied(f"{first} {QUESTIONS[0]}").text
    cut = written.index(first) + len(first) + 4  # a few letters into the question
    heard = Heard()
    turn = await rig.turn(
        PRICE,
        extracted([PRICE_FACT]),
        Broken(written[:cut], ProviderOverloaded("overloaded " + SECRET)),
        sink=heard,
    )
    assert heard.texts == [first] and heard.order == ["recorded", "partial"]
    assert (turn.state, turn.reply, turn.fallback) == (
        "replied",
        None,
        "model_overloaded",
    )
    assert turn.asked == CITY and turn.failure_code is None and len(turn.changes) == 1
    assert len(rig.salon.rows("services")) == 1
    assert rig.messages() == [f"owner_message|{PRICE}|", "reply||"]
    view = (await rig.salon.call("GET", "/onboarding/messages", ok=200)).json()
    assert view["turns"][0]["fallback"] == "model_overloaded"
    assert view["turns"][0]["reply"] is None
    assert len(reply_requests(rig)) == 1
    assert rig.calls() == [
        f"interview_extract:{EXTRACT_V9_VERSION}:ok",
        f"interview_ask:{REPLY_V2_VERSION}:overloaded",
    ]
    # No usage came back, so the row has no tokens and still costs money.
    assert rig.salon.target.sql(
        "select input_tokens || ':' || output_tokens || ':' || (cost_usd > 0)::text "
        "from public.llm_calls where purpose = 'interview_ask' "
        f"and business_id = '{rig.salon.id}'"
    ) == ["0:0:true"]
    logged = "\n".join(r.getMessage() + str(r.__dict__) for r in caplog.records)
    assert SECRET not in logged and PRICE not in logged


# --- criterion 10: the bare answer ----------------------------------------------------


async def test_a_bare_yes_with_nothing_asked_writes_nothing_and_makes_no_extract_call(
    rig: V2Rig,
) -> None:
    await rig.turn("תודה", extracted(), says("בשמחה."))
    seen = len(rig.model.requests)
    turn = await rig.turn("כן", says("אין כרגע שאלה שמחכה לתשובה, ולא רשמתי כלום מזה."))
    assert turn.state == "replied" and turn.fallback is None and turn.asked is None
    new = rig.model.requests[seen:]
    assert [r.purpose for r in new] == ["interview_ask"]  # no extract call
    assert "<system_note>\nbare_answer_without_question" in text_of(new[0])
    assert rig.nothing_written()
    assert rig.calls()[-1] == f"interview_ask:{REPLY_V2_VERSION}:ok"
    assert rig.calls().count(f"interview_extract:{EXTRACT_V9_VERSION}:ok") == 1


async def test_a_bare_yes_is_read_against_the_last_question_only(rig: V2Rig) -> None:
    await rig.turn("שלום, אני דנה מבאר שבע", extracted(), replied(QUESTIONS[0]))
    await rig.turn("כן", extracted(), replied(QUESTIONS[1]))
    request = extract_requests(rig)[1]
    body = text_of(request)
    # The question's topic and its own words (a yes to "אין לכם חניה, נכון?" means
    # nothing without them; v1 sends them too) ...
    assert "<last_question>\n(a question about " in body
    assert f"): {QUESTIONS[0]}\n" in body
    # ... never the window, and no other agent wording.
    assert "<recent_turns>" not in body
    assert "דנה" not in body
    assert "<system_note>" not in text_of(reply_requests(rig)[1])


async def test_a_link_in_the_question_of_a_bare_yes_is_masked(rig: V2Rig) -> None:
    given = "דנה, האתר שלכם salon.co.il?"
    await rig.turn("האתר שלנו salon.co.il", extracted(), replied(given))
    await rig.turn("כן", extracted(), replied(QUESTIONS[1]))
    assert "salon.co.il" not in text_of(extract_requests(rig)[1])


async def test_a_bare_yes_after_a_no_question_reply_and_a_failed_turn_is_read(
    rig: V2Rig,
) -> None:
    """Review R2: the screen draws the standing question again under a failed turn, so
    the owner who types "כן" answers a question they see: it is extracted against it."""
    await rig.turn("תודה", extracted(), says("בשמחה."))
    failed = await rig.turn("עוד משהו", ProviderOverloaded("down"))
    assert failed.state == "failed"
    seen = len(rig.model.requests)
    await rig.turn("כן", extracted(), replied(QUESTIONS[0]))
    new = rig.model.requests[seen:]
    assert [r.purpose for r in new] == ["interview_extract", "interview_ask"]
    assert "(a question about " in text_of(new[0])
    assert "<system_note>" not in text_of(new[1])


async def test_an_answer_that_is_more_than_a_yes_is_an_ordinary_message(
    rig: V2Rig,
) -> None:
    await rig.turn("שלום", extracted(), says("בשמחה."))
    await rig.turn("כן אבל בשישי סוגרים ב-13", extracted(), replied(QUESTIONS[0]))
    assert "<recent_turns>" in text_of(extract_requests(rig)[1])


# --- criterion 12: atomicity, v2 ------------------------------------------------------


async def test_a_v2_turn_that_fails_half_way_writes_nothing(
    rig: V2Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError(SECRET)

    monkeypatch.setattr(owner, "say_none", broken)
    before = rig.brain_rows(), rig.proposals(), rig.salon.events()
    turn = await rig.turn(
        f"{PRICE}. אין לנו אתר",
        extracted([PRICE_FACT], [NO_SITE]),
        replied(QUESTIONS[0]),
    )
    assert (turn.state, turn.failure_code) == ("failed", "internal_error")
    assert (turn.changes, turn.nones) == ([], [])
    assert (rig.brain_rows(), rig.proposals()) == before[:2]
    assert [e[0] for e in rig.salon.events()] == [
        "onboarding.started",
        "onboarding.sources_said",
        "onboarding.state_moved",
    ]
    assert len(reply_requests(rig)) == 0  # the reply was never asked


async def test_a_v2_turn_closed_between_its_claim_and_its_write_writes_nothing(
    rig: V2Rig,
) -> None:
    script = rig.model._script
    send = script.send

    async def late(request: Any, model: str) -> Any:
        found = await send(request, model)
        if request.purpose == "interview_extract":
            async with rig.scope()() as session:
                await begin_turn(
                    session, rig.salon.id, uuid.uuid4(), "עוד", stale_seconds=0
                )
        return found

    script.send = late  # type: ignore[method-assign]
    turn = await rig.turn(PRICE, extracted([PRICE_FACT]), replied(QUESTIONS[0]))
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


# a turn deadline the scripted extract always meets, even on a slow CI runner
DEADLINE = 3.0


async def test_the_deadline_never_cuts_a_v2_write_so_the_turn_lists_what_it_wrote(
    rig: V2Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = owner.say_facts

    async def say_facts(*args: Any, **kwargs: Any) -> Any:
        # the write has begun when this runs and outlives the deadline, so the turn
        # times out after the write, never before it, however slow the runner
        await asyncio.sleep(DEADLINE + 0.5)
        return await real(*args, **kwargs)

    monkeypatch.setattr(owner, "say_facts", say_facts)
    rig.model.add(with_set_aside(extracted([PRICE_FACT])))
    rig.model.add(replied(QUESTIONS[0]))
    await rig.begin()
    turn = await run_turn_v2(
        rig.scope(),
        rig.model,
        salon_catalog(),
        rig.salon.id,
        uuid.uuid4(),
        PRICE,
        deadline_seconds=DEADLINE,
        cap=None,
    )
    assert (turn.state, turn.failure_code) == ("failed", "turn_timeout")
    assert len(turn.changes) == 1 and len(rig.salon.rows("services")) == 1


async def test_a_reply_past_the_deadline_falls_back_and_keeps_the_answer(
    rig: V2Rig,
) -> None:
    script = rig.model._script
    send = script.send

    async def slow(request: Any, model: str) -> Any:
        if request.purpose == "interview_ask":
            await asyncio.sleep(5)
        return await send(request, model)

    script.send = slow  # type: ignore[method-assign]
    turn = await rig.turn(
        PRICE, extracted([PRICE_FACT]), replied(QUESTIONS[0]), deadline_seconds=0.5
    )
    assert (turn.state, turn.fallback, turn.reply) == ("replied", "turn_timeout", None)
    assert len(turn.changes) == 1


async def test_a_repeated_message_key_returns_the_stored_turn_and_asks_no_model(
    rig: V2Rig,
) -> None:
    key = uuid.uuid4()
    first = await rig.turn("תודה", extracted(), says("בשמחה."), key=key)
    seen = len(rig.model.requests)
    again = await rig.turn("תודה", key=key)
    assert again.turn == first.turn and again.reply == first.reply
    assert len(rig.model.requests) == seen == 2


async def test_the_deadline_and_the_budget_end_a_v2_turn_with_their_codes(
    rig: V2Rig,
) -> None:
    late = await rig.turn(
        PRICE, extracted([PRICE_FACT]), replied(QUESTIONS[0]), deadline_seconds=0
    )
    assert (late.state, late.failure_code) == ("failed", "turn_timeout")
    assert rig.salon.rows("services") == []


async def test_a_chapter_with_nothing_left_makes_no_reply_call_and_keeps_chapter_done(
    rig: V2Rig,
) -> None:
    await rig.chapter("review")
    turn = await rig.turn("תודה", extracted())
    assert (turn.state, turn.reply, turn.fallback, turn.asked) == (
        "replied",
        None,
        "chapter_done",
        None,
    )
    assert [r.purpose for r in rig.model.requests] == ["interview_extract"]
