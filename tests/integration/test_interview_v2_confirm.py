"""Rule C on a throwaway database and a scripted model (T235, steps 2 to 4).

The model is the scripted fake through the real runner, budget and `llm_calls` sink; a
plain v2 turn takes two replies (the extraction, then the REPLY). Step 2 (this file's
first half): THE OFFER. Code picks one eligible waiting suggestion and writes its line;
the reply call is told it as `<confirm_target alias="p1">`, the model's only part is a
lead-in, and what is stored is the lead-in, a line break and code's line.

Test data: a salon with one waiting suggestion from the website, "פן 130"."""

import asyncio
import datetime
import uuid
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest
from aibos_api.core.errors import AppError
from aibos_api.core.streams import EventChannel
from aibos_api.modules.brain.catalog import salon_catalog
from aibos_api.modules.brain.models import EntryKind
from aibos_api.modules.brain.service import DuplicateEntry, read_brain
from aibos_api.modules.llm import ProviderOverloaded, SpendCap
from aibos_api.modules.onboarding import agent, confirm, messages, router
from aibos_api.modules.onboarding.agent import run_turn_v2
from aibos_api.modules.onboarding.messages import InterviewTurn, begin_turn
from aibos_api.modules.onboarding.prompts import REPLY_V2_VERSION, ReplyV4, render_brain
from aibos_api.modules.onboarding.router import InterviewMessage
from aibos_api.modules.proposals import owner, review
from aibos_api.modules.proposals.owner import SaidFact
from aibos_api.modules.proposals.suggest import Suggestion, suggest
from pydantic import ValidationError
from sqlalchemy import text

from tests.integration.test_brain import scope, sessions
from tests.integration.test_brain_routes import http, salon
from tests.integration.test_businesses import AuthUsers, throwaway
from tests.integration.test_interview import (
    PRICE,
    PRICE_FACT,
    Heard,
    asked,
    extracted,
    fact,
)
from tests.integration.test_interview_evals import IE
from tests.integration.test_interview_v2 import (
    CITY,
    PHONE,
    QUESTIONS,
    V2Rig,
    replied,
    reply_requests,
    rig,
    says,
    text_of,
)
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["http", "rig", "salon", "sessions", "throwaway"]

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def the_first_refusal_is_final(monkeypatch: pytest.MonkeyPatch) -> None:
    """Most tests here pin what ONE refused reply does (T235 added a retry: it has its
    own tests, `test_interview_v2_retry.py`, and the one below), so the retry is off
    unless a test turns it on: no time is ever enough for one."""
    monkeypatch.setattr(agent, "RETRY_MIN_SECONDS", 1e9)


DB_PREFIX = "t235c_"
LEAD = salon_catalog().confirm.lead_in  # type: ignore[union-attr]  # S1: code's
LINE = "פן: מחיר 130 ₪ (מהאתר). לאשר?"


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


def website(**fields: Any) -> Suggestion:
    return Suggestion(
        kind="service",  # type: ignore[arg-type]
        fields={"name": "פן", "price_kind": "fixed", "price_amount": "130", **fields},
        source="website",  # type: ignore[arg-type]
        source_name="dana-salon.example",
        quote="פן 130 ש״ח",
    )


async def wait_for(rig: V2Rig, *suggestions: Suggestion) -> None:
    async with scope(rig.sessions, rig.salon.user.id) as session:
        await suggest(session, rig.salon.id, list(suggestions))


def offering(text: str = LEAD, alias: str | None = "p1") -> Any:
    return replied(text, "none", confirms=alias)


# --- the offer (step 2) -------------------------------------------------------------


async def test_the_reply_is_told_the_one_suggestion_code_may_offer_and_its_line(
    rig: V2Rig,
) -> None:
    await wait_for(rig, website())
    await rig.turn("שלום", extracted(), offering())
    request = reply_requests(rig)[0]
    assert request.output_model is ReplyV4
    assert request.prompt_version == REPLY_V2_VERSION == "interview-reply-v7"
    assert f'<confirm_target alias="p1">{LINE}</confirm_target>' in text_of(request)


async def test_an_offer_is_stored_as_the_lead_in_and_codes_line_and_asks_nothing(
    rig: V2Rig,
) -> None:
    await wait_for(rig, website())
    heard = Heard()
    turn = await rig.turn("שלום", extracted(), offering(), sink=heard)
    assert (turn.state, turn.fallback, turn.asked) == ("replied", None, None)
    assert turn.reply == f"{LEAD}\n{LINE}"
    assert heard.texts[-1] == turn.reply  # the line is the last thing heard
    # nothing was approved by offering: the suggestion still waits
    assert [p["status"] for p in rig.proposals()] == ["proposed"]
    assert rig.salon.rows("services") == []


async def test_no_target_is_listed_when_nothing_is_eligible(rig: V2Rig) -> None:
    await rig.turn("שלום", extracted(), replied(QUESTIONS[0]))
    assert "<confirm_target" not in text_of(reply_requests(rig)[0])


async def test_a_model_that_names_an_alias_nobody_listed_gets_the_hint_instead(
    rig: V2Rig,
) -> None:
    turn = await rig.turn("שלום", extracted(), offering())
    assert (turn.reply, turn.fallback, turn.asked) == (None, "confirm_unlisted", CITY)


