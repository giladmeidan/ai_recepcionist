"""What code makes of the model's extraction and question (T203 decisions 1 to 4).
Pure: no SQL, no model. The model proposes; this file decides.

SAID OR INFERRED (decision 1). A fact the owner SAID takes the owner's path (approved
at once, with an undo). A fact is said only when:

- its `quote` is found, verbatim, in this turn's owner message. Both are compared in one
  form: NFC, invisible format marks (RLM, ZWJ ...) removed, every run of white space one
  space. Nothing else is forgiven: not case, not punctuation, not a typo fixed;
- the quote is at least `MIN_QUOTE_CHARS` long;
- EVERY DIGIT-BEARING VALUE IT STATES IS IN THE QUOTE (`digits_shown`): a price's amount
  and the hour of each time (opening, closing, a break) among the quote's numbers; a
  duration as a number or one of `DURATION_WORDS` ("חצי שעה" is 30); a phone's digits
  as one run of the quote's, separators (space, -, ., /, brackets) ignored. A day said
  closed needs a word of closing (`numbers.CLOSED_WORDS`). The entry's name need not be
  there:
  "130" after "כמה עולה תספורת?" names the haircut by the question;
- it is not hedged (`is_hedged`): the model says so, or a word of doubt (`HEDGES`) is in
  the quote's sentence, or in the sentence before or after it when the part of that
  sentence next to the quote is at most `SHORT_SENTENCE_WORDS` words ("120? לא בטוחה").
  "בערך" (or "כ-", "about") next to a DURATION is not doubt: a duration is approximate
  by nature; next to a price it is. When the quote is not in the message at all, the
  whole message is read for doubt. A hedged fact is neither said nor inferred: it is
  dropped ("נראה לי 120" records nothing, not even a suggestion).

Any other fact the model gives (no quote, a quote the message does not hold, a value
the quote does not show) is INFERRED: it becomes an `interview` suggestion that waits
in "מוח עסקי" (`inferred.py`), never an owner's row. A none that is not said is dropped:
there is no suggestion of a none. The model never says whether there are sources
(T223): the owner's button on the sources step is the one writer of
`has_sources`. A phone none the message takes back ("אין לנו טלפון קווי, רק
וואטסאפ": WhatsApp, a mobile or a cell named and not denied) is refused and counted
(`takes_the_none_back`); every other none stands.

ONE ENTRY, ONE FACT (decision 2). The model may give a day or an entry in pieces; the
said facts about one entry (its kind and match key) are merged, later fields over
earlier ones. Every weekday said in a turn is ONE change (the week is undone together);
every other entry is a change of its own.

A VALUE THE MODEL WROTE IN ITS OWN FORMAT is turned into the Brain's here (a weekday's
name into its number, "9" into "09:00", "true" into a boolean, "₪120" or "120 שקל"
into "120"); one that cannot be is refused and counted, never guessed. ONE BAD FIELD
DOES NOT SINK THE FACT (the eval of 2026-12-06: "פן החל מ-90, תלוי באורך" lost its
price): a field the kind does not have, or a value that cannot be read, is left out and
the fact counted once as refused; the rest stands on its own words. A fact whose key
cannot be read, or that has nothing left but its key once a field is left out, is
refused whole.
"""

import datetime
import functools
import re
import unicodedata
import uuid
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, ClassVar, Literal

from aibos_api.core.quotes import normal
from aibos_api.modules.brain.catalog import AskedIn, Catalog, Tier
from aibos_api.modules.brain.models import (
    OWNER_ONLY,
    Brain,
    EntryKind,
    PolicyTopic,
)
from aibos_api.modules.brain.nones import NONE_FIELDS, NoneTarget
from aibos_api.modules.brain.service import TABLES
from aibos_api.modules.onboarding.later import starts_later
from aibos_api.modules.onboarding.left_out import LeftOut, Reason, left_out
from aibos_api.modules.onboarding.prompts import (
    WEEKDAYS,
    Asked,
    Extraction,
    ExtractionV10,
    FactOut,
    LikeDayOut,
    NoneOut,
    SetAsideOut,
)
from aibos_api.modules.proposals.entries import match_key
from aibos_api.modules.proposals.rules import KnownEntries, Suggested
from aibos_api.modules.sources import numbers

MIN_QUOTE_CHARS = 2
# At most this many facts and nones of one message are read; the rest are dropped.
MAX_FACTS = 30
MAX_NONES = 10
MAX_DAY_COPIES = 14  # two a day: a week is never more
# At most this many set-asides of one message are read (T234); the rest are dropped.
MAX_SET_ASIDE = 5
MAX_ASK_CHARS = 1000
# Words of doubt, in Hebrew (found anywhere in a word: "ואולי" is "אולי") and in English
# (whole words, any case). "כ-" before a number is doubt too (`_ABOUT_A_NUMBER`).
HEDGES = (
    "נראה לי",
    "נדמה לי",
    "בערך",
    "אולי",
    "כנראה",
    "לא בטוח",
    "לא בטוחה",
    "לא בטוחים",
    "לא יודע",
    "לא יודעת",
    "לא יודעים",
    "אבדוק",
    "נבדוק",
    "צריך לבדוק",
    "צריכה לבדוק",
    "צריך לשאול",
    "צריכה לשאול",
    "אני חושב",
    "אני חושבת",
    "משהו כמו",
    "בסביבות",
    "פחות או יותר",
    "לא זוכר",
    "לא זוכרת",
    "אשאל",
    "נשאל",
)
# A bare answer (T233, design 6.2): a message that is only one of these words, once
# punctuation, emoji and spaces are taken out. Closed lists, DRAFT Hebrew for the owner
# to judge (O4). Anything longer ("כן אבל", "כן, ובשישי 16", "אולי") is an ordinary
# message. The word is never a fact by itself: it is read against the question asked,
# and when none was asked nothing reads it at all.
YES_WORDS = ("כן", "כן בבקשה", "נכון", "בדיוק", "ברור", "בטח", "yes", "yeah", "yep")
NO_WORDS = ("לא", "לא תודה", "no", "nope")
ENGLISH_HEDGES = (
    "maybe",
    "i think",
    "about",
    "around",
    "not sure",
    "i'll check",
    "probably",
)
_ENGLISH_HEDGE = re.compile(
    r"(?<![a-z])(?:" + "|".join(re.escape(h) for h in ENGLISH_HEDGES) + r")(?![a-z])"
)
_ABOUT_A_NUMBER = re.compile(r"(?<![א-ת])כ[-־]?\s?[0-9]")
# A neighbouring sentence is read for doubt when the part of it next to the quote is at
# most this many words: "120. לא בטוחה" is doubt about 120; a long sentence is its own.
SHORT_SENTENCE_WORDS = 4
# A duration in words; longest first, so "שעה וחצי" is not read as "שעה".
DURATION_WORDS = (
    ("שלושת רבעי שעה", 45),
    ("שעתיים וחצי", 150),
    ("שעה וחצי", 90),
    ("רבע שעה", 15),
    ("חצי שעה", 30),
    ("שעתיים", 120),
    ("שעה", 60),
)
_DURATION = (
    r"(?:[0-9]+(?:\.[0-9]+)?\s*(?:דקות|דק['׳]?|שעות|minutes?|mins?|hours?)"
    + "".join(f"|{re.escape(w)}" for w, _ in DURATION_WORDS)
    + ")"
)
_APPROX = r"(?:בערך|פחות או יותר|(?<![א-ת])כ[-־]?|about|around)"
# "בערך" and its kind next to a duration: taken out before doubt is looked for.
_APPROX_DURATION = re.compile(
    rf"{_APPROX}\s*{_DURATION}(?![א-ת])|{_DURATION}\s*(?:בערך|פחות או יותר)"
)
_CLAUSE_END = re.compile(r"[,;،]")
# The reply may not say that it recorded or did anything (decision 3, and an injected
# "publish" or "approve"): the rows say what was done. In the first person (past,
# singular and plural) anywhere; in the passive ("נשמר", "פורסם") at the start of a
# clause, or in a sentence that is not a question: "יש שירות נוסף?" and "חניה שמורה?"
# ask, "המחיר נשמר." claims. A leading ו, ש or כש is allowed.
_FIRST_PERSON = (
    "רשמתי|רשמנו|שמרתי|שמרנו|קיבלתי|קיבלנו|קבלתי|קבלנו|עדכנתי|עדכנו|"
    "הוספתי|הוספנו|הכנסתי|הכנסנו|תיעדתי|תיעדנו|קלטתי|קלטנו|"
    "פרסמתי|פרסמנו|אישרתי|אישרנו|סימנתי|סימנו|דילגתי|דילגנו|ביצעתי|ביצענו"
)
_PASSIVE = (
    "נרשם|נרשמה|נרשמו|רשום|רשומה|רשומים|רשומות|"
    "נשמר|נשמרה|נשמרו|שמור|שמורה|שמורים|שמורות|"
    "התקבל|התקבלה|התקבלו|עודכן|עודכנה|עודכנו|נוסף|נוספה|נוספו|"
    "הוכנס|הוכנסה|הוכנסו|פורסם|פורסמה|פורסמו|אושר|אושרה|אושרו|"
    "סומן|סומנה|סומנו|דולג|דולגה|דולגו|בוצע|בוצעה|בוצעו"
)
_PREFIX = r"(?<![א-ת])(?:ו|ש|וש|כש)?"
CLAIMS = re.compile(rf"{_PREFIX}(?:{_FIRST_PERSON})(?![א-ת])")
_PASSIVE_CLAIM = re.compile(rf"{_PREFIX}(?:{_PASSIVE})(?![א-ת])")
_CLAUSE_START = re.compile(r"(?:^|[.,!?:;\n–—-])\s*$")
_SENTENCE_END = re.compile(r"[.!?\n]")
# T212: another way to reach the salon by number, which a phone none must not deny:
# "אין לנו קו קבוע, רק נייד", "טלפון אין, הכל בווצאפ". WhatsApp in the spellings owners
# type (every one starts with a double vav or is English), a mobile, a cell.
_NUMBER_CHANNEL = re.compile(
    r"וו\s?א?(?:[טצ]ס?|סט)\s?[-־]?\s?א?[פף]"
    r"|what[’']?s?\s?-?\s?app"
    r"|(?<![א-ת])[ובלהכמש]{0,2}(?:נייד|סלולא?רי?ת?)(?![א-ת])"
    r"|\b(?:mobile|cell(?:phone| phone)?)\b",
    re.IGNORECASE,
)
# What stands in the way of a negation reaching the channel: "אין לנו טלפון ואין לנו
# וואטסאפ" denies both, "אין קו, רק נייד" does not.
_NEGATOR = re.compile(r"^ו?(?:אין|בלי|ללא|no|without|not)$", re.IGNORECASE)
_CONTRAST_WORD = re.compile(
    r"^ו?(?:רק|אבל|אלא|מלבד|חוץ|פרט|למעט|יש|only|just|but|except)$", re.IGNORECASE
)
_CLAUSE_END = re.compile(r"[,.;:!?\n،–—]")
NEGATION_REACH = 3  # words back from the channel in which a negator still counts
_KIND = {kind.value: kind for kind in EntryKind if kind not in OWNER_ONLY}
_TIMES = ("opens_at", "closes_at", "break_starts_at", "break_ends_at")
_CLOCK = re.compile(r"^([01]?[0-9]|2[0-3])(?::([0-5][0-9]))?$")
_AMOUNT = re.compile(r"^[0-9]+(?:\.[0-9]{1,2})?$")
_CURRENCY = re.compile(r'₪|ש["״]ח|שקלים|שקל|ILS|NIS', re.IGNORECASE)
_PRICE_KINDS = ("fixed", "from", "on_consultation")
# The fields whose value is a number the quote must show (`digits_shown`): the ones a
# value echoed from the Brain is taken out of (T236).
_ECHOABLE = (*_TIMES, "price_amount", "duration_minutes", "phone")
_KEYS: dict[EntryKind, tuple[str, ...]] = {
    EntryKind.LOCATION: (),
    EntryKind.HOURS: ("weekday",),
    EntryKind.SERVICE: ("name",),
    EntryKind.EMPLOYEE: ("name",),
    EntryKind.POLICY: ("topic",),
    EntryKind.FAQ: ("question",),
    EntryKind.PREFERENCES: (),
}


