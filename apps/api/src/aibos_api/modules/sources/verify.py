"""What code makes of the model's facts (T206 step 3, criteria 8 and 9). Pure: no SQL,
no model. The model proposes; this file decides.

A FACT IS KEPT ONLY WHEN
- its kind is one a document may give (service, hours, policy, employee, faq: never
  `preferences` or `location`, never one the model made up);
- its `quote` (at most `MAX_QUOTE_CHARS`) is found verbatim on the page it names, or, if
  not there, on another page of the same chunk (that page is then the fact's page). Both
  are compared in one form: NFC, the invisible and control marks removed with
  `parsing.clean_text` (the cleaning the page was stored with), every run of white space
  one space. Nothing else is forgiven: not case, not punctuation, not a typo fixed;
- every value it states that carries a number is in the quote (`numbers_shown`): a
  price's amount, the hour of each time, a duration as a number, a number of hours or
  one of the duration words, the day of a dated exception; a day said closed has a word
  of closing in the quote;
- it is valid field by field and as an entry (`Suggestion`, the Brain's own models).

Anything else is DROPPED AND COUNTED, never stored. A field the kind does not have, or
a value that cannot be read, is left out of a fact whose key and other fields stand (the
fact is counted once); one whose key cannot be read is dropped whole. The same fact
twice in one document is one.

A DATED DAY. The model gives "MM-DD" for a day whose day and month the page writes; the
year is the first one on or after the day the file was uploaded, which code picks.
"""

import datetime
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import ValidationError

from aibos_api.modules.brain.models import EntryKind, PolicyTopic, Source
from aibos_api.modules.brain.service import TABLES
from aibos_api.modules.proposals.suggest import (
    KEY_NAMES,
    Confidence,
    DateKind,
    Suggestion,
    key_of,
)
from aibos_api.modules.sources.chunking import Chunk
from aibos_api.modules.sources.parsing import clean_text
from aibos_api.modules.sources.prompts import Extraction, FactOut

MIN_QUOTE_CHARS = 3
MAX_QUOTE_CHARS = 300
# At most this many facts of one chunk are read; the rest are dropped.
MAX_FACTS_PER_CHUNK = 120
WEEKDAYS = (
    "sunday",
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
)
KINDS = {
    kind.value: kind
    for kind in (
        EntryKind.SERVICE,
        EntryKind.HOURS,
        EntryKind.POLICY,
        EntryKind.EMPLOYEE,
        EntryKind.FAQ,
    )
}
CLOSED_WORDS = ("סגור", "סגורה", "סגורים", "סגורות", "לא עובדים", "חופש", "closed")
DURATION_WORDS = (
    ("שלושת רבעי שעה", 45),
    ("שעתיים וחצי", 150),
    ("שעה וחצי", 90),
    ("רבע שעה", 15),
    ("חצי שעה", 30),
    ("שעתיים", 120),
    ("שעה", 60),
)
_HOURS = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*(?:שעות|שעה|hours?)")
_CLOCK = re.compile(r"^([01]?[0-9]|2[0-3])(?::([0-5][0-9]))?$")
_AMOUNT = re.compile(r"^[0-9]+(?:\.[0-9]{1,2})?$")
_CURRENCY = re.compile(r'₪|ש["״]ח|שקלים|שקל|ILS|NIS', re.IGNORECASE)
_MONTH_DAY = re.compile(r"^([0-9]{1,2})-([0-9]{1,2})$")
_PRICE_KINDS = ("fixed", "from", "on_consultation")
_DIGITS = re.compile(r"[0-9]+")
_THOUSANDS = re.compile(r"(?<![0-9])[0-9]{1,3}(?:,[0-9]{3})+(?![0-9])")
_TIMES = ("opens_at", "closes_at", "break_starts_at", "break_ends_at")
_PLAIN = re.compile(r"\s+")


def normal(text: str) -> str:
    """The form a quote and a page are compared in (see the module docstring)."""
    return _PLAIN.sub(" ", clean_text(text)).strip()


class Unreadable(ValueError):
    """A value in the model's format that is not one the Brain can hold."""


def _clock(value: str) -> str:
    found = _CLOCK.match(value.strip())
    if found is None:
        raise Unreadable("time")
    return f"{int(found.group(1)):02d}:{found.group(2) or '00'}"


def _date(value: str, uploaded_on: datetime.date) -> str:
    found = _MONTH_DAY.match(value.strip())
    if found is None:
        raise Unreadable("on_date")
    month, day = int(found.group(1)), int(found.group(2))
    for year in (uploaded_on.year, uploaded_on.year + 1, uploaded_on.year + 4):
        try:
            candidate = datetime.date(year, month, day)
        except ValueError:
            continue
        if candidate >= uploaded_on:
            return candidate.isoformat()
    raise Unreadable("on_date")


def _value(name: str, raw: str, uploaded_on: datetime.date) -> Any:
    value = raw.strip()
    if name == "weekday":
        if value.lower() not in WEEKDAYS:
            raise Unreadable(name)
        return WEEKDAYS.index(value.lower())
    if name == "on_date":
        return _date(value, uploaded_on)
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
        amount = _CURRENCY.sub("", value).replace(",", "").replace(" ", "")
        if not _AMOUNT.match(amount):
            raise Unreadable(name)
        return amount
    if name == "price_kind" and value not in _PRICE_KINDS:
        raise Unreadable(name)
    if name == "topic" and value not in {t.value for t in PolicyTopic}:
        raise Unreadable(name)
    return value


