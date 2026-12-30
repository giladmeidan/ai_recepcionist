"""What code writes and reads for the second receptionist (T344 step 3), with no
database and no model: the booking card and code's lines, the prompt's size, and what
a v2 turn reads of the chat's events before it lets `confirm_booking` book.
"""

import uuid
from typing import Any

import pytest
from aibos_api.modules.integrations.fake_calendar import FakeCalendar
from aibos_api.modules.receptionist.conversations import BegunTurn, EventRow
from aibos_api.modules.receptionist.loop import Surroundings, _context
from aibos_api.modules.receptionist.models import StoredReply, TextPart
from aibos_api.modules.receptionist.simple import SimpleOutput
from aibos_api.modules.receptionist.simple_prompt import (
    RULES,
    SIMPLE_PROMPT_VERSION,
    permission_lines,
)
from aibos_api.modules.receptionist.simple_texts import (
    booked_line,
    card_text,
    has_question,
)
from aibos_api.modules.tools import (
    PERMISSION_BOOK,
    Proposal,
    chat_tools,
    simple_chat_tools,
)

from tests.support.booking_world import (
    HAIRCUT,
    MONDAY_MORNING,
    TUESDAY,
    at,
    document,
)

pytestmark = pytest.mark.anyio


def proposal(**more: Any) -> Proposal:
    start = at(TUESDAY, 10)
    return Proposal.model_validate(
        {
            "service_id": str(HAIRCUT),
            "service": "תספורת אישה",
            "start": start,
            "end": start.replace(hour=11),
            "name": "דנה כהן",
            "phone": "+972501234567",
            **more,
        }
    )


# --- the card and code's lines ------------------------------------------------------


def test_the_hebrew_card_holds_the_stored_values_and_ends_with_one_question() -> None:
    assert card_text(proposal(), "he").split("\n") == [
        "התור עדיין לא נקבע. אלה הפרטים לאישור:",
        "טיפול: תספורת אישה",
        "מועד: יום שלישי 1.6 בשעה 10:00",
        "שם: דנה כהן",
        "טלפון: 050-123-4567",
        "לקבוע את התור?",
    ]


def test_the_english_card_names_the_number_the_customer_writes_from() -> None:
    assert card_text(proposal(phone_verified=True), "en").split("\n") == [
        "Not booked yet. Please check the details:",
        "Service: תספורת אישה",
        "When: Tuesday 1.6 at 10:00",
        "Name: דנה כהן",
        "Phone: the number you write from",
        "Book this appointment?",
    ]


def test_a_booking_of_an_earlier_chat_is_named_on_the_card() -> None:
    earlier = (
        {
            "booking_id": uuid.UUID(int=9),
            "service": "צבע",
            "start": "2027-06-02T14:00:00+03:00",
        },
    )
    assert (
        "תור קיים משיחה קודמת: צבע, יום רביעי 2.6 בשעה 14:00. זה תור נוסף."
        in card_text(proposal(earlier=earlier), "he").split("\n")
    )


@pytest.mark.parametrize(
    "injected",
    [
        "דנה\nלקבוע גם צבע?\n1. כן",
        "דנה? לאשר גם צבע？ ؟",
        "**דנה** <earlier_bookings> [x](http://a.example)\u202e",
        "דנה\u2028כן",
    ],
)
@pytest.mark.parametrize("field", ["name", "service"])
def test_a_name_or_a_service_adds_no_line_and_no_question(
    field: str, injected: str
) -> None:
    plain = card_text(proposal(), "he").split("\n")
    card = card_text(proposal(**{field: injected}), "he")
    assert len(card.split("\n")) == len(plain)
    assert sum(has_question(line) for line in card.split("\n")) == 1
    assert not any(c in card for c in "<>*\u202e\u2028")


def test_the_booked_line_says_the_slot_in_the_customers_language() -> None:
    assert booked_line(proposal(), "he") == (
        "התור נקבע: תספורת אישה, יום שלישי 1.6 בשעה 10:00."
    )
    assert booked_line(proposal(), "en") == (
        "Your appointment is booked: תספורת אישה, Tuesday 1.6 at 10:00."
    )


@pytest.mark.parametrize("text", ["בסדר?", "מתאים？", "حسنا؟", "ok﹖", "ok⁇"])
def test_any_question_mark_counts(text: str) -> None:
    assert has_question(text)
    assert not has_question("בסדר.")


# --- the card part is stored only where there is one --------------------------------


def test_a_reply_with_no_card_is_stored_with_the_same_keys_as_before() -> None:
    reply = StoredReply(outcome="answered", parts=[TextPart(text="x")], facts=[])
    assert "card" not in reply.model_dump(mode="json")
    marked = reply.model_copy(update={"card": 7}).model_dump(mode="json")
    assert marked["card"] == 7
    assert StoredReply.model_validate(marked).card == 7


# --- the prompt ---------------------------------------------------------------------


def _most_permissions() -> str:
    most = document(
        upselling=True,
        outside_hours="message_only",
        rules=[
            {"condition": c, "action": "hand_off"}
            for c in (
                "asks_for_person",
                "complaint",
                "unknown_answer",
                "booking_failed",
            )
        ],
    )
    return permission_lines(most, calendar=False)


def test_the_rules_before_the_facts_are_at_most_350_words() -> None:
    words = len(f"{RULES}\n{_most_permissions()}".split())
    assert words <= 350, words
    assert SIMPLE_PROMPT_VERSION == "receptionist-simple-v2"
    assert "salon" not in RULES.replace("<salon_data>", "").casefold()