def _span(quote: str, message: str) -> tuple[int, int] | None:
    found = normal(message).find(normal(quote))
    if found < 0:
        return None
    return found, found + len(normal(quote))


def is_verbatim(quote: str, message: str) -> bool:
    return len(normal(quote)) >= MIN_QUOTE_CHARS and _span(quote, message) is not None


def has_doubt(text: str) -> bool:
    """A word of doubt in this text, once "בערך" next to a duration is taken out."""
    plain = _APPROX_DURATION.sub(" ", normal(text).replace("’", "'"))
    english = plain.casefold()
    return (
        any(h in plain for h in HEDGES)
        or _ABOUT_A_NUMBER.search(plain) is not None
        or _ENGLISH_HEDGE.search(english) is not None
    )


def _short(part: str) -> bool:
    return 0 < len(part.split()) <= SHORT_SENTENCE_WORDS


def is_hedged(quote: str, message: str) -> bool:
    """Doubt in the quote's sentence, or in the part next to it of the sentence before
    or after when that part is short; in the whole message when the quote is not in it
    (see the module docstring)."""
    text = normal(message)
    span = _span(quote, message)
    if span is None or not normal(quote):
        return has_doubt(text)
    start, end = span
    ends_before = [m for m in _SENTENCE_END.finditer(text, 0, start)]
    begins = ends_before[-1].end() if ends_before else 0
    next_end = _SENTENCE_END.search(text, end)
    stops = next_end.start() if next_end else len(text)
    window = [text[begins:stops]]
    if ends_before:  # the sentence before: its last clause
        earlier = [m.end() for m in ends_before[:-1]]
        sentence = text[(earlier[-1] if earlier else 0) : ends_before[-1].start()]
        last = _CLAUSE_END.split(sentence)[-1]
        if _short(last):
            window.append(last)
    if next_end is not None:  # the sentence after: its first clause
        following = _SENTENCE_END.search(text, next_end.end())
        sentence = text[next_end.end() : following.start() if following else None]
        first = _CLAUSE_END.split(sentence)[0]
        if _short(first):
            window.append(first)
    return any(has_doubt(part) for part in window)


class Unreadable(ValueError):
    """A value in the model's format that is not one the Brain can hold."""


def clock_of(value: str) -> str:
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
        return clock_of(value)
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
    return value


def fields_of(fact: FactOut) -> tuple[dict[str, Any], int]:
    """The fact's fields in the Brain's JSON form, and how many were left out (a field
    its kind does not have, a value that cannot be read). `Unreadable` when the field
    that names the entry cannot be read."""
    kind = _KIND[fact.kind]
    known = TABLES[kind].data.model_fields
    found: dict[str, Any] = {}
    dropped = 0
    for one in fact.fields:
        if one.name not in known:
            dropped += 1
            continue
        try:
            found[one.name] = _value(one.name, one.value)
        except Unreadable:
            if one.name in _KEYS[kind]:
                raise
            dropped += 1
    return found, dropped


def digits_shown(fields: Mapping[str, Any], quote: str) -> bool:
    """Every digit-bearing value of the fact is in the quote, and a day said closed has
    a word of closing (see the module docstring). The rules are the document reading's
    (`sources/numbers.py`): one copy."""
    return numbers.structured_digits_shown(fields, normal(quote))


@dataclass(frozen=True)
class OwnerFact:
    """A fact the owner said, about one entry, ready for `proposals.owner.say_facts`."""

    kind: EntryKind
    fields: dict[str, Any]
    quote: str


@dataclass(frozen=True)
class SaidExtra:
    """An extra charge the owner said (T364): the treatment as the model names it, and
    the owner's words, which go into its description as they are."""

    service: str | None
    words: str
    quote: str
    sure: bool = True


@dataclass(frozen=True)
class InferredFact:
    kind: EntryKind
    fields: dict[str, Any]


@dataclass(frozen=True)
class SaidNoneFact:
    target: NoneTarget
    quote: str


@dataclass(frozen=True)
class DayCopy:
    """The owner said one weekday has the hours of another (T236 rule 3). It holds no
    time: the write copies the Brain's day `like` and only suggests it. `stated` is
    what this same message stated of `like`: the copy needs the Brain to hold it."""

    day: int
    like: int
    stated: Mapping[str, Any] = field(default_factory=dict)
    kind: ClassVar[EntryKind] = EntryKind.HOURS


@dataclass(frozen=True)
class SetAside:
    """A topic the owner declined or put off, as code keeps it (`set_aside`): the
    requirement, why, the owner's words, and whether the catalog calls it critical
    (a critical one is put off, never passed)."""

    requirement: str
    why: Literal["declined", "later"]
    quote: str
    critical: bool


