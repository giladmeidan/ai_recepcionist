"""What code reads of a turn on our own diary before a reply is sent (T352): that she
says something was saved (`diary_reply.says_saved`), that the customer has said yes
(`turn.said_yes_to`), and what a reply has wrong (`loop.DiaryLooks.wrong_with`)."""

import asyncio
import time
import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from aibos_api.modules.receptionist.booking_words import slot_of
from aibos_api.modules.receptionist.conversations import BegunTurn
from aibos_api.modules.receptionist.diary_reply import says_saved
from aibos_api.modules.receptionist.loop import (
    Answer,
    DiaryLooks,
    Surroundings,
)
from aibos_api.modules.receptionist.models import (
    ActionRecord,
    StoredReply,
    TextPart,
    TurnOutput,
    TurnView,
)
from aibos_api.modules.receptionist.turn import (
    TurnContext,
    known_bookings,
    said_yes_to,
)
from aibos_api.modules.tools.contracts import BookingSummary, LookedTime, ToolOutcome
from aibos_api.modules.tools.diary_change import PresentAppointment

from tests.support.booking_world import HAIRCUT, TUESDAY, document

ZONE = ZoneInfo("Asia/Jerusalem")
TEN = datetime(TUESDAY.year, TUESDAY.month, TUESDAY.day, 10, tzinfo=ZONE)
NOW = datetime(2027, 5, 31, 8, tzinfo=UTC)
LOOKED = LookedTime(HAIRCUT, TEN, uuid.UUID(int=1), "נועה")
ASKS = "תספורת אישה ביום שלישי 1.6 בשעה 10:00 אצל נועה, על שם תמר לוי. לקבוע?"
BOOKED = ActionRecord(
    tool="create_booking", version=2, result="booked", result_id=uuid.UUID(int=9)
)


@pytest.mark.parametrize(
    ("text", "says"),
    [
        # From the fifth paid run.
        ("תודה, רשמתי אצלי את הרגישות לאמוניה. לקבוע?", True),
        ("לפי הבקשה שלך, ורשמנו את הרגישות ביומן.", True),
        ("Thank you, I've noted your sensitivity.", True),
        ("תודה. לקבוע את התור?", False),
        ("להשאיר הודעה לצוות? לרשום?", False),
        ("עדיין לא רשמתי דבר.", False),
        ("כמו שציינתי, המחיר 120 שקלים.", False),
        ("ציינת רגישות לאמוניה.", False),
        ("אחרי הקביעה נרשום את זה.", False),
    ],
)
def test_what_says_it_was_saved(text: str, says: bool) -> None:
    assert says_saved(text) is says


def turn(
    text: str | None, outcome: Any = "clarify", *actions: ActionRecord
) -> TurnView:
    reply = None
    if text is not None:
        reply = StoredReply(outcome=outcome, parts=[TextPart(text=text)], facts=[])
    return TurnView(
        turn=1,
        customer_text="כן",
        state="failed" if reply is None else "replied",
        reply=reply,
        actions=list(actions),
    )


MADE = turn("נקבע: יום שלישי 1.6 בשעה 10:00 אצל נועה.", "booked", BOOKED)
MORE = "יש לך תור ביום שלישי 1.6 בשעה 10:00 אצל נועה. לקבוע תור נוסף?"


@pytest.mark.parametrize(
    ("history", "yes"),
    [
        ([turn(ASKS)], True),
        ([turn(None)], False),
        # Booked already: by that reply, by the turn that then failed, or earlier.
        ([turn(ASKS, "booked")], False),
        ([turn(ASKS), turn(None, "clarify", BOOKED)], False),
        ([MADE, turn(MORE)], False),
        ([turn(MORE)], True),  # nothing was booked in this chat: that is a new one
    ],
)
def test_a_yes_to_what_is_booked_already_is_no_yes(
    history: list[TurnView], yes: bool
) -> None:
    begun = BegunTurn(
        business_id=uuid.uuid4(),
        conversation_id=uuid.uuid4(),
        turn=9,
        snapshot_id=uuid.uuid4(),
        channel="whatsapp",
        text="כן",
        contact_phone=None,
        contact_name=None,
    )
    context = TurnContext(snapshot=None, history=history)  # type: ignore[arg-type]
    known = known_bookings(history, (), ZONE)
    found = said_yes_to(document(), context, begun, [LOOKED], known, NOW)
    assert (found == LOOKED) is yes


