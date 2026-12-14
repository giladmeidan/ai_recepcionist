"""The chapters stay on the screen and the server does not hold the agent to them
(T237, criteria 4 to 6; ScriptedLLM, real DB).

Step 2, the open question: a question the agent asked in another chapter stands, for the
screen (with the flag on) and for the next extract's `<last_question>`; with the flag
off the screen shows the chapter's own first question as it always did; a "לא עכשיו", a
move or an answer ends it.

Step 3, the chapter's end: the turn after which the chapter has nothing left to ask
still makes the reply call, with no candidates and the note `chapter_end`; the reply
answers and asks nothing, stored with text, `asked` and `fallback` NULL; a reply that
asks anyway is refused, retried once, then ends `chapter_done` with no text; going back
to an earlier part is only a follow-up of what the owner just said."""

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from aibos_api.core.db import SessionFactory
from aibos_api.modules.brain.catalog import salon_catalog
from aibos_api.modules.onboarding import agent, context
from aibos_api.modules.onboarding.chapters import Chapter, chapter_of
from aibos_api.modules.onboarding.messages import Ending, append_ending, begin_turn

from tests.integration.test_brain import sessions
from tests.integration.test_brain_routes import Salon, http, salon
from tests.integration.test_businesses import AuthUsers, Target, throwaway
from tests.integration.test_interview import fact, served
from tests.integration.test_interview_v2 import (
    CITY,
    V2Rig,
    replied,
    reply_requests,
    says,
    text_of,
)
from tests.integration.test_interview_v2_confirm import (
    APPROVED,
    LEAD,
    LINE,
    offering,
    wait_for,
    website,
)
from tests.integration.test_interview_v2_flag import get_view, with_flag
from tests.integration.test_interview_v2_set_aside import candidates_of_request, ex
from tests.integration.test_setup_spend_cap import CAP, nothing_written, spend, through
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


# --- going back, driven by the turn (criterion 4) -------------------------------------

WEEK_DONE = (
    "array["
    + ",".join(
        f"'hours.{d}'" for d in ("sunday", "monday", "tuesday", "wednesday", "thursday")
    )
    + "]"
)
FRIDAY = fact(
    "hours", "ביום שישי פתוחים 9–13", weekday="friday", opens_at="9", closes_at="13"
)


async def test_in_policies_a_message_about_hours_may_be_followed_by_an_hours_question(
    throwaway: Target, rig: V2Rig
) -> None:
    await rig.chapter("policies", passed=WEEK_DONE)  # only Saturday is left of hours
    turn = await rig.turn(
        "ביום שישי פתוחים 9–13",
        ex([FRIDAY]),
        replied("ומה שעות הפתיחה בשבת?", SATURDAY),
    )
    assert (turn.state, turn.asked, turn.fallback) == ("replied", SATURDAY, None)
    listed = candidates_of_request(reply_requests(rig)[0])
    assert len(listed) <= 6
    assert SATURDAY in listed  # a follow-up of what was just said, from another part
    body = text_of(reply_requests(rig)[0])
    saturday = next(ln for ln in body.splitlines() if ln.startswith(f"- {SATURDAY}:"))
    # reply-v7: what was just spoken of is marked, listed first, and stands
    assert "(another part, just spoken of)" in saturday
    assert "(this part)" in body
    async with served(with_flag(throwaway, True), rig.model) as app:
        question = (await get_view(through(rig.salon, app.http)))["open_question"]
    assert (question["requirement"], question["text"]) == (
        SATURDAY,
        "ומה שעות הפתיחה בשבת?",
    )


async def test_an_earlier_part_not_touched_by_the_message_is_not_offered_far_down(
    rig: V2Rig,
) -> None:
    """Hours are not among the three from other parts when the message was not about
    them: asking one is `off_list`, and the answer stays recorded."""
    await rig.chapter("policies")
    turn = await rig.turn("היי", ex(), replied("ומה שעות הפתיחה בשבת?", SATURDAY))
    assert (turn.reply, turn.fallback, turn.asked) == (
        None,
        "off_list",
        "policies.cancellation",
    )
    assert SATURDAY not in candidates_of_request(reply_requests(rig)[0])


