"""One-off days and extra charges the owner says (T364): what code makes of the model's
`dates` and `extras`. Pure: no SQL, no model. The model proposes; this file decides.

A ONE-OFF DAY becomes a dated row of the opening hours, never a weekday's:

- the model gives the day and month only; code gives the year (`numbers.next_date`: the
  next time that date comes, today included, in the business's zone). A year written
  beside the date is that year; a day that is past is refused;
- the day AND the month must be in the owner's words as one date (`date_shown`), like
  every time (the date's own numbers are no time), and a closed day needs a word of
  closing. Otherwise it is inferred: a suggestion, when it is a whole day;
- no day and month in the message, or nothing said of what happens that day: the agent
  asks (`CLARIFY_DATE`). A weekday's fact that repeats the one-off day is dropped.

AN EXTRA CHARGE is the owner's words added to its treatment's description; the price and
what the description already says stay (`with_extra`). The treatment must be one the
business has and the owner spoke of (`treatment_of`): when it is not certain which, the
agent asks (`CLARIFY_EXTRA`). The same extra is never there twice; the same extra with
another amount takes the old one's place; an extra that may be a change of an old one
becomes a suggestion with both, for the owner to settle. A fact that turned the charge
into a treatment, a price or a description is dropped.

What is unsure is dropped, as every fact is (`said.is_hedged`). A follow-up is asked
once: an owner who was just asked it and is still unclear is not asked again.
"""

import datetime
import re
from collections.abc import Sequence
from typing import Any

from aibos_api.core.quotes import normal
from aibos_api.modules.brain.models import EntryKind
from aibos_api.modules.onboarding.prompts import (
    CLARIFY_DATE,
    CLARIFY_EXTRA,
    DateOut,
    ExtractionV10,
    ExtraOut,
    FactOut,
)
from aibos_api.modules.onboarding.said import (
    InferredFact,
    OwnerFact,
    Plan,
    SaidExtra,
    Unreadable,
    clock_of,
    is_hedged,
    is_verbatim,
)
from aibos_api.modules.sources import numbers

MAX_DATES = 20
MAX_EXTRAS = 10
MAX_EXTRA_CHARS = 200
_MONTH_DAY = re.compile(r"^([0-9]{1,2})-([0-9]{1,2})$")
_YEAR_AFTER = re.compile(r"^\s*[./]?\s*20[0-9]{2}(?![0-9])")
_TIMES = ("opens_at", "closes_at", "break_starts_at", "break_ends_at")
_EXTRA_WORD = re.compile(
    r"תוספת|תוספות|(?<![א-ת])(?:ב)?(?:עוד|יותר|נוסף)(?![א-ת])|extra"
)
_LEAD = "תוספת: "
_WORD = re.compile(r"[א-תa-z]+(?:[\"״'׳][א-תa-z]+)*")
# Words of a charge that say nothing of WHEN it is charged.
_PLAIN = frozenset(
    {
        "תוספת",
        "בתוספת",
        "תוספות",
        "התוספת",
        "עוד",
        "יותר",
        "נוסף",
        "יש",
        "זה",
        "זו",
        "עולה",
        "עולים",
        "עלות",
        "מחיר",
        "המחיר",
        "של",
        "על",
        "את",
        "עם",
        "גם",
        "רק",
        "או",
        "כולל",
        "ש״ח",
        "שח",
        "שקל",
        "שקלים",
        "מוסיפים",
        "גובים",
        "לוקחים",
        "extra",
        "ils",
        "nis",
    }
)
_PREFIXES = "ובהלמשכ"


def without_one_offs(extraction: ExtractionV10) -> list[FactOut]:
    """The facts that do not repeat a one-off day or an extra charge as something else:
    a weekday's hours that are the one-off day's, a treatment or a price that is the
    charge; and a description that holds the charge loses that field."""
    kept: list[FactOut] = []
    for fact in extraction.facts:
        if fact.kind == "hours" and any(_same_day(fact, d) for d in extraction.dates):
            continue
        if fact.kind == "service":
            left = fact
            for extra in extraction.extras:
                if _is_the_charge(fact, extra):
                    break
                left = _without_charge_in_description(left, extra)
            else:
                if len(left.fields) > 1 or len(fact.fields) == len(left.fields):
                    kept.append(left)
            continue
        kept.append(fact)
    return kept


def _overlap(one: str, other: str) -> bool:
    a, b = normal(one), normal(other)
    return bool(a and b) and (a in b or b in a)


