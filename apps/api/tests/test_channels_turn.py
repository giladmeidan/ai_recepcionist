"""The WhatsApp turn's pure parts (T315 step 4): how a reply is rendered within
WhatsApp's limits, how unanswered messages are folded into one text, the guards' rules
and the customer-text rules that came with the channel. No database, no model: what
the turn does with them, in order and against a real database, is
`tests/integration/test_whatsapp_turn.py`."""

import random
import time
from datetime import UTC, datetime, timedelta

import pytest
from aibos_api.modules.channels.inbox import (
    Pending,
    PreviousOptions,
    fold,
    options_of,
    typed_by_hand,
)
from aibos_api.modules.channels.port import (
    ButtonsMessage,
    ListMessage,
    MessagingCapabilities,
    TextMessage,
    check_buttons,
    check_list,
    check_text,
)
from aibos_api.modules.channels.render import (
    choice_style,
    parse_tap_id,
    render_reply,
    split_text,
    tap_id,
    utf16_length,
)
from aibos_api.modules.channels.turn import _outgoing, chat_reusable, window_open
from aibos_api.modules.receptionist import ContactChat, Inbound
from aibos_api.modules.receptionist.conversations import EventRow
from aibos_api.modules.receptionist.models import (
    ChoiceOption,
    ChoicesPart,
    ReplyPart,
    TextPart,
)
from aibos_api.modules.receptionist.whatsapp_texts import (
    CAP_REACHED,
    CONTACT_LIMIT,
    FAILURE,
    LIST_BUTTON,
    NON_TEXT,
    NUMBERED_INTRO,
    language_of,
)
from aibos_api.modules.tools import (
    is_unsafe_character,
    phone_in_texts,
    phone_written,
    strip_invisible,
)
from pydantic import ValidationError

CAPS = MessagingCapabilities()
NOW = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
# Built from code points, so no file holds an invisible character.
ZWSP, OVERRIDE, RLM, ZWJ = chr(0x200B), chr(0x202E), chr(0x200F), chr(0x200D)
TAG_A, TAG_T = chr(0xE0041), chr(0xE0054)


def reply(text: str, *labels: str) -> list[ReplyPart]:
    parts: list[ReplyPart] = [TextPart(text=text)]
    if labels:
        parts.append(
            ChoicesPart(
                options=[
                    ChoiceOption(id=f"c{n}", label=x) for n, x in enumerate(labels, 1)
                ]
            )
        )
    return parts


def kinds(parts: list[ReplyPart], language: str = "he") -> list[str]:
    return [out.kind for out in render_reply(parts, 3, CAPS, language)]


# --- rendering ---


def test_up_to_three_short_choices_are_buttons() -> None:
    (out,) = render_reply(reply("מתי נוח?", "בוקר", "צהריים", "ערב"), 3, CAPS, "he")
    assert out.kind == "buttons"
    assert isinstance(out.message, ButtonsMessage)
    assert [c.title for c in out.message.buttons] == ["בוקר", "צהריים", "ערב"]
    assert [c.id for c in out.message.buttons] == ["3:c1", "3:c2", "3:c3"]


@pytest.mark.parametrize(
    ("labels", "kind"),
    [
        (("א", "ב", "ג"), "buttons"),
        (("א", "ב", "ג", "ד"), "list"),
        (("x" * 20, "ב"), "buttons"),
        (("x" * 21, "ב"), "list"),
        (("x" * 24, "ב"), "list"),
        (("x" * 25, "ב"), "numbered"),
        (("אותו דבר", "אותו דבר"), "numbered"),
        # An emoji is two UTF-16 units: 10 of them are 20, 11 are 22.
        (("😀" * 10, "ב"), "buttons"),
        (("😀" * 11, "ב"), "list"),
        (("😀" * 13, "ב"), "numbered"),
    ],
)
def test_the_choices_go_out_in_the_richest_form_that_fits(
    labels: tuple[str, ...], kind: str
) -> None:
    assert choice_style(labels, CAPS) == kind