async def test_a_bare_no_to_a_question_taken_back_to_another_part_is_read_against_it(
    rig: V2Rig,
) -> None:
    await rig.chapter("policies", passed=WEEK_DONE)
    first = await rig.turn(
        "ביום שישי פתוחים 9–13", ex([FRIDAY]), replied("ומה בשבת?", SATURDAY)
    )
    assert first.asked == SATURDAY
    await rig.turn("לא", ex(), replied("ומה מדיניות הביטול?", CANCELLATION))
    extracts = [r for r in rig.model.requests if r.purpose == "interview_extract"]
    topic = context.question_about(salon_catalog(), SATURDAY)
    assert f"<last_question>\n{topic}: ומה בשבת?\n" in text_of(extracts[1])


# --- criterion 5: the chapter's end ---------------------------------------------------

UNDERSTOOD = "הבנתי, תודה."
ALL_BUT_CITY = (
    "location.phone",
    "location.street",
    "location.website",
    "location.email",
    "location.arrival_notes",
)
CITY_FACT = fact("location", "הסלון שלי בנהריה", city="נהריה")
OWNER_CITY = "הסלון שלי בנהריה"
ONE_LEFT = "array[" + ",".join(f"'{r}'" for r in ALL_BUT_CITY) + "]"
ALL_PASSED = "array[" + ",".join(f"'{r}'" for r in (*ALL_BUT_CITY, CITY)) + "]"


async def test_the_turn_that_finishes_a_chapter_makes_the_reply_call_and_asks_nothing(
    throwaway: Target, rig: V2Rig, caplog: pytest.LogCaptureFixture
) -> None:
    await rig.chapter("business", passed=ONE_LEFT)
    turn = await rig.turn(
        "הסלון שלי בנהריה, ומה זה אומר?",
        ex([CITY_FACT]),
        says(UNDERSTOOD),
    )
    assert (turn.state, turn.asked, turn.fallback) == ("replied", None, None)
    assert turn.reply == UNDERSTOOD
    assert rig.salon.rows("business_locations") != []
    (request,) = reply_requests(rig)
    body = text_of(request)
    assert "<candidates>\n(none)\n</candidates>" in body
    assert "<system_note>\nchapter_end\n</system_note>" in body
    # the screen: no open question, with the flag off and on
    assert (await get_view(rig.salon))["open_question"] is None
    async with served(with_flag(throwaway, True), rig.model) as app:
        view = await get_view(through(rig.salon, app.http))
    assert view["open_question"] is None
    assert (view["turns"][0]["reply"], view["turns"][0]["asked"]) == (
        UNDERSTOOD,
        None,
    )


