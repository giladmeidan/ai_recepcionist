"""What code makes of the model's extraction and question (T203 decisions 1 to 4).
Pure: no SQL, no model. The model proposes; this file decides.

SAID OR INFERRED (decision 1). A fact the owner SAID takes the owner's path (approved
at once, with an undo). A fact is said only when:

- its `quote` is found, verbatim, in this turn's owner message. Both are compared in one
  form: NFC, invisible format marks (RLM, ZWJ ...) removed, every run of white space one
  space. Nothing else is forgiven: not case, not punctuation, not a typo fixed;
- the quote is at least `MIN_QUOTE_CHARS` long;
- a price's amount is written in the quote, in digits ("120" for 120.00): a quote that
  names the service but not the number does not show the owner said that number;
- it is not hedged: the model says so, or the sentence of the message the quote sits
  in, or the one after it ("120? לא בטוחה"), holds a word of doubt (`HEDGES`). A
  hedged fact is neither said nor inferred: it is dropped ("נראה לי 120" records
  nothing).

Any other fact the model gives (no quote, a quote the message does not hold, a price
the quote does not show) is INFERRED: it becomes an `interview` suggestion that waits
in "מוח עסקי" (`inferred.py`), never an owner's row. A none or the answer about sources
that is not said is dropped: there is no suggestion of a none.

ONE ENTRY, ONE FACT (decision 2). The model may give a day or an entry in pieces; the
said facts about one entry (its kind and match key) are merged, later fields over
earlier ones. Every weekday said in a turn is ONE change (the week is undone together);
every other entry is a change of its own.

A VALUE THE MODEL WROTE IN ITS OWN FORMAT is turned into the Brain's here (a weekday's
name into its number, "9" into "09:00", "true" into a boolean, "₪120" into "120"); one
that cannot be is refused and counted, never guessed.
"""

import re
import unicodedata
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from aibos_api.modules.brain.models import Brain, EntryKind
from aibos_api.modules.brain.nones import NONE_FIELDS, NoneTarget
from aibos_api.modules.onboarding.prompts import (
    WEEKDAYS,
    Asked,
    Extraction,
    FactOut,
    NoneOut,
)
from aibos_api.modules.proposals.entries import match_key

MIN_QUOTE_CHARS = 2
# At most this many facts and nones of one message are read; the rest are dropped.
MAX_FACTS = 30
MAX_NONES = 10
MAX_ASK_CHARS = 1000
# Words of doubt. The sentence of the message that holds the quote is read for them.
HEDGES = (
    "נראה לי",
    "בערך",
    "אולי",
    "לא בטוח",
    "לא בטוחה",
    "לא בטוחים",
    "אבדוק",
    "נבדוק",
    "צריך לבדוק",
    "צריכה לבדוק",
    "אני חושב",
    "אני חושבת",
    "משהו כמו",
    "בסביבות",
    "לא זוכר",
    "לא זוכרת",
    "אשאל",
    "נשאל",
)
# The reply may not say that it recorded anything (decision 3): the rows say it. The
# verbs of recording, saving, receiving, updating, adding and putting in, in the first
# person (past, singular and plural) and the passive, with a leading ו, ש or כש.
_RECORD_VERBS = (
    "רשמתי|רשמנו|נרשם|נרשמה|נרשמו|רשום|רשומה|רשומים|"
    "שמרתי|שמרנו|נשמר|נשמרה|נשמרו|שמור|שמורה|"
    "קיבלתי|קיבלנו|קבלתי|קבלנו|התקבל|התקבלה|התקבלו|"
    "עדכנתי|עדכנו|עודכן|עודכנה|עודכנו|"
    "הוספתי|הוספנו|נוסף|נוספה|נוספו|"
    "הכנסתי|הכנסנו|הוכנס|הוכנסה|הוכנסו|"
    "תיעדתי|תיעדנו|קלטתי|קלטנו"
)
CLAIMS = re.compile(rf"(?<![א-ת])(?:ו|ש|וש|כש)?(?:{_RECORD_VERBS})(?![א-ת])")
_SENTENCE_END = re.compile(r"[.!?\n]")
_KIND = {kind.value: kind for kind in EntryKind}
_TIMES = ("opens_at", "closes_at", "break_starts_at", "break_ends_at")
_CLOCK = re.compile(r"^([01]?[0-9]|2[0-3])(?::([0-5][0-9]))?$")
_AMOUNT = re.compile(r"^[0-9]+(?:\.[0-9]{1,2})?$")
_DIGITS = re.compile(r"[0-9]+")
_KEYS: dict[EntryKind, tuple[str, ...]] = {
    EntryKind.LOCATION: (),
    EntryKind.HOURS: ("weekday",),
    EntryKind.SERVICE: ("name",),
    EntryKind.EMPLOYEE: ("name",),
    EntryKind.POLICY: ("topic",),
    EntryKind.FAQ: ("question",),
    EntryKind.PREFERENCES: (),
}