@dataclass
class Plan:
    """What the turn writes. `changes` are the owner's changes, each a list of facts
    (one list is one change). `refused` counts what could not be read at all.
    `set_aside` is filled by the v2 turn after `plan` (T234); `plan` never reads it.
    `partial_days` is set by the v2 turn alone (T236): the write may then complete a
    change of part of a day from the Brain (`owner.say_facts`). For v1 the write
    decides (`interview._takes_part_days`, T370)."""

    changes: list[list[OwnerFact]] = field(default_factory=list)
    inferred: list[InferredFact] = field(default_factory=list)
    nones: list[SaidNoneFact] = field(default_factory=list)
    refused: int = 0
    hedged: int = 0
    set_aside: list[SetAside] = field(default_factory=list)
    partial_days: bool = False
    # filled by `add_day_copies` (T236, v2 only)
    day_copies: list[DayCopy] = field(default_factory=list)
    # the weekdays `plan` was told something about and did not take whole: a fact that
    # was unsure, inferred, unreadable or had a field left out (T236 A2: never copied)
    unsettled_days: set[int] = field(default_factory=set)
    # filled by `one_off.add` (T364, v1 only): the dated days and the extra charges the
    # owner said, and what of them the next question must ask about
    dates: list[OwnerFact] = field(default_factory=list)
    extras: list[SaidExtra] = field(default_factory=list)
    follow_ups: set[str] = field(default_factory=set)
    # the detail each of them is about, listed should it never be asked (T370)
    unasked: dict[str, LeftOut] = field(default_factory=dict)
    # the follow-up the owner is answering in this message: never asked twice in a row
    answering: str | None = None
    # what a treatment's name is looked for in: this message and the open question
    heard: str = ""
    # which details were not recorded (T370): one for each `refused` and each `hedged`
    left_out: list[LeftOut] = field(default_factory=list)
    # filled by `plan_by_start` (T370): what the owner said starts later (`later.py`);
    # the write only suggests it
    later: list[OwnerFact] = field(default_factory=list)


def _key(kind: EntryKind, fields: Mapping[str, Any]) -> tuple[EntryKind, str | None]:
    return kind, match_key(kind, fields)


def without_echoes[E: Extraction](extraction: E, brain: Brain) -> E:
    """T236 rule 2 (v2 only, before `plan`): a digit-bearing value equal to what the
    Brain holds now for the same field of the same entry, and not in the fact's quote,
    is not part of the fact (a price's kind and amount together): the model copied it,
    the owner did not say it. It only takes out, and only when the quote shows every
    number that is left, or nothing is left (A3). A fact with nothing left but its key
    is already known: it is dropped, neither written nor counted as refused."""
    known = KnownEntries(
        {
            EntryKind.HOURS: brain.hours,
            EntryKind.SERVICE: brain.services,
            EntryKind.LOCATION: [] if brain.location is None else [brain.location],
        }
    )
    facts = [_without_echo(fact, known) for fact in extraction.facts]
    return extraction.model_copy(update={"facts": [f for f in facts if f is not None]})


def _without_echo(fact: FactOut, known: KnownEntries) -> FactOut | None:
    kind = _KIND[fact.kind]
    try:
        fields, dropped = fields_of(fact)
    except Unreadable:
        return fact  # `plan` counts it
    if any(fields.get(name) is None for name in _KEYS[kind]):
        return fact
    about = Suggested(uuid.uuid4(), kind, None, match_key(kind, fields), fields)
    entry = known.target(about).entry
    if entry is None:  # a new entry, or several of its name: nothing is its echo
        return fact
    now = known.fields(kind, entry)
    echoed = {
        name
        for name in _ECHOABLE
        if name in fields
        and _equals(name, fields[name], now.get(name))
        and not digits_shown({name: fields[name]}, fact.quote)
    }
    if "price_amount" in echoed:
        if fields.get("price_kind") in (None, now.get("price_kind")):
            echoed.add("price_kind")
        else:  # the same number as another kind of price: a change, not an echo
            echoed.discard("price_amount")
    if not echoed:
        return fact
    rest = {name: value for name, value in fields.items() if name not in echoed}
    left = set(rest) - set(_KEYS[kind])
    if fields.get("is_closed") is False and now.get("is_closed") is False:
        left.discard("is_closed")  # "open" about an open day says nothing new
    if not left and not dropped:
        return None
    # A3: what is left must be the owner's own words. Else the model worked it out from
    # what it copied, and the fact stays whole (it becomes a suggestion).
    if left and not digits_shown(rest, fact.quote):
        return fact
    return fact.model_copy(
        update={"fields": [f for f in fact.fields if f.name not in echoed]}
    )


def _equals(name: str, said: Any, held: Any) -> bool:
    """The model's value and the Brain's are one value ("120" and "120.00" are)."""
    if held is None:
        return False
    if name == "price_amount":
        return Decimal(str(said)) == Decimal(str(held))
    return bool(said == held)


def plan(extraction: Extraction, owner_text: str, brain: Brain) -> Plan:
    """See the module docstring."""
    out = Plan()
    said: dict[tuple[EntryKind, str | None], OwnerFact] = {}
    for fact in extraction.facts[:MAX_FACTS]:
        kind = _KIND[fact.kind]
        try:
            fields, dropped = fields_of(fact)
        except Unreadable:
            out.refused += 1
            out.left_out.append(of_fact(fact, "unclear"))
            out.unsettled_days |= _days_of(fact)
            continue
        if any(fields.get(name) is None for name in _KEYS[kind]):
            out.refused += 1  # a fact must name its entry
            out.left_out.append(of_fact(fact, "unclear"))
            continue
        if dropped:
            out.refused += 1
            out.left_out.append(of_fact(fact, "unclear", recorded=fields))
            out.unsettled_days |= _days_of(fact)
            if not set(fields) - set(_KEYS[kind]):
                continue  # what it said was left out: only its key is left
        if fact.hedged or is_hedged(fact.quote, owner_text):
            out.hedged += 1
            out.left_out.append(of_fact(fact, "unsure"))
            out.unsettled_days |= _days_of(fact)
            continue
        if not is_verbatim(fact.quote, owner_text) or not digits_shown(
            fields, fact.quote
        ):
            out.unsettled_days |= _days_of(fact)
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
            out.left_out.append(of_none(none, "unclear"))
        elif none.hedged or is_hedged(none.quote, owner_text):
            out.hedged += 1
            out.left_out.append(of_none(none, "unsure"))
        elif is_verbatim(none.quote, owner_text):
            if takes_the_none_back(none, owner_text):
                out.refused += 1
                out.left_out.append(of_none(none, "unclear"))
            else:
                out.nones.append(SaidNoneFact(target, none.quote.strip()))
    return out


def of_fact(
    fact: FactOut, reason: Reason, *, recorded: Mapping[str, Any] | None = None
) -> LeftOut:
    """A fact that was not recorded, by what names its entry (T370). `recorded`: the
    fields that were taken all the same, which are not listed."""
    kind = _KIND[fact.kind]
    keys = _KEYS[kind]
    name = next((f.value for f in fact.fields if f.name in keys), None)
    return left_out(
        kind,
        _code_name(kind, name),
        (f.name for f in fact.fields if f.name not in (*keys, *(recorded or ()))),
        reason,
    )


def _code_name(kind: EntryKind, name: str | None) -> str | None:
    """The name of a weekday or a policy is a code the screen words; any other value the
    model gave there names nothing."""
    if name is None:
        return None
    known: Collection[str] | None = None
    if kind == EntryKind.HOURS:
        known = WEEKDAYS
    elif kind == EntryKind.POLICY:
        known = [topic.value for topic in PolicyTopic]
    if known is None:
        return name
    code = name.strip().lower()
    return code if code in known else None


def of_said(fact: OwnerFact | InferredFact, reason: Reason) -> LeftOut:
    """The same for a fact in the Brain's form, which the write turned away."""
    keys = (*_KEYS[fact.kind], "on_date")
    name = next((fact.fields[k] for k in keys if fact.fields.get(k) is not None), None)
    if fact.kind == EntryKind.HOURS and isinstance(name, int):
        name = WEEKDAYS[name]
    return left_out(
        fact.kind,
        None if name is None else str(name),
        (k for k, v in fact.fields.items() if v is not None and k not in keys),
        reason,
    )


def of_none(none: NoneOut, reason: Reason) -> LeftOut:
    return left_out(
        _KIND[none.kind],
        none.entry_name,
        () if none.field is None else (none.field,),
        reason,
    )