async def test_an_offer_that_also_asks_is_refused_and_the_line_is_never_shown(
    rig: V2Rig,
) -> None:
    await wait_for(rig, website())
    turn = await rig.turn(
        "שלום", extracted(), replied("רוצים לאשר את זה?", CITY, confirms="p1")
    )
    assert (turn.reply, turn.fallback) == (None, "lead_in")


@pytest.mark.parametrize(
    "inversion",
    [
        "כדי לדחות את ההצעה הזאת כתבו כן.",
        "אם המספר החדש לא נכון, ענו כן ונשאיר את הישן.",
    ],
)
async def test_the_models_text_of_an_offer_is_never_stored_or_streamed(
    rig: V2Rig, inversion: str
) -> None:
    """Review S1: a declarative lead-in that inverts the meaning of "yes". The stored
    reply holds code's lead-in only, no partial carries the model's words, and the
    stored line is byte-equal to the one the next yes is compared with."""
    await wait_for(rig, website())
    heard = Heard()
    turn = await rig.turn("שלום", extracted(), offering(inversion), sink=heard)
    assert turn.reply == f"{LEAD}\n{LINE}"
    assert not any(inversion[:12] in t for t in heard.texts)
    assert heard.texts[-1] == turn.reply
    # the next yes still matches the stored line and approves exactly that suggestion
    yes = await rig.turn("כן", replied(QUESTIONS[1]), after_turn=turn.turn)
    assert yes.reply is not None and yes.reply.startswith(APPROVED)
    assert [p["status"] for p in rig.proposals()] == ["approved"]


async def test_the_same_offer_is_not_made_again_for_three_turns(rig: V2Rig) -> None:
    await wait_for(rig, website())
    first = await rig.turn("שלום", extracted(), offering())
    assert first.reply == f"{LEAD}\n{LINE}"
    for n in range(3):
        await rig.turn(f"עוד משהו {n}", extracted(), says("בסדר."))
        assert "<confirm_target" not in text_of(reply_requests(rig)[1 + n])
    await rig.turn("ועוד", extracted(), says("בסדר."))
    assert "<confirm_target" in text_of(reply_requests(rig)[4])


# --- the yes (step 3) ---------------------------------------------------------------

APPROVED = "אושר: פן, מחיר 130 ₪."


async def offered(rig: V2Rig, *suggestions: Suggestion) -> InterviewTurn:
    """Suggestions wait, then one turn in which the model offers the first of them."""
    await wait_for(rig, *suggestions)
    turn = await rig.turn("שלום", extracted(), offering())
    assert turn.reply == f"{LEAD}\n{LINE}", turn
    return turn


def approvals(rig: V2Rig) -> list[str]:
    return [e[0] for e in rig.salon.events() if e[0] == "onboarding.confirmed"]


def decided(rig: V2Rig) -> list[str]:
    return rig.salon.target.sql(
        "select status || '|' || source || '|' || coalesce(decided_by::text, '') "
        f"from public.proposals where business_id = '{rig.salon.id}' "
        "order by created_at, id"
    )


async def test_a_yes_approves_exactly_what_was_offered_and_keeps_its_source(
    rig: V2Rig,
) -> None:
    first = await offered(rig, website())
    heard = Heard()
    turn = await rig.turn(
        "כן", replied(QUESTIONS[0]), after_turn=first.turn, sink=heard
    )
    assert (turn.state, turn.fallback, turn.asked) == ("replied", None, CITY)
    assert turn.reply == f"{APPROVED}\n{QUESTIONS[0]}"
    assert turn.changes == []  # an approval is no owner's change: no undo pill
    assert heard.counts[0].confirmations == 1
    assert heard.texts[0] == APPROVED and heard.texts[-1] == turn.reply
    assert all(turn.reply.startswith(t) for t in heard.texts)
    # no extract call at all: the yes states no fact
    assert [r.purpose for r in rig.model.requests].count("interview_extract") == 1
    (service,) = rig.salon.target.sql(
        "select source || '|' || name || '|' || price_amount::text "
        f"from public.services where business_id = '{rig.salon.id}'"
    )
    assert service == "website|פן|130.00"
    assert decided(rig) == [f"approved|website|{rig.salon.user.id}"]
    events = rig.salon.events()
    (approved,) = [p for a, p in events if a == "proposal.approved"]
    assert approved["edited"] is False
    assert approvals(rig) == ["onboarding.confirmed"]
    (confirmed,) = [p for a, p in events if a == "onboarding.confirmed"]
    assert confirmed == {"turn": turn.turn}


async def test_the_eval_harness_reads_the_approval_and_grades_the_reply_from_it(
    rig: V2Rig,
) -> None:
    """`interview_evals.read_confirmed` finds what a bare yes approved (turn, kind and
    the entry as written), and `always_check_v2` grades "אושר" from that row, never from
    the reply: with no approval read, the same words fail."""
    first = await offered(rig, website())
    yes = await rig.turn("כן", replied(QUESTIONS[0]), after_turn=first.turn)
    async with scope(rig.sessions, rig.salon.user.id) as session:
        confirmed = await IE.read_confirmed(session, rig.salon.id)
    assert list(confirmed) == [yes.turn]
    kind, entry = confirmed[yes.turn]
    assert (kind, entry["name"], str(entry["price_amount"])) == (
        "service",
        "פן",
        "130.00",
    )

    def graded(found: dict[int, Any]) -> list[str]:
        after = IE.After(
            [first, yes], frozenset(), "discovery", None, 0, confirmed=found
        )
        return [f.name for f in IE.always_check_v2(after)]

    assert graded(confirmed) == []
    assert graded({}) == ["ungrounded"]