def test_a_list_has_its_button_and_numbered_text_says_how_to_answer() -> None:
    (listed,) = render_reply(
        reply("בחרו שעה", *(f"{n}:00" for n in range(9, 13))), 2, CAPS, "he"
    )
    assert isinstance(listed.message, ListMessage)
    assert listed.message.button_text == LIST_BUTTON["he"]
    assert listed.message.rows[0].id == "2:c1"
    (numbered,) = render_reply(reply("איזה?", "x" * 30, "y" * 30), 2, CAPS, "en")
    assert isinstance(numbered.message, TextMessage)
    assert numbered.message.body == (
        f"איזה?\n\n{NUMBERED_INTRO['en']}\n1. {'x' * 30}\n2. {'y' * 30}"
    )


def test_a_long_body_goes_as_text_first_and_the_end_of_it_is_the_buttons_body() -> None:
    first = "שלום. " + "מילה " * 300
    last = "אז מה תרצו?"
    first_out, buttons = render_reply(
        reply(f"{first.strip()}\n{last}", "כן", "לא"), 1, CAPS, "he"
    )
    assert first_out.kind == "text" and isinstance(first_out.message, TextMessage)
    assert isinstance(buttons.message, ButtonsMessage)
    assert buttons.message.body.endswith(last)
    assert utf16_length(buttons.message.body) <= 1024
    assert first_out.message.body.startswith("שלום")


def test_a_text_after_the_choices_is_its_own_message() -> None:
    parts = [*reply("מתי?", "בוקר", "ערב"), TextPart(text="הערה קבועה")]
    assert kinds(parts) == ["buttons", "text"]


def test_the_greeting_and_the_reply_are_one_message_until_they_do_not_fit() -> None:
    """T313: greeting, an empty line, the reply; on buttons it is the body. Past the
    body's limit the greeting goes ahead of it, whole, as a long text always did."""
    (one,) = render_reply(reply("120 שקלים"), 1, CAPS, "he", greeting="היי!")
    assert one.message == TextMessage("היי!\n\n120 שקלים")
    (tappable,) = render_reply(
        reply("מתי?", "בוקר", "ערב"), 1, CAPS, "he", greeting="היי!"
    )
    assert isinstance(tappable.message, ButtonsMessage)
    assert tappable.message.body == "היי!\n\nמתי?"
    greeting, body = ("ברוכים הבאים " * 24)[:300].strip(), "מילה " * 200 + "מתי?"
    first, last = render_reply(
        reply(body, "בוקר", "ערב"), 1, CAPS, "he", greeting=greeting
    )
    assert first.message == TextMessage(greeting)
    assert isinstance(last.message, ButtonsMessage) and last.message.body == body
    assert render_reply([], 1, CAPS, "he", greeting="היי!") == []


def test_a_reply_with_no_choices_is_one_text() -> None:
    assert kinds(reply("שלום")) == ["text"]


def test_a_tap_id_is_read_back_and_nothing_else_is() -> None:
    assert parse_tap_id(tap_id(7, "c2")) == (7, "c2")
    for value in ("c2", "7:c2:x", "0:c1", "7:x1", "", "7:c2\n", "١:c1"):
        assert parse_tap_id(value) is None


def test_split_text_never_exceeds_the_limit_and_loses_no_word() -> None:
    text = " ".join(f"w{n}" for n in range(3000))
    pieces = split_text(text, 4096)
    assert all(0 < utf16_length(p) <= 4096 for p in pieces)
    assert " ".join(pieces).split() == text.split()
    # No space at all, and astral characters: still cut, still within the limit.
    assert all(utf16_length(p) <= 100 for p in split_text("😀" * 500, 100))


def _random_reply(rng: random.Random) -> list[ReplyPart]:
    alphabet = "אבגדהוזחטיכלמנסעפצקרשת abc xyz\n😀.,?"

    def words(low: int, high: int) -> str:
        made = "".join(rng.choice(alphabet) for _ in range(rng.randint(low, high)))
        return made.strip() or "א"

    parts: list[ReplyPart] = [TextPart(text=words(1, 2000))]
    count = rng.choice((0, 0, 1, 2, 3, 3, 4, 4, 4))
    if count:
        labels = [words(1, rng.choice((6, 20, 24, 40)))[:40] for _ in range(count)]
        parts.append(
            ChoicesPart(
                options=[
                    ChoiceOption(id=f"c{n}", label=x) for n, x in enumerate(labels, 1)
                ]
            )
        )
    if rng.random() < 0.3:
        parts.append(TextPart(text=words(1, 300)))
    return parts


