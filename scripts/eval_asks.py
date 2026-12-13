"""The ask-word counter (T234, design 11.3): which requirements a reply ASKS, read from
its text by code. The eval harnesses (`--agent v2` only) count an ask with it, so a
reply that declares `asks: none` and says "ספרו לי מה המחיר" is still a re-ask of the
prices, and a re-ask with no question mark is seen.

A sentence of a reply is an ask when it ends with "?" or its first word is an ask lead
(after any connector), AND it holds an ask word or phrase of a requirement
(`packages/eval-datasets/asks.he.yaml`). A sentence that only says what was recorded
("נרשם: אין אתר") is not an ask, whatever words it holds. WHAT IT CANNOT SEE: an ask
with no listed word. It is a counter, not a reader of intent; the declared `asked` stays
beside it in every report so the two can be read like for like with the T229 baseline.

Pure: no database, model or network. Used by `interview_evals.py` and
`conversation_evals.py`, which import it by name from `scripts/`."""

import importlib
import re
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
ASKS_FILE = REPO_ROOT / "packages/eval-datasets/asks.he.yaml"
# A Hebrew prefix of one or two letters before a word ("ב", "וב").
_PREFIX_LETTERS = "ובהלמכש"
_WORD = re.compile(r"[^\W\d_]{2,}")
_SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+|\n+")
_ENDS_WITH_QUESTION = re.compile(r"[?؟][\"'”’)\]\s]*$")
# How far into a sentence a lead may stand: after connectors only, never in the middle.
_LEAD_REACH = 4


class AsksError(Exception):
    """The ask-word file is wrong; plain words."""


@dataclass(frozen=True)
class AskWords:
    leads: frozenset[str]
    connectors: frozenset[str]
    statements: tuple[tuple[str, ...], ...]
    words: dict[str, tuple[tuple[str, ...], ...]]


def _tokens(text: str) -> list[str]:
    return _WORD.findall(text)


def load(path: Path = ASKS_FILE) -> AskWords:
    yaml = importlib.import_module("yaml")
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    try:
        words = {
            str(rid): tuple(
                phrase for item in items if (phrase := tuple(_tokens(str(item))))
            )
            for rid, items in raw["requirements"].items()
        }
        found = AskWords(
            leads=frozenset(str(w) for w in raw["leads"]),
            connectors=frozenset(str(w) for w in raw["connectors"]),
            statements=tuple(tuple(_tokens(str(s))) for s in raw["statements"]),
            words=words,
        )
    except (KeyError, TypeError, AttributeError):
        raise AsksError(
            f"{path.name}: leads, connectors or requirements missing"
        ) from None
    empty = sorted(rid for rid, lists in found.words.items() if not lists)
    if empty:
        raise AsksError(f"{path.name}: no words for {', '.join(empty)}")
    return found


@cache
def default_words() -> AskWords:
    return load()


def _is_word(token: str, word: str) -> bool:
    """`token` is `word`, or `word` after a prefix of one or two Hebrew letters."""
    if token == word:
        return True
    return any(
        len(token) == len(word) + size
        and token.endswith(word)
        and all(c in _PREFIX_LETTERS for c in token[:size])
        for size in (1, 2)
    )


def _holds(tokens: Sequence[str], phrase: Sequence[str]) -> bool:
    return any(
        all(_is_word(tokens[i + j], w) for j, w in enumerate(phrase))
        for i in range(len(tokens) - len(phrase) + 1)
    )


def _opens_with_a_lead(sentence: str, words: AskWords) -> bool:
    tokens = sentence.split()
    for at, raw in enumerate(tokens[:_LEAD_REACH]):
        word = raw.strip(" ,.:;!-–—\"'()")
        # a lead may carry the "ו" of "וכמה"
        if word in words.leads or (word[:1] == "ו" and word[1:] in words.leads):
            return not _states(tokens[at:], words)
        if word not in words.connectors:
            return False
    return False


def _states(tokens: Sequence[str], words: AskWords) -> bool:
    """The sentence opens with a statement ("מה שרשום: ..."), not an ask: "מה" and a
    word that begins with "ש", or one of the listed `statements`."""
    plain = _tokens(" ".join(tokens[:3]))
    if len(plain) >= 2 and plain[0] in ("מה", "ומה") and plain[1][:1] == "ש":
        return True
    return any(tuple(plain[: len(phrase)]) == phrase for phrase in words.statements)


def sentences(reply: str) -> list[str]:
    return [p.strip() for p in _SENTENCE_BREAK.split(reply) if p.strip()]


def asks(sentence: str, words: AskWords | None = None) -> bool:
    """The sentence is a question or opens with an ask lead."""
    words = words or default_words()
    return bool(_ENDS_WITH_QUESTION.search(sentence)) or _opens_with_a_lead(
        sentence, words
    )


def asks_in(reply: str | None, words: AskWords | None = None) -> frozenset[str]:
    """The requirement ids the reply's text asks (none for no reply)."""
    if not reply:
        return frozenset()
    words = words or default_words()
    found: set[str] = set()
    for sentence in sentences(reply):
        if not asks(sentence, words):
            continue
        tokens = _tokens(sentence)
        for rid, phrases in words.words.items():
            if any(_holds(tokens, phrase) for phrase in phrases):
                found.add(rid)
    return frozenset(found)


def asked_ids(declared: str | None, reply: str | None) -> frozenset[str]:
    """What a turn asked: the requirement it declared (`InterviewTurn.asked`, also a
    fallback's, whose reply has no text) and every one its text asks."""
    found = asks_in(reply)
    return found if declared is None else found | {declared}


def asked_declared(declared: str | None) -> frozenset[str]:
    """What the turn declared, alone: the figure printed beside the counted one (like
    for like with T229, which read only this)."""
    return frozenset() if declared is None else frozenset({declared})
