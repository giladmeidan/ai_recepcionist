"""What code reads of a turn on our own diary before a reply is sent (T352): that she
says something was saved (`loop.says_saved`), that the customer has said yes
(`turn.said_yes_to`), and what a reply has wrong (`loop.DiaryLooks.wrong_with`)."""

import uuid
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from aibos_api.modules.receptionist.booking_words import slot_of
from aibos_api.modules.receptionist.conversations import BegunTurn
from aibos_api.modules.receptionist.loop import (
    Answer,
    DiaryLooks,
    Surroundings,
    says_saved,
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
from aibos_api.modules.tools.contracts import BookingSummary, LookedTime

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