def normal(text: str) -> str:
    """The form a quote and a message are compared in."""
    kept = "".join(
        c for c in unicodedata.normalize("NFC", text) if unicodedata.category(c) != "Cf"
    )
    return " ".join(kept.split())


def _span(quote: str, message: str) -> tuple[int, int] | None:
    found = normal(message).find(normal(quote))
    if found < 0:
        return None
    return found, found + len(normal(quote))


def is_verbatim(quote: str, message: str) -> bool:
    return len(normal(quote)) >= MIN_QUOTE_CHARS and _span(quote, message) is not None


def is_hedged(quote: str, message: str) -> bool:
    """A word of doubt in the sentences of the message that the quote touches, or in
    the sentence after them."""
    text = normal(message)
    span = _span(quote, message)
    if span is None:
        return any(h in normal(quote) for h in HEDGES)
    start, end = span
    before = [m.end() for m in _SENTENCE_END.finditer(text, 0, start)]
    after = _SENTENCE_END.search(text, end)
    if after is not None:  # and the sentence after it: "120? לא בטוחה"
        after = _SENTENCE_END.search(text, after.end())
    sentence = text[(before[-1] if before else 0) : (after.start() if after else None)]
    return any(h in sentence for h in HEDGES)


class Unreadable(ValueError):
    """A value in the model's format that is not one the Brain can hold."""


def _clock(value: str) -> str:
    found = _CLOCK.match(value.strip())
    if found is None:
        raise Unreadable("time")
    return f"{int(found.group(1)):02d}:{found.group(2) or '00'}"


def _value(name: str, raw: str) -> Any:
    value = raw.strip()
    if name == "weekday":
        if value.lower() not in WEEKDAYS:
            raise Unreadable(name)
        return WEEKDAYS.index(value.lower())
    if name == "is_closed":
        if value.lower() not in ("true", "false"):
            raise Unreadable(name)
        return value.lower() == "true"
    if name in _TIMES:
        return _clock(value)
    if name == "duration_minutes":
        if not value.isascii() or not value.isdigit():
            raise Unreadable(name)
        return int(value)
    if name == "price_amount":
        amount = value.replace("₪", "").replace(",", "").replace(" ", "")
        if not _AMOUNT.match(amount):
            raise Unreadable(name)
        return amount
    return value


def fields_of(fact: FactOut) -> dict[str, Any]:
    """The fact's fields in the Brain's JSON form; `Unreadable` names the field."""
    found: dict[str, Any] = {}
    for one in fact.fields:
        found[one.name] = _value(one.name, one.value)
    return found


def _amount_shown(fields: Mapping[str, Any], quote: str) -> bool:
    amount = fields.get("price_amount")
    if amount is None:
        return True
    whole = str(amount).split(".")[0].lstrip("0") or "0"
    numbers = _DIGITS.findall(normal(quote).replace(",", ""))
    return any((n.lstrip("0") or "0") == whole for n in numbers)


@dataclass(frozen=True)
class OwnerFact:
    """A fact the owner said, about one entry, ready for `proposals.owner.say_facts`."""

    kind: EntryKind
    fields: dict[str, Any]
    quote: str


@dataclass(frozen=True)
class InferredFact:
    kind: EntryKind
    fields: dict[str, Any]


@dataclass(frozen=True)
class SaidNoneFact:
    target: NoneTarget
    quote: str


@dataclass
class Plan:
    """What the turn writes. `changes` are the owner's changes, each a list of facts
    (one list is one change). `refused` counts what could not be read at all."""

    changes: list[list[OwnerFact]] = field(default_factory=list)
    inferred: list[InferredFact] = field(default_factory=list)
    nones: list[SaidNoneFact] = field(default_factory=list)
    has_sources: bool | None = None
    refused: int = 0
    hedged: int = 0