def _same_day(fact: FactOut, day: DateOut) -> bool:
    if not _overlap(fact.quote, day.quote):
        return False
    said = {f.name: f.value.strip() for f in fact.fields}
    if said.get("is_closed", "").lower() == "true":
        return day.is_closed
    try:
        times = {n: clock_of(said[n]) for n in _TIMES if n in said}
        dated = {n: clock_of(v) for n in _TIMES if (v := getattr(day, n))}
    except Unreadable:
        return False
    return bool(times) and any(dated.get(n) == v for n, v in times.items())


def _is_the_charge(fact: FactOut, extra: ExtraOut) -> bool:
    amount = next((f.value for f in fact.fields if f.name == "price_amount"), None)
    if amount is None or not _overlap(fact.quote, extra.quote):
        return False
    return numbers.structured_digits_shown(
        {"price_amount": re.sub(r"[^0-9.]", "", amount) or None}, normal(extra.quote)
    )


def _without_charge_in_description(fact: FactOut, extra: ExtraOut) -> FactOut:
    fields = [
        f
        for f in fact.fields
        if f.name != "description" or not _overlap(f.value, extra.quote)
    ]
    return fact.model_copy(update={"fields": fields})


def add(
    out: Plan,
    extraction: ExtractionV10,
    owner_text: str,
    today: datetime.date,
    *,
    answering: str | None = None,
    last_question: str | None = None,
) -> Plan:
    """Put the one-off days and the extras of this message into the turn's plan.
    `answering`: the follow-up the owner was asked last, when it stands."""
    out.answering = answering
    out.heard = normal(f"{owner_text} {last_question or ''}").lower()
    days: dict[str, OwnerFact] = {}
    for item in extraction.dates[:MAX_DATES]:
        _add_date(out, days, item, owner_text, today)
    out.dates += [days[key] for key in sorted(days)]
    for extra in extraction.extras[:MAX_EXTRAS]:
        _add_extra(out, extra, owner_text)
    return out


def ask_about(out: Plan, what: str) -> None:
    """The next question is about this; when it was asked just now, it is counted as
    not recorded instead."""
    if out.answering == what:
        out.refused += 1
    else:
        out.follow_ups.add(what)


def _add_date(
    out: Plan,
    days: dict[str, OwnerFact],
    item: DateOut,
    owner_text: str,
    today: datetime.date,
) -> None:
    if item.hedged or is_hedged(item.quote, owner_text):
        out.hedged += 1
        return
    found = None if item.on_date is None else _MONTH_DAY.match(item.on_date.strip())
    if found is None:
        ask_about(out, CLARIFY_DATE)
        return
    month, day = int(found.group(1)), int(found.group(2))
    try:
        times = {n: clock_of(v) for n in _TIMES if (v := getattr(item, n))}
    except Unreadable:
        out.refused += 1
        return
    on_date = _dated(month, day, item.quote, owner_text, today)
    if on_date is None:
        out.refused += 1
        return
    if not item.is_closed and not times:
        ask_about(out, CLARIFY_DATE)
        return
    fields: dict[str, Any] = {"on_date": on_date.isoformat()}
    fields |= {"is_closed": True} if item.is_closed else times
    quote = normal(item.quote)
    if (
        not is_verbatim(item.quote, owner_text)
        or not numbers.date_shown(month, day, quote)
        or not numbers.structured_digits_shown(
            fields, numbers.without_date(month, quote)
        )
    ):
        out.inferred.append(InferredFact(EntryKind.HOURS, fields))
        return
    key = fields["on_date"]
    earlier = days.get(key)
    if earlier is not None and not item.is_closed and "is_closed" not in earlier.fields:
        fields = {**earlier.fields, **fields}
    days[key] = OwnerFact(EntryKind.HOURS, fields, item.quote.strip())


def _dated(
    month: int, day: int, quote: str, message: str, today: datetime.date
) -> datetime.date | None:
    """The day with its year, or None: no such day, two years said, or a day past."""
    said = numbers.years(normal(quote))
    if not said and normal(quote):
        # the model cut the year off the end of its quote
        _, _, after = normal(message).partition(normal(quote))
        year = _YEAR_AFTER.match(after)
        said = numbers.years(year.group()) if year else set()
    if not said:
        try:
            return numbers.next_date(month, day, today)
        except ValueError:
            return None
    if len(said) > 1:
        return None
    try:
        found = datetime.date(said.pop(), month, day)
    except ValueError:
        return None
    return found if found >= today else None


