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
from aibos_api.modules.tools.contracts import LookedTime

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
    assert looks().wrong_with(asks, set(), {"create_booking"}) is None
    assert looks().wrong_with(asks, {"booked"}, {"create_booking"}) is None
    assert looks(None).wrong_with(asks, set(), set()) is None
    noted = answer("רשמתי את ההודעה, והצוות יחזור אליך.")
    assert looks(None).wrong_with(noted, set(), set()) is not None
    assert looks(None, saved=True).wrong_with(noted, set(), set()) is None


def test_a_reply_written_after_a_refused_booking_can_still_be_sent() -> None:
    """It knows of that try, so an extra round that fails does not hide it."""
    state = looks(None)
    state.acted = True
    unnamed = answer("Tuesday 1.6 at 10:00 with Noa. Shall I book it?")
    assert state.wrong_with(unnamed, set(), {"create_booking"}) is not None
    assert state.held is not None and state.acted is False


def test_a_summary_that_leaves_out_the_name_is_told_once() -> None:
    state = looks(None)
    state.customer_texts = ("אפשר תספורת אישה? שמי תמר לוי",)
    unnamed = answer(ASKS.replace(", על שם תמר לוי", ""))
    told = state.wrong_with(unnamed, set(), set())
    assert told is not None and "the name it is booked under, so" in told
    assert state.wrong_with(unnamed, set(), set()) is None
    other = answer(ASKS.replace("תמר", "ליה"))
    assert looks(None).wrong_with(other, set(), set()) is None  # no name known
    state = looks(None)
    state.customer_texts = ("שמי תמר לוי",)
    assert state.wrong_with(other, set(), set()) is not None
    state = looks(None)
    state.phone_known = False
    told = state.wrong_with(answer(ASKS), set(), set())
    assert told is not None and "the phone number" in told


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


def test_a_question_the_guard_misreads_is_told_unless_a_booking_was_tried() -> None:
    misread = answer(ASKS.replace(". לקבוע?", ", למספר שממנו נכתבה ההודעה, לקבוע?"))
    told = looks(None).wrong_with(misread, set(), set())
    assert told is not None and "say it without them" in told and "ההודעה" in told
    assert "הוואטסאפ הזה" in told
    assert looks(None).wrong_with(misread, set(), {"create_booking"}) is None
    state = looks(None)
    state.to_read_back = True  # it was refused only for its read-back
    assert state.wrong_with(misread, set(), {"create_booking"}) is not None
    state = looks(None)
    state.phone_known = False
    told = state.wrong_with(answer(misread.output.text + " 0501234567"), set(), set())
    assert told is not None and "הוואטסאפ" not in told
    state = looks(None)
    state.asked = {"agreed"}  # told to book it: not told to ask again
    assert state.wrong_with(misread, set(), set()) is None


def test_a_summary_that_names_two_or_nobody_as_needed_is_told() -> None:
    two = answer("אצל דנה תפוס. " + ASKS)
    state = looks(None)
    state.looked = [*state.looked, LookedTime(HAIRCUT, TEN, uuid.UUID(int=2), "דנה")]
    told = state.wrong_with(two, set(), set())
    assert told is not None and "still say that this person is not free" in told
    bare = answer(ASKS.replace("אצל נועה", "נועה תטפל בך"))
    told = looks(None).wrong_with(bare, set(), set())
    assert told is not None and "with נועה" in told