def looks(agreed: LookedTime | None = LOOKED, saved: bool = False) -> DiaryLooks:
    return DiaryLooks(Surroundings(document(), lambda: NOW), [LOOKED], agreed, saved)


def answer(text: str) -> Answer:
    return Answer(TurnOutput(outcome="clarify", text=text, choices=[], facts=[]))


def test_each_thing_is_told_once_and_a_booking_is_told_alone() -> None:
    state = looks()
    noted = answer(f"רשמתי את זה. {ASKS}")
    first = state.wrong_with(noted, set(), set())
    assert first is not None and "Call create_booking now" in first
    assert "no tool has saved" not in first
    # Told to book, she writes the same again: now only what she says of saving.
    second = state.wrong_with(noted, set(), set())
    assert second is not None and "no tool has saved" in second
    assert state.wrong_with(noted, set(), set()) is None and state.rounds == 2


def test_what_was_done_or_tried_is_not_asked_for_again() -> None:
    asks = answer(ASKS)
    told = looks().wrong_with(asks, set(), {"create_booking"})
    assert told is not None and "Call create_booking" not in told
    assert looks().wrong_with(asks, {"booked"}, {"create_booking"}) is None
    assert (
        looks().wrong_with(asks, set(), {"create_booking", "booking_unconfirmed"})
        is None
    )
    noted = answer("רשמתי את ההודעה, והצוות יחזור אליך.")
    assert looks(None).wrong_with(noted, set(), set()) is not None
    assert looks(None, saved=True).wrong_with(noted, set(), set()) is None


def test_a_reply_written_after_a_refused_booking_can_still_be_sent() -> None:
    """It knows of that try, so an extra round that fails does not hide it."""
    state = looks(None)
    state.acted = True
    assert state.wrong_with(answer(ASKS), set(), {"create_booking"}) is not None
    assert state.held is not None and state.acted is False


def test_a_summary_in_her_own_words_is_told_once_and_not_after_a_yes() -> None:
    state = looks(None)
    told = state.wrong_with(answer(ASKS), set(), set())
    assert told is not None and "call propose_booking now" in told
    assert state.wrong_with(answer(ASKS), set(), set()) is None
    state = looks(None)
    state.asked = {"agreed"}  # told to book it: not told to ask again
    assert state.wrong_with(answer(ASKS), set(), set()) is None


def summary(refuses: str = "@") -> BookingSummary:
    return BookingSummary(
        service="תספורת אישה",
        start=TEN,
        person="נועה",
        name="תמר לוי",
        phone=None,
        earlier=(),
        accepts=lambda text: refuses not in text,
    )


CARD = (
    "פרטי התור: תספורת אישה, יום שלישי 1.6 בשעה 10:00, אצל נועה, על שם תמר לוי, "
    "למספר הוואטסאפ הזה.\nלקבוע את התור?"
)