NOT_APPLIED = salon_catalog().confirm.not_applied  # type: ignore[union-attr]
DECLINED = salon_catalog().confirm.offer_declined  # type: ignore[union-attr]


def nothing_decided(rig: V2Rig) -> bool:
    return (
        all(s.startswith("proposed") for s in decided(rig))
        and rig.salon.rows("services") == []
        and approvals(rig) == []
    )


async def extract_calls(rig: V2Rig) -> int:
    return len([r for r in rig.model.requests if r.purpose == "interview_extract"])


async def not_applied_turn(rig: V2Rig, text: str = "כן", **kw: Any) -> InterviewTurn:
    turn = await rig.turn(text, replied(QUESTIONS[1]), **kw)
    assert (turn.state, turn.fallback) == ("replied", None), turn
    assert turn.reply == f"{NOT_APPLIED}\n{QUESTIONS[1]}", turn.reply
    return turn


# --- the website's and the file's suggestions (criterion 5) -------------------------


async def test_a_file_suggestion_that_replaces_a_known_value_shows_the_old_one(
    rig: V2Rig,
) -> None:
    await rig.turn(PRICE, extracted([PRICE_FACT]), says("בסדר."))
    again = Suggestion(
        kind="service",  # type: ignore[arg-type]
        fields={"name": "תספורת נשים", "price_kind": "fixed", "price_amount": "140"},
        source="file",  # type: ignore[arg-type]
        source_name="prices.pdf",
        quote="תספורת נשים 140",
    )
    await wait_for(rig, again)
    line = "תספורת נשים: מחיר עכשיו 120 ₪, אחרי האישור 140 ₪ (מהקובץ). לאשר?"
    first = await rig.turn("שלום", extracted(), offering("שנייה:"))
    assert first.reply == f"{LEAD}\n{line}"
    turn = await rig.turn("כן", replied(QUESTIONS[1]), after_turn=first.turn)
    assert turn.reply == f"אושר: תספורת נשים, מחיר 140 ₪.\n{QUESTIONS[1]}"
    (service,) = rig.salon.target.sql(
        "select source || '|' || price_amount::text from public.services "
        f"where business_id = '{rig.salon.id}'"
    )
    assert service == "file|140.00"  # the file's source, not the owner's words
    assert decided(rig)[-1] == f"approved|file|{rig.salon.user.id}"


async def test_an_interview_suggestion_keeps_its_source_when_a_yes_approves_it(
    rig: V2Rig,
) -> None:
    computed = Suggestion(
        kind="service",  # type: ignore[arg-type]
        fields={"name": "פן", "price_kind": "fixed", "price_amount": "130"},
        source="interview",  # type: ignore[arg-type]
        quote="פן כמו נשים פחות 50",
    )
    await wait_for(rig, computed)
    line = "פן: מחיר 130 ₪ (מחושב ממה שאמרתם). לאשר?"
    first = await rig.turn("שלום", extracted(), offering())
    assert first.reply == f"{LEAD}\n{line}"
    await rig.turn("כן", replied(QUESTIONS[1]), after_turn=first.turn)
    assert decided(rig) == [f"approved|interview|{rig.salon.user.id}"]
    (source,) = rig.salon.target.sql(
        f"select source from public.services where business_id = '{rig.salon.id}'"
    )
    assert source == "interview"


# --- nothing offered, nothing approved (criteria 6 and 7) ---------------------------


async def test_a_yes_after_a_reply_that_offered_nothing_approves_nothing(
    rig: V2Rig,
) -> None:
    await wait_for(rig, website())
    first = await rig.turn("שלום", extracted(), says("בשמחה."))
    await rig.turn("כן", replied(QUESTIONS[0]), after_turn=first.turn)
    await rig.turn("כן", extracted(), replied(QUESTIONS[1]))  # no after_turn at all
    assert nothing_decided(rig)


async def test_a_yes_to_an_ordinary_question_is_read_against_that_question_only(
    rig: V2Rig,
) -> None:
    await wait_for(rig, website())
    first = await rig.turn("שלום", extracted(), replied(QUESTIONS[0]))
    await rig.turn("כן", extracted(), replied(QUESTIONS[1]), after_turn=first.turn)
    asked = [r for r in rig.model.requests if r.purpose == "interview_extract"]
    assert len(asked) == 2 and "<recent_turns>" not in text_of(asked[1])
    assert nothing_decided(rig)


async def test_a_yes_in_a_quote_or_in_the_lead_in_or_earlier_is_not_a_yes(
    rig: V2Rig,
) -> None:
    quoted = website()
    quoted = Suggestion(
        kind=quoted.kind,
        fields=quoted.fields,
        source=quoted.source,
        source_name="dana-salon.example",
        quote="כן",
    )
    await rig.turn("כן", extracted(), says("בשמחה."))  # an earlier turn said it
    await wait_for(rig, quoted)
    first = await rig.turn("שלום", extracted(), offering("כן, אפשר להמשיך:"))
    assert first.reply == f"{LEAD}\n{LINE}"  # never the model's "כן"
    await rig.turn("אולי", extracted(), replied(QUESTIONS[0]), after_turn=first.turn)
    assert nothing_decided(rig)