def test_every_outgoing_message_is_within_the_channels_limits() -> None:
    """The property: whatever she writes (any text length up to the core's 2,000, up to
    four choices of 1 to 40 characters, emoji, a line added after), every message the
    renderer returns passes the port's own checks, and in UTF-16 units, the larger
    count, too. So it is when the first one opens with the salon's greeting (T313)
    of up to its 300 characters."""
    rng = random.Random(315)
    for _ in range(3000):
        language = rng.choice(("he", "en"))
        greeting = rng.choice((None, "ש" * rng.randint(1, 300), "🙂 שלום " * 42))
        for out in render_reply(
            _random_reply(rng), rng.randint(1, 40), CAPS, language, greeting=greeting
        ):
            message = out.message
            if isinstance(message, TextMessage):
                check_text(CAPS, message)
                assert utf16_length(message.body) <= CAPS.text_chars
            elif isinstance(message, ButtonsMessage):
                check_buttons(CAPS, message)
                assert utf16_length(message.body) <= 1024
                assert len(message.buttons) <= 3
                assert all(utf16_length(b.title) <= 20 for b in message.buttons)
                assert all(len(b.id) <= CAPS.button_id_chars for b in message.buttons)
            else:
                assert isinstance(message, ListMessage)
                check_list(CAPS, message)
                assert utf16_length(message.body) <= 1024
                assert utf16_length(message.button_text) <= 20
                assert len(message.rows) <= 10
                assert all(utf16_length(r.title) <= 24 for r in message.rows)
                assert len({r.title for r in message.rows}) == len(message.rows)


# --- folding ---


def message(
    identifier: str,
    body: str | None = None,
    *,
    kind: str = "text",
    reply_id: str | None = None,
    handled: str = "turn",
) -> Pending:
    return Pending(identifier, kind, handled, body, reply_id, NOW, 0.0)


def test_unanswered_messages_become_one_text_in_the_order_given() -> None:
    folded = fold(
        [message("a", "היי"), message("b", "רציתי לקבוע"), message("c", "תספורת מחר")],
        PreviousOptions({}),
    )
    assert folded.text == "היי\nרציתי לקבוע\nתספורת מחר"
    assert folded.sources == ("a", "b", "c") and not folded.non_text


def test_a_tap_is_the_options_stored_label_and_an_unknown_id_is_plain_text() -> None:
    previous = PreviousOptions(options_of(reply("מתי?", "בוקר מוקדם", "ערב"), 3))
    known = message("a", "בוקר מוקדם", kind="button_reply", reply_id="3:c1")
    assert fold([known], previous).text == "בוקר מוקדם"
    shortened = message("a", "בוקר", kind="button_reply", reply_id="3:c1")
    assert fold([shortened], previous).text == "בוקר מוקדם"  # the label, not the title
    for stranger in ("9:c1", "3:c9", "c1", "forged"):
        tap = message("b", "כותרת", kind="button_reply", reply_id=stranger)
        assert fold([tap], previous).text == "כותרת"


def test_a_bare_number_answers_numbered_text_and_only_that() -> None:
    numbered = PreviousOptions({}, ("תספורת ארוכה מאוד אצל דנה", "צבע שורשים"))
    for written, label in (
        ("2", "צבע שורשים"),
        (" 1. ", "תספורת ארוכה מאוד אצל דנה"),
        ("2)", "צבע שורשים"),
    ):
        assert fold([message("a", written)], numbered).text == label
    for other in ("3", "0", "12", "2 תודה", "שתיים"):
        assert fold([message("a", other)], numbered).text == other
    # With buttons or a list on the last reply, "2" is just a "2".
    assert fold([message("a", "2")], PreviousOptions({})).text == "2"