def _add_extra(out: Plan, extra: ExtraOut, owner_text: str) -> None:
    if extra.hedged or is_hedged(extra.quote, owner_text):
        out.hedged += 1
        return
    words = normal(extra.quote).strip(" .,;:!")
    if (
        not is_verbatim(extra.quote, owner_text)
        or not words
        or len(words) > MAX_EXTRA_CHARS
    ):
        out.refused += 1
        return
    sure = True
    if _EXTRA_WORD.search(words.lower()) is None:
        # "50 ש״ח לשיער ארוך" alone reads as a price. After our own question about an
        # extra it is one; otherwise the owner looks at it first.
        words, sure = _LEAD + words, out.answering == CLARIFY_EXTRA
    out.extras.append(SaidExtra(extra.service, words, extra.quote.strip(), sure))


# --- which treatment ------------------------------------------------------------------


def _tokens(text: str) -> list[str]:
    return _WORD.findall(normal(text).lower().replace('"', "״"))


def _heard(word: str, heard: Sequence[str]) -> bool:
    """The word, with prefix letters allowed ("בצבע"), or another form of it ("תספורת"
    and "תספורות")."""
    for one in heard:
        forms = {one}
        bare = one
        while len(bare) > 2 and bare[0] in _PREFIXES:
            bare = bare[1:]
            forms.add(bare)
        for form in forms:
            if form == word:
                return True
            shared = 0
            for a, b in zip(form, word, strict=False):
                if a != b:
                    break
                shared += 1
            if shared >= max(3, min(len(form), len(word)) - 1):
                return True
    return False


def treatment_of(named: str | None, names: Sequence[str], heard: str) -> str | None:
    """The business's treatment an extra is charged on, as it is written there, or None
    when it is not certain. The only treatment there is needs no naming; any other must
    be named by the model as it is written, spoken of in `heard` (the message and the
    open question), and be the one that fits those words best."""
    if named is None:
        return names[0] if len(names) == 1 else None
    wanted = _tokens(named)
    same = [n for n in names if _tokens(n) == wanted]
    if len(same) != 1:
        return names[0] if len(names) == 1 and _shares(named, names[0]) else None
    words = _tokens(heard)
    spoken = {n: {w for w in _tokens(n) if _heard(w, words)} for n in names}
    mine = spoken[same[0]]
    if len(names) == 1:
        return same[0]
    if not mine:
        return None
    if len(mine) == len(set(wanted)):  # said whole; a longer one said whole beats it
        longer = [n for n in names if n != same[0] and mine < set(_tokens(n))]
        return None if any(spoken[n] == set(_tokens(n)) for n in longer) else same[0]
    others = [n for n in names if n != same[0] and mine <= spoken[n]]
    return None if others else same[0]


def _shares(one: str, other: str) -> bool:
    words = _tokens(other)
    return any(_heard(w, words) for w in _tokens(one))


# --- into the description -------------------------------------------------------------


def _when(text: str, name: str) -> frozenset[str]:
    """The words of a charge that say when it is charged, prefix letters aside."""
    own = _tokens(name)
    kept = {
        w for w in _tokens(text) if w not in _PLAIN and not (own and _heard(w, own))
    }
    return frozenset(w[1:] if len(w) > 3 and w[0] in "בלה" else w for w in kept)


def with_extra(
    description: str | None, words: str, name: str
) -> tuple[str | None, bool]:
    """The description with the extra, and whether code is sure of it. (None, True):
    it is already there. Not sure: an old sentence may be the same extra with another
    amount, so both are kept and the owner decides."""
    before = (description or "").strip()
    if normal(words).lower() in normal(before).lower():
        return None, True
    amounts, when = numbers.integers(words), _when(words, name)
    sure = True
    for sentence in re.split(r"(?<=[.!?])\s+|\n", before):
        old = sentence.strip(" .!?")
        had = numbers.integers(old)
        if not had:
            continue
        old_when = _when(old, name)
        if old_when == when and _EXTRA_WORD.search(old.lower()):
            if had == amounts:
                return None, True
            return before.replace(old, words, 1), True
        if old_when & when:
            sure = False
    if not before:
        return words, sure
    joint = " " if before[-1] in ".!?" else ". "
    return f"{before}{joint}{words}", sure
