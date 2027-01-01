"""A lasting change that starts later ("מהחודש הבא סוגרים ב-18:00"; T370). Pure.

The Brain has no start date: a fact is true from the next publish. So what the owner
says starts later is never recorded as true now. It waits as a suggestion with the
owner's whole message as its quote, to approve when the time comes (owner,
2026-12-31). Code reads it from the owner's words by a closed list of phrases; the
model is not asked. When the words leave a doubt, the fact waits: a suggestion too many
costs a tap, a change too early reaches the customers.

WHICH WORDS. "from" with the next week, month or year, the 1st of the month, tomorrow, a
weekday "הבא", a month's name, or a day and a month; "after the holidays". A date or a
month said with no year is later only when it comes within half a year ("מינואר" said
in March is "since January"), unless the words are of a start ("החל מ-1.9"). "החל
מ-90" is a price, "מ-9:30" an hour, and a range of days ("מ-1.8 עד 10.8") is no lasting
change: none is a start. Nor is one in a sentence about the past ("התחלנו ממאי").

WHICH FACTS. The phrase belongs to a fact when it stands in the fact's sentence before
the fact's words end, or after them in the same clause, or in a later clause that says
nothing else ("סוגרים ב-18:00, וזה מהחודש הבא"). "עכשיו 90 ומהחודש הבא 100" is two
facts: the phrase is the second's. A sentence with the phrase and no fact of its own
belongs to its neighbours; one that holds only the phrase ("מהחודש הבא:"), to all that
follow it. A quote that stands in the message twice is later when either place is.
"""

import datetime
import re
from collections.abc import Sequence
from dataclasses import dataclass

from aibos_api.core.quotes import normal
from aibos_api.modules.sources import numbers