def fields_of(
    fact: FactOut, kind: EntryKind, uploaded_on: datetime.date
) -> tuple[dict[str, Any], int]:
    """The fact's fields in the Brain's JSON form, and how many were left out (a field
    its kind does not have, a value that cannot be read). `Unreadable` when the field
    that names the entry cannot be read, or is missing."""
    known = TABLES[kind].data.model_fields
    keys = KEY_NAMES[kind]
    found: dict[str, Any] = {}
    left_out = 0
    for one in fact.fields:
        if one.name not in known:
            left_out += 1
            continue
        try:
            found[one.name] = _value(one.name, one.value, uploaded_on)
        except Unreadable:
            if one.name in keys:
                raise
            left_out += 1
    if not any(name in found for name in keys):
        raise Unreadable("key")
    return found, left_out


def _numbers(quote: str) -> set[int]:
    """The numbers a quote holds. A comma is a separator ("120,45" in a CSV row is 120
    and 45) and, between groups of three digits, a thousands mark ("1,200" is 1200 as
    well as 1 and 200)."""
    text = normal(quote)
    found = {int(n) for n in _DIGITS.findall(text)}
    found |= {int(m.replace(",", "")) for m in _THOUSANDS.findall(text)}
    return found


def _durations(quote: str) -> set[int]:
    """The minutes the quote says: its numbers, its numbers of hours, its words (the
    longest first)."""
    text = normal(quote)
    found: set[int] = {round(float(n) * 60) for n in _HOURS.findall(text)}
    for words, minutes in DURATION_WORDS:
        if words in text:
            found.add(minutes)
            text = text.replace(words, " ")
    return found | _numbers(text)


def numbers_shown(fields: Mapping[str, Any], quote: str) -> bool:
    """Every number the fact states is in the quote, and a day said closed has a word of
    closing (see the module docstring)."""
    numbers = _numbers(quote)
    amount = fields.get("price_amount")
    if amount is not None and int(str(amount).split(".")[0] or "0") not in numbers:
        return False
    for name in _TIMES:
        value = fields.get(name)
        if value is not None and int(str(value).split(":")[0]) not in numbers:
            return False
    minutes = fields.get("duration_minutes")
    if minutes is not None and int(minutes) not in _durations(quote):
        return False
    on_date = fields.get("on_date")
    if on_date is not None and datetime.date.fromisoformat(on_date).day not in numbers:
        return False
    if fields.get("is_closed") is True:
        return any(word in normal(quote) for word in CLOSED_WORDS)
    return True


@dataclass
class Verified:
    """What stays, in the document's order, and how many facts were dropped (a fact
    left out whole, or kept without a field that could not be read)."""

    suggestions: list[Suggestion] = field(default_factory=list)
    dropped: int = 0


def _page_of(fact: FactOut, quote: str, pages: Mapping[int, str]) -> int | None:
    """The page that holds the quote: the one the fact names, else another of the
    chunk."""
    named = pages.get(fact.page)
    if named is not None and quote in named:
        return fact.page
    return next((number for number, text in pages.items() if quote in text), None)


def verify(
    parts: Sequence[tuple[Chunk, Extraction]],
    *,
    file_name: str,
    uploaded_on: datetime.date,
) -> Verified:
    """The suggestions of every chunk's extraction that pass, and the rest counted."""
    out = Verified()
    seen: set[tuple[EntryKind, str | None, str]] = set()
    for chunk, extraction in parts:
        pages = {page.number: normal(page.text) for page in chunk.pages}
        for fact in extraction.facts[:MAX_FACTS_PER_CHUNK]:
            made = _one(fact, pages, file_name, uploaded_on)
            if made is None:
                out.dropped += 1
                continue
            suggestion, left_out = made
            out.dropped += 1 if left_out else 0
            key = (
                suggestion.kind,
                key_of(suggestion.kind, suggestion.fields),
                repr(sorted(suggestion.fields.items())),
            )
            if key in seen:
                continue  # the same fact twice in one document is one
            seen.add(key)
            out.suggestions.append(suggestion)
        out.dropped += max(0, len(extraction.facts) - MAX_FACTS_PER_CHUNK)
    return out


def _one(
    fact: FactOut,
    pages: Mapping[int, str],
    file_name: str,
    uploaded_on: datetime.date,
) -> tuple[Suggestion, int] | None:
    kind = KINDS.get(fact.kind.strip().lower())
    if kind is None:
        return None
    quote = normal(fact.quote)
    if not MIN_QUOTE_CHARS <= len(quote) <= MAX_QUOTE_CHARS:
        return None
    page = _page_of(fact, quote, pages)
    if page is None:
        return None
    try:
        fields, left_out = fields_of(fact, kind, uploaded_on)
    except Unreadable:
        return None
    if left_out and not set(fields) - set(KEY_NAMES[kind]):
        return None  # what it said was left out: only its key is left
    if not numbers_shown(fields, quote):
        return None
    note: Literal["policy_without_topic"] | None = (
        "policy_without_topic"
        if kind == EntryKind.FAQ and fact.reads_like_a_rule
        else None
    )
    try:
        suggestion = Suggestion(
            kind=kind,
            fields=fields,
            source=Source.FILE,
            source_name=file_name,
            source_place=str(page),
            quote=quote,
            source_date=uploaded_on,
            source_date_kind=DateKind.READ,
            confidence=Confidence(fact.confidence),
            note=note,
        )
    except (ValidationError, ValueError):
        return None
    return suggestion, left_out