@pytest.mark.parametrize(
    ("said", "kept"),
    [
        ("דנה תפוסה בשעה הזו.", "דנה תפוסה בשעה הזו."),
        ("דנה תפוסה ב-10:00. תודה!", "דנה תפוסה ב-10:00. תודה!"),
        # Asks, claims a booking or a note, offers a time, spoils the summary.
        ("תודה! מתאים לך?", "תודה!"),
        ("נקבע לך תור. המחיר 120 שקלים.", "המחיר 120 שקלים."),
        ("רשמתי את הרגישות. תודה.", "תודה."),
        ("נועה פנויה ב-11:00.\nתודה.", "תודה."),
        ("תודה. @ משהו.", "תודה."),
        # A denial beside an offer, a time in words, a booking that stands.
        ("דנה לא פנויה ב-10:00, היא פנויה ב-17:00.", ""),
        ("אפשר גם בארבע וחצי אצל מיכל. תודה.", "תודה."),
        ("התור מאושר. תודה.", "תודה."),
        ("שיניתי לנועה. הכל מוכן!", ""),
        ("You are all set.", ""),
        ("לקבוע תספורת אישה ביום שלישי 1.6 בשעה 10:00 אצל נועה?", ""),
        ("", ""),
        ("א" * 2100, ""),
    ],
)
def test_her_words_stand_above_the_summary_code_writes(said: str, kept: str) -> None:
    state = looks(None)
    state.customer_texts = ("היי",)
    state.summary = summary()
    ready = state.summed_up(answer(said).output, set(), set(), 1)
    assert ready is not None and ready.held_back == 1
    assert ready.output.text == (f"{kept}\n\n{CARD}" if kept else CARD)
    assert ready.output.choices == ["כן", "לא"]


def test_a_summary_needs_no_words_of_hers_and_goes_after_no_booking() -> None:
    state = looks(None)
    state.customer_texts = ("Hi",)
    state.summary = summary()
    ready = state.summed_up(None, {"message_taken"}, set(), 0)
    assert ready is not None and ready.output.outcome == "clarify"
    assert ready.output.text.endswith("Shall I book it?")
    assert ready.output.choices == ["Yes", "No"]
    taken = answer("Thank you.").output.model_copy(update={"outcome": "message_taken"})
    ready = state.summed_up(taken, {"message_taken"}, set(), 0)
    assert ready is not None and ready.output.outcome == "message_taken"
    ready = state.summed_up(taken, set(), set(), 0)  # nothing was taken
    assert ready is not None and ready.output.outcome == "clarify"
    assert state.summed_up(None, {"booked"}, set(), 0) is None
    assert state.summed_up(None, set(), {"booking_unconfirmed"}, 0) is None
    state.summary = None
    assert state.summed_up(None, set(), set(), 0) is None


@pytest.mark.parametrize(
    ("said", "added"),
    [
        ("הזמן פנוי. לקבוע?", "מה אורך השיער?\nיש רגישות לצבע או לחומרים?"),
        ("מה אורך השיער שלך?", "יש רגישות לצבע או לחומרים?"),
        ("מה אורך השיער? ויש רגישות לחומרים או לצבע?", ""),
        ("How long is your hair, and any allergies?", ""),
        ("Is that OK?", ""),  # may be the question, in other words
        ("The time is free.", "מה אורך השיער?\nיש רגישות לצבע או לחומרים?"),
    ],
)
def test_a_question_of_the_salons_is_never_left_out(said: str, added: str) -> None:
    state = looks(None)
    state.to_ask = ("מה אורך השיער?", "יש רגישות לצבע או לחומרים")
    done = state.complete(answer(said)).output
    assert done.text == (f"{said}\n{added}" if added else said)
    state.to_ask = ()
    assert state.complete(answer(said)).output.text == said


def test_an_english_question_left_out_of_an_english_reply_is_added() -> None:
    state = looks(None)
    state.to_ask = ("Any allergies to hair dye?",)
    done = state.complete(answer("What is your last name?")).output
    assert done.text == "What is your last name?\nAny allergies to hair dye?"