def plan_by_start[E: Extraction](
    extraction: E, owner_text: str, brain: Brain, today: datetime.date
) -> Plan:
    """`plan`, with what starts later (T370, `later.py`) kept apart: it is checked as
    any fact is, and then only waits (`Plan.later`). Planned on its own, so that "120,
    and from next month 140" records the 120. A none cannot wait: it is listed."""
    facts = extraction.facts[:MAX_FACTS]
    nones = extraction.nones[:MAX_NONES]
    dates = extraction.dates if isinstance(extraction, ExtractionV10) else []
    quotes = [f.quote for f in facts] + [n.quote for n in nones]
    quotes += [d.quote for d in dates]
    coming = [starts_later(f.quote, owner_text, today, quotes) for f in facts]
    ending = [starts_later(n.quote, owner_text, today, quotes) for n in nones]
    if not any((*coming, *ending)):
        return plan(extraction, owner_text, brain)
    now, then = (
        plan(
            extraction.model_copy(
                update={
                    "facts": [f for f, c in zip(facts, coming, strict=True) if c is at],
                    "nones": [n for n, c in zip(nones, ending, strict=True) if c is at],
                }
            ),
            owner_text,
            brain,
        )
        for at in (False, True)
    )
    now.later = [fact for change in then.changes for fact in change]
    now.inferred += then.inferred
    now.refused += then.refused + len(then.nones)
    now.hedged += then.hedged
    now.left_out += then.left_out
    now.left_out += [
        left_out(
            none.target.kind,
            _entry_name(brain, none.target),
            () if none.target.field is None else (none.target.field,),
            "later",
        )
        for none in then.nones
    ]
    # a day that will change is not copied onto another as it is now (T236 A2)
    now.unsettled_days |= then.unsettled_days | {
        int(f.fields["weekday"]) for f in now.later if "weekday" in f.fields
    }
    return now


def _entry_name(brain: Brain, target: NoneTarget) -> str | None:
    names = [(e.id, e.name) for e in brain.services]
    names += [(e.id, e.name) for e in brain.employees]
    return next((name for i, name in names if i == target.entry_id), None)


def _days_of(fact: FactOut) -> set[int]:
    """The weekday an hours fact is about, read from the fact as the model gave it (one
    that cannot be read whole still says its day)."""
    if _KIND[fact.kind] != EntryKind.HOURS:
        return set()
    return {
        WEEKDAYS.index(one.value)
        for one in fact.fields
        if one.name == "weekday" and one.value in WEEKDAYS
    }


def set_aside(
    items: Sequence[SetAsideOut], owner_text: str, catalog: Catalog
) -> list[SetAside]:
    """T234, design 4.3. The set-asides of this message that code keeps. One is
    kept only when (a) its requirement is one the catalog has and the interview
    asks (not a `settings` one, not the sources question), (b) its quote is
    verbatim in THIS message (`is_verbatim`: no context block, no earlier turn can
    be one), (c) the quote holds a Hebrew word of ITS OWN requirement's topic
    (`Requirement.topic_words`, prefix letters allowed: "תודה" names no topic, so
    it silences nothing) and (d) outside those words it holds a decline or a later
    marker (`Discovery.decline_markers`; both lists are the template's data). One
    quote may serve several requirements only when it names each one's topic. The
    hedge check does not apply: "אחזור אליכם" is how an owner puts a topic off. A
    false refusal only asks the question again; a false keep silences one, so the
    check errs to refusing. At most `MAX_SET_ASIDE` are read, one per requirement
    (the first), and none from a bare yes or no, which can only answer the
    question asked. Whether the requirement is still missing is judged in the
    write transaction, after this turn's facts."""
    if is_bare_answer(owner_text) or catalog.discovery is None:
        return []
    markers = catalog.discovery.decline_markers
    asked = {r.id: r for r in catalog.requirements if r.state == AskedIn.DISCOVERY}
    kept: dict[str, SetAside] = {}
    for item in items[:MAX_SET_ASIDE]:
        requirement = asked.get(item.requirement)
        if (
            requirement is None
            or item.requirement in kept
            or not is_verbatim(item.quote, owner_text)
            or not _declines_its_topic(item.quote, requirement.topic_words, markers)
        ):
            continue
        kept[item.requirement] = SetAside(
            item.requirement,
            item.why,
            item.quote.strip(),
            requirement.tier == Tier.CRITICAL,
        )
    return list(kept.values())


def _declines_its_topic(
    quote: str, topic_words: Sequence[str], markers: Sequence[str]
) -> bool:
    """The quote names the topic (one of `topic_words`) and, in the words that are not
    the topic's, a decline or later marker ("בלי תור" names the topic and declines
    nothing)."""
    tokens = words_of(quote)
    used: set[int] = set()
    for phrase in topic_words:
        parts = words_of(phrase)
        for i in range(len(tokens) - len(parts) + 1):
            if all(_is_word(tokens[i + j], w) for j, w in enumerate(parts)):
                used.update(range(i, i + len(parts)))
    if not used:
        return False
    rest = " ".join(t for i, t in enumerate(tokens) if i not in used)
    return _marker_pattern(tuple(markers)).search(rest) is not None


@functools.lru_cache(maxsize=4)
def _marker_pattern(markers: tuple[str, ...]) -> re.Pattern[str]:
    """The markers as one pattern: each at the start of a word (a Hebrew prefix letter
    or two before it allowed), its end open ("תדלג" is also "תדלגו")."""
    alternatives = "|".join(
        r"\s+".join(re.escape(part) for part in marker.split()) for marker in markers
    )
    return re.compile(
        rf"(?<![א-ת])[{_PREFIX_LETTERS}]{{0,2}}(?:{alternatives or '(?!)'})"
    )


def hedged_keys(extraction: Extraction, owner_text: str) -> frozenset[str]:
    """The numbers of the facts `plan` drops as unsure in this message (the model said
    so, or a word of doubt stands in the quote's sentence): "פן נראה לי 90, אבדוק" has
    90. A reply may not say such a number as a recorded or a known thing (T233 fix pass:
    the message's own numbers are on `grounded`'s allow-list except these). `plan` is
    not changed: this reads the same extraction by the same two tests."""
    keys: set[str] = set()
    for fact in extraction.facts[:MAX_FACTS]:
        if fact.hedged or is_hedged(fact.quote, owner_text):
            keys |= number_keys(fact.quote)
            for one in fact.fields:
                keys |= number_keys(one.value)
    return frozenset(keys)


def takes_the_none_back(none: NoneOut, message: str) -> bool:
    """T212. A phone none says the salon has no number at all. It is refused when the
    owner's message, before or after the quote, names another way to reach them by
    number (WhatsApp, a mobile, a cell) that it does not itself deny: "אין לנו קו
    קבוע, רק נייד" says the salon has a number (the eval of 2026-12-08: Haiku clipped
    the quote to its first half and wrote the none). Any other none stands, whatever
    follows it: "אין לי עובדים, רק אני" is a true none and must not be asked again."""
    if none.field != "phone":
        return False
    text = normal(message)
    return any(not _denied(text, m.start()) for m in _NUMBER_CHANNEL.finditer(text))


