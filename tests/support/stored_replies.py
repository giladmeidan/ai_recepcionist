"""The receptionist's replies of the paid runs that are in the repository (T352's and
T353's results under `tasks/evidence/`) and of her recorded chats (the cassettes), for
the check of a reply's language (T386, criterion 3): none of them may be stopped.

Invented salons and customers, phones of zeros. Each reply is read once, however often
it was said. `language` is the one its customer wrote in (the salon of every one answers
in Hebrew and in English), never what the product or the reply says. A few hold ONE
stray foreign word inside a Hebrew sentence ("נתפסה entretemps"): a slip that the evals
count as `mixed_script`, and no reply in another language."""

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ("tasks/evidence/T352", "tasks/evidence/T353")
CASSETTES = (
    "tests/integration/cassettes/receptionist",
    "tests/integration/cassettes/whatsapp",
    "tests/integration/cassettes/simulation",
)


@dataclass(frozen=True)
class StoredReply:
    language: str  # he or en
    text: str
    choices: tuple[str, ...]


def _language(said: list[str]) -> str:
    """By the last message with letters; code's stand-in for a voice note has none."""
    for text in reversed(said):
        if text.startswith("[The customer") or not re.search(r"[A-Za-zא-ת]", text):
            continue
        return "he" if re.search(r"[א-ת]", text) else "en"
    return "he"


def _of_results(path: Path) -> Iterator[StoredReply]:
    found = json.loads(path.read_text(encoding="utf-8"))
    for run in found if isinstance(found, list) else [found]:
        for chat in run["attempts"]:
            said: list[str] = []
            for turn in chat["turns"]:
                said.append(turn["customer_text"])
                if turn["reply"] is None:
                    continue
                parts = turn["reply"]["parts"]
                yield StoredReply(
                    _language(said),
                    "\n".join(p["text"] for p in parts if p["type"] == "text"),
                    tuple(
                        o["label"]
                        for p in parts
                        if p["type"] == "choices"
                        for o in p["options"]
                    ),
                )


def _answer(response: dict[str, Any]) -> str:
    """The text of a recorded model answer, streamed or whole."""
    if "json" in response:
        content = response["json"].get("content", [])
        return "".join(b["text"] for b in content if b["type"] == "text")
    out = ""
    for line in str(response.get("sse") or response.get("text") or "").splitlines():
        if line.startswith("data:"):
            event = json.loads(line.removeprefix("data:"))
            if event.get("delta", {}).get("type") == "text_delta":
                out += event["delta"]["text"]
    return out


def _of_cassette(path: Path) -> Iterator[StoredReply]:
    """What she wrote in a recorded chat. The one recorded customer who writes English
    is told by the reply's language line in the request, code's own."""
    for entry in json.loads(path.read_text(encoding="utf-8"))["entries"]:
        answer = _answer(entry["response"])
        if not answer.startswith("{"):
            continue
        said = json.loads(answer)
        if not isinstance(said.get("text"), str):
            continue
        asked = json.dumps(entry["request"], ensure_ascii=False)
        due = re.findall(r"<reply_language>(\w+)</reply_language>", asked)
        yield StoredReply(
            "en" if due and due[-1] == "English" else "he",
            said["text"],
            tuple(said.get("choices") or ()),
        )


@cache
def stored_replies() -> tuple[StoredReply, ...]:
    found: dict[StoredReply, None] = {}
    for folder in RESULTS:
        for path in sorted((ROOT / folder).glob("*.json")):
            found |= dict.fromkeys(_of_results(path))
    for folder in CASSETTES:
        for path in sorted((ROOT / folder).glob("*.json")):
            found |= dict.fromkeys(_of_cassette(path))
    return tuple(found)