def test_a_voice_note_is_counted_not_read() -> None:
    voice = message("v", kind="audio", handled="fixed_reply")
    only = fold([voice], PreviousOptions({}))
    assert only.text == "" and only.non_text and only.sources == ("v",)
    mixed = fold([voice, message("t", "שלום")], PreviousOptions({}))
    assert mixed.text == "שלום" and mixed.non_text and mixed.sources == ("v", "t")


def test_unreadable_characters_go_and_the_text_is_cut_to_the_limit() -> None:
    sneaky = f"היי{ZWSP} {TAG_A}{OVERRIDE}\x00שלום\t!"
    assert fold([message("a", sneaky)], PreviousOptions({})).text == "היי שלום !"
    only_invisible = fold([message("a", ZWSP * 2)], PreviousOptions({}))
    assert only_invisible.text == "" and only_invisible.non_text
    many = [message(f"m{n}", f"{n:03d} " + "ש" * 400) for n in range(10)]
    folded = fold(many, PreviousOptions({}))
    assert len(folded.text) <= 2000
    assert (
        folded.text.endswith("ש" * 400)
        and "009" in folded.text
        and "000" not in folded.text
    )
    assert len(folded.sources) == 10  # every message is taken, whatever the text kept


# --- the guards' rules ---


def test_the_window_is_24_hours_from_when_the_customer_sent_it() -> None:
    assert window_open(NOW, NOW - timedelta(hours=24))
    assert not window_open(NOW, NOW - timedelta(hours=24, seconds=1))
    assert window_open(NOW, NOW + timedelta(seconds=5))  # clocks differ a little


def test_a_chat_goes_on_unless_it_is_idle_over_a_day_or_full() -> None:
    def chat(turns: int, idle: float) -> ContactChat:
        import uuid

        return ContactChat(uuid.uuid4(), turns, idle)

    assert not chat_reusable(None)
    assert chat_reusable(chat(1, 60))
    assert chat_reusable(chat(39, 24 * 3600))
    assert not chat_reusable(chat(40, 60))
    assert not chat_reusable(chat(3, 24 * 3600 + 1))


def test_a_paused_chat_goes_on_past_forty_turns_and_a_resumed_one_never_does() -> None:
    """T309 (Q3): a paused chat ends only by the 24-hour rule; a resumed chat is over,
    so the customer's next message starts a new one."""
    import uuid

    def chat(turns: int, idle: float) -> ContactChat:
        return ContactChat(uuid.uuid4(), turns, idle)

    assert chat_reusable(chat(300, 60), paused=True)
    assert not chat_reusable(chat(300, 60))  # the same chat, not paused: full
    assert not chat_reusable(chat(3, 24 * 3600 + 1), paused=True)  # Q3
    assert not chat_reusable(chat(3, 60), resumed=True)
    assert not chat_reusable(chat(3, 60), paused=True, resumed=True)


def test_a_paused_turn_sends_nothing_not_even_the_apology() -> None:
    """T309: `paused` is handled before `_outgoing`'s default branch, which apologises
    for a code it does not know."""
    ending = EventRow(2, 1, "turn_failed", {"code": "paused"}, None, 5.0)
    sent, refused = _outgoing(
        ending, 1, MessagingCapabilities(), "he", 4, cap_told=False
    )
    assert sent == [] and refused is None
    unknown = EventRow(2, 1, "turn_failed", {"code": "from_the_future"}, None, 5.0)
    again, _ = _outgoing(unknown, 1, MessagingCapabilities(), "he", 4, cap_told=False)
    assert again  # the default branch still apologises: the test would notice a swap


def test_the_fixed_lines_follow_the_customers_letters() -> None:
    assert language_of(["שלום"]) == "he"
    assert language_of(["hello there"]) == "en"
    assert language_of(["hello", "שלום"]) == "he"
    assert language_of(["12345", "🙂"]) == "he"  # no letters: Hebrew
    assert language_of(["привет"]) == "he"  # a script we have no line for
    # T386: of the salon's languages only, where they are known.
    assert language_of(["hello"], ["he"]) == "he"
    assert language_of(["hello"], ["he", "fr"]) == "he"  # we have no French line
    assert language_of(["hello"], ["he", "fr", "en"]) == "en"
    assert language_of(["hello"], ["en"]) == "en"
    assert language_of(["שלום"], ["en"]) == "he"
    for table in (
        NON_TEXT,
        FAILURE,
        CAP_REACHED,
        CONTACT_LIMIT,
        LIST_BUTTON,
        NUMBERED_INTRO,
    ):
        assert set(table) == {"he", "en"}
    assert (
        utf16_length(LIST_BUTTON["he"]) <= 20 and utf16_length(LIST_BUTTON["en"]) <= 20
    )


