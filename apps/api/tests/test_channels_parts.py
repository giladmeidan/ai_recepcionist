"""How many outbound WhatsApp parts the receptionist's recorded replies need (T320
step 1, protection plan section 3, check 4). The per-reply ceiling
(`WHATSAPP_REPLY_MAX_PARTS`, default 4) must sit above the largest reply the
recordings hold, so no recorded reply changes. No stack, no model: the final answer of
every recorded conversation is rebuilt as the code stores it (`build_reply`) and
rendered as the channel sends it (`render_reply`), alone and with the fixed non-text
line the worker appends.
"""

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

import pytest
from aibos_api.core.settings import Settings
from aibos_api.modules.channels.port import MessagingCapabilities
from aibos_api.modules.channels.render import render_reply
from aibos_api.modules.receptionist import whatsapp_texts as texts
from aibos_api.modules.receptionist.models import StoredReply, TextPart, TurnOutput
from aibos_api.modules.receptionist.replies import build_reply
from pydantic import ValidationError

CASSETTES = Path(__file__).resolve().parents[3] / "tests" / "integration" / "cassettes"
SETS = ("receptionist", "whatsapp", "simulation")
CAPS = MessagingCapabilities()
# The default of `WHATSAPP_REPLY_MAX_PARTS`, read from the setting.
CEILING = Settings.model_fields["whatsapp_reply_max_parts"].default


def _streamed_text(body: str) -> tuple[str, str | None]:
    """(text, stop reason) of a recorded server-sent-events stream."""
    pieces: list[str] = []
    stop: str | None = None
    for line in body.splitlines():
        if not line.startswith("data:"):
            continue
        event = json.loads(line[5:])
        if event.get("type") == "content_block_delta":
            delta = event["delta"]
            if delta.get("type") == "text_delta":
                pieces.append(delta["text"])
        elif event.get("type") == "message_delta":
            stop = event["delta"].get("stop_reason")
    return "".join(pieces), stop


def _final_text(response: dict[str, Any]) -> str | None:
    """The text of a recorded answer that ended the turn, else None (a tool call)."""
    if "json" in response:
        message = response["json"]
        if message.get("stop_reason") == "tool_use":
            return None
        return "".join(
            block["text"] for block in message["content"] if block["type"] == "text"
        )
    text, stop = _streamed_text(response["text"])
    return None if stop == "tool_use" else text


def recorded_outputs() -> list[tuple[str, TurnOutput]]:
    """Every recorded final answer that is a receptionist reply, with its file."""
    found: list[tuple[str, TurnOutput]] = []
    for name in SETS:
        for path in sorted((CASSETTES / name).glob("*.json")):
            for entry in json.loads(path.read_text(encoding="utf-8"))["entries"]:
                text = _final_text(entry["response"])
                if not text:
                    continue
                try:
                    output = TurnOutput.model_validate_json(text)
                except ValidationError:
                    continue  # another schema (a simulated customer, a judge)
                if output.text.strip():  # an empty text is held back and asked again
                    found.append((path.name, output))
    return found


def _parts(output: TurnOutput, *, with_non_text_line: bool, language: str) -> int:
    reply, _ = build_reply(output, {})
    parts = list(reply.parts)
    if with_non_text_line:
        parts.append(TextPart(text=texts.NON_TEXT[language]))
    return len(
        render_reply(
            StoredReply(**{**reply.model_dump(), "parts": parts}).parts,
            1,
            CAPS,
            language,
        )
    )


def _cassettes_are_pending() -> bool:
    """A cassette set is named in the `PENDING_RECORDING` of its own test while a change
    of the RULES has deleted it and it is not recorded again."""
    for name in SETS:
        source = (CASSETTES.parent / f"test_{name}_cassettes.py").read_text(
            encoding="utf-8"
        )
        line = re.search(r"^PENDING_RECORDING[^=]*=\s*(.*)$", source, re.MULTILINE)
        assert line is not None, name
        if "frozenset()" not in line.group(1):
            return True
    return False


def test_every_recorded_reply_fits_the_ceiling() -> None:
    outputs = recorded_outputs()
    if not outputs and _cassettes_are_pending():
        # T313: a change of the RULES deleted the cassettes until the orchestrator
        # records them again: only that marker excuses an absence.
        pytest.skip("the cassettes are pending re-recording")
    # 100 final answers are recorded; 5 have an empty text (held back, asked again) and
    # are left out: 95 replies. A recording added later only adds to it. While a set is
    # marked pending its replies are missing, and every reply there is still checked.
    assert _cassettes_are_pending() or len(outputs) >= 95
    plain: Counter[int] = Counter()
    with_line: Counter[int] = Counter()
    longest = 0
    for _file, output in outputs:
        for language in ("he", "en"):
            alone = _parts(output, with_non_text_line=False, language=language)
            plus = _parts(output, with_non_text_line=True, language=language)
            plain[alone] += 1
            with_line[plus] += 1
        longest = max(longest, len(output.text))
    # Strictly below: a reply that reaches the ceiling would already be refused.
    assert max(plain) < CEILING, plain
    assert max(with_line) < CEILING, with_line
    print(
        f"replies={len(outputs)} longest={longest} "
        f"plain={dict(plain)} line={dict(with_line)}"
    )


def test_the_structural_maximum_is_under_the_ceiling() -> None:
    """A text over 1,024 characters, choices that need a list, and the non-text line:
    the most one reply can ever take (3), whatever the model writes. The longest
    greeting before the longest reply (T313) takes no more, even when every character
    counts two."""
    long_text = ("שלום " * 300).strip()  # 1,499 characters
    output = TurnOutput(
        outcome="answered", text=long_text, choices=["א", "ב"], facts=[]
    )
    assert _parts(output, with_non_text_line=True, language="he") == 3
    assert 3 < CEILING
    for choices in ([], ["א", "ב"], ["🙂" * 40, "ב"]):
        longest = TurnOutput(
            outcome="answered", text="🙂" * 2000, choices=choices, facts=[]
        )
        reply, _ = build_reply(longest, {})
        parts = [*reply.parts, TextPart(text=texts.NON_TEXT["en"])]
        assert len(render_reply(parts, 1, CAPS, "he", greeting="🙂" * 300)) <= 3


@pytest.mark.parametrize("language", ["he", "en"])
def test_the_non_text_line_is_one_part(language: str) -> None:
    parts = render_reply([TextPart(text=texts.NON_TEXT[language])], 1, CAPS, language)
    assert len(parts) == 1
