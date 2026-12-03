"""From what the model returned to what is stored and sent: plain text, option ids
made by code, facts turned into a section and an id (T105 decisions 5 and 6, ADR-021
decision 3).

CODE TRIMS WHAT THE API DOES NOT ENFORCE (review C2, C3, E7). A text over
`MAX_REPLY_CHARS` is cut, choices over `MAX_CHOICE_CHARS` are dropped and the first
`MAX_CHOICES` stay, facts beyond `MAX_FACTS` are cut and counted as dropped, and every
character a person could not safely read (`tools.is_unsafe_character`: control, lone
surrogates, bidirectional overrides; line breaks stay) is stripped. The stream sends
and the reply stores the same `shown_text`.

THE CLEANING HAS A BOUND (review S2, C10). The text is cut BEFORE it is cleaned, and
every Markdown pattern that could scan far looks at most a few hundred characters
ahead, so a crafted text cannot make the cleaning quadratic.
"""

import re
from collections.abc import Mapping

from aibos_api.modules.llm import InvalidOutput
from aibos_api.modules.receptionist.models import (
    MAX_CHOICE_CHARS,
    MAX_CHOICES,
    MAX_FACTS,
    MAX_REPLY_CHARS,
    ChoiceOption,
    ChoicesPart,
    FactView,
    ReplyPart,
    StoredReply,
    TextPart,
    TurnOutput,
)
from aibos_api.modules.receptionist.prompt import Entry, resolve_facts
from aibos_api.modules.tools import is_unsafe_character

# Every pattern that scans ahead has a bound: a text of `[` or `<a` with no end would
# otherwise be scanned to its end from each start (quadratic).
_FENCE = re.compile(r"^```.*$", re.MULTILINE)
_IMAGE = re.compile(r"!\[([^\]]{0,200})\]\([^)]{0,500}\)")
_LINK = re.compile(r"\[([^\]]{1,200})\]\(([^)]{1,500})\)")
_BOLD = re.compile(r"\*\*(.{1,300}?)\*\*|__(.{1,300}?)__", re.DOTALL)
_ITALIC = re.compile(r"(?<![\w*])\*(?![\s*])(.{1,300}?)(?<![\s*])\*(?![\w*])")
_CODE = re.compile(r"`([^`]{0,300})`")
_HEADING = re.compile(r"^ {0,3}#{1,6}[ \t]+", re.MULTILINE)
_BULLET = re.compile(r"^[ \t]*[-*+•][ \t]+", re.MULTILINE)
_TAG = re.compile(r"</?[a-zA-Z][^>]{0,200}>")
_BLANKS = re.compile(r"\n{3,}")


def strip_markdown(text: str) -> str:
    """The text with Markdown and HTML taken out, so no channel has to render either. A
    link keeps its address in brackets; a bullet becomes a plain dash."""
    text = _FENCE.sub("", text)
    text = _IMAGE.sub(r"\1", text)
    text = _LINK.sub(r"\1 (\2)", text)
    text = _BOLD.sub(lambda m: m.group(1) or m.group(2), text)
    text = _ITALIC.sub(r"\1", text)
    text = _CODE.sub(r"\1", text)
    text = _HEADING.sub("", text)
    text = _BULLET.sub("- ", text)
    text = _TAG.sub("", text)
    return _BLANKS.sub("\n\n", text).strip()


def shown_text(text: str) -> str:
    """The text as a customer may see it, in the stream and in the stored reply alike:
    cut to `MAX_REPLY_CHARS` first, unreadable characters stripped (a tab is a space,
    `\\r\\n` is a line break), then Markdown and HTML taken out. May be empty."""
    cut = text[:MAX_REPLY_CHARS].replace("\r\n", "\n").replace("\r", "\n")
    cut = cut.replace("\t", " ")
    readable = "".join(c for c in cut if c == "\n" or not is_unsafe_character(c))
    return strip_markdown(readable)


def build_reply(
    output: TurnOutput, index: Mapping[str, Entry]
) -> tuple[StoredReply, list[FactView]]:
    """The stored reply, and the entries its facts point at (for the stream only).
    The option ids are `c1`, `c2`, ... in order: stable inside a reply, made by code."""
    text = shown_text(output.text)
    if not text:  # nothing but markup: not an answer
        raise InvalidOutput("the reply holds no text once markup is taken out")
    parts: list[ReplyPart] = [TextPart(text=text)]
    labels = [shown_text(label) for label in output.choices]
    kept = [x for x in labels if x and len(x) <= MAX_CHOICE_CHARS][:MAX_CHOICES]
    options = [
        ChoiceOption(id=f"c{number}", label=label)
        for number, label in enumerate(kept, start=1)
    ]
    if options:
        parts.append(ChoicesPart(options=options))
    facts, dropped, entries = resolve_facts(output.facts[:MAX_FACTS], index)
    dropped += max(0, len(output.facts) - MAX_FACTS)
    reply = StoredReply(
        outcome=output.outcome, parts=parts, facts=facts, dropped_facts=dropped
    )
    return reply, entries