_HALF_A_YEAR = datetime.timedelta(days=183)
_DAYS = "ראשון|שני|שלישי|רביעי|חמישי|שישי|שבת"
_HEBREW = "|".join(re.escape(n) for m in numbers.MONTH_NAMES for n in m[:1]) + "|מרס"
_ENGLISH = "|".join(n for m in numbers.MONTH_NAMES for n in m[-2:])
_START = r"(?<![א-ת])ו?ש?"
_FROM = (
    r"(?<![a-z])(?:starting(?:\s+(?:from|on))?|as\s+of|from)\s+(?:the\s+)?"
    r"(?:beginning\s+of\s+)?"
)
# The words after a date that make it a range of days: "עד 10.2", "- 10.2", "ל-10.2".
# "until further notice" and an hour ("עד 18:00") are no end.
_UNTIL = r"(?:ו?עד|until|till|through|to)(?![א-תa-z])\s*+"
_MORE = r"(?:ה|ל)?-?\s*(?:the\s+)?[0-9א-תa-z]"
_NO_RANGE = (
    rf"(?!\s*(?:{_UNTIL}(?!הודעה|further|ה?-?[0-9]{{1,2}}:){_MORE}"
    r"|[-–—]\s*[0-9]|ל-?\s*[0-9]))"
)
# After "next month" or "tomorrow" a bare number is an hour too: "ממחר עד 18".
_NO_DAYS = rf"(?!\s*{_UNTIL}(?!הודעה|further|ה?-?[0-9]{{1,2}}(?![0-9./])){_MORE})"
# What needs no calendar to be later. The `?+` and `{1,2}+` here and below keep a match
# from giving up its end to get past the check for a range.
_NEXT = re.compile(
    rf"{_START}(?:החל\s+)?(?:"
    r"מ(?:תחילת\s+)?ה?(?:שבוע|חודש|שנה)\s+(?:הבא|הקרוב)ה?(?![א-ת])"
    rf"|מ(?:יום\s+)?ה?(?:{_DAYS})\s+(?:הבא|הקרוב)ה?(?![א-ת])"
    r"|מה?-?\s*(?:1|ראשון)\s+ל?ה?חודש(?![א-ת])(?:\s+(?:הבא|הקרוב)(?![א-ת]))?+"
    r"|ממחר(?:תיים)?+(?![א-ת])"
    rf"|מ?אחרי\s+החגים(?![א-ת])){_NO_DAYS}"
    rf"|{_FROM}(?:(?:1st|first)\s+of\s+)?(?:next\s+(?:week|month|year)|tomorrow)"
    rf"(?![a-z]){_NO_DAYS}"
)
_DATE = re.compile(
    rf"(?:{_START}(?:(?P<starts>החל\s+)[מב]|מ)(?:תאריך\s+|יום\s+|ה)?-?\s*|{_FROM})"
    r"(?P<day>[0-9]{1,2}+)[./](?P<month>[0-9]{1,2}+)"
    r"(?:[./](?P<year>20[0-9]{2}|[0-9]{2}))?+"
    rf"(?![0-9]|:[0-9]){_NO_RANGE}"
)
_NAMED = re.compile(
    rf"{_START}(?:(?P<starts>החל\s+)[מב]|מ)(?:תחילת\s+|חודש\s+|יום\s+|ה)?-?\s*"
    r"(?:(?P<day>[0-9]{1,2})\s*[בל]-?)?"
    rf"(?P<name>{_HEBREW})(?![א-ת])(?:\s+(?P<year>20[0-9]{{2}}))?+{_NO_RANGE}"
    rf"|{_FROM}(?:(?P<day_first>[0-9]{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?)?"
    rf"(?P<name_en>{_ENGLISH})(?![a-z])"
    r"(?:\s+(?P<day_en>[0-9]{1,2}+)(?![:0-9])(?:st|nd|rd|th)?+)?+"
    rf"(?:,?\s+(?P<year_en>20[0-9]{{2}}))?+{_NO_RANGE}"
)
# Words that say a date was a start of something already so.
_PAST = re.compile(
    r"(?<![א-ת])(?:היינו|היה|הייתה|היתה|התחלנו|התחלתי|עברנו|פתחנו|אנחנו\s+כבר|כבר)"
    r"(?![א-ת])|(?<![a-z])(?:since|started|we\s+have\s+been|already)(?![a-z])"
)
_LINE_END = re.compile(r"[!?\n]|\.(?![0-9])")
_CLAUSE_END = re.compile(r"[,;]")
_DIGIT = re.compile("[0-9]")


@dataclass(frozen=True)
class _Phrase:
    begins: int
    ends: int
    on: tuple[int, int] | None  # the month and day it names


def starts_later(
    quote: str, message: str, today: datetime.date, quotes: Sequence[str] = ()
) -> bool:
    """The owner's words `quote` are about something that begins after today. `quotes`:
    the words of everything read from this message, so that a sentence about another
    fact does not pass its start on. False when the quote is not in the message: such a
    fact is never recorded as said."""
    lines = _split(message)
    words = " ".join(_split(quote)).strip(" .,;:")
    if not words:
        return False
    others = {" ".join(_split(q)).strip(" .,;:") for q in quotes} - {words, ""}
    found = [_phrases(line, today) for line in lines]
    quoted = others | {words}
    shared = [_shared(x, at, quoted) for x, at in zip(lines, found, strict=True)]
    text, starts = " ".join(lines), [0]
    for line in lines:
        starts.append(starts[-1] + len(line) + 1)
    at = text.find(words)
    while at >= 0:
        ends = at + len(words)
        touched = [
            i for i, s in enumerate(starts[:-1]) if s < ends and at < s + len(lines[i])
        ]
        for i in touched:
            span = (max(at - starts[i], 0), min(ends - starts[i], len(lines[i])))
            if any(_belongs(lines[i], one, span, others) for one in found[i]):
                return True
        first, last = touched[0], touched[-1]
        if (
            any(one == _ALL for one in shared[:first])
            or (first > 0 and shared[first - 1] is not None)
            or (
                last + 1 < len(lines)
                and shared[last + 1] is not None
                and not lines[last + 1].endswith(":")
            )
        ):
            return True
        at = text.find(words, at + 1)
    return False