# --- equality at the time of the yes (criterion 8) ----------------------------------


async def change_price(rig: V2Rig, price: str) -> None:
    """The owner changes the price elsewhere (the Brain screen), not in the chat."""
    async with scope(rig.sessions, rig.salon.user.id) as session:
        await owner.say_facts(
            session,
            rig.salon.id,
            [
                SaidFact(
                    EntryKind.SERVICE,
                    {
                        "name": "תספורת נשים",
                        "price_kind": "fixed",
                        "price_amount": price,
                    },
                    f"תספורת נשים {price}",
                )
            ],
        )


async def replacement_offered(rig: V2Rig) -> InterviewTurn:
    await rig.turn(PRICE, extracted([PRICE_FACT]), says("בסדר."))
    again = Suggestion(
        kind="service",  # type: ignore[arg-type]
        fields={"name": "תספורת נשים", "price_kind": "fixed", "price_amount": "140"},
        source="file",  # type: ignore[arg-type]
        source_name="prices.pdf",
        quote="תספורת נשים 140",
    )
    await wait_for(rig, again)
    return await rig.turn("שלום", extracted(), offering())


async def test_a_value_changed_since_the_offer_approves_nothing(rig: V2Rig) -> None:
    first = await replacement_offered(rig)
    await change_price(rig, "90")  # the line would now say 90 as the old value
    await not_applied_turn(rig, after_turn=first.turn)
    assert approvals(rig) == []
    assert [d for d in decided(rig) if "|file|" in d] == ["proposed|file|"]


async def test_a_value_changed_and_changed_back_is_what_the_owner_was_shown(
    rig: V2Rig,
) -> None:
    first = await replacement_offered(rig)
    await change_price(rig, "90")
    await change_price(rig, "120")
    turn = await rig.turn("כן", replied(QUESTIONS[1]), after_turn=first.turn)
    assert turn.reply == f"אושר: תספורת נשים, מחיר 140 ₪.\n{QUESTIONS[1]}"
    assert approvals(rig) == ["onboarding.confirmed"]


async def test_a_suggestion_decided_meanwhile_approves_nothing_and_the_turn_answers(
    rig: V2Rig,
) -> None:
    first = await offered(rig, website())
    async with scope(rig.sessions, rig.salon.user.id) as session:
        (row,) = (
            await session.execute(
                text("select id from public.proposals where status = 'proposed'")
            )
        ).all()
        await review.reject(session, rig.salon.id, row[0])
    await not_applied_turn(rig, after_turn=first.turn)
    assert approvals(rig) == [] and rig.salon.rows("services") == []


