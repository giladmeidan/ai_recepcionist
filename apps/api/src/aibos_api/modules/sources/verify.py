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
- every number it states is in the quote (`numbers_shown`, `numbers.py`): a price with
  its cents, each time with its minutes, a duration (a number, a number of hours or one
  of the duration words), the day AND the month of a dated exception, a phone as one
  run, and every run of digits in any text it states (a statement, an answer, a
  description, a name); a day said closed has a word of closing in the quote;
- a service or an employee is named in its quote (`name_shown`);
- it is valid field by field and as an entry (`Suggestion`, the Brain's own models).

Anything else is DROPPED AND COUNTED, never stored. A field the kind does not have, or
a value that cannot be read, is left out of a fact whose key and other fields stand (the
fact is kept, and counted in `left_out` only); one whose key cannot be read is dropped
whole. The same fact
twice in one document is one: the one from the first page.

THE DOCUMENT'S DATE (T209, a hint). The model may give the date the document says it was
written or updated (`Extraction.document_date`). `stated_date` keeps it only for a FILE
and only when: its quote (at most `MAX_DATE_QUOTE_CHARS`, and at most
`MAX_DATE_QUOTE_WORDS` words besides the date and its cue words: a sentence is not a
date) is verbatim on a page the model was shown; the quote itself writes that month and
that year (code reads the quote, not the model's numbers); it holds a word of writing or
updating and none of a copyright, a sale, an expiry, a start date, an appointment, a
founding or a closing; and the first day of that month is not after the day the file was
uploaded. The check is by month: a date in the month of the upload is kept, one in the
next month is not, whatever the day. Every suggestion of the file then has it as
`document` (the first of the month: only month and year are ever shown), else the day
it was uploaded as `read`. Two different valid dates in one document are none. It never
changes a fact, a status or which value wins; a website keeps the day read.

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
from aibos_api.modules.sources import numbers
from aibos_api.modules.sources.chunking import Chunk
from aibos_api.modules.sources.parsing import clean_text
from aibos_api.modules.sources.prompts import DocumentDateOut, Extraction, FactOut

MIN_QUOTE_CHARS = 3
MAX_QUOTE_CHARS = 300
MAX_DATE_QUOTE_CHARS = 60
# The words left in a date's quote, besides what says it is a date (a word of writing
# or updating, a month, a number): a title ("מחירון") and a little more. A line that has
# more is a sentence, and an order to the model can carry a cue word and a date as well
# as a real date line can (T209 review, E1).
MAX_DATE_QUOTE_WORDS = 4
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
_CLOCK = re.compile(r"^([01]?[0-9]|2[0-3])(?::([0-5][0-9]))?$")
_AMOUNT = re.compile(r"^[0-9]+(?:\.[0-9]{1,2})?$")
_CURRENCY = re.compile(r'₪|ש["״]ח|שקלים|שקל|ILS|NIS', re.IGNORECASE)
_MONTH_DAY = re.compile(r"^([0-9]{1,2})-([0-9]{1,2})$")
_PRICE_KINDS = ("fixed", "from", "on_consultation")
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


TEXT_FIELDS = (
    "name",
    "description",
    "statement",
    "question",
    "answer",
    "role",
    "specialties",
    "notes",
    "note",
)


def numbers_shown(fields: Mapping[str, Any], quote: str) -> bool:
    """Every number the fact states is in the quote (`numbers.py`): the price with its
    cents, each time with its minutes, the duration, the day AND the month of a dated
    exception, a phone as one run, and every run of digits in any text the fact states
    (a statement, an answer, a description, a name, a note). A day said closed has a
    word of closing."""
    text = normal(quote)
    if not numbers.structured_digits_shown(fields, text):
        return False
    on_date = fields.get("on_date")
    if on_date is not None:
        day = datetime.date.fromisoformat(on_date)
        if day.day not in numbers.integers(text):
            return False
        if not numbers.month_shown(day.month, text, numbers.integers(text)):
            return False
    return all(
        numbers.text_digits_shown(str(fields[name]), text)
        for name in TEXT_FIELDS
        if isinstance(fields.get(name), str)
    )


_NAME_WORD = re.compile(r"[^\W_]+", re.UNICODE)


def name_shown(kind: EntryKind, fields: Mapping[str, Any], quote: str) -> bool:
    """A service or an employee is named in its quote (after `clean_text`, in any
    case): every word of the name is in the quote. A name that is the row's name and a
    variant ("תספורת נשים קצר", from a table whose header says "קצר") is shown by a
    quote that holds the header and the row; a name the page does not say is not a fact
    of the page."""
    if kind not in (EntryKind.SERVICE, EntryKind.EMPLOYEE):
        return True
    words = _NAME_WORD.findall(normal(str(fields.get("name", ""))).casefold())
    text = normal(quote).casefold()
    return bool(words) and all(word in text for word in words)


# --- the document's own date ----------------------------------------------------------

_MONTHS_HE = (
    ("ינואר",),
    ("פברואר",),
    ("מרץ", "מרס"),
    ("אפריל",),
    ("מאי",),
    ("יוני",),
    ("יולי",),
    ("אוגוסט",),
    ("ספטמבר",),
    ("אוקטובר",),
    ("נובמבר",),
    ("דצמבר",),
)
_MONTHS_EN = (
    ("january", "jan"),
    ("february", "feb"),
    ("march", "mar"),
    ("april", "apr"),
    ("may",),
    ("june", "jun"),
    ("july", "jul"),
    ("august", "aug"),
    ("september", "sept", "sep"),
    ("october", "oct"),
    ("november", "nov"),
    ("december", "dec"),
)
_LETTER = r"[A-Za-z\u05d0-\u05ea]"
# A month's name, with one Hebrew prefix letter (ב, ל, מ, ו, ה, ש) and a maqaf or hyphen
# after it; then at most a day of the month, and the four-digit year.
_NAMED_MONTH = [
    re.compile(
        rf"(?<!{_LETTER})(?:[בלמוהש][\u05be\-]?)?(?:{'|'.join(names)})(?!{_LETTER})"
        r"(?:\s*[0-9]{1,2})?[\s,.\u05be\-]*([0-9]{4})(?![0-9])",
        re.IGNORECASE,
    )
    for names in (he + en for he, en in zip(_MONTHS_HE, _MONTHS_EN, strict=True))
]
# 3.11.2026, 03/11/26 (day first); 11/2026; 2026-11 or 2026-11-03.
_DAY_MONTH_YEAR = re.compile(
    r"(?<![0-9])[0-9]{1,2}[./\-]([0-9]{1,2})[./\-]([0-9]{4}|[0-9]{2})(?![0-9])"
)
_MONTH_YEAR = re.compile(r"(?<![0-9./\-])([0-9]{1,2})[./\-]([0-9]{4})(?![0-9])")
_ISO_MONTH = re.compile(r"(?<![0-9])([0-9]{4})-([0-9]{2})(?![0-9])")
# What a document writes beside the date of its own writing or updating.
_WRITING = (
    "מעודכן",
    "עודכן",
    "עודכנו",
    "עדכון",
    "נכון ל",
    "תאריך עדכון",
    "נערך",
    "נכתב",
    "update",
    "as of",
    "revised",
    "last modified",
    "dated",
)
# What makes a date something else: a copyright year, a sale or an offer, an expiry,
# a date a price or a rule starts from or lasts until.
_NOT_THE_DOCUMENT = (
    "©",
    "copyright",
    "זכויות",
    "מבצע",
    "sale",
    "offer",
    "expire",
    "expiry",
    "תפוגה",
    "until",
    "valid",
    "בתוקף",
    "החל מ",
    "starting",
    "effective",
)
_UNTIL = re.compile(r"(?<![א-ת])עד(?![א-ת])")
# Other dates a salon writes that are not the document's own: an appointment, the year
# it was founded, a date a rule starts or lasts from, a day it is closed. Whole words
# (with one Hebrew prefix letter), so a longer word that holds them is not one.
_OTHER_DATE = re.compile(
    r"(?<![A-Za-z\u05d0-\u05ea])[בלמוהשכ]?\u05be?"
    r"(?:תור|תורים|הוקם|הוקמה|נוסד|נוסדה|נפתח|נפתחה|תקף|תקפה|תקפים|מאז|סגור|סגורה|סגורים"
    r"|since|from|founded|established|opened|closed|appointment|booking|booked|starts?)"
    r"(?![A-Za-z\u05d0-\u05ea])",
    re.IGNORECASE,
)
_WORD = re.compile(r"[A-Za-z\u05d0-\u05ea]{2,}")
_MONTH_NAMES = {name for names in _MONTHS_HE + _MONTHS_EN for name in names}


def _extra_words(quote: str) -> int:
    """How many words of two letters or more the quote holds besides its cue words and
    its month names: what is left of a line once the date and what says it is a date
    are taken out."""
    rest = quote.casefold()
    for cue in _WRITING:
        rest = rest.replace(cue.casefold(), " ")
    found = 0
    for word in _WORD.findall(rest):
        bare = word[1:] if word[0] in "בלמוהש" else word
        if word not in _MONTH_NAMES and bare not in _MONTH_NAMES:
            found += 1
    return found


def quote_states(quote: str, year: int, month: int) -> bool:
    """The quote itself writes this month of this year: a month's name and a four-digit
    year after it, or a numeric date (day first), or month and year, or ISO."""
    if any(
        int(found.group(1)) == year for found in _NAMED_MONTH[month - 1].finditer(quote)
    ):
        return True
    full = ((int(f.group(1)), int(f.group(2))) for f in _DAY_MONTH_YEAR.finditer(quote))
    if any(m == month and (y == year or y + 2000 == year) for m, y in full):
        return True
    if any(
        int(f.group(1)) == month and int(f.group(2)) == year
        for f in _MONTH_YEAR.finditer(quote)
    ):
        return True
    return any(
        int(f.group(1)) == year and int(f.group(2)) == month
        for f in _ISO_MONTH.finditer(quote)
    )


def stated_date(
    stated: DocumentDateOut, pages: Mapping[int, str], uploaded_on: datetime.date
) -> datetime.date | None:
    """The first of the month the document says it was written or updated, or None
    (see the module docstring). `pages` are the normal texts the model was shown."""
    quote = normal(stated.quote)
    if not quote or len(quote) > MAX_DATE_QUOTE_CHARS:
        return None
    if not 1 <= stated.month <= 12 or not 2000 <= stated.year <= uploaded_on.year:
        return None
    if not any(quote in text for text in pages.values()):
        return None
    if not quote_states(quote, stated.year, stated.month):
        return None
    lowered = quote.casefold()
    if not any(word in lowered for word in _WRITING):
        return None
    if any(word in lowered for word in _NOT_THE_DOCUMENT) or _UNTIL.search(quote):
        return None
    if _OTHER_DATE.search(quote) or _extra_words(quote) > MAX_DATE_QUOTE_WORDS:
        return None
    day = datetime.date(stated.year, stated.month, 1)
    return day if day <= uploaded_on else None


def document_date(
    parts: Sequence[tuple[Chunk, Extraction]], uploaded_on: datetime.date
) -> datetime.date | None:
    """The one valid date of a document across its calls; none when no call gave one
    or two gave different ones."""
    found = {
        day
        for chunk, extraction in parts
        if (
            day := stated_date(
                extraction.document_date,
                {page.number: normal(page.text) for page in chunk.pages},
                uploaded_on,
            )
        )
        is not None
    }
    return found.pop() if len(found) == 1 else None


@dataclass
class Verified:
    """What stays, in the document's order, and how many facts were dropped whole.
    `left_out` counts the fields of kept facts that could not be read (not shown to the
    owner: the fact itself is kept once, and is not also a dropped one)."""

    suggestions: list[Suggestion] = field(default_factory=list)
    dropped: int = 0
    left_out: int = 0


def _page_of(
    quote: str, pages: Mapping[int, str], document: Mapping[int, str]
) -> int | None:
    """The place of a quote: the FIRST page, in the document's order, whose text holds
    it, not the page the model cites (T207 review C10: the model's choice among pages
    that say the same can change between two readings, and a reading is closed or kept
    by its exact place). The quote must still be on a page of the chunk the model saw;
    the first page may be an earlier chunk's."""
    if not any(quote in text for text in pages.values()):
        return None
    return next((n for n in sorted(document) if quote in document[n]), None)


def _document_pages(parts: Sequence[tuple[Chunk, Extraction]]) -> dict[int, str]:
    """Every page's text across the chunks (pieces of one page joined), by number."""
    pieces: dict[int, list[str]] = {}
    for chunk, _ in parts:
        for page in chunk.pages:
            pieces.setdefault(page.number, []).append(page.text)
    return {number: normal("\n".join(texts)) for number, texts in pieces.items()}


def verify(
    parts: Sequence[tuple[Chunk, Extraction]],
    *,
    file_name: str,
    uploaded_on: datetime.date,
    source: Literal[Source.FILE, Source.WEBSITE] = Source.FILE,
    places: Mapping[int, str] | None = None,
) -> Verified:
    """The suggestions of every chunk's extraction that pass, and the rest counted.
    `file_name` is the source's name (a file's name, a website's host). A fact's place
    is the first page whose text holds its quote: its number, or `places[page]` for a
    website (the page's address). Each (chunk, extraction) is one call of the model: the
    cap `MAX_FACTS_PER_CHUNK` is per call."""
    out = Verified()
    seen: set[tuple[EntryKind, str | None, str]] = set()
    document = _document_pages(parts)
    # A website keeps the day read: its pages have no date of their own that we trust.
    stated = document_date(parts, uploaded_on) if source == Source.FILE else None
    for chunk, extraction in parts:
        pages = {page.number: normal(page.text) for page in chunk.pages}
        # Each part is one call of the model, so the cap is per call: a chunk asked
        # again in halves keeps the facts of both halves (T207 review C8).
        made_all: list[tuple[int, Suggestion, int]] = []
        for fact in extraction.facts[:MAX_FACTS_PER_CHUNK]:
            made = _one(
                fact, pages, document, file_name, uploaded_on, stated, source, places
            )
            if made is None:
                out.dropped += 1
            else:
                made_all.append(made)
        # In the order of the places, whatever order the model listed them in: the same
        # fact on several pages is kept from the first page (T207). `sorted` is stable,
        # so a page's own facts keep the model's order.
        for _, suggestion, left_out in sorted(made_all, key=lambda m: m[0]):
            out.left_out += left_out  # kept, so not also "dropped" (review C1)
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
    document: Mapping[int, str],
    file_name: str,
    uploaded_on: datetime.date,
    stated: datetime.date | None,
    source: Literal[Source.FILE, Source.WEBSITE],
    places: Mapping[int, str] | None,
) -> tuple[int, Suggestion, int] | None:
    kind = KINDS.get(fact.kind.strip().lower())
    if kind is None:
        return None
    quote = normal(fact.quote)
    if not MIN_QUOTE_CHARS <= len(quote) <= MAX_QUOTE_CHARS:
        return None
    page = _page_of(quote, pages, document)
    if page is None:
        return None
    try:
        fields, left_out = fields_of(fact, kind, uploaded_on)
    except Unreadable:
        return None
    if left_out and not set(fields) - set(KEY_NAMES[kind]):
        return None  # what it said was left out: only its key is left
    if not numbers_shown(fields, quote) or not name_shown(kind, fields, quote):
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
            source=source,
            source_name=file_name,
            source_place=str(page) if places is None else places[page],
            quote=quote,
            source_date=uploaded_on if stated is None else stated,
            source_date_kind=DateKind.READ if stated is None else DateKind.DOCUMENT,
            confidence=Confidence(fact.confidence),
            note=note,
        )
    except (ValidationError, ValueError):
        return None
    return page, suggestion, left_out
