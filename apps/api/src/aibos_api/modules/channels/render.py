"""From her stored reply to what WhatsApp shows (T315, ADR-021 decision 3, ADR-031
decision 5): text, up to three reply buttons, or a list. Pure: no database, no clock.

THE RULES (docs/references/whatsapp-cloud-api.md, the limits in
`MessagingCapabilities`). Choices that fit are tappable: up to 3 with titles of at most
20 characters are reply buttons; up to 10 with titles of at most 24 are a list (one
button that opens it); any other choices (a longer title, a duplicate title) are
numbered lines under the text, and the customer answers with the number. Every
interactive body is at most 1,024 characters (the smaller of the two bounds: a list's
own is 4,096, and one number for both is simpler to keep true); a longer text goes first
as a plain text message and the last lines of it are the body. A plain text message is
at most 4,096.

WHAT IS COUNTED. The reference does not say whether Meta counts code points or UTF-16
units, so every limit here is checked in UTF-16 units, the larger of the two: an emoji
counts 2. A title that is near the limit on one count and over on the other becomes a
list, or numbered text, instead of a refused send.

THE IDS. A button or row id is `<turn>:<option id>` (`c1`...): option ids repeat from
one reply to the next, and a tap on an old message must still mean what that message
said. `parse_tap_id` reads it back."""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from aibos_api.modules.channels.port import (
    ButtonsMessage,
    Choice,
    ListMessage,
    MessagingCapabilities,
    TextMessage,
)
from aibos_api.modules.receptionist import whatsapp_texts as texts
from aibos_api.modules.receptionist.models import ChoicesPart, ReplyPart, TextPart

__all__ = [
    "Outgoing",
    "choice_style",
    "numbered_lines",
    "parse_tap_id",
    "render_reply",
    "tap_id",
    "utf16_length",
]

type Message = TextMessage | ButtonsMessage | ListMessage

_TAP_ID = re.compile(r"([1-9][0-9]{0,3}):(c[1-9][0-9]{0,2})")
# One option's line in numbered text, and the most numbered lines (the core offers at
# most four choices; the cap keeps the text bounded whatever it offers).
_MAX_NUMBERED = 20


@dataclass(frozen=True)
class Outgoing:
    """One message to send. `kind` is `text`, `buttons` or `list` (the row's kind)."""

    kind: str
    message: Message


def utf16_length(value: str) -> int:
    return len(value.encode("utf-16-le")) // 2


def tap_id(turn: int, option_id: str) -> str:
    return f"{turn}:{option_id}"


def parse_tap_id(value: str) -> tuple[int, str] | None:
    """(turn, option id) of an id we made, else None (a stranger's, an old format)."""
    found = _TAP_ID.fullmatch(value)
    return None if found is None else (int(found.group(1)), found.group(2))


def numbered_lines(labels: Sequence[str]) -> str:
    return "\n".join(f"{number}. {label}" for number, label in enumerate(labels, 1))


def _prefix_end(text: str, limit: int) -> int:
    """The largest index such that `text[:index]` is within `limit` UTF-16 units."""
    units = 0
    for index, character in enumerate(text):
        units += 2 if ord(character) > 0xFFFF else 1
        if units > limit:
            return index
    return len(text)


def split_text(text: str, limit: int) -> list[str]:
    """`text` in pieces of at most `limit` UTF-16 units, cut at a line break or a space
    when there is one in the second half of a piece, else anywhere. Never an empty
    piece."""
    pieces: list[str] = []
    rest = text.strip()
    while rest:
        end = _prefix_end(rest, limit)
        if end < len(rest):
            window = rest[:end]
            cut = max(window.rfind("\n"), window.rfind(" "))
            if cut >= end // 2:
                end = cut
        piece, rest = rest[:end].strip(), rest[end:].strip()
        if piece:
            pieces.append(piece)
    return pieces


def _split_for_body(text: str, limit: int) -> tuple[str, str]:
    """(head, tail): `tail` is the end of `text` that fits `limit`, starting at a line
    break or a space when there is one; `head` is what is before it ('' when `text`
    fits)."""
    if utf16_length(text) <= limit:
        return "", text
    start = len(text) - _prefix_end(text[::-1], limit)
    for mark in ("\n", " "):
        found = text.find(mark, start)
        if 0 < found < len(text) - 1:
            return text[:found].strip(), text[found:].strip()
    return text[:start].strip(), text[start:].strip()


def _fits(titles: Sequence[str], count: int, limit: int) -> bool:
    return (
        1 <= len(titles) <= count
        and all(1 <= utf16_length(title) <= limit for title in titles)
        and len(set(titles)) == len(titles)
    )


def _text_messages(body: str, caps: MessagingCapabilities) -> list[Outgoing]:
    return [
        Outgoing("text", TextMessage(piece))
        for piece in split_text(body, caps.text_chars)
    ]


def choice_style(labels: Sequence[str], caps: MessagingCapabilities) -> str:
    """How choices with these titles go out: `buttons`, `list` or `numbered`."""
    if _fits(labels, caps.max_buttons, caps.button_title_chars):
        return "buttons"
    if _fits(labels, caps.max_list_rows, caps.row_title_chars):
        return "list"
    return "numbered"


def _choices(
    body: str,
    part: ChoicesPart,
    turn: int,
    caps: MessagingCapabilities,
    language: str,
) -> list[Outgoing]:
    options = part.options[:_MAX_NUMBERED]
    titles = [option.label for option in options]
    choices = tuple(Choice(tap_id(turn, option.id), option.label) for option in options)
    body = body or texts.CHOOSE[language]
    kind = choice_style(titles, caps)
    if kind == "numbered":
        # Numbered text: one plain message, the choices under the words.
        lines = f"{texts.NUMBERED_INTRO[language]}\n{numbered_lines(titles)}"
        return _text_messages(f"{body}\n\n{lines}", caps)
    head, tail = _split_for_body(body, caps.body_chars)
    first = _text_messages(head, caps) if head else []
    if kind == "buttons":
        return [*first, Outgoing("buttons", ButtonsMessage(tail, choices))]
    return [
        *first,
        Outgoing("list", ListMessage(tail, texts.LIST_BUTTON[language], choices)),
    ]


def render_reply(
    parts: Sequence[ReplyPart],
    turn: int,
    caps: MessagingCapabilities,
    language: str,
    *,
    greeting: str | None = None,
) -> list[Outgoing]:
    """The messages for a reply's parts, in order. Text parts before a choices part are
    its body; text after the last choices part goes as plain messages. With a `greeting`
    (a WhatsApp chat's first reply, T313) the first message opens with it and an empty
    line; the two are one text for every limit here."""
    if greeting and parts:
        first = parts[0]
        parts = (
            [TextPart(text=f"{greeting}\n\n{first.text}"), *parts[1:]]
            if isinstance(first, TextPart)
            else [TextPart(text=greeting), *parts]
        )
    out: list[Outgoing] = []
    pending: list[str] = []
    for part in parts:
        if isinstance(part, TextPart):
            pending.append(part.text)
        elif isinstance(part, ChoicesPart) and part.options:
            out += _choices("\n\n".join(pending), part, turn, caps, language)
            pending = []
        # A choices part with no options says nothing.
    # What is left is plain text; the fixed line a channel adds comes here.
    for text in pending:
        out += _text_messages(text, caps)
    return out