def _denied(text: str, at: int) -> bool:
    """The channel named at `at` is itself denied ("ואין לנו וואטסאפ"): a negator within
    `NEGATION_REACH` words before it, in the same clause, with no contrast word
    between."""
    clause = _CLAUSE_END.split(text[:at])[-1].split()
    near = clause[-NEGATION_REACH:]
    for i in range(len(near) - 1, -1, -1):
        if _CONTRAST_WORD.match(near[i]):
            return False
        if _NEGATOR.match(near[i]):
            return True
    return False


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
    candidate; None when there is no candidate. A pick outside them is `off_list`
    (`is_off_list`): the question is not shown, and the turn falls back to the first."""
    if asked.asks in candidates:
        return asked.asks
    return candidates[0] if candidates else None


def is_off_list(asks: str, candidates: Sequence[str]) -> bool:
    return bool(candidates) and asks not in candidates


def shown_text(text: str, limit: int = MAX_ASK_CHARS) -> str:
    """The question as it is stored and shown: plain, trimmed, at most `limit`
    characters (v1's `MAX_ASK_CHARS`; v2's reply passes its own). Markdown emphasis and
    list marks are taken out."""
    plain = re.sub(r"[*_`#>]+", "", text)
    lines = [" ".join(line.split()) for line in plain.splitlines()]
    joined = "\n".join(line for line in lines if line)
    return joined[:limit].strip()


def _bare_form(text: str) -> str:
    """The message as a yes or a no word is compared: case, punctuation, emoji and
    spacing taken out."""
    letters = "".join(
        c
        for c in normal(text).casefold()
        if unicodedata.category(c)[0] in "LN" or c == " "
    )
    return " ".join(letters.split())


def is_bare_answer(text: str) -> bool:
    """The whole message is a yes or a no word (`YES_WORDS`, `NO_WORDS`) and nothing
    else, whatever its case, punctuation, emoji or spacing. Pre-checks only: the
    extraction of a bare answer still goes through `plan`."""
    return _bare_form(text) in (*YES_WORDS, *NO_WORDS)


def is_yes(text: str) -> bool:
    """The whole message is one entry of `YES_WORDS` (T235, rule C): the one list, never
    a second copy of it. "כן אבל" and "כן, ובשישי 16" are not."""
    return _bare_form(text) in YES_WORDS


def is_no(text: str) -> bool:
    """The whole message is one entry of `NO_WORDS`."""
    return _bare_form(text) in NO_WORDS


def claims_a_record(text: str) -> bool:
    """The reply says it recorded or did something: a first-person verb anywhere, or a
    passive one at the start of a clause or in a sentence that is not a question."""
    plain = normal(text)
    if CLAIMS.search(plain) is not None:
        return True
    for found in _PASSIVE_CLAIM.finditer(plain):
        if _CLAUSE_START.search(plain, 0, found.start()) is not None:
            return True
        stop = _SENTENCE_END.search(plain, found.end())
        if stop is None or stop.group() not in "?":
            return True
    return False


def asks_a_question(text: str) -> bool:
    return "?" in text or "؟" in text


def asks_more_than_one(text: str) -> bool:
    """More than one question mark: the reply asks one question (decision of the
    recording run, 2026-12-05)."""
    return text.count("?") + text.count("؟") > 1


# --- the v2 reply, graded against rows (T233 step 1, design §4.2) ---------------------
#
# `claims_a_record` above stays byte for byte for the v1 path. `grounded` is v2's guard:
# it does not ban a record word, it asks that the sentence is TRUE. Pure: the rows are
# given (code read them from the database), the text is the model's. Three kinds of
# sentence: (a) a claim of recording THIS turn needs a row of the matching class and
# its numbers must be that row's; (b) a statement of what the Brain holds ("רשום",
# "עוד לא נרשם") needs no row but its numbers must be on the allow-list; (c) a negated
# first person ("לא רשמתי") is always allowed. Nothing here is ever evidence of a fact
# (§6.2): the Brain render, the rows and the owner's messages only say which numbers
# and links a reply may repeat.

type RowClass = Literal["said", "set_aside", "confirmed"]

# The words of a claim, by class. A word of `claims_a_record`'s two lists that is not
# here is a test failure (`test_said_grounded`), so the two guards cannot drift apart.
_FIRST_PERSON_CLASS: dict[str, str] = {
    **dict.fromkeys(
        [
            "רשמתי",
            "רשמנו",
            "שמרתי",
            "שמרנו",
            "קיבלתי",
            "קיבלנו",
            "קבלתי",
            "קבלנו",
            "עדכנתי",
            "עדכנו",
            "הוספתי",
            "הוספנו",
            "הכנסתי",
            "הכנסנו",
            "תיעדתי",
            "תיעדנו",
            "קלטתי",
            "קלטנו",
            # T233 fix pass (security review): other verbs of the same claim. These
            # words are in v2's lists only; v1's `CLAIMS` stays as it was.
            "הזנתי",
            "הזנו",
            "הגדרתי",
            "הגדרנו",
            "קבעתי",
            "קבענו",
            # T236 A7: what a model says after "like Thursday": a copy writes no row
            "העתקתי",
            "העתקנו",
            "שיניתי",
            "שינינו",
        ],
        "said",
    ),
    **dict.fromkeys(["אישרתי", "אישרנו"], "confirmed"),
    **dict.fromkeys(["סימנתי", "סימנו", "דילגתי", "דילגנו"], "set_aside"),
    **dict.fromkeys(["פרסמתי", "פרסמנו", "ביצעתי", "ביצענו"], "never"),
}
_PASSIVE_CLASS: dict[str, str] = {
    **dict.fromkeys(
        [
            "נרשם",
            "נרשמה",
            "נרשמו",
            "נשמר",
            "נשמרה",
            "נשמרו",
            "התקבל",
            "התקבלה",
            "התקבלו",
            "עודכן",
            "עודכנה",
            "עודכנו",
            "נוסף",
            "נוספה",
            "נוספו",
            "הוכנס",
            "הוכנסה",
            "הוכנסו",
            "הוזן",
            "הוזנה",
            "הוזנו",
            "הוגדר",
            "הוגדרה",
            "הוגדרו",
            "נקבע",
            "נקבעה",
            "נקבעו",
            "מעודכן",
            "מעודכנת",
            "מעודכנים",
            "מעודכנות",
            "הועתק",
            "הועתקה",
            "הועתקו",
        ],
        "said",
    ),
    **dict.fromkeys(["אושר", "אושרה", "אושרו"], "confirmed"),
    **dict.fromkeys(["סומן", "סומנה", "סומנו", "דולג", "דולגה", "דולגו"], "set_aside"),
    **dict.fromkeys(["פורסם", "פורסמה", "פורסמו", "בוצע", "בוצעה", "בוצעו"], "never"),
}
# "What the Brain holds", not "what I did": always allowed (its numbers still checked).
_STATIVE = frozenset(
    ["רשום", "רשומה", "רשומים", "רשומות", "שמור", "שמורה", "שמורים", "שמורות"],
)
_CLAIM_WORD = re.compile(
    rf"{_PREFIX}(?P<word>"
    + "|".join(
        sorted(
            {*_FIRST_PERSON_CLASS, *_PASSIVE_CLASS, *_STATIVE},
            key=len,
            reverse=True,
        )
    )
    + r")(?![א-ת])"
)
# A negation within `NEGATION_REACH` words before the word, in its clause.
_NEGATORS = frozenset({"לא", "אין", "טרם", "בלי", "ללא"})
_CLAUSE_BREAK = re.compile(r"[,;:.!?\n،–—]")
# A number the reply may repeat from a waiting suggestion only in a sentence that names
# where it came from and claims nothing.
SOURCE_WORDS = ("באתר", "בקובץ", "במסמך", "בהצעה", "מהאתר", "מהקובץ", "מהמסמך")


@dataclass(frozen=True)
class Row:
    """One row of this turn the reply may speak of: its alias, its class, the numbers of
    its values (a change's `before` too), as `number_keys` made them, and the words of
    its entry."""

    alias: str
    cls: RowClass
    keys: frozenset[str] = frozenset()
    # The words of the entry the row is about (its name, its key, the day of an hours
    # entry, every short text of its values): a claim that names another entry than the
    # rows' is refused (T233 fix pass, design 4.2). None: the row was built without its
    # kind and says nothing about which entry it is, so no name is judged against it.
    words: frozenset[str] | None = None
    # A `set_aside` row only (T234 fix pass): the Hebrew topic phrases of the OTHER
    # requirements, as word tuples. "דילגתי על המייל" beside only Friday's row names a
    # topic that no row is about and is refused.
    foreign: tuple[tuple[str, ...], ...] = ()


@dataclass(frozen=True)
class Refusal:
    """Why `grounded` refused. `code` is the turn's fallback code; `why` is for a log
    and a test, never for the owner."""

    code: Literal["ungrounded", "link_not_given"]
    why: str


# --- numbers -----------------------------------------------------------------------

_PHONE = re.compile(r"(?<![\d.,:])0\d(?:[-\s.]?\d){7,8}(?![\d:])")
_CLOCK_TIME = re.compile(r"(?<![\d.,:])([01]?[0-9]|2[0-3]):([0-5][0-9])(?![\d:])")
_AMOUNT_TOKEN = re.compile(
    r"(?<![\d.,])(?P<n>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
    r"(?P<unit>\s*(?:שעות|שעה|דקות|דק['׳]?|hours?|minutes?|mins?))?"
)
_DURATION_PHRASES = tuple(d for d in DURATION_WORDS if d[0] != "שעה")
_DURATION_PHRASE = re.compile(
    r"(?<![א-ת])[ובלמהכש]?(?P<w>"
    + "|".join(re.escape(w) for w, _ in _DURATION_PHRASES)
    + r")(?![א-ת])"
)
_UNIT_WORD = re.compile(
    r"^[ובלמהכש]{0,2}(?:שקל|שקלים|שח|ש\"ח|ש״ח|₪|דקות|דקה|שעות|שעה|דק['׳]?)$"
)
# "שעות" is left out of the fail-closed units: "שעות הפתיחה" are opening hours.
_BARE_UNIT = re.compile(r"^(?:שקל|שקלים|שח|ש\"ח|ש״ח|דקות)$")
_HOURS_WORD = re.compile(r"^[ובלמהכש]{0,2}(?:שעות|שעה)$")
# What may stand before a bare unit without being a number ("כמה דקות", "עוד שקלים").
_NOT_A_NUMBER = frozenset(
    [
        "כמה",
        "בכמה",
        "הרבה",
        "כל",
        "עוד",
        "גם",
        "רק",
        "של",
        "מספר",
        "אלה",
        "אלו",
        "אותן",
        "אותם",
        "מעט",
        "קצת",
        "אחרי",
        "לפני",
        "תוך",
        "בעוד",
        "עד",
        "בערך",
        "פחות",
        "יותר",
        "מעל",
        "מתחת",
        "בין",
        "עם",
        "ללא",
        "בלי",
        "את",
        "ה",
    ]
)
# The Hebrew number words (units and tens in both genders, hundreds, thousands). The
# kinds: u unit, t tens, h a hundred in one word, hm "מאות" (times a hundred), k a
# thousand in one word, km "אלפים" (times a thousand).
_LEXICON: dict[str, tuple[str, int]] = {
    **{w: ("u", 1) for w in ["אחד", "אחת"]},
    **{w: ("u", 2) for w in ["שניים", "שנים", "שתיים", "שתים", "שני", "שתי"]},
    **{w: ("u", 3) for w in ["שלוש", "שלושה", "שלושת"]},
    **{w: ("u", 4) for w in ["ארבע", "ארבעה", "ארבעת"]},
    **{w: ("u", 5) for w in ["חמש", "חמישה", "חמשת"]},
    **{w: ("u", 6) for w in ["שש", "שישה", "ששת"]},
    **{w: ("u", 7) for w in ["שבע", "שבעה", "שבעת"]},
    **{w: ("u", 8) for w in ["שמונה", "שמונת"]},
    **{w: ("u", 9) for w in ["תשע", "תשעה", "תשעת"]},
    **{w: ("u", 10) for w in ["עשר", "עשרה", "עשרת"]},
    "עשרים": ("t", 20),
    "שלושים": ("t", 30),
    "ארבעים": ("t", 40),
    "חמישים": ("t", 50),
    "שישים": ("t", 60),
    "שבעים": ("t", 70),
    "שמונים": ("t", 80),
    "תשעים": ("t", 90),
    "מאה": ("h", 100),
    "מאתיים": ("h", 200),
    "מאות": ("hm", 100),
    "אלף": ("k", 1000),
    "אלפיים": ("k", 2000),
    "אלפים": ("km", 1000),
}
_CLEAN_EDGES = " .,;:!?()[]{}\"'״׳-–—"
_ISO_OR_UUID = re.compile(
    r"^(?:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
    r"|\d{4}-\d{2}-\d{2}(?:[T ].*)?)$",
    re.IGNORECASE,
)
_NOT_A_NUMBER_KEY = frozenset(
    {"id", "entry_id", "business_id", "source", "updated_at", "created_at"}
    | {"weekday", "on_date", "sort_order"}
)


@dataclass(frozen=True)
class _Num:
    keys: frozenset[str]
    judged: bool = True


def _decimal_key(raw: str) -> str:
    value = Decimal(raw.replace(",", ""))
    return "n:" + format(value.normalize(), "f")


def _lexicon_word(word: str) -> tuple[str, int] | None:
    found = _LEXICON.get(word)
    if found is None and word[:1] in "ובלמכה":
        found = _LEXICON.get(word[1:])
    return found


def _phrase_value(parts: Sequence[tuple[str, int]]) -> int:
    total = current = 0
    for kind, value in parts:
        if kind in ("u", "t", "h"):
            current += value
        elif kind == "hm":
            current = (current or 1) * 100
        elif kind == "k":
            total += (current or 1) * 1000 if value == 1000 else value
            current = 0 if value == 1000 else current
        else:  # "km"
            total += (current or 1) * 1000
            current = 0
    return total + current


def _numbers_in(text: str) -> tuple[list[_Num], str | None]:
    """Every number of `text` as comparable keys: a time `9:00` is `t:9:00` and `n:9`,
    an amount `1,500.00` is `n:1500`, a phone is its digits, a duration is minutes, a
    number word is read by the lexicon. Second: a word that is not a number standing
    before a unit of money or time ("ארבעיים ש״ח"): the reply then fails closed."""
    found: list[_Num] = []
    plain = normal(text).replace("’", "'")
    plain = _PHONE.sub(
        lambda m: _keep(found, _Num(frozenset({"p:" + re.sub(r"\D", "", m[0])}))),
        plain,
    )
    plain = _CLOCK_TIME.sub(
        lambda m: _keep(found, _Num(_clock_keys(m[1], m[2]))), plain
    )
    plain = _DURATION_PHRASE.sub(
        lambda m: _keep(found, _Num(frozenset({f"n:{_minutes(m['w'])}"}))), plain
    )

    def amount(m: re.Match[str]) -> str:
        key = _decimal_key(m["n"])
        unit = m["unit"]
        if unit is not None and _HOURS_WORD.match(unit.strip()):
            key = "n:" + format((Decimal(key[2:]) * 60).normalize(), "f")
        return _keep(found, _Num(frozenset({key})))

    plain = _AMOUNT_TOKEN.sub(amount, plain)
    return _words_in(plain, found)


def _keep(found: list[_Num], number: _Num) -> str:
    found.append(number)
    return " \u0000 "  # a gap that is neither a word nor a digit


def _clock_keys(hour: str, minute: str) -> frozenset[str]:
    keys = {f"t:{int(hour)}:{minute}"}
    if minute == "00":
        keys.add(f"n:{int(hour)}")
    return frozenset(keys)


def _minutes(phrase: str) -> int:
    return dict(DURATION_WORDS)[phrase]


def _words_in(plain: str, found: list[_Num]) -> tuple[list[_Num], str | None]:
    marks = plain.split()
    cleaned = [w.strip(_CLEAN_EDGES) for w in marks]
    taken: set[int] = set()
    unknown: str | None = None
    i = 0
    while i < len(cleaned):
        first = _lexicon_word(cleaned[i]) if cleaned[i] else None
        if first is None:
            i += 1
            continue
        parts = [first]
        j = i + 1
        while j < len(cleaned) and cleaned[j]:
            more = _lexicon_word(cleaned[j])
            if more is None:
                break
            parts.append(more)
            j += 1
        value = _phrase_value(parts)
        after = cleaned[j] if j < len(cleaned) else ""
        near_unit = bool(after) and _UNIT_WORD.match(after) is not None
        hours = near_unit and _HOURS_WORD.match(after) is not None
        if near_unit and hours:
            value *= 60
        found.append(_Num(frozenset({f"n:{value}"}), judged=near_unit or value >= 20))
        taken.update(range(i, j))
        i = j
    for index, word in enumerate(cleaned):
        if not word or _BARE_UNIT.match(word) is None or index == 0:
            continue
        before = cleaned[index - 1]
        base = before[1:] if before[:1] in ("ו", "ה") else before
        if (
            index - 1 in taken
            or not before
            or any(c.isdigit() for c in before)
            or "\u0000" in marks[index - 1]
            or before in _NOT_A_NUMBER
            or base in _NOT_A_NUMBER
            or not re.fullmatch(r"[א-ת]+", before)
        ):
            continue
        unknown = unknown or before
    return found, unknown


def number_keys(text: str) -> frozenset[str]:
    """Every number key of the text, judged or not (for an allow-list)."""
    return frozenset(k for n in _numbers_in(text)[0] for k in n.keys)


def row_of(
    alias: str,
    cls: RowClass,
    after: Mapping[str, Any] | None,
    before: Mapping[str, Any] | None = None,
    *,
    named: bool = False,
) -> Row:
    """A row of this turn for `grounded`: the numbers of every value of the entry as the
    change left it and as it was before ("90 ₪ במקום 80": the 80 is the row's). `named`:
    the row also carries the words of its entry (`entry_words`), so a claim naming
    another entry can be told from one naming this; without it the row names nothing and
    no name is judged against it."""
    keys: set[str] = set()
    for entry in (after, before):
        keys |= _values_keys(entry)
    words = entry_words(after, before) if named else None
    return Row(alias, cls, frozenset(keys), words)


# --- the words of an entry -----------------------------------------------------------


def add_day_copies(
    out: Plan,
    items: Sequence[LikeDayOut],
    owner_text: str,
    facts: Sequence[FactOut] = (),
) -> None:
    """T236 rules 3 and 4 (v2 only, after `plan`): the model's "this day is like that
    day" items. One is kept only when it is certain: not hedged, its quote verbatim,
    naming both days and with no negation, two different days, one day to copy for each
    day, a day this message does not also state, and a copied day that is not itself to
    be copied onto (the order of the items then changes nothing) and that nothing said
    here was left unrecorded about (A2: `plan`'s own, a dropped item of its own, or an
    unsure fact of `facts`, the extraction before its echoes were taken out). Anything
    else is counted."""
    found: dict[int, set[int]] = {}  # day -> the days it was said to be like
    unsettled = set(out.unsettled_days)
    for fact in facts[:MAX_FACTS]:
        if fact.hedged or is_hedged(fact.quote, owner_text):
            unsettled |= _days_of(fact)
    for item in items[:MAX_DAY_COPIES]:
        day, like = WEEKDAYS.index(item.day), WEEKDAYS.index(item.like)
        if item.hedged or is_hedged(item.quote, owner_text):
            out.hedged += 1
            out.left_out.append(left_out(EntryKind.HOURS, item.day, (), "unsure"))
            unsettled.add(day)
        elif (
            day == like
            or not is_verbatim(item.quote, owner_text)
            or _NEGATION.search(normal(item.quote)) is not None
            or not (_names_day(item.quote, day) and _names_day(item.quote, like))
        ):
            out.refused += 1
            out.left_out.append(left_out(EntryKind.HOURS, item.day, (), "unclear"))
            unsettled.add(day)
        else:
            found.setdefault(day, set()).add(like)
    stated = {
        int(f.fields["weekday"]): f.fields
        for change in out.changes
        for f in change
        if f.kind == EntryKind.HOURS
    }
    for day, likes in found.items():
        if len(likes) > 1 or day in stated or likes & (found.keys() | unsettled):
            out.refused += 1
            out.left_out.append(left_out(EntryKind.HOURS, WEEKDAYS[day], (), "unclear"))
            continue
        (like,) = likes
        out.day_copies.append(DayCopy(day, like, stated.get(like, {})))


def _names_day(text: str, day: int) -> bool:
    """The text of a day copy names this weekday: in words, the bare name too ("שני
    כמו ראשון": a copy's quote is about days), or in English, or by its letter with a
    geresh or after "יום"."""
    tokens = [token.casefold() for token in words_of(text)]
    name = _DAY_WORDS[day][-1]
    if _names(tokens, (name,)) or _names(tokens, (WEEKDAYS[day],)):
        return True
    plain = normal(text)
    return any(
        _DAY_LETTERS.index(letter) == day
        for letter in [*_DAY_LETTER.findall(plain), *_LETTER_AFTER_DAY.findall(plain)]
    )


_WORD = re.compile(r"[^\W\d_]{2,}")
# A one- or two-letter prefix of a Hebrew word: "ו", "ב", "ל", "ה", "כ", "מ", "ש" and
# their pairs ("וב", "שה", "כש", "מה"...).
_PREFIX_LETTERS = "ובהלמכש"
# The days, as a reply says them. DRAFT Hebrew (O4). A day that is also an ordinary word
# ("שני", "ראשון", "שלישי", "רביעי": second, first, third, fourth) counts only after
# "יום".
_DAY_WORDS: tuple[tuple[str, ...], ...] = (
    ("יום", "ראשון"),
    ("יום", "שני"),
    ("יום", "שלישי"),
    ("יום", "רביעי"),
    ("חמישי",),
    ("שישי",),
    ("שבת",),
)
# A day by its letter ("ו׳", "ב-ה'"): א is Sunday, ש Saturday.
_DAY_LETTERS = "אבגדהוש"
_DAY_LETTER = re.compile(
    rf"(?<![א-ת])(?:[ובהלמש]{{1,2}}-?)?([{_DAY_LETTERS}])[׳'’](?![א-ת])"
)
# The same with no geresh, after "יום" only ("ביום ו").
_LETTER_AFTER_DAY = re.compile(
    rf"(?<![א-ת])[ובהלמכש]{{0,2}}יום[ \-־]([{_DAY_LETTERS}])(?![א-ת])"
)
# A "like another day" that says it is not: "שישי לא כמו חמישי" (A6).
_NEGATION = re.compile(
    r"(?<![א-ת])[ושה]{0,2}(?:לא|אין|אינו|אינה|אינם|טרם|בלי|ללא)(?![א-ת])"
    r"|\bnot\b|n't\b",
    re.IGNORECASE,
)
_TEXT_VALUE_MAX = 80


def words_of(text: str) -> list[str]:
    """The words of a text: letters only, two or more, each as written."""
    return _WORD.findall(normal(text))


def _is_word(token: str, word: str) -> bool:
    """`token` is `word`, or `word` with a Hebrew prefix of one or two letters."""
    if token == word:
        return True
    for size in (1, 2):
        if (
            len(token) == len(word) + size
            and token.endswith(word)
            and all(c in _PREFIX_LETTERS for c in token[:size])
        ):
            return True
    return False


def entry_words(*entries: Mapping[str, Any] | None) -> frozenset[str]:
    """The words an entry is called by: the day of an hours entry, and every text of
    its values that is short enough to be a name (a long statement is not one)."""
    found: set[str] = set()
    for entry in entries:
        if entry is None:
            continue
        weekday = entry.get("weekday")
        if (
            isinstance(weekday, int)
            and not isinstance(weekday, bool)
            and 0 <= weekday < len(_DAY_WORDS)
        ):
            found.update(_DAY_WORDS[weekday])
        found.update(_text_words(entry))
    return frozenset(found)


def _text_words(value: Any) -> set[str]:
    if isinstance(value, Mapping):
        return {
            w
            for key, item in value.items()
            if key not in _NOT_A_NUMBER_KEY
            for w in _text_words(item)
        }
    if isinstance(value, list | tuple):
        return {w for item in value for w in _text_words(item)}
    if isinstance(value, str) and not _ISO_OR_UUID.match(value.strip()):
        return set(words_of(value)) if len(value) <= _TEXT_VALUE_MAX else set()
    return set()


def _values_keys(value: Any) -> set[str]:
    if isinstance(value, Mapping):
        return {
            k
            for key, item in value.items()
            if key not in _NOT_A_NUMBER_KEY
            for k in _values_keys(item)
        }
    if isinstance(value, bool) or value is None:
        return set()
    if isinstance(value, (list, tuple)):
        return {k for item in value for k in _values_keys(item)}
    text = str(value)
    if _ISO_OR_UUID.match(text.strip()):
        return set()
    return set(number_keys(text))


# --- links ---------------------------------------------------------------------------

_MARKDOWN_LINK = re.compile(r"\[(?P<label>[^\]]*)\]\((?P<url>[^)\s]+)[^)]*\)")
_URL = re.compile(r"(?i)\b(?:https?://|www\.)[^\s<>()\"'\]]+")
_EMAIL = re.compile(
    r"[A-Za-z0-9](?:[A-Za-z0-9._%+-]*[A-Za-z0-9])?@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+"
)
_HANDLE = re.compile(r"(?<![\w@])@[A-Za-z0-9_.]{2,}")
# A domain's labels are letters of any script (a Hebrew name with a hyphen is a real
# address); its top-level domain is ASCII letters or one of the Hebrew-script ones, a
# closed list (an open one reads "ביטול.תודה", a sentence with no space, as a link).
_HEBREW_TLDS = ("ישראל", "קום", "שוק")
_LABEL = r"[^\W_](?:(?:[^\W_]|-)*[^\W_])?"
_DOMAIN = re.compile(
    rf"(?i)(?<![\w@.])(?:{_LABEL}\.)+(?:[a-z]{{2,24}}|{'|'.join(_HEBREW_TLDS)})"
    r"(?:/[^\s<>()\"']*)?(?![\w-])"
)
# What an address may be written with to get past a pattern: fullwidth letters and dots,
# an ideographic or halfwidth full stop, zero-width and other format characters.
_DOTS = str.maketrans("\u3002\uff61\u2024\ufe52\uff0e", ".....")
_PREFIX_HYPHEN = re.compile(r"^[ובהלמכש]{1,2}-(?=.)")


def fold_links(text: str) -> str:
    """The text as the link guard reads it: NFKC (fullwidth letters, digits and dots
    become ASCII), the ideographic and halfwidth full stops a dot, every format
    character (`Cf`: zero-width space, soft hyphen, RLM) taken out. Detection and the
    mask run on this form, never on the raw text, so an address written with a lookalike
    dot is the address."""
    folded = unicodedata.normalize("NFKC", text).translate(_DOTS)
    return "".join(c for c in folded if unicodedata.category(c) != "Cf")


def _link_key(raw: str) -> str:
    key = raw.strip().lower()
    key = re.sub(r"^mailto:", "", key)
    key = re.sub(r"^https?://", "", key)
    key = re.sub(r"^www\.", "", key)
    key = key.rstrip("/.,;:!?)")
    # "ב-תורים-דנה.ישראל" is the address with the Hebrew prefix of a word before it.
    return _PREFIX_HYPHEN.sub("", key)


def links_in(text: str) -> tuple[list[str], str]:
    """The links of the text as comparable keys (markdown link targets, URLs, e-mail
    addresses, `@` handles, bare domains and `wa.me/...`), and the text, folded
    (`fold_links`), with each one blanked out, so a number inside a link is not read as
    a number."""
    keys: list[str] = []
    rest = fold_links(text)

    def markdown(m: re.Match[str]) -> str:
        keys.append(_link_key(m["url"]))
        return f" {m['label']} "

    def bare(m: re.Match[str]) -> str:
        keys.append(_link_key(m[0]))
        return " "

    rest = _MARKDOWN_LINK.sub(markdown, rest)
    for pattern in (_URL, _EMAIL, _HANDLE, _DOMAIN):
        rest = pattern.sub(bare, rest)
    return keys, rest


def given_links(*texts: str) -> frozenset[str]:
    return frozenset(k for t in texts for k in links_in(t)[0])


def mask_links(text: str, mark: str) -> str:
    """The text with each link `links_in` finds (a markdown link as a whole, a URL, an
    e-mail address, a handle, a bare domain) replaced by `mark`: what a page's quote is
    shown as to the model, so a link a page planted never reaches a reply."""
    masked = _MARKDOWN_LINK.sub(lambda m: f" {mark} ", fold_links(text))
    for pattern in (_URL, _EMAIL, _HANDLE, _DOMAIN):
        masked = pattern.sub(f" {mark} ", masked)
    return " ".join(masked.split())


# --- the guard -----------------------------------------------------------------------


def _clause_before(sentence: str, end: int) -> list[str]:
    return _CLAUSE_BREAK.split(sentence[:end])[-1].split()


def _negated(sentence: str, start: int) -> bool:
    near = _clause_before(sentence, start)[-NEGATION_REACH:]
    return any(w.lstrip("ו") in _NEGATORS for w in near)


def _sentences(text: str) -> list[tuple[str, str]]:
    """(sentence, its terminator) of each, one line at a time; a full stop inside a
    number or a domain ends nothing."""
    out: list[tuple[str, str]] = []
    for line in text.replace("\r", "").split("\n"):
        for m in re.finditer(r"(.+?)(?:([.!?؟]+)(?=\s|$)|$)", line.strip()):
            body = normal(m[1])
            if body:
                out.append((body, m[2] or ""))
    return out


@dataclass(frozen=True)
class _Claim:
    cls: str  # "never" for the words that are never allowed
    word: str
    start: int


# "נקבע" and "הוגדר" also say WHERE a thing is set ("נקבע במסך ההגדרות שלה"), which
# claims nothing was recorded. Only that use is let through: the word followed by the
# place of a setting, with at most one word between ("נקבע בנפרד, במסך ההגדרות").
# "הוגדר במערכת" and the like stay claims.
_SETTING_PLACE = re.compile(
    r"(?:[\s,]+[^\s,.?!]+)?[\s,]+ב(?:מסך|הגדרות|עמוד|דף|לשונית)"
)
_WHERE_SET = frozenset(
    ["נקבע", "נקבעה", "נקבעו", "הוגדר", "הוגדרה", "הוגדרו"],
)


def _claim_hits(sentence: str, ends: str) -> list[_Claim]:
    """The un-negated claim words of the sentence, where each stands. A stative word, a
    negated word and a passive word inside a question claim nothing."""
    hits: list[_Claim] = []
    for m in _CLAIM_WORD.finditer(sentence):
        word = m["word"]
        if word in _STATIVE or _negated(sentence, m.start()):
            continue
        if word in _WHERE_SET and _SETTING_PLACE.match(sentence, m.end()):
            continue
        if word in _FIRST_PERSON_CLASS:
            cls = _FIRST_PERSON_CLASS[word]
        else:
            clause_start = _CLAUSE_START.search(sentence, 0, m.start()) is not None
            if not clause_start and ends.startswith(("?", "؟")):
                continue
            cls = _PASSIVE_CLASS[word]
        hits.append(_Claim(cls, word, m.start()))
    return hits


# --- which entry a claim names -------------------------------------------------------

_SOFT_BREAK = re.compile(r"[,;،]")


def _claim_clause(sentence: str, start: int) -> str:
    """The clause a claim word stands in. A clause that is only the claim ("שבת סגור,
    נרשם.") takes the one before it: what was recorded is said there."""
    spans: list[tuple[int, int]] = []
    low = 0
    for m in _SOFT_BREAK.finditer(sentence):
        spans.append((low, m.start()))
        low = m.end()
    spans.append((low, len(sentence)))
    at = next(i for i, (a, b) in enumerate(spans) if a <= start <= b)
    first = at - 1 if at > 0 and len(words_of(sentence[slice(*spans[at])])) <= 2 else at
    return " ".join(sentence[slice(*spans[i])] for i in range(first, at + 1))


def _names(tokens: Sequence[str], phrase: Sequence[str]) -> bool:
    for i in range(len(tokens) - len(phrase) + 1):
        if all(_is_word(tokens[i + j], w) for j, w in enumerate(phrase)):
            return True
    return False


def _other_entry(clause: str, rows: Sequence[Row], others: Sequence[str]) -> str | None:
    """A known entry the clause names that none of these rows is about: the phrase,
    else None. Only entries code knows (`others`: the Brain's, the waiting
    suggestions'; the days; the other topics a `set_aside` row lists) can be told: an
    invented name is not found. A phrase whose every word is a row's is the row's own
    entry. The caller gives the rows of the claim's own class only: a set-aside's words
    never ground "נרשם" and a record's never ground "דילגתי" (T234 fix pass)."""
    if any(row.words is None for row in rows):
        return None
    mine: set[str] = set()
    foreign: list[tuple[str, ...]] = []
    for row in rows:
        mine |= row.words or frozenset()
        foreign += row.foreign
    tokens = words_of(clause)
    phrases = [tuple(words_of(o)) for o in others] + list(_DAY_WORDS) + foreign
    for phrase in phrases:
        if phrase and not all(w in mine for w in phrase) and _names(tokens, phrase):
            return " ".join(phrase)
    return None


def grounded(
    text: str,
    *,
    rows: Sequence[Row],
    brain: str,
    message: str,
    earlier: Sequence[Row] = (),
    window: Sequence[str] = (),
    waiting: Sequence[str] = (),
    others: Sequence[str] = (),
    hedged: Collection[str] = (),
) -> Refusal | None:
    """None when every sentence of the reply is true by code's reading; else why not
    (§4.2). `rows`: this turn's, read from the database. `brain`: the render the model
    saw. `message`: the owner's message of this turn. `earlier`: rows of earlier turns
    (a harness that reads the Brain after several turns): their numbers are on the
    allow-list, they are never a claim's rows. `window`: the owner's messages of
    the recent turns (links only: their numbers are never allowed, a hedged "נראה לי
    500" is not the Brain's price). `waiting`: values of waiting suggestions, which a
    sentence naming its source may repeat. `others`: the names of the entries that
    exist elsewhere (the Brain's, the waiting suggestions'): a claim that names one of
    them and no row of this turn is about it is refused, as is one that names a day no
    row is about. `hedged`: the numbers of the facts `plan` dropped as unsure in this
    very message: the message's own numbers are on the allow-list except these ("פן
    נראה לי 90, אבדוק" does not make 90 something the reply may say is recorded)."""
    linked = given_links(brain, message, *window)
    keys_of_links, stripped = links_in(text)
    if any(k not in linked for k in keys_of_links):
        return Refusal("link_not_given", "a link nobody gave")
    allowed = set(number_keys(brain)) | (set(number_keys(message)) - set(hedged))
    allowed |= {k for row in (*rows, *earlier) for k in row.keys}
    waiting_keys = {k for value in waiting for k in number_keys(value)}
    by_class: dict[str, list[Row]] = {}
    for row in rows:
        by_class.setdefault(row.cls, []).append(row)
    for sentence, ends in _sentences(stripped):
        hits = _claim_hits(sentence, ends)
        claims = [h.cls for h in hits if h.cls != "never"]
        never = [h.word for h in hits if h.cls == "never"]
        if never:
            return Refusal("ungrounded", f"never allowed: {never[0]}")
        for cls in claims:
            if cls not in by_class:
                return Refusal("ungrounded", f"a {cls} claim with no {cls} row")
        for hit in hits:
            # a claim is judged against the rows of its own kind: a set-aside's words
            # never ground a record claim, nor a record's a "דילגתי"
            own = [
                r for r in rows if (r.cls == "set_aside") == (hit.cls == "set_aside")
            ]
            other = _other_entry(_claim_clause(sentence, hit.start), own, others)
            if other is not None:
                return Refusal("ungrounded", f"names an entry not recorded: {other}")
        numbers, unknown = _numbers_in(sentence)
        if unknown is not None:
            return Refusal("ungrounded", f"a word that is not a number: {unknown}")
        judged = [n for n in numbers if n.judged]
        if claims:
            ok = {k for cls in set(claims) for r in by_class[cls] for k in r.keys}
            ok |= {f"n:{len(by_class[cls])}" for cls in set(claims)}
            ok |= {f"n:{len(rows)}"}
        else:
            ok = set(allowed)
            if any(w in sentence for w in SOURCE_WORDS):
                ok |= waiting_keys
        for number in judged:
            if not number.keys & ok:
                return Refusal(
                    "ungrounded", f"a number that is not given: {sorted(number.keys)}"
                )
    return None