async def test_a_reply_that_asks_at_a_chapters_end_is_refused_retried_then_chapter_done(
    rig: V2Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(agent, "RETRY_MIN_SECONDS", 0.0)
    await rig.chapter("business", passed=ONE_LEFT)
    turn = await rig.turn(
        OWNER_CITY,
        ex([CITY_FACT]),
        replied(f"{UNDERSTOOD} מה השעות?", "hours.sunday"),
        replied(f"{UNDERSTOOD} מה השעות?", "hours.sunday"),
    )
    assert (turn.state, turn.reply, turn.asked, turn.fallback) == (
        "replied",
        None,
        None,
        "chapter_done",
    )
    assert len(reply_requests(rig)) == 2  # the first and the one retry
    retry = text_of(reply_requests(rig)[1])
    assert "previous_reply_refused: off_list" in retry
    # the retry repeats what the first request said: the chapter's end, no candidates
    assert "chapter_end" in retry and "<candidates>\n(none)\n</candidates>" in retry
    assert (await get_view(rig.salon))["open_question"] is None
    assert len(rig.salon.rows("business_locations")) == 1  # the answer stays recorded


async def test_a_question_mark_with_asks_none_is_refused_the_same_way(
    rig: V2Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(agent, "RETRY_MIN_SECONDS", 0.0)
    await rig.chapter("business", passed=ONE_LEFT)
    turn = await rig.turn(
        OWNER_CITY,
        ex([CITY_FACT]),
        says(f"{UNDERSTOOD} עוד משהו?"),
        says(f"{UNDERSTOOD} עוד משהו?"),
    )
    assert (turn.reply, turn.fallback) == (None, "chapter_done")
    retry = text_of(reply_requests(rig)[1])
    assert "previous_reply_refused: question_when_none" in retry
    assert "chapter_end" in retry and "<candidates>\n(none)\n</candidates>" in retry


async def test_the_retry_may_answer_and_then_the_turn_is_an_ordinary_chapter_end(
    rig: V2Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(agent, "RETRY_MIN_SECONDS", 0.0)
    await rig.chapter("business", passed=ONE_LEFT)
    turn = await rig.turn(
        OWNER_CITY,
        ex([CITY_FACT]),
        replied("מה השעות?", "hours.sunday"),
        says(UNDERSTOOD),
    )
    assert (turn.reply, turn.asked, turn.fallback) == (UNDERSTOOD, None, None)


async def test_a_failed_reply_call_at_a_chapters_end_falls_back_to_chapter_done(
    rig: V2Rig,
) -> None:
    await rig.chapter("business", passed=ONE_LEFT)
    turn = await rig.turn(OWNER_CITY, ex([CITY_FACT]))  # no reply scripted
    assert (turn.state, turn.reply, turn.asked, turn.fallback) == (
        "replied",
        None,
        None,
        "chapter_done",
    )
    assert len(rig.salon.rows("business_locations")) == 1


async def test_the_next_turns_about_hours_are_recorded_and_ask_nothing(
    rig: V2Rig,
) -> None:
    await rig.chapter("business", passed=ALL_PASSED)
    sunday = fact(
        "hours", "ראשון פתוחים 9–19", weekday="sunday", opens_at="9", closes_at="19"
    )
    first = await rig.turn("ראשון פתוחים 9–19", ex([sunday]), says(UNDERSTOOD))
    assert (first.reply is not None, first.asked, first.fallback) == (True, None, None)
    monday = fact(
        "hours", "שני פתוחים 9–19", weekday="monday", opens_at="9", closes_at="19"
    )
    second = await rig.turn("שני פתוחים 9–19", ex([monday]), says(UNDERSTOOD))
    assert (second.reply is not None, second.asked, second.fallback) == (
        True,
        None,
        None,
    )
    assert len(rig.salon.rows("business_hours")) == 2
    assert all(
        "<candidates>\n(none)\n</candidates>" in text_of(r) for r in reply_requests(rig)
    )
    assert (await get_view(rig.salon))["open_question"] is None


async def test_a_bare_yes_to_an_offer_at_a_chapters_end_gets_codes_sentence_and_no_call(
    rig: V2Rig,
) -> None:
    await rig.chapter("business", passed=ALL_PASSED)
    await wait_for(rig, website())
    offer = await rig.turn("שלום", extracted_nothing(), offering())
    assert (offer.reply, offer.asked) == (f"{LEAD}\n{LINE}", None)
    before = len(rig.model.requests)
    yes = await rig.turn("כן", after_turn=offer.turn)
    assert (yes.state, yes.reply, yes.asked, yes.fallback) == (
        "replied",
        APPROVED,
        None,
        None,
    )
    assert len(rig.model.requests) == before  # no extract, no reply call
    assert [p["status"] for p in rig.proposals()] == ["approved"]


def extracted_nothing() -> Any:
    return ex()


async def test_in_review_a_turn_still_ends_chapter_done_with_no_call(
    rig: V2Rig,
) -> None:
    await rig.chapter("review")
    turn = await rig.turn("שלום", ex())
    assert (turn.state, turn.reply, turn.fallback) == ("replied", None, "chapter_done")
    assert [r.purpose for r in rig.model.requests] == ["interview_extract"]


async def test_a_list_the_cooldown_emptied_is_never_read_as_a_chapters_end(
    rig: V2Rig,
) -> None:
    """Nothing is askable outside the business chapter and its one question was asked
    in both of the latest replies: the cooldown would empty the list, so it keeps it;
    the chapter has something left, so this is not a chapter's end. Two guards hold
    this and each covers the other (`cooled` keeps a part's last question; so does
    `candidates_v2`; the end itself is read from the uncooled list), so this test cannot
    go red for one of them alone: `test_status_cooldown.py` and
    `test_status_v2_ranking.py` pin each; this one pins the three together."""
    elsewhere = [
        r.id
        for r in salon_catalog().requirements
        if chapter_of(r.id) not in (None, Chapter.BUSINESS)
    ]
    ids = (*ALL_BUT_CITY, *elsewhere)
    await rig.chapter(
        "business", passed="array[" + ",".join(f"'{i}'" for i in ids) + "]"
    )
    for n in range(2):
        async with rig.scope()() as session:
            begun = await begin_turn(session, rig.salon.id, uuid.uuid4(), f"הודעה {n}")
        await append_ending(rig.scope(), begun, Ending(body="באיזו עיר?", asked=CITY))
    turn = await rig.turn("היי", ex(), replied("באיזו עיר הסלון?", CITY))
    assert (turn.asked, turn.fallback) == (CITY, None)
    assert candidates_of_request(reply_requests(rig)[0]) == [CITY]
    assert "chapter_end" not in text_of(reply_requests(rig)[0])


async def test_a_refusal_at_a_chapters_end_with_no_time_for_the_retry_is_one_call(
    rig: V2Rig,
) -> None:
    """The file's default (`RETRY_MIN_SECONDS` huge): no time for a whole second call,
    so the first refusal is final: one reply call, then today's end card."""
    await rig.chapter("business", passed=ONE_LEFT)
    turn = await rig.turn(
        OWNER_CITY, ex([CITY_FACT]), replied(f"{UNDERSTOOD} מה השעות?", "hours.sunday")
    )
    assert (turn.state, turn.reply, turn.asked, turn.fallback) == (
        "replied",
        None,
        None,
        "chapter_done",
    )
    assert len(reply_requests(rig)) == 1
    assert len(rig.salon.rows("business_locations")) == 1


async def test_the_later_chapter_ends_when_nothing_put_off_is_left(
    rig: V2Rig,
) -> None:
    """`later` holds what the owner put off: when the answer takes the last one, the
    turn is a chapter's end like any other (a reply with no candidates)."""
    await rig.chapter("later", skipped="array['location.phone']")
    phone = fact("location", "הטלפון 04-9550123", phone="04-9550123")
    turn = await rig.turn("הטלפון 04-9550123", ex([phone]), says(UNDERSTOOD))
    assert (turn.state, turn.reply, turn.asked, turn.fallback) == (
        "replied",
        UNDERSTOOD,
        None,
        None,
    )
    (request,) = reply_requests(rig)
    body = text_of(request)
    assert "<candidates>\n(none)\n</candidates>" in body and "chapter_end" in body
    assert (await get_view(rig.salon))["open_question"] is None


async def test_a_chapter_end_message_that_touches_another_parts_group_lists_nothing(
    rig: V2Rig,
) -> None:
    """The last item of this part and a fact of another part's group in one message:
    the follow-up group would be listed outside a chapter's end, but at its end code
    gives none, so the reply asks nothing (and asking the hours question is refused)."""
    await rig.chapter("business", passed=ONE_LEFT)
    turn = await rig.turn(
        f"{OWNER_CITY}. ביום שישי פתוחים 9–13",
        ex([CITY_FACT, FRIDAY]),
        says(UNDERSTOOD),
    )
    assert (turn.reply, turn.asked, turn.fallback) == (UNDERSTOOD, None, None)
    assert len(rig.salon.rows("business_hours")) == 1
    (request,) = reply_requests(rig)
    body = text_of(request)
    assert "<candidates>\n(none)\n</candidates>" in body and "chapter_end" in body
    assert (await get_view(rig.salon))["open_question"] is None


async def test_at_a_chapters_end_asking_about_the_hours_just_spoken_of_is_off_list(
    rig: V2Rig,
) -> None:
    await rig.chapter("business", passed=ONE_LEFT)
    turn = await rig.turn(
        f"{OWNER_CITY}. ביום שישי פתוחים 9–13",
        ex([CITY_FACT, FRIDAY]),
        replied(ASK_SATURDAY, SATURDAY),
    )
    assert (turn.reply, turn.asked, turn.fallback) == (None, None, "chapter_done")


async def test_a_chapter_end_turn_at_the_daily_cap_stops_before_any_call(
    rig: V2Rig,
) -> None:
    await rig.chapter("business", passed=ONE_LEFT)
    await spend(rig, CAP, "interview_ask")
    turn = await rig.turn(OWNER_CITY, daily_cap_usd=CAP)
    assert rig.model.requests == []
    assert (turn.state, turn.failure_code, turn.reply) == (
        "failed",
        "budget_exhausted",
        None,
    )
    nothing_written(rig)


async def test_the_first_turn_of_a_chapter_with_things_left_is_not_a_chapters_end(
    rig: V2Rig,
) -> None:
    await rig.chapter("business")
    await rig.turn("היי", ex(), replied("באיזו עיר?", CITY))
    body = text_of(reply_requests(rig)[0])
    assert "chapter_end" not in body and "(this part)" in body