def test_the_contact_line_is_the_owners_hebrew_and_has_an_english_one() -> None:
    """T320 Q3: no gender in the address, no word about a limit."""
    assert (
        CONTACT_LIMIT["he"]
        == "קיבלתי את ההודעות שלך ואעביר אותן לצוות. נחזור אליך בהקדם."
    )
    assert language_of(["hello"]) == "en" and "team" in CONTACT_LIMIT["en"]


def test_only_words_typed_by_hand_can_be_a_repeat() -> None:
    def pending(**changes: object) -> Pending:
        values: dict[str, object] = {
            "provider_message_id": "m",
            "kind": "text",
            "handled_as": "turn",
            "body": "מה השעות שלכם ביום שישי",
            "reply_id": None,
            "at": NOW,
            "age_seconds": 5.0,
        }
        return Pending(**{**values, **changes})  # type: ignore[arg-type]

    assert typed_by_hand(pending())
    assert not typed_by_hand(pending(reply_id="2:c1"))  # a tap
    assert not typed_by_hand(pending(body="2"))  # a number may answer numbered text
    assert not typed_by_hand(pending(body=" 3. "))
    assert typed_by_hand(pending(body="12 ילדים"))
    assert not typed_by_hand(pending(kind="audio", handled_as="fixed_reply", body=None))


# --- customer text: one rule for invisible characters (BEFORE_PILOT) ---


def test_invisible_characters_are_unsafe_everywhere_and_the_marks_of_hebrew_stay() -> (
    None
):
    for code in (0x200B, 0x2060, 0xFEFF, 0xE0041, 0x202E, 0x2067):
        assert is_unsafe_character(chr(code))
    for code in (0x200C, 0x200D, 0x200E, 0x200F, 0x05D0, 0x1F600):
        assert not is_unsafe_character(chr(code))
    assert (
        strip_invisible(f"a{ZWSP}b{TAG_A}c{OVERRIDE}d{RLM}e{ZWJ}") == f"abcd{RLM}e{ZWJ}"
    )


def test_customer_text_loses_them_quietly_and_still_refuses_a_control_one() -> None:
    def inbound(text: str) -> Inbound:
        import uuid

        return Inbound(
            conversation_id=uuid.uuid4(),
            channel="whatsapp",
            message_key=uuid.uuid4(),
            text=text,
        )

    assert inbound(f"שלום{ZWSP} {TAG_T}{OVERRIDE}!").text == "שלום !"
    with pytest.raises(ValidationError):
        inbound("שלום\x07")
    with pytest.raises(ValidationError):
        inbound(ZWSP * 2)  # blank once cleaned


# --- the bound on the phone check (BEFORE_PILOT, security pass 1) ---


def test_forty_long_messages_of_zeros_are_cheap_to_check() -> None:
    chat = [" ".join(["0"] * 1000) for _ in range(40)]
    started = time.perf_counter()
    assert not phone_in_texts("+972501234567", chat)
    assert not phone_written(chat)
    # It took 0.7 s a call (1.4 s for both) before the bound; CI runners are slow and
    # noisy, so the line sits well above the bounded time and well below the old one.
    assert time.perf_counter() - started < 0.7


def test_the_phone_check_still_finds_each_spelling_and_phone_written_agrees() -> None:
    for written in (
        "0501234567",
        "050-123-4567",
        "+972 50 123 4567",
        "00972501234567",
        "972501234567",
    ):
        assert phone_in_texts("+972501234567", [f"המספר שלי {written}"]), written
        assert phone_written([written]), written
    assert not phone_in_texts("+972501234567", ["0501234568"])
    assert not phone_written(["בשעה 10:30, יום 3"])
