"""One-off days and extra charges the owner says (T364): what code makes of the model's
`dates` and `extras`. Pure: no SQL, no model. The model proposes; this file decides.

A ONE-OFF DAY becomes a dated row of the opening hours, never a weekday's:

- the model gives the day and month only; code gives the year (`numbers.next_date`: the
  next time that date comes, today included, in the business's zone). A year written
  beside the date is that year; a day that is past is refused;
- the day AND the month must be in the owner's words as one date (`date_shown`), like
  every time (the date's own numbers are no time), and a closed day needs a word of
  closing. Otherwise it is inferred: a suggestion when it is a whole day, else asked;
- the agent asks (`CLARIFY_DATE`) when the message does not say the day and month, says
  nothing of what happens that day, says "closed" with an hour, or says a range of days
  (only its ends would be kept). A weekday's fact that repeats the one-off day is
  dropped, never one of another weekday.

AN EXTRA CHARGE is the owner's words added to its treatment's description; the price and
what the description already says stay (`with_extra`). The treatment must be one the
business has and the owner spoke of (`treatment_of`), and the amount must be said: when
it is not certain which, or how much, the agent asks (`CLARIFY_EXTRA`).
The same extra is never there twice; the same extra with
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
from aibos_api.modules.onboarding.later import is_own_date, starts_later
from aibos_api.modules.onboarding.left_out import LeftOut, Reason, left_out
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
_YEAR_AFTER = re.compile(r"^(?:\s*[./]?\s*20[0-9]{2}|[./][0-9]{2})(?![0-9:])")
_ENDS_WITH_DATE = re.compile(r"(?:(?<![0-9])[0-9]{1,2}[./][0-9]{1,2}|[א-תA-Za-z])$")
_PAST = re.compile(
    r"(?<![א-ת])(?:היינו|היה|הייתה|היתה|סגרנו|סגרתי|אתמול|שלשום)(?![א-ת])"
)
_CLOSED = re.compile(
    r"(?<![א-ת])[ושהבכל]{0,2}(?:סגור|סגורה|סגורים|סגורות|חופש|חופשה|חופשת|לא עובדים)"
    r"(?![א-ת])|(?<![a-z])closed(?![a-z])"
)
_NOT_CLOSED = re.compile(
    r"(?<![א-ת])(?:לא|איננו|אינו)\s+(?:[א-ת]+\s+)?סגור|not\s+closed"
)
# An hour beside "closed": "נסגור ב-14:00", "סגור מ-14", "משעה 14". Never a date.
_HOUR = re.compile(
    r"(?<![0-9])[0-9]{1,2}:[0-5][0-9]|(?:משעה|בשעה|החל מ-?|(?<![א-ת])מ-?)\s*"
    r"[0-9]{1,2}(?![0-9./])"
)
_EVERY = re.compile(r"(?<![א-ת])[ובה]{0,2}(?:כל(?!\s+היום)|ימי)\s")
WEEKDAYS = (
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
)
_DAY_NAMES = {
    "sunday": "ראשון",
    "monday": "שני",
    "tuesday": "שלישי",
    "wednesday": "רביעי",
    "thursday": "חמישי",
    "friday": "שישי",
    "saturday": "שבת",
}
_TIMES = ("opens_at", "closes_at", "break_starts_at", "break_ends_at")
_EXTRA = (
    r"(?:[א-ת]{0,2}תוספ(?:ת|ות)|(?<![א-ת])ב?(?:עוד|יותר|נוסף|נוספים)(?![א-ת])"
    r"|(?<![א-ת])(?:מוסיפ|נוסיף)[א-ת]*|extra)"
)
_EXTRA_WORD = re.compile(_EXTRA)
# A sum of money: a number with its currency, or a number beside the word for an extra.
_SUM = re.compile(
    r"[0-9]\s*(?:ש[\"״'׳]?ח|שקל|₪|%|אחוז|nis|ils)|₪\s*[0-9]"
    rf"|{_EXTRA}\s+(?:[^\s0-9]+\s+){{0,4}}[0-9]|[0-9]\s+{_EXTRA}"
)
_CLAUSE = re.compile(r"[,;.]\s+|\s+(?=ו(?:תוספת|עוד|בתוספת|מוסיפים))")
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
        "היא",
        "הוא",
        "עכשיו",
        "מעכשיו",
        "היום",
        "בעצם",
        "שלנו",
        "אצלנו",
    }
)
_PREFIXES = "ובהלמשכ"


def without_one_offs(
    extraction: ExtractionV10,
    owner_text: str,
    today: datetime.date,
    *,
    answering: str | None = None,
) -> list[FactOut]:
    """The facts that do not repeat a one-off day or an extra charge as something else:
    a weekday's hours that are the one-off day's, a treatment or a price that is the
    charge; and a description that holds the charge loses that field."""
    kept: list[FactOut] = []
    for fact in extraction.facts:
        if fact.kind == "hours" and any(
            _same_day(fact, d, owner_text, today) for d in extraction.dates
        ):
            continue
        if fact.kind == "service":
            left = fact
            for extra in extraction.extras:
                if _is_the_charge(fact, extra, answering == CLARIFY_EXTRA):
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


def _same_day(
    fact: FactOut, day: DateOut, owner_text: str, today: datetime.date
) -> bool:
    """The fact is the one-off day again. Not when the date falls on another weekday
    ("בשבת וב-25 בדצמבר סגור"), unless the weekday is written as that date's own
    ("ביום חמישי, 24.12"); nor when the quote says every week."""
    if not _overlap(fact.quote, day.quote) or _EVERY.search(normal(fact.quote)):
        return False
    said = {f.name: f.value.strip() for f in fact.fields}
    found = _month_and_day(day.on_date)
    if found is not None:
        quote, _ = _in_message(day.quote, owner_text)
        on_date = _dated(*found, quote, today)
        weekday = said.get("weekday", "").lower()
        if (
            on_date
            and weekday != WEEKDAYS[on_date.weekday()]
            and not _is_named_as(weekday, normal(fact.quote))
        ):
            return False
    if said.get("is_closed", "").lower() == "true":
        return day.is_closed
    try:
        times = {n: clock_of(said[n]) for n in _TIMES if n in said}
        dated = {n: clock_of(v) for n in _TIMES if (v := getattr(day, n))}
    except Unreadable:
        return False
    return bool(times) and any(dated.get(n) == v for n, v in times.items())


def _is_named_as(weekday: str, quote: str) -> bool:
    """The weekday stands right beside a date, with no "and" between them."""
    name = _DAY_NAMES.get(weekday)
    if name is None:
        return False
    date = r"[0-9]{1,2}(?:[./][0-9]|\s*[בל]-?[א-ת])"
    return bool(
        re.search(rf"{name}[\s,(]+[בה]?-?\s*{date}", quote)
        or re.search(rf"[0-9א-ת][\s,(]+(?:ב?יום\s+){name}", quote)
    )


def _is_the_charge(fact: FactOut, extra: ExtraOut, answering: bool) -> bool:
    """The fact's price is the extra's own amount, not a price said beside it. Words
    with nothing of an extra in them are one only as the answer to our question."""
    amount = next((f.value for f in fact.fields if f.name == "price_amount"), None)
    if amount is None or not _overlap(fact.quote, extra.quote):
        return False
    clauses = _CLAUSE.split(normal(extra.quote).lower())
    charged = [c for c in clauses if answering or _EXTRA_WORD.search(c)]
    return bool(charged) and numbers.structured_digits_shown(
        {"price_amount": re.sub(r"[^0-9.]", "", amount) or None}, " ".join(charged)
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
        _add_extra(out, extra, owner_text, extraction.facts, today)
    return out


def ask_about(out: Plan, what: str, item: LeftOut) -> None:
    """The next question is about this; when it was asked just now, it is counted and
    listed as not recorded instead."""
    if out.answering == what:
        _refuse(out, item)
    else:
        out.follow_ups.add(what)
        out.unasked.setdefault(what, item)


def _refuse(out: Plan, item: LeftOut) -> None:
    out.refused += 1
    out.left_out.append(item)


def _of_day(item: DateOut, today: datetime.date, reason: Reason) -> LeftOut:
    """The day, as the date it would have been stored under when the model gave one."""
    found = _month_and_day(item.on_date)
    on_date = None if found is None else _dated(*found, item.quote, today)
    return left_out(
        EntryKind.HOURS,
        None if on_date is None else on_date.isoformat(),
        (n for n in _TIMES if getattr(item, n) is not None),
        reason,
    )


def of_extra(extra: ExtraOut | SaidExtra, reason: Reason) -> LeftOut:
    return left_out(EntryKind.SERVICE, extra.service, ("extra",), reason)


def without_later_days(
    extraction: ExtractionV10, owner_text: str, today: datetime.date
) -> tuple[ExtractionV10, list[LeftOut]]:
    """T370: "מ-1.2 סוגרים ב-18:00" is no one-off day, whatever the model read; a day
    with a date of its own beside a start still is one. The first is taken out, and
    listed unless the message's weekday hours say the same (those wait as a
    suggestion, `said.plan_by_start`)."""
    quotes = [f.quote for f in extraction.facts] + [n.quote for n in extraction.nones]
    quotes += [d.quote for d in extraction.dates]
    later = [
        d
        for d in extraction.dates
        if not (
            (on := _month_and_day(d.on_date)) and is_own_date(*on, owner_text, today)
        )
        and starts_later(d.quote, owner_text, today, quotes)
    ]
    if not later:
        return extraction, []
    week = [f for f in extraction.facts if f.kind == "hours"]
    return (
        extraction.model_copy(
            update={"dates": [d for d in extraction.dates if d not in later]}
        ),
        [
            _of_day(d, today, "later")
            for d in later
            if not any(_overlap(f.quote, d.quote) for f in week)
        ],
    )


def _add_date(
    out: Plan,
    days: dict[str, OwnerFact],
    item: DateOut,
    owner_text: str,
    today: datetime.date,
) -> None:
    unclear = _of_day(item, today, "unclear")
    if item.hedged or is_hedged(item.quote, owner_text):
        out.hedged += 1
        out.left_out.append(_of_day(item, today, "unsure"))
        return
    if _PAST.search(normal(item.quote)):
        _refuse(out, unclear)
        return
    found = _month_and_day(item.on_date)
    message = normal(owner_text)
    if found is None or not numbers.date_shown(*found, message):
        ask_about(
            out, CLARIFY_DATE, unclear
        )  # no date was said, whatever the model gave
        return
    month, day = found
    try:
        times = {n: clock_of(v) for n in _TIMES if (v := getattr(item, n))}
    except Unreadable:
        _refuse(out, unclear)
        return
    quote, whole = _in_message(item.quote, owner_text)
    said = numbers.without_date(month, quote)
    if (
        not whole
        or numbers.in_a_range(month, day, message)
        or (item.is_closed and (times or _HOUR.search(said)))
        or (not item.is_closed and not times)
    ):
        ask_about(out, CLARIFY_DATE, unclear)
        return
    on_date = _dated(month, day, quote, today)
    if on_date is None or (item.is_closed and _NOT_CLOSED.search(quote.lower())):
        _refuse(out, unclear)
        return
    fields: dict[str, Any] = {"on_date": on_date.isoformat()}
    fields |= {"is_closed": True} if item.is_closed else times
    if (
        not is_verbatim(item.quote, owner_text)
        or not numbers.date_shown(month, day, quote)
        or not numbers.structured_digits_shown(fields, said)
        or (item.is_closed and not _CLOSED.search(quote.lower()))
    ):
        if item.is_closed or ("opens_at" in times and "closes_at" in times):
            out.inferred.append(InferredFact(EntryKind.HOURS, fields))
        else:  # "סוגרים ב-2": half a day is no suggestion, so which hours?
            ask_about(out, CLARIFY_DATE, unclear)
        return
    key = fields["on_date"]
    earlier = days.get(key)
    if earlier is not None and not item.is_closed and "is_closed" not in earlier.fields:
        fields = {**earlier.fields, **fields}
    days[key] = OwnerFact(EntryKind.HOURS, fields, item.quote.strip())


def _month_and_day(on_date: str | None) -> tuple[int, int] | None:
    found = None if on_date is None else _MONTH_DAY.match(on_date.strip())
    return None if found is None else (int(found.group(1)), int(found.group(2)))


def _in_message(quote: str, message: str) -> tuple[str, bool]:
    """The quote, with the year the model cut off its end put back; and whether it is
    whole: False when everywhere it stands in the message it cuts a number in two ("4
    בדצמבר" out of "24 בדצמבר", "ב-14" out of "ב-14:30")."""
    words, text = normal(quote), normal(message)
    at, seen = text.find(words), False
    while words and at >= 0:
        seen = True
        before, after = text[:at], text[at + len(words) :]
        year = _YEAR_AFTER.match(after) if _ENDS_WITH_DATE.search(words) else None
        if year is not None:
            after = after[year.end() :]
        cut = (words[0].isdigit() and re.search(r"[0-9][.:/]?$", before)) or (
            (year is not None or words[-1].isdigit())
            and re.match(r"(?:[.:/]|,(?=[0-9]{3}))?[0-9]", after)
        )
        if not cut:
            return words + (year.group() if year else ""), True
        at = text.find(words, at + 1)
    return words, not seen


def _dated(
    month: int, day: int, quote: str, today: datetime.date
) -> datetime.date | None:
    """The day with its year, or None: no such day, two years said, or a day past."""
    said = numbers.years_of(month, day, quote)
    if not said:
        return numbers.next_date(month, day, today)
    if len(said) > 1:
        return None
    try:
        found = datetime.date(said.pop(), month, day)
    except ValueError:
        return None
    return found if found >= today else None


def _add_extra(
    out: Plan,
    extra: ExtraOut,
    owner_text: str,
    facts: Sequence[FactOut],
    today: datetime.date,
) -> None:
    if extra.hedged or is_hedged(extra.quote, owner_text):
        out.hedged += 1
        out.left_out.append(of_extra(extra, "unsure"))
        return
    words = normal(extra.quote).strip(" .,;:!")
    lowered = words.lower()
    asked = out.answering == CLARIFY_EXTRA
    named = _EXTRA_WORD.search(lowered) is not None
    if (
        not named
        and not asked
        and (not numbers.integers(words) or any(_prices(f, extra) for f in facts))
    ):
        # "90 שקל, תלוי באורך": nothing in the words says it is extra. What holds no
        # number, or is a fact's price, is not one; the rest the owner looks at.
        return
    if named and any(_is_an_add_on(f, lowered) for f in facts):
        return
    if (
        not is_verbatim(extra.quote, owner_text)
        or not words
        or len(words) > MAX_EXTRA_CHARS
    ):
        _refuse(out, of_extra(extra, "unclear"))
        return
    _, whole = _in_message(extra.quote, owner_text)
    stated = numbers.integers(words) if asked or not named else _SUM.search(lowered)
    if not whole or not stated:
        ask_about(out, CLARIFY_EXTRA, of_extra(extra, "unclear"))  # how much?
        return
    words = _from_the_charge(words, extra.service) if named else _LEAD + words
    out.extras.append(
        # An answer that leaves out WHEN it is charged is not stored as if always.
        SaidExtra(
            extra.service,
            words,
            extra.quote.strip(),
            # One that starts later only waits (T370).
            (bool(_when(words, extra.service or "")) if asked else named)
            and not starts_later(extra.quote, owner_text, today),
        )
    )


def _prices(fact: FactOut, extra: ExtraOut) -> bool:
    return (
        fact.kind == "service"
        and any(f.name == "price_amount" for f in fact.fields)
        and _overlap(fact.quote, extra.quote)
    )


def _is_an_add_on(fact: FactOut, words: str) -> bool:
    """ "תוספת של מסכה" with no sum is a treatment of its own, when the model also gave
    it as one."""
    name = next((f.value for f in fact.fields if f.name == "name"), "")
    wanted = re.escape(normal(name).lower())
    return bool(
        fact.kind == "service"
        and wanted
        and not _SUM.search(words)
        and re.search(rf"{_EXTRA}\s+(?:של\s+)?{wanted}", words)
    )


def _from_the_charge(words: str, service: str | None) -> str:
    """ "בצבע מלא יש תוספת 50" is stored on that treatment as "תוספת 50": what stands
    before the charge and only names the treatment is left out."""
    found = _EXTRA_WORD.search(words.lower())
    if found is None or not found.start():
        return words
    own = [*_tokens(service or ""), "יש", "אצלנו", "לנו"]
    lead = _tokens(words[: found.start()])
    if numbers.integers(words[: found.start()]) or not all(
        any(_heard(w, [one]) for w in own) for one in lead
    ):
        return words
    return words[found.start() :]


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
        # "צבע" for the only "צבע מלא" there is; never another treatment beside it.
        return names[0] if len(names) == 1 and _within(named, names[0]) else None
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


def _within(named: str, name: str) -> bool:
    words, own = _tokens(named), _tokens(name)
    return bool(words) and all(_heard(w, own) for w in words)


# --- into the description -------------------------------------------------------------


def _when(text: str, name: str) -> frozenset[str]:
    """The words of a charge that say when it is charged, prefix letters aside."""
    own = _tokens(name)
    kept = {
        w
        for w in _tokens(text)
        if w not in _PLAIN and not any(_heard(o, [w]) for o in own)
    }
    return frozenset(w[1:] if len(w) > 3 and w[0] in "בלה" else w for w in kept)


def _alike(one: str, other: str) -> bool:
    """The same word, or another form of it ("ארוך", "ארוכות")."""
    return one == other or (len(one) > 2 and len(other) > 2 and one[:3] == other[:3])


def _may_be_same(old: frozenset[str], new: frozenset[str]) -> bool:
    """Two charges may be one: one of them has nothing of its own that says when.
    "לשיער ארוך" and "לשיער עבה" each have."""
    alone_old = [w for w in old if not any(_alike(w, n) for n in new)]
    alone_new = [w for w in new if not any(_alike(w, o) for o in old)]
    return not alone_old or not alone_new


_SENTENCE = re.compile(r"[^\n.!?]+(?:[.!?](?!\s|$)[^\n.!?]*)*")


def with_extra(
    description: str | None, words: str, name: str
) -> tuple[str | None, bool]:
    """The description with the extra, and whether code is sure of it. (None, True):
    it is already there. Not sure: an old sentence may be the same extra with another
    amount, so both are kept and the owner decides."""
    before = (description or "").strip()
    amounts, when = numbers.integers(words), _when(words, name)
    sure = True
    for found in _SENTENCE.finditer(before):
        old = found.group().strip()
        had = numbers.integers(old)
        if normal(old).lower() == normal(words).lower():
            return None, True
        if not had:
            continue
        old_when = _when(old, name)
        if old_when == when and _EXTRA_WORD.search(old.lower()):
            if had == amounts or not amounts:
                return None, True
            start = found.start() + len(found.group()) - len(found.group().lstrip())
            return before[:start] + words + before[start + len(old) :], True
        if _may_be_same(old_when, when):
            if had == amounts and not when and _EXTRA_WORD.search(old.lower()):
                return None, True
            sure = False
    if not before:
        return words, sure
    joint = " " if before[-1] in ".!?" else ". "
    return f"{before}{joint}{words}", sure