def is_own_date(month: int, day: int, message: str, today: datetime.date) -> bool:
    """The message gives this day for itself and not as a start: "מהחודש הבא סוגרים
    ב-18:00, וב-14.2 סגור" says both."""
    return numbers.date_shown(month, day, normal(message)) and not any(
        one.on == (month, day)
        for line in _split(message)
        for one in _phrases(line, today)
    )


def says_later(text: str) -> bool:
    """The text says a start, whatever today is: for a stored quote, whose time may have
    come since."""
    return any(
        pattern.search(line) is not None
        for line in _split(text)
        for pattern in (_NEXT, _DATE, _NAMED)
    )


def _split(message: str) -> list[str]:
    parts = (normal(part).lower() for part in _LINE_END.split(message))
    return [part.replace("־", "-") for part in parts if part]


def _phrases(text: str, today: datetime.date) -> list[_Phrase]:
    """Where in `text` something is said to begin after `today`."""
    past = _PAST.search(text) is not None
    found = [_Phrase(*m.span(), None) for m in _NEXT.finditer(text)]
    for m in _DATE.finditer(text):
        on = (int(m["month"]), int(m["day"]))
        if _is_later(on, m["year"], today, _says_start(m), past):
            found.append(_Phrase(*m.span(), on))
    for m in _NAMED.finditer(text):
        name = m["name"] or m["name_en"]
        month = next(i for i, n in enumerate(numbers.MONTH_NAMES, 1) if name in n)
        on = (month, int(m["day"] or m["day_first"] or m["day_en"] or 1))
        if _is_later(on, m["year"] or m["year_en"], today, _says_start(m), past):
            found.append(_Phrase(*m.span(), on))
    return found


def _says_start(found: re.Match[str]) -> bool:
    return found["starts"] is not None or found[0].startswith(("starting", "as of"))


def _is_later(
    on: tuple[int, int], year: str | None, today: datetime.date, start: bool, past: bool
) -> bool:
    if year is None:
        coming = numbers.next_date(*on, today)
        if coming is None or coming == today or past:
            return False
        return start or coming <= today + _HALF_A_YEAR
    try:
        return datetime.date(int(year) % 100 + 2000, *on) > today
    except ValueError:
        return False


def _belongs(
    line: str, phrase: _Phrase, words: tuple[int, int], others: set[str]
) -> bool:
    if phrase.begins < words[1]:
        return True
    after = _CLAUSE_END.search(line, phrase.ends)
    ends = after.start() if after else len(line)
    joined = line[phrase.begins] == "ו" or line[: phrase.begins].endswith(" and ")
    if joined and _DIGIT.search(line, phrase.ends, ends):
        return False
    commas = list(_CLAUSE_END.finditer(line, words[1], phrase.begins))
    if not commas:
        return True
    return _says_nothing_else(
        line[commas[-1].end() : ends], phrase, commas[-1].end(), others
    )


_NEAR = "near"  # its start is its neighbours' too
_ALL = "all"  # a heading: everything after it


def _shared(line: str, phrases: list[_Phrase], quotes: set[str]) -> str | None:
    """Whether the line's start is about more than the line."""
    for one in phrases:
        if _says_nothing_else(line, one, 0, quotes):
            rest = line[: one.begins] + " " + line[one.ends :]
            return _ALL if len(re.findall(r"\w+", rest)) <= 2 else _NEAR
    return None


def _says_nothing_else(
    text: str, phrase: _Phrase, offset: int, quotes: set[str]
) -> bool:
    """No number beside the phrase's own, and no words another fact was read from."""
    rest = text[: phrase.begins - offset] + " " + text[phrase.ends - offset :]
    return _DIGIT.search(rest) is None and not any(
        q in text and not _is_phrase(q, text, phrase, offset) for q in quotes
    )


def _is_phrase(quote: str, text: str, phrase: _Phrase, offset: int) -> bool:
    return quote in text[phrase.begins - offset : phrase.ends - offset]
