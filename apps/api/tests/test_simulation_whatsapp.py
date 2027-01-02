"""The simulation's WhatsApp mode, pure parts (T306 step 3, D5): what the customer's
side folds to (a burst, a tap) and what her stored replies look like on WhatsApp's
limits. No database, no model; the channel's own `fold` and `render_reply` do the work,
so these tests pin the seam: the right inputs reach them and their output is carried
unchanged."""

import uuid
from datetime import UTC, datetime

from aibos_api.modules.receptionist.models import (
    ChoiceOption,
    ChoicesPart,
    StoredReply,
    TextPart,
    TurnView,
)
from aibos_api.modules.simulation import whatsapp

CHAT = uuid.UUID("11111111-1111-1111-1111-111111111111")
AT = datetime(2027, 3, 1, 6, 0, tzinfo=UTC)


def view(
    turn: int, parts: list[TextPart | ChoicesPart], customer: str = "שלום"
) -> TurnView:
    return TurnView(
        turn=turn,
        customer_text=customer,
        state="replied",
        reply=StoredReply(outcome="clarify", parts=list(parts), facts=[]),
    )


def options(*labels: str) -> ChoicesPart:
    return ChoicesPart(
        options=[ChoiceOption(id=f"c{n}", label=x) for n, x in enumerate(labels, 1)]
    )


TIMES = ("09:00", "10:00", "11:00", "14:00")  # four: a list, not buttons


def test_the_first_message_is_a_burst_of_two_folded_into_one_text() -> None:
    folded = whatsapp.burst(CHAT, 1, "כמה עולה תספורת?", AT)
    assert folded.text == "שלום\nכמה עולה תספורת?"
    assert len(folded.sources) == 2 and len(set(folded.sources)) == 2
    assert not folded.non_text


def test_a_later_line_is_one_message_and_the_ids_come_from_the_chat_and_number() -> (
    None
):
    first = whatsapp.plain(CHAT, 2, "כן, בבקשה תקבעו לי.", AT)
    again = whatsapp.plain(CHAT, 2, "כן, בבקשה תקבעו לי.", AT)
    other = whatsapp.plain(CHAT, 3, "כן, בבקשה תקבעו לי.", AT)
    assert first.text == "כן, בבקשה תקבעו לי." and len(first.sources) == 1
    assert first.sources == again.sources != other.sources


def test_a_tap_on_a_list_row_folds_to_that_rows_own_label() -> None:
    turns = [view(1, [TextPart(text="מתי?"), options(*TIMES)])]
    tap = whatsapp.tap_for(turns[-1], "10:00")
    assert tap is not None
    assert (tap.turn, tap.option_id, tap.label, tap.kind) == (
        1,
        "c2",
        "10:00",
        "list_reply",
    )
    folded = whatsapp.tapped(CHAT, 2, tap, turns, AT)
    assert folded.text == "10:00" and len(folded.sources) == 1


def test_up_to_three_short_choices_are_buttons() -> None:
    last = view(1, [options("09:00", "10:00", "11:00")])
    tap = whatsapp.tap_for(last, "11:00")
    assert tap is not None and tap.kind == "button_reply" and tap.option_id == "c3"


def test_nothing_is_tapped_when_no_option_names_the_time_or_it_is_numbered_text() -> (
    None
):
    assert whatsapp.tap_for(view(1, [options("09:00", "11:00")]), "10:00") is None
    assert whatsapp.tap_for(view(1, [TextPart(text="מתי?")]), "10:00") is None
    assert whatsapp.tap_for(None, "10:00") is None
    long = "יום שלישי ראשון לחודש בשעה 10:00 בבוקר"  # over 24 characters: numbered
    assert whatsapp.tap_for(view(1, [options(long, "אחר")]), "10:00") is None
    failed = TurnView(turn=1, customer_text="x", state="failed")
    assert whatsapp.tap_for(failed, "10:00") is None


def test_a_tap_id_she_never_gave_is_plain_text_not_an_option() -> None:
    turns = [view(1, [options(*TIMES)])]
    tap = whatsapp.Tap(turn=7, option_id="c9", label="14:00", kind="list_reply")
    assert whatsapp.tapped(CHAT, 2, tap, turns, AT).text == "14:00"  # what was shown
    old = view(1, [options("08:00", "08:30", "09:00", "09:30")])
    mapped = whatsapp.Tap(turn=1, option_id="c1", label="ignored", kind="list_reply")
    assert whatsapp.tapped(CHAT, 2, mapped, [old], AT).text == "08:00"


def test_her_replies_render_as_text_buttons_and_list_rows_with_the_ids_she_gave() -> (
    None
):
    turns = [
        view(1, [TextPart(text="שלום, איך אפשר לעזור?")]),
        view(2, [TextPart(text="מתי?"), options("09:00", "10:00")]),
        view(3, [TextPart(text="איזו שעה?"), options(*TIMES)]),
    ]
    shown = whatsapp.render_transcript(turns)
    assert [(m.turn, m.kind) for m in shown] == [
        (1, "text"),
        (2, "buttons"),
        (3, "list"),
    ]
    assert shown[0].body == "שלום, איך אפשר לעזור?" and shown[0].choices == []
    assert [(c.id, c.title) for c in shown[1].choices] == [
        ("2:c1", "09:00"),
        ("2:c2", "10:00"),
    ]
    assert shown[2].body == "איזו שעה?" and shown[2].button_text == "בחירה"
    assert [c.id for c in shown[2].choices] == ["3:c1", "3:c2", "3:c3", "3:c4"]


def test_the_rendering_follows_the_language_and_skips_a_turn_with_no_reply() -> None:
    turns = [
        view(1, [TextPart(text="Which time?"), options(*TIMES)], customer="Hello"),
        TurnView(turn=2, customer_text="x", state="failed"),
    ]
    (only,) = whatsapp.render_transcript(turns)
    assert only.kind == "list" and only.button_text == "Choose"
    (only,) = whatsapp.render_transcript(turns, ["he", "en"])
    assert only.button_text == "Choose"
    (only,) = whatsapp.render_transcript(turns, ["he"])  # T386: a Hebrew-only salon
    assert only.button_text == "בחירה"