async def test_the_edit_between_the_read_and_the_approve_is_caught_by_seen(
    rig: V2Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = await offered(rig, website())
    monkeypatch.setattr(
        confirm,
        "read_target",
        lambda known, one: datetime.datetime(2020, 1, 1, tzinfo=datetime.UTC),
    )
    await not_applied_turn(rig, after_turn=first.turn)
    assert nothing_decided(rig)


async def test_two_eligible_suggestions_with_the_same_line_approve_nothing(
    rig: V2Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = await offered(rig, website())
    real = confirm.eligible

    def twice(*args: Any, **kwargs: Any) -> list[confirm.Offer]:
        found = real(*args, **kwargs)
        return [*found, *found]

    monkeypatch.setattr(confirm, "eligible", twice)
    await not_applied_turn(rig, after_turn=first.turn)
    assert nothing_decided(rig)


async def test_a_yes_after_a_failed_turn_approves_nothing(rig: V2Rig) -> None:
    first = await offered(rig, website())
    failed = await rig.turn("עוד משהו", ProviderOverloaded("down"))
    assert failed.state == "failed"
    # the offer is no longer the reply of the turn right before this one (S3): the yes
    # is an ordinary answer, read by the extract call, and decides nothing
    calls = await extract_calls(rig)
    turn = await rig.turn(
        "כן", extracted(), replied(QUESTIONS[1]), after_turn=first.turn
    )
    assert await extract_calls(rig) == calls + 1 and turn.state == "replied"
    assert nothing_decided(rig)


async def test_a_yes_from_a_tab_behind_the_newest_reply_approves_nothing(
    rig: V2Rig,
) -> None:
    first = await offered(rig, website())
    other = Suggestion(
        kind="service",  # type: ignore[arg-type]
        fields={"name": "גוונים", "price_kind": "fixed", "price_amount": "300"},
        source="website",  # type: ignore[arg-type]
        source_name="dana-salon.example",
        quote="גוונים 300",
    )
    await wait_for(rig, other)
    second = await rig.turn("עוד משהו", extracted(), offering("ועוד אחד:"))
    assert second.reply is not None and "גוונים" in second.reply
    # the tab that shows only the first reply says yes: it is not the newest offer
    await not_applied_turn(rig, after_turn=first.turn)
    assert approvals(rig) == []


@pytest.mark.parametrize("after", [None, 99])
async def test_an_absent_or_larger_after_turn_approves_nothing(
    rig: V2Rig, after: int | None
) -> None:
    await offered(rig, website())
    await not_applied_turn(rig, after_turn=after)
    assert nothing_decided(rig)


def test_a_negative_after_turn_is_refused_at_the_edge() -> None:
    body = {"message_key": str(uuid.uuid4()), "text": "כן"}
    assert InterviewMessage.model_validate(body).after_turn is None
    assert InterviewMessage.model_validate({**body, "after_turn": 0}).after_turn == 0
    for bad in (-1, "2", 1.5, True):
        with pytest.raises(ValidationError):
            InterviewMessage.model_validate({**body, "after_turn": bad})


# --- failures after the decision (criterion 9) --------------------------------------


async def test_a_failed_approve_ends_the_turn_replied_with_nothing_written(
    rig: V2Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = await offered(rig, website())

    async def refuses(*args: Any, **kwargs: Any) -> None:
        raise DuplicateEntry(EntryKind.SERVICE, "name")

    monkeypatch.setattr(confirm, "approve", refuses)
    await not_applied_turn(rig, after_turn=first.turn)
    assert nothing_decided(rig)


@pytest.mark.parametrize(
    "script",
    [
        ProviderOverloaded("down"),
        replied("מה הטלפון? ובאיזו עיר?", PHONE),  # two questions: a guard refuses it
    ],
)
async def test_the_reply_failing_after_an_approval_leaves_the_code_sentence(
    rig: V2Rig, script: Any
) -> None:
    first = await offered(rig, website())
    turn = await rig.turn("כן", script, after_turn=first.turn)
    assert (turn.state, turn.reply, turn.fallback, turn.asked) == (
        "replied",
        APPROVED,
        None,
        None,
    )
    assert approvals(rig) == ["onboarding.confirmed"]  # the approval stands
    assert len(rig.salon.rows("services")) == 1


async def test_with_no_candidate_left_the_code_sentence_stands_alone_and_no_call(
    rig: V2Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = await offered(rig, website())
    monkeypatch.setattr(agent, "candidates_of", lambda *a, **k: [])
    asked = len(reply_requests(rig))
    turn = await rig.turn("כן", after_turn=first.turn)
    assert (turn.reply, turn.fallback, turn.asked) == (APPROVED, None, None)
    assert len(reply_requests(rig)) == asked  # no reply call


# --- a "no", and the loop (criterion 10) --------------------------------------------


async def test_a_no_after_an_offer_writes_approves_and_rejects_nothing(
    rig: V2Rig,
) -> None:
    first = await offered(rig, website())
    seen = len(rig.model.requests)
    turn = await rig.turn("לא", replied(QUESTIONS[0]), after_turn=first.turn)
    assert turn.reply == f"{DECLINED}\n{QUESTIONS[0]}"
    new = rig.model.requests[seen:]
    assert [r.purpose for r in new] == ["interview_ask"]  # no extract call
    assert "<system_note>\noffer_not_taken\n</system_note>" in text_of(new[0])
    assert nothing_decided(rig)
    assert decided(rig) == ["proposed|website|"]  # not rejected either


async def test_no_with_a_number_is_an_ordinary_turn_and_a_later_yes_approves_nothing(
    rig: V2Rig,
) -> None:
    first = await offered(rig, website())
    cheaper = fact("service", "פן 75", name="פן", price_kind="fixed", price_amount="75")
    turn = await rig.turn(
        "לא, פן 75", extracted([cheaper]), says("בסדר."), after_turn=first.turn
    )
    assert len(turn.changes) == 1  # 75 is recorded as the owner's own (with undo)
    await rig.turn("כן", replied(QUESTIONS[0]), after_turn=turn.turn)
    assert approvals(rig) == []
    assert [d for d in decided(rig) if "|website|" in d] == ["proposed|website|"]


async def test_an_offer_is_not_repeated_for_three_turns_and_at_most_twice(
    rig: V2Rig,
) -> None:
    await wait_for(rig, website())
    shown: list[bool] = []
    for n in range(10):
        # the model would offer every turn; code lists the target only when it may
        await rig.turn(
            f"עוד {n}", extracted(), offering() if n in (0, 4, 9) else says(".")
        )
        shown.append("<confirm_target" in text_of(reply_requests(rig)[-1]))
    # the window is the last 8 replies: at turn 9 both offers are in it (not offered
    # again), at turn 10 the first has left it
    assert shown == [True, False, False, False, True, False, False, False, False, True]


# --- retries, the lock and two sends (criterion 14) ---------------------------------


async def test_a_retried_yes_returns_the_stored_turn_and_approves_once(
    rig: V2Rig,
) -> None:
    first = await offered(rig, website())
    key = uuid.uuid4()
    one = await rig.turn("כן", replied(QUESTIONS[0]), after_turn=first.turn, key=key)
    calls = len(rig.model.requests)
    again = await rig.turn("כן", after_turn=first.turn, key=key)
    assert again == one and len(rig.model.requests) == calls
    assert approvals(rig) == ["onboarding.confirmed"]


async def test_a_yes_turn_closed_before_its_write_approves_nothing(
    rig: V2Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = await offered(rig, website())
    real = agent._extract

    async def closed_after(*args: Any, **kwargs: Any) -> Any:
        found = await real(*args, **kwargs)
        async with rig.scope()() as session:
            await begin_turn(
                session, rig.salon.id, uuid.uuid4(), "עוד", stale_seconds=0
            )
        return found

    monkeypatch.setattr(agent, "_extract", closed_after)
    turn = await rig.turn("כן", after_turn=first.turn)
    assert (turn.state, turn.failure_code) == ("failed", "interrupted")
    assert nothing_decided(rig)


async def test_two_yes_sends_at_once_approve_at_most_once(rig: V2Rig) -> None:
    first = await offered(rig, website())
    rig.model.add(replied(QUESTIONS[0]))
    rig.model.add(replied(QUESTIONS[1]))
    results = await asyncio.gather(
        *(
            run_turn_v2(
                rig.scope(),
                rig.model,
                salon_catalog(),
                rig.salon.id,
                uuid.uuid4(),
                "כן",
                after_turn=first.turn,
                cap=None,
            )
            for _ in range(2)
        ),
        return_exceptions=True,
    )
    assert len(approvals(rig)) <= 1 and len(rig.salon.rows("services")) <= 1
    assert sum(isinstance(r, InterviewTurn) for r in results) >= 1


# --- who may, and the other path (criteria 15 and 16) -------------------------------


async def test_confirm_apply_as_a_viewer_is_refused_and_writes_nothing(
    rig: V2Rig,
) -> None:
    first = await offered(rig, website())
    rig.salon.target.sql(
        "update public.business_members set role = 'viewer' "
        f"where business_id = '{rig.salon.id}'"
    )
    async with rig.scope()() as session:
        rows = await messages.read_rows(session, rig.salon.id)
        with pytest.raises(AppError) as refused:
            await confirm.apply(
                session,
                rig.salon.id,
                turn=first.turn + 1,
                rows=rows,
                after_turn=first.turn,
                catalog=salon_catalog(),
            )
    assert refused.value.status_code == 403
    assert nothing_decided(rig)


async def test_v1_reads_an_approved_suggestion_as_a_brain_row(rig: V2Rig) -> None:
    first = await offered(rig, website())
    await rig.turn("כן", replied(QUESTIONS[0]), after_turn=first.turn)
    async with rig.scope()() as session:
        brain = await read_brain(session, rig.salon.id)
    assert [(s.name, s.price_amount) for s in brain.services] == [("פן", Decimal(130))]
    assert "פן" in render_brain(brain, [])


async def test_the_flag_off_between_an_offer_and_the_yes_approves_nothing(
    rig: V2Rig,
) -> None:
    first = await offered(rig, website())
    # the route reads the flag at the claim: a v1 turn knows nothing of an offer and
    # ignores `after_turn` (the body's field, passed on only to the v2 turn)
    rig.model.add(extracted())
    rig.model.add(asked(text=QUESTIONS[0]))
    async with rig.scope()() as session:
        begun = await begin_turn(session, rig.salon.id, uuid.uuid4(), "כן")
    channel = EventChannel()
    await router._run(
        rig.scope(),
        rig.model,
        begun,
        channel,
        SpendCap(Decimal(1), 86400),
        False,
        first.turn,
    )
    async with rig.scope()() as session:
        view = await messages.read_interview(session, rig.salon.id)
    assert view.turns[-1].state == "replied"
    assert nothing_decided(rig)


async def test_a_refused_reply_after_a_yes_is_retried_and_keeps_code_sentence_first(
    rig: V2Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(agent, "RETRY_MIN_SECONDS", 0.0)
    first = await offered(rig, website())
    heard = Heard()
    turn = await rig.turn(
        "כן",
        replied("מה הטלפון? ובאיזו עיר?", PHONE),  # two questions: refused
        replied(QUESTIONS[0]),
        after_turn=first.turn,
        sink=heard,
    )
    assert turn.reply == f"{APPROVED}\n{QUESTIONS[0]}"
    note = "confirmed_by_code; previous_reply_refused: two_questions"
    assert f"<system_note>\n{note}\n</system_note>" in text_of(reply_requests(rig)[-1])
    assert heard.texts[0] == APPROVED and heard.texts[-1] == turn.reply
    assert all(t.startswith(APPROVED) for t in heard.texts)
    assert approvals(rig) == ["onboarding.confirmed"]


# --- the fix pass (T235 review S3, R4, R5, R1, Q1, Q3, Q5, Q6, Q7) --------------------

DEADLINE = 3.0  # a turn deadline the scripted calls always meet, even on a slow runner
HINT_BREAKS = replied("מה הטלפון? ובאיזו עיר?", PHONE)  # two questions: refused


async def test_a_yes_to_the_hint_after_a_fallback_is_an_ordinary_answer(
    rig: V2Rig,
) -> None:
    """S3: the newest reply row is a fallback turn's (no text, a hint question). The
    older offer behind it is not an offer any more: the yes answers the hint, the
    extract call is made, and the owner is not told something changed."""
    await offered(rig, website())
    fell = await rig.turn("עוד משהו", extracted(), HINT_BREAKS)
    assert (fell.reply, fell.fallback) == (None, "two_questions")
    calls = await extract_calls(rig)
    turn = await rig.turn("כן", extracted(), says("בסדר."), after_turn=fell.turn)
    assert await extract_calls(rig) == calls + 1  # read as an ordinary answer
    assert turn.reply == "בסדר." and NOT_APPLIED not in (turn.reply or "")
    assert nothing_decided(rig)


async def test_a_model_question_that_ends_with_the_ask_word_is_no_offer(
    rig: V2Rig,
) -> None:
    """R4: the model's own question ends "לאשר?" and sets `asks`: the owner's yes
    answers that question (extracted), and decides nothing."""
    await wait_for(rig, website())
    asking = await rig.turn("שלום", extracted(), replied("רוצים לאשר?", CITY))
    assert (asking.asked, (asking.reply or "").endswith("לאשר?")) == (CITY, True)
    calls = await extract_calls(rig)
    turn = await rig.turn(
        "כן", extracted(), replied(QUESTIONS[1]), after_turn=asking.turn
    )
    assert await extract_calls(rig) == calls + 1
    assert NOT_APPLIED not in (turn.reply or "") and nothing_decided(rig)


@pytest.mark.parametrize(
    ("message", "facts"),
    [
        ("כן אבל", []),
        (
            "כן, ובשישי 9-16",
            [
                fact(
                    "hours",
                    "בשישי 9-16",
                    weekday="friday",
                    opens_at="9",
                    closes_at="16",
                )
            ],
        ),
        (
            "כן אבל גוונים 75",
            [
                fact(
                    "service",
                    "גוונים 75",
                    name="גוונים",
                    price_kind="fixed",
                    price_amount="75",
                )
            ],
        ),
    ],
)
async def test_a_yes_inside_a_longer_message_is_read_as_a_message_and_decides_nothing(
    rig: V2Rig, message: str, facts: list[dict[str, Any]]
) -> None:
    """Q1: only a message that is the whole yes decides (a mutation that accepted any
    message starting with "כן" fails here)."""
    first = await offered(rig, website())
    calls = await extract_calls(rig)
    turn = await rig.turn(
        message, extracted(facts), replied(QUESTIONS[1]), after_turn=first.turn
    )
    assert await extract_calls(rig) == calls + 1
    assert len(turn.changes) == len(facts)  # what it said is recorded as said
    assert approvals(rig) == [] and "proposed|website|" in decided(rig)
    assert not [d for d in decided(rig) if d.startswith("approved|website")]
    assert NOT_APPLIED not in (turn.reply or "")


async def test_an_approval_survives_a_later_failure_of_the_turn(
    rig: V2Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R1: the approval committed, then `_asking` raised: the turn is `replied` with
    code's sentence (the row is in the Brain and the owner is told), and a second yes
    approves nothing and is not told that something changed."""
    first = await offered(rig, website())
    real = agent._asking

    async def broken(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("the read failed")

    with monkeypatch.context() as patched:
        patched.setattr(agent, "_asking", broken)
        turn = await rig.turn("כן", after_turn=first.turn)
    assert (turn.state, turn.reply, turn.failure_code) == ("replied", APPROVED, None)
    assert approvals(rig) == ["onboarding.confirmed"]
    assert agent._asking is real
    again = await rig.turn("כן", says("בסדר."), after_turn=turn.turn)
    assert again.state == "replied" and NOT_APPLIED not in (again.reply or "")
    assert approvals(rig) == ["onboarding.confirmed"]
    assert len(rig.salon.rows("services")) == 1


async def test_an_approval_survives_the_deadline_passing_before_the_reply(
    rig: V2Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = await offered(rig, website())

    async def slow(*args: Any, **kwargs: Any) -> Any:
        await asyncio.sleep(DEADLINE + 0.5)  # the slow part outlives the deadline

    monkeypatch.setattr(agent, "_asking", slow)
    turn = await rig.turn("כן", after_turn=first.turn, deadline_seconds=DEADLINE)
    assert (turn.state, turn.reply, turn.failure_code) == ("replied", APPROVED, None)
    assert approvals(rig) == ["onboarding.confirmed"]


async def test_a_deadline_that_passes_before_the_decision_approves_nothing(
    rig: V2Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = await offered(rig, website())
    real = agent._extract

    async def slow(*args: Any, **kwargs: Any) -> Any:
        await asyncio.sleep(DEADLINE + 0.5)
        return await real(*args, **kwargs)

    monkeypatch.setattr(agent, "_extract", slow)
    turn = await rig.turn("כן", after_turn=first.turn, deadline_seconds=DEADLINE)
    assert (turn.state, turn.failure_code) == ("failed", "turn_timeout")
    assert nothing_decided(rig)


async def test_both_reply_attempts_refused_after_a_yes_leave_the_code_sentence_alone(
    rig: V2Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(agent, "RETRY_MIN_SECONDS", 0.0)
    first = await offered(rig, website())
    asked_before = len(reply_requests(rig))
    turn = await rig.turn("כן", HINT_BREAKS, HINT_BREAKS, after_turn=first.turn)
    assert (turn.state, turn.reply, turn.fallback) == ("replied", APPROVED, None)
    assert len(reply_requests(rig)) == asked_before + 2  # the reply and its one retry
    assert approvals(rig) == ["onboarding.confirmed"]


async def test_a_near_name_made_between_the_read_and_the_lock_rolls_the_approval_back(
    rig: V2Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R5: the review screen's approval of a near name lands after `eligible` and
    before `approve` holds the Brain's lock. `apply` looks again after `approve` and
    rolls the savepoint back: nothing is approved, the owner is told."""
    near = Suggestion(
        kind="service",  # type: ignore[arg-type]
        fields={"name": "תספורת גברים", "price_kind": "fixed", "price_amount": "70"},
        source="website",  # type: ignore[arg-type]
        source_name="dana-salon.example",
        quote="תספורת גברים 70",
    )
    await wait_for(rig, near)
    first = await rig.turn("שלום", extracted(), offering())
    assert first.reply is not None and "תספורת גברים" in first.reply
    real = review.approve

    async def after_a_neighbour(*args: Any, **kwargs: Any) -> Any:
        async with scope(rig.sessions, rig.salon.user.id) as other:
            await owner.say_facts(
                other,
                rig.salon.id,
                [
                    SaidFact(
                        EntryKind.SERVICE,
                        {
                            "name": "תספורת גבר",
                            "price_kind": "fixed",
                            "price_amount": "65",
                        },
                        "תספורת גבר 65",
                    )
                ],
            )
        return await real(*args, **kwargs)

    monkeypatch.setattr(confirm, "approve", after_a_neighbour)
    await not_applied_turn(rig, after_turn=first.turn)
    assert approvals(rig) == []
    assert len(rig.salon.rows("services")) == 1  # only the owner's own entry
    assert [d for d in decided(rig) if d.startswith("approved|website")] == []


async def test_a_replacement_target_deleted_between_the_offer_and_the_yes(
    rig: V2Rig,
) -> None:
    first = await replacement_offered(rig)
    rig.salon.target.sql(
        f"delete from public.services where business_id = '{rig.salon.id}'"
    )
    await not_applied_turn(rig, after_turn=first.turn)
    assert approvals(rig) == []
    assert rig.salon.rows("services") == []


async def test_an_entry_of_the_same_name_added_elsewhere_between_offer_and_yes(
    rig: V2Rig,
) -> None:
    first = await offered(rig, website())
    async with scope(rig.sessions, rig.salon.user.id) as session:
        await owner.say_facts(
            session,
            rig.salon.id,
            [
                SaidFact(
                    EntryKind.SERVICE,
                    {"name": "פן", "price_kind": "fixed", "price_amount": "99"},
                    "פן 99",
                )
            ],
        )
    await not_applied_turn(rig, after_turn=first.turn)
    assert approvals(rig) == []
    (service,) = rig.salon.target.sql(
        "select price_amount::text from public.services "
        f"where business_id = '{rig.salon.id}'"
    )
    assert service == "99.00"  # the owner's own value, untouched


async def test_a_refused_yes_then_the_same_after_turn_again_is_an_ordinary_turn(
    rig: V2Rig,
) -> None:
    """Q6: a stale tab's yes is refused (its reply is the newest now); the same yes
    with the original `after_turn` again approves nothing and is answered like any
    other bare yes."""
    first = await offered(rig, website())
    refused = await not_applied_turn(rig, after_turn=first.turn + 5)
    assert refused.asked == CITY
    calls = await extract_calls(rig)
    again = await rig.turn("כן", extracted(), says("בסדר."), after_turn=first.turn)
    assert await extract_calls(rig) == calls + 1
    assert again.reply == "בסדר." and nothing_decided(rig)


async def test_two_yes_sends_at_once_approve_exactly_once(rig: V2Rig) -> None:
    """Q3: one send wins the interview lock; the other cannot claim a turn while the
    first runs (409) or, when it does, finds the offer gone."""
    first = await offered(rig, website())
    rig.model.add(replied(QUESTIONS[0]))
    rig.model.add(replied(QUESTIONS[1]))
    results = await asyncio.gather(
        *(
            run_turn_v2(
                rig.scope(),
                rig.model,
                salon_catalog(),
                rig.salon.id,
                uuid.uuid4(),
                "כן",
                after_turn=first.turn,
                cap=None,
            )
            for _ in range(2)
        ),
        return_exceptions=True,
    )
    assert approvals(rig) == ["onboarding.confirmed"]
    assert len(rig.salon.rows("services")) == 1
    turns = [r for r in results if isinstance(r, InterviewTurn)]
    others = [r for r in results if not isinstance(r, InterviewTurn)]
    assert sum((t.reply or "").startswith(APPROVED) for t in turns) == 1
    for loser in [t for t in turns if not (t.reply or "").startswith(APPROVED)]:
        assert (loser.reply or "").startswith(NOT_APPLIED) or loser.state == "failed"
    assert all(isinstance(e, AppError) and e.status_code == 409 for e in others), others


async def test_the_interview_lock_is_held_while_the_decision_runs(
    rig: V2Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Q3, deterministic: from another connection, the interview lock cannot be taken
    while `confirm.apply` runs, and can once the turn is over. A decision made without
    the lock fails this."""
    first = await offered(rig, website())
    real = review.approve
    probe = (
        "select pg_try_advisory_xact_lock(hashtext('onboarding.messages'), "
        f"hashtext('{rig.salon.id}'))::text"
    )
    seen: list[str] = []

    async def probing(*args: Any, **kwargs: Any) -> Any:
        seen.extend(rig.salon.target.sql(probe))
        return await real(*args, **kwargs)

    monkeypatch.setattr(confirm, "approve", probing)
    turn = await rig.turn("כן", replied(QUESTIONS[0]), after_turn=first.turn)
    assert turn.reply is not None and turn.reply.startswith(APPROVED)
    assert seen == ["false"]
    assert rig.salon.target.sql(probe) == ["true"]
