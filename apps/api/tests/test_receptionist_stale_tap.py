"""A tap answers the reply it was made on (T330 review S3): the fold keeps which reply
each tap answered, the turn's first event stores it, and the loop tells the booking
guard when a tap in the messages it reads is on an older reply than her last one. No
database; the whole WhatsApp turn is `tests/integration/test_whatsapp_turn.py`."""

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from aibos_api.modules.channels.inbox import (
    UNKNOWN_TURN,
    Pending,
    PreviousOptions,
    fold,
    options_of,
)
from aibos_api.modules.receptionist.conversations import (
    BegunTurn,
    EventRow,
    _claim_payload,
)
from aibos_api.modules.receptionist.loop import _context, stale_tap
from aibos_api.modules.receptionist.models import (
    ChoiceOption,
    ChoicesPart,
    Inbound,
    TextPart,
)

NOW = datetime(2026, 12, 8, 9, 0, tzinfo=UTC)
YES = "כן, לקבוע"


def tap(identifier: str, reply_id: str, title: str) -> Pending:
    return Pending(identifier, "button_reply", "turn", title, reply_id, NOW, 0.0)


def offered(turn: int, *labels: str) -> dict[tuple[int, str], str]:
    part = ChoicesPart(
        options=[ChoiceOption(id=f"c{n}", label=x) for n, x in enumerate(labels, 1)]
    )
    return options_of([part], turn)


# --- the fold ---------------------------------------------------------------------


def test_a_tap_keeps_the_turn_of_the_reply_it_was_made_on() -> None:
    previous = PreviousOptions({**offered(1, YES, "לא"), **offered(2, YES, "לא")})
    older = fold([tap("a", "1:c1", YES)], previous)
    newer = fold([tap("a", "2:c1", YES)], previous)
    assert older.tapped_turns == (1,) and newer.tapped_turns == (2,)
    assert older.text == YES  # what the model is shown does not change


def test_a_tap_of_no_reply_of_this_chat_is_unknown_and_still_reads_as_its_label() -> (
    None
):
    previous = PreviousOptions(offered(2, YES, "לא"))
    for reply_id, title in (
        ("9:c1", YES),  # a turn this chat never had
        ("forged", YES),
        ("2:c1", "כן, תור נוסף"),  # an older chat's id collides: another title
    ):
        folded = fold([tap("a", reply_id, title)], previous)
        assert folded.tapped_turns == (UNKNOWN_TURN,)
    # The echoed title is compared up to spaces and not otherwise.
    spaced = fold([tap("a", "2:c1", f" {YES}  ")], previous)
    assert spaced.tapped_turns == (2,)


def test_typed_words_and_a_bare_number_are_no_tap() -> None:
    typed = Pending("t", "text", "turn", "כן", None, NOW, 0.0)
    numbered = PreviousOptions({}, ("כן, לקבוע", "לא"))
    assert fold([typed], PreviousOptions({})).tapped_turns == ()
    assert fold([typed], numbered).tapped_turns == ()


def test_two_taps_in_one_burst_are_two_entries_in_order() -> None:
    previous = PreviousOptions({**offered(1, YES), **offered(3, YES)})
    both = fold([tap("a", "1:c1", YES), tap("b", "3:c1", YES)], previous)
    assert both.tapped_turns == (1, 3)


# --- what the turn's first event holds ----------------------------------------------


def inbound(**more: Any) -> Inbound:
    return Inbound(
        conversation_id=uuid.UUID(int=1),
        channel="whatsapp",
        message_key=uuid.UUID(int=2),
        text="כן",
        **more,
    )


def test_the_taps_are_stored_beside_the_sources_only_when_there_is_one() -> None:
    assert "tapped_turns" not in _claim_payload(inbound(sources=("a",)))
    stored = _claim_payload(inbound(sources=("a",), tapped_turns=(1, 0)))
    assert stored["tapped_turns"] == [1, 0] and stored["sources"] == ["a"]


# --- the loop ---------------------------------------------------------------------


def row(turn: int, kind: str, payload: dict[str, Any]) -> EventRow:
    return EventRow(0, turn, kind, payload, uuid.uuid4(), 0.0)


def said(turn: int) -> EventRow:
    parts = [TextPart(text="לאשר?").model_dump(mode="json")]
    return row(turn, "reply", {"outcome": "clarify", "parts": parts, "facts": []})


def message(turn: int, **payload: Any) -> EventRow:
    return row(turn, "customer_message", {"text": YES, **payload})


@pytest.mark.parametrize(
    ("rows", "turn", "stale"),
    [
        # the tap answers her last reply (turn 2): no yes is lost
        (
            [message(1), said(1), message(2), said(2), message(3, tapped_turns=[2])],
            3,
            False,
        ),
        # it answers the one before (turn 1): while she wrote turn 2's reply
        (
            [message(1), said(1), message(2), said(2), message(3, tapped_turns=[1])],
            3,
            True,
        ),
        # an id or a title that is not this chat's
        ([message(1), said(1), message(2, tapped_turns=[0])], 2, True),
        # one stale tap among a good one
        (
            [message(1), said(1), message(2), said(2), message(3, tapped_turns=[2, 1])],
            3,
            True,
        ),
        # typed words, and a payload with no taps
        ([message(1), said(1), message(2)], 2, False),
        # an unanswered turn's stale tap is read with the yes by the guard too
        (
            [
                message(1),
                said(1),
                message(2),
                said(2),
                message(3, tapped_turns=[1]),
                message(4),
            ],
            4,
            True,
        ),
        # a tap of an earlier, answered turn is not this message's
        ([message(1, tapped_turns=[0]), said(1), message(2)], 2, False),
        # a payload that is not numbers is stale, never trusted
        ([message(1), said(1), message(2, tapped_turns=["x"])], 2, True),
    ],
)
def test_a_tap_is_stale_unless_it_answers_her_last_reply(
    rows: list[EventRow], turn: int, stale: bool
) -> None:
    assert stale_tap(rows, turn) is stale


def test_the_context_carries_the_flag_and_nothing_else_changes() -> None:
    rows = [message(1), said(1), message(2), said(2), message(3, tapped_turns=[1])]
    begun = BegunTurn(
        business_id=uuid.UUID(int=2),
        conversation_id=uuid.UUID(int=1),
        turn=3,
        snapshot_id=uuid.UUID(int=3),
        channel="whatsapp",
        text=YES,
        contact_phone=None,
        contact_name=None,
    )
    context = _context(begun, rows, frozenset(), None)
    assert context.stale_tap is True
    assert context.customer_texts == (YES, YES, YES)  # the model's words are unchanged
    fresh = _context(
        begun, [*rows[:-1], message(3, tapped_turns=[2])], frozenset(), None
    )
    assert fresh.stale_tap is False