def _key(kind: EntryKind, fields: Mapping[str, Any]) -> tuple[EntryKind, str | None]:
    return kind, match_key(kind, fields)


def plan(extraction: Extraction, owner_text: str, brain: Brain) -> Plan:
    """See the module docstring."""
    out = Plan()
    said: dict[tuple[EntryKind, str | None], OwnerFact] = {}
    for fact in extraction.facts[:MAX_FACTS]:
        kind = _KIND[fact.kind]
        try:
            fields = fields_of(fact)
        except Unreadable:
            out.refused += 1
            continue
        if any(fields.get(name) is None for name in _KEYS[kind]):
            out.refused += 1  # a fact must name its entry
            continue
        if fact.hedged or is_hedged(fact.quote, owner_text):
            out.hedged += 1
            continue
        if not is_verbatim(fact.quote, owner_text) or not _amount_shown(
            fields, fact.quote
        ):
            out.inferred.append(InferredFact(kind, fields))
            continue
        key = _key(kind, fields)
        earlier = said.get(key)
        if earlier is None:
            said[key] = OwnerFact(kind, fields, fact.quote.strip())
        else:
            quote = earlier.quote
            if normal(fact.quote) not in normal(quote):
                quote = f"{quote}\n{fact.quote.strip()}"
            said[key] = OwnerFact(kind, {**earlier.fields, **fields}, quote)
    week = [f for f in said.values() if f.kind == EntryKind.HOURS]
    if week:
        out.changes.append(sorted(week, key=lambda f: int(f.fields["weekday"])))
    out.changes += [[f] for f in said.values() if f.kind != EntryKind.HOURS]
    for none in extraction.nones[:MAX_NONES]:
        target = _none_target(none, brain)
        if target is None:
            out.refused += 1
        elif none.hedged or is_hedged(none.quote, owner_text):
            out.hedged += 1
        elif is_verbatim(none.quote, owner_text):
            out.nones.append(SaidNoneFact(target, none.quote.strip()))
    sources = extraction.sources
    if (
        sources is not None
        and is_verbatim(sources.quote, owner_text)
        and not is_hedged(sources.quote, owner_text)
    ):
        out.has_sources = sources.has_sources
    return out


def _none_target(none: NoneOut, brain: Brain) -> NoneTarget | None:
    """The none as the record names it, or None when it names nothing a none can be:
    a field that is not an optional field of the kind, or an entry the Brain lacks."""
    kind = _KIND[none.kind]
    entry_id: uuid.UUID | None = None
    if none.entry_name is not None:
        if none.field is None:
            return None
        names: list[tuple[str, uuid.UUID]] = []
        if kind == EntryKind.SERVICE:
            names = [(e.name, e.id) for e in brain.services]
        elif kind == EntryKind.EMPLOYEE:
            names = [(e.name, e.id) for e in brain.employees]
        wanted = match_key(kind, {"name": none.entry_name})
        found = [i for n, i in names if match_key(kind, {"name": n}) == wanted]
        if len(found) != 1:
            return None
        entry_id = found[0]
    if none.field is not None and none.field not in NONE_FIELDS.get(kind, set()):
        return None
    try:
        return NoneTarget(kind=kind, field=none.field, entry_id=entry_id)
    except ValueError:
        return None


# --- the question ---------------------------------------------------------------------


def chosen(asked: Asked, candidates: Sequence[str]) -> str | None:
    """The requirement the reply asks (decision 4): the model's pick when it is a
    candidate, else the first candidate; None when there is none."""
    if asked.asks in candidates:
        return asked.asks
    return candidates[0] if candidates else None


def shown_text(text: str) -> str:
    """The question as it is stored and shown: plain, trimmed, at most
    `MAX_ASK_CHARS` characters. Markdown emphasis and list marks are taken out."""
    plain = re.sub(r"[*_`#>]+", "", text)
    lines = [" ".join(line.split()) for line in plain.splitlines()]
    joined = "\n".join(line for line in lines if line)
    return joined[:MAX_ASK_CHARS].strip()


def claims_a_record(text: str) -> bool:
    return CLAIMS.search(normal(text)) is not None


def asks_a_question(text: str) -> bool:
    return "?" in text or "؟" in text


def asks_more_than_one(text: str) -> bool:
    """More than one question mark: the reply asks one question (decision of the
    recording run, 2026-12-05)."""
    return text.count("?") + text.count("؟") > 1
