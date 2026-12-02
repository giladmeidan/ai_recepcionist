"""From what the model returned to what is stored and sent: plain text, option ids made
by code, facts turned into a section and an id (T105 decisions 5 and 6, ADR-021 decision
3).
"""

import re
from collections.abc import Mapping
from typing import Any

from aibos_api.modules.llm import InvalidOutput
from aibos_api.modules.receptionist.models import (
    ChoiceOption,
    ChoicesPart,
    ReplyPart,
    StoredReply,
    TextPart,
    TurnOutput,
)
from aibos_api.modules.receptionist.prompt import Entry, resolve_facts

_FENCE = re.compile(r"^```.*$", re.MULTILINE)
_IMAGE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
_LINK = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
_BOLD = re.compile(r"\*\*(.+?)\*\*|__(.+?)__", re.DOTALL)
_ITALIC = re.compile(r"(?<![\w*])\*(?![\s*])(.+?)(?<![\s*])\*(?![\w*])")
_CODE = re.compile(r"`([^`]*)`")
_HEADING = re.compile(r"^ {0,3}#{1,6}[ \t]+", re.MULTILINE)
_BULLET = re.compile(r"^[ \t]*[-*+•][ \t]+", re.MULTILINE)
_TAG = re.compile(r"</?[a-zA-Z][^>]*>")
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


def build_reply(
    output: TurnOutput, index: Mapping[str, Entry]
) -> tuple[StoredReply, list[dict[str, Any]]]:
    """The stored reply, and the entries its facts point at (for the stream only).
    The option ids are `c1`, `c2`, ... in order: stable inside a reply, made by code."""
    text = strip_markdown(output.text)
    if not text:  # nothing but markup: not an answer
        raise InvalidOutput("the reply holds no text once markup is taken out")
    parts: list[ReplyPart] = [TextPart(text=text)]
    labels = [strip_markdown(label) for label in output.choices]
    options = [
        ChoiceOption(id=f"c{number}", label=label)
        for number, label in enumerate((x for x in labels if x), start=1)
    ]
    if options:
        parts.append(ChoicesPart(options=options))
    facts, dropped, entries = resolve_facts(output.facts, index)
    reply = StoredReply(
        outcome=output.outcome, parts=parts, facts=facts, dropped_facts=dropped
    )
    return reply, entries