@pytest.mark.parametrize(
    ("text", "choices", "told"),
    [
        # As if the summary came by itself (the review before paid run 10).
        ("תודה תמר, נועה פנויה ביום שלישי 1.6 בשעה 10:00.", [], True),
        ("תודה תמר, נועה פנויה. לקבוע את התור?", [], True),
        ("תודה תמר.", [], True),
        ("תודה תמר, נועה פנויה ביום שלישי 1.6 בשעה 10:00. מתאים?", [], True),
        ("Noa is free on Tuesday at 10:00. Does that work for you?", [], True),
        ("נועה פנויה ביום שלישי. איזו שעה נוחה לך?", [], False),
        ("נועה פנויה ב-10:00. יש רגישות לצבע?", [], False),
        ("בסדר לך שאשאיר הודעה לצוות?", [], False),
        ("נועה פנויה ב-10:00. על איזה שם לקבוע?", [], False),
        ("איזו שעה נוחה?", ["10:00", "11:00"], False),
        ("יש 10:00 או 11:00.", [], False),
        ("כמה זמן נמשך התור שהיה לך?", [], False),
    ],
)
def test_an_answer_with_no_summary_and_no_question_is_told(
    text: str, choices: list[str], told: bool
) -> None:
    state = looks(None)
    eleven = LookedTime(HAIRCUT, TEN.replace(hour=11), LOOKED.person_id, "נועה")
    state.looked.append(eleven)
    output = TurnOutput(outcome="clarify", text=text, choices=choices, facts=[])
    said = state.wrong_with(Answer(output), set(), set())
    assert (said is not None and "call propose_booking now" in said) is told
    if told:  # not where she called for it, or a message was saved in this chat
        assert (
            looks(None).wrong_with(Answer(output), set(), {"propose_booking"}) is None
        )
    if text == "תודה תמר.":
        assert looks(None, saved=True).wrong_with(Answer(output), set(), set()) is None


def outcome(code: str | None = None, **more: Any) -> ToolOutcome:
    return ToolOutcome(
        status="succeeded" if code is None else "refused",
        content="{}",
        is_error=code is not None,
        tool="propose_booking",
        version=2,
        error_code=code,
        **more,
    )


def test_a_second_call_never_takes_the_first_summary_or_a_question_away() -> None:
    state = looks(None)
    state.content_of(outcome("question_not_asked", to_ask=("מה אורך השיער?",)))
    state.content_of(outcome("time_not_offered"))
    assert state.to_ask == ("מה אורך השיער?",)
    alone = state.only_questions()
    assert alone is not None and alone.output.text.strip() == "מה אורך השיער?"
    first = summary()
    assert state.content_of(outcome(summary=first)) == "{}"
    assert "only one booking" in state.content_of(outcome(summary=summary()))
    state.content_of(outcome("time_not_offered"))
    assert state.summary is first and not state.to_ask


def test_a_ready_reply_is_not_lost_to_the_turns_deadline() -> None:
    async def left(spent: float) -> float:
        state = looks(None)
        state.began = time.monotonic() - spent
        return state.round_ends() - asyncio.get_running_loop().time()

    assert asyncio.run(left(5)) == pytest.approx(35, abs=1)
    assert asyncio.run(left(60)) == pytest.approx(20, abs=1)
    assert asyncio.run(left(85)) < 0  # sent at once


def test_the_appointment_the_customer_has_is_not_asked_for_again() -> None:
    more = answer("התור שלך ביום שלישי 1.6 ב-10:00. לקבוע תור נוסף?")
    assert looks(None).wrong_with(more, set(), set()) is not None
    state = looks(None)
    state.booked = (slot_of(TEN),)
    assert state.wrong_with(more, set(), set()) is None


def test_a_time_nobody_looked_for_is_told_but_not_where_the_salon_approves() -> None:
    offer = answer("לקבוע ביום שלישי 1.6 בשעה 15:00?")
    told = looks(None).wrong_with(offer, set(), set())
    assert told is not None and "Your reply offers 15:00" in told
    state = looks(None)
    state.approval = True
    assert state.wrong_with(offer, set(), set()) is None


def which(
    appointments: tuple[PresentAppointment, ...],
    looked: list[LookedTime],
    *choices: str,
    team: tuple[str, ...] | None = ("מיכל", "דנה"),
) -> list[str]:
    """The choices as the customer gets them, under "which one to cancel?"."""
    world = Surroundings(document(), lambda: NOW, appointments=appointments, team=team)
    output = TurnOutput(
        outcome="clarify", text="איזה תור לבטל?", choices=list(choices), facts=[]
    )
    state = DiaryLooks(world, looked, can_change=True)
    return state.complete(Answer(output)).output.choices