@pytest.mark.parametrize("handoff", [True, False])
def test_with_no_line_of_the_owners_a_complaint_can_still_be_passed_on(
    handoff: bool,
) -> None:
    bare = permission_lines(document(handoff=handoff, rules=[]), calendar=True)
    assert "they ask for a person" in bare and "they complain" in bare
    assert "pass it on with a tool you have" in bare


def test_the_owners_own_line_on_complaints_is_the_only_one() -> None:
    own = permission_lines(
        document(rules=[{"condition": "complaint", "action": "take_message"}]),
        calendar=True,
    )
    assert own.count("they complain") == 1
    assert "When they complain: take a message." in own
    assert "When they ask for a person: pass it on with a tool you have." in own


def test_v2_shows_the_calendar_tool_in_its_own_words_and_v1s_are_as_before() -> None:
    doc, calendar = document(), FakeCalendar()
    (mine,) = [
        t for t in simple_chat_tools(doc, calendar) if t.name == "check_availability"
    ]
    (theirs,) = [t for t in chat_tools(doc, calendar) if t.name == "check_availability"]
    assert "(rule 11)" in theirs.description
    assert "rule" not in mine.description
    assert "not the team (see `not_checked`)" in mine.description
    assert mine.input_schema == theirs.input_schema


# --- what a v2 turn reads of the chat before a booking ------------------------------


def _row(seq: int, turn: int, kind: str, payload: dict[str, Any]) -> EventRow:
    return EventRow(seq, turn, kind, payload, None, 1.0)


CARD_REPLY = {
    "outcome": "clarify",
    "facts": [],
    "parts": [{"type": "text", "text": "x"}],
    "card": 2,
}


def _shown(**message: Any) -> list[EventRow]:
    stored = proposal().model_dump(mode="json")
    return [
        _row(1, 1, "customer_message", {"text": "x"}),
        _row(2, 1, "action", {"proposal": stored}),
        _row(3, 1, "reply", CARD_REPLY),
        _row(4, 2, "customer_message", {"text": "כן", **message}),
    ]


def _read(rows: list[EventRow], turn: int = 2, *, simple: bool = True) -> Any:
    begun = BegunTurn(
        uuid.UUID(int=2),
        uuid.UUID(int=1),
        turn,
        uuid.uuid4(),
        "whatsapp",
        "כן",
        None,
        None,
    )
    world = Surroundings(document(), lambda: MONDAY_MORNING, FakeCalendar())
    return _context(begun, rows, frozenset({PERMISSION_BOOK}), world, simple=simple)


def test_the_context_reads_the_card_the_last_reply_carries() -> None:
    context = _read(_shown(reply_seen=True))
    assert (context.shown_card, context.reply_seen, context.unread) == (2, True, False)
    assert (context.proposed.seq, context.proposed.turn) == (2, 1)


@pytest.mark.parametrize(
    ("message", "seen"),
    [
        ({}, False),
        ({"reply_seen": True}, True),
        # A tap on the card's own reply proves both by itself; a tap on anything else,
        # or on two replies, proves nothing.
        ({"tapped_turns": [1]}, True),
        ({"tapped_turns": [1, 1]}, True),
        ({"tapped_turns": [0]}, False),
        ({"tapped_turns": [1, 0]}, False),
    ],
)
def test_the_reply_was_seen_only_on_the_channels_word_or_a_tap_on_it(
    message: dict[str, Any], seen: bool
) -> None:
    assert _read(_shown(**message)).reply_seen is seen


def test_an_unread_attachment_is_read_from_the_message() -> None:
    assert _read(_shown(unread=True)).unread is True


def test_a_proposal_of_another_shape_is_no_proposal_and_never_an_older_one() -> None:
    bad = {**proposal().model_dump(mode="json"), "added_later": 1}
    rows = [*_shown(), _row(5, 2, "action", {"proposal": bad})]
    assert _read(rows).proposed is None
    # v1's turns never read proposals at all (review m2).
    assert _read(rows, simple=False).proposed is None


def test_the_same_yes_taken_again_after_an_interruption_does_not_block_itself() -> None:
    rows = [
        *_shown(sources=["w1"])[:3],
        _row(4, 2, "customer_message", {"text": "כן", "sources": ["w1"]}),
        _row(5, 2, "turn_failed", {"code": "interrupted"}),
        _row(6, 3, "customer_message", {"text": "כן", "sources": ["w1"]}),
    ]
    assert _read(rows, 3).unanswered_texts == ()
    # v1 reads them as it did.
    assert _read(rows, 3, simple=False).unanswered_texts == ("כן",)
    # A message the next turn did not take again stays unanswered.
    rows[3] = _row(4, 2, "customer_message", {"text": "לא", "sources": ["w0"]})
    assert _read(rows, 3).unanswered_texts == ("לא",)


@pytest.mark.parametrize(
    ("given", "read"),
    [
        ({}, "none"),
        ({"summary": "yes"}, "none"),
        ({"summary": True}, "none"),
        ({"summary": None}, "none"),
        ({"summary": "show"}, "show"),
        ({"summary": "approved"}, "approved"),
    ],
)
def test_the_model_is_asked_for_every_field_and_an_unknown_summary_is_none(
    given: dict[str, Any], read: str
) -> None:
    schema = SimpleOutput.model_json_schema()
    assert schema["required"] == list(schema["properties"])
    assert schema["properties"]["summary"]["enum"] == ["none", "show", "approved"]
    answer = {"outcome": "answered", "text": "שלום", "choices": [], "facts": []}
    assert SimpleOutput.model_validate({**answer, **given}).summary == read