def test_choices_are_named_only_where_none_could_be_a_time_of_any_look() -> None:
    def hers(number: int, name: str, start: datetime) -> PresentAppointment:
        return PresentAppointment(
            number,
            uuid.uuid4(),
            str(number),
            name,
            LOOKED.service_id,
            "תספורת אישה",
            start,
            start + timedelta(hours=1),
            LOOKED.person_id,
            LOOKED.person,
            True,
        )

    first, second = LOOKED.start, LOOKED.start + timedelta(days=1)
    two = (hers(1, "תמר לוי", first), hers(2, "נועם לוי", second))
    said = [f"{t:%H:%M}, {t.day}.{t.month}" for t in (first, second)]
    named = [f"{a.name}, {a.start.day}.{a.start.month}, {a.start:%H:%M}" for a in two]
    other = replace(LOOKED, person_id=uuid.uuid4(), person="דנה")
    assert which(two, [], *said) == named
    # The time of an earlier look that the customer has booked since is theirs.
    assert which(two, [LOOKED], *said) == named
    # The same hour with somebody else, from a look of an earlier turn.
    assert which(two, [other], *said) == said
    # Who works there could not be read: a name may be one of theirs.
    assert which(two, [], *said, team=None) == said


TOO_LATE = PresentAppointment(
    1,
    uuid.uuid4(),
    "1",
    "תמר לוי",
    HAIRCUT,
    "תספורת אישה",
    LOOKED.start,
    LOOKED.start + timedelta(hours=1),
    LOOKED.person_id,
    LOOKED.person,
    False,
)


def left(
    *appointments: PresentAppointment,
    texts: tuple[str, ...] = ("אפשר לבטל את התור שלי מחר?", "אז תעבירי הודעה שלא אגיע"),
    confirmed: frozenset[str] = frozenset({"message_taken"}),
    facts: tuple[str, ...] = ("policies/1",),
    tried: frozenset[str] = frozenset(),
) -> str | None:
    world = Surroundings(document(), lambda: NOW, appointments=appointments)
    state = DiaryLooks(world, [], can_change=True, customer_texts=texts)
    hers = TurnOutput(
        outcome="message_taken",
        text="ביטלתי את הבקשה ורשמתי לצוות.",
        choices=["תודה"],
        facts=list(facts),
    )
    found = state.message_left(hers, set(confirmed), set(tried))
    assert found is None or not found.output.choices
    return None if found is None else found.output.text


def test_a_message_left_where_it_is_too_late_is_told_by_code() -> None:
    assert left(TOO_LATE) == (
        "רשמתי את ההודעה לצוות. התור ביום שלישי 1.6 בשעה 10:00, אצל נועה, על שם "
        "תמר לוי, עדיין קבוע: לא בוצע בו שינוי. הצוות יחזור אליכם."
    )
    english = left(TOO_LATE, texts=("Cancel my appointment", "Please tell them"))
    assert english is not None and "still stands" in english


def test_any_other_turn_with_a_message_keeps_her_words() -> None:
    assert left(replace(TOO_LATE, changeable=True)) is None
    assert left() is None
    assert left(TOO_LATE, TOO_LATE) is None
    assert left(TOO_LATE, texts=("תגידי להם שאאחר קצת",)) is None
    assert left(TOO_LATE, texts=("אפשר שיתקשרו אליי בטלפון?",)) is None
    assert left(TOO_LATE, texts=("תתקשרו אליי בטל' 050-0000000",)) is None
    # The change was asked about earlier, and they have moved on since.
    earlier = ("אפשר לבטל את התור?", "טוב, אגיע", "תשאירי הודעה לגבי קרטין")
    assert left(TOO_LATE, texts=earlier) is None
    assert left(TOO_LATE, confirmed=frozenset()) is None
    assert left(TOO_LATE, confirmed=frozenset({"message_taken", "booked"})) is None
    assert left(TOO_LATE, tried=frozenset({"booking_unconfirmed"})) is None
    # She answers something else of the salon too.
    assert left(TOO_LATE, facts=("policies/1", "services/2")) is None
