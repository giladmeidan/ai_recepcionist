"""A lasting change that starts later ("מהחודש הבא סוגרים ב-18:00"; T370). Pure.

The Brain has no start date: a fact is true from the next publish. So what the owner
says starts later is never recorded as true now. It waits as a suggestion with the
owner's whole message as its quote, to approve when the time comes (owner,
2026-12-31). Code reads it from the owner's words by a closed list of phrases; the
model is not asked.

WHICH WORDS. "from" with the next week, month or year, tomorrow, a weekday "הבא", a
month's name, or a day and a month. A date or a month said with no year is later only
when it comes within half a year: "מינואר" said in March is "since January". "החל
מ-90" is a price, "מ-9:30" an hour, and a range ("מ-1.8 עד 10.8") is no lasting
change: none is a start.

WHICH FACTS. The phrase belongs to a fact when it stands in the fact's sentence before
the fact's words end, or after them in the same clause, or alone in its own clause
("סוגרים ב-18:00, החל מהחודש הבא"); and a line that holds only the phrase ("מהחודש
הבא:") belongs to all that follows it.
"""

import datetime
import re

from aibos_api.core.quotes import normal
from aibos_api.modules.sources import numbers

_HALF_A_YEAR = datetime.timedelta(days=183)
_DAYS = "ראשון|שני|שלישי|רביעי|חמישי|שישי|שבת"
_MONTH = (
    "(?:" + "|".join(re.escape(n) for m in numbers.MONTH_NAMES for n in m[:1]) + "|מרס)"
)
_ENGLISH_MONTH = "(?:" + "|".join(n for m in numbers.MONTH_NAMES for n in m[-2:]) + ")"
_START = r"(?<![א-ת])ו?(?:ש)?(?:החל\s+)?"
_FROM = r"(?<![a-z])(?:starting(?:\s+from)?|as\s+of|from)\s+"
# What needs no calendar to be later.
_NEXT = re.compile(
    rf"{_START}מ(?:תחילת\s+)?ה?(?:שבוע|חודש|שנה)\s+הבאה?(?![א-ת])"
    rf"|{_START}ממחר(?:תיים)?(?![א-ת])"
    rf"|{_START}מ(?:יום\s+)?ה?(?:{_DAYS})\s+הבאה?(?![א-ת])"
    rf"|{_FROM}(?:next\s+(?:week|month|year)|tomorrow)(?![a-z])"
)
_NO_RANGE = r"(?!\s*(?:[-–]|ו?עד|to|until|till)\s*[0-9א-תa-z])"
_YEAR = r"(?:[./](?P<{0}>20[0-9]{{2}}|[0-9]{{2}}))?"
_DATE = re.compile(
    rf"(?:{_START}מ(?:תאריך\s+|ה)?-?\s*|{_FROM})"
    r"(?P<day>[0-9]{1,2})[./](?P<month>[0-9]{1,2})"
    + _YEAR.format("year")
    + rf"(?![0-9:]){_NO_RANGE}"
)
_NAMED = re.compile(
    rf"{_START}מ(?:תחילת\s+|חודש\s+|ה)?-?\s*(?:(?P<day>[0-9]{{1,2}})\s*[בל]-?)?"
    rf"(?P<name>{_MONTH})(?![א-ת])(?:\s+(?P<year>20[0-9]{{2}}))?{_NO_RANGE}"
    rf"|{_FROM}(?P<name_en>{_ENGLISH_MONTH})(?![a-z])(?:\s+(?P<day_en>[0-9]{{1,2}}))?"
    rf"(?:,?\s+(?P<year_en>20[0-9]{{2}}))?{_NO_RANGE}"
)
_LINE_END = re.compile(r"[!?\n]|\.(?![0-9])")
_CLAUSE_END = re.compile(r"[,;]")


def starts_later(quote: str, message: str, today: datetime.date) -> bool:
    """The owner's words `quote` are about something that begins after today. False when
    they are not in the message: such a fact is never recorded as said."""
    words = normal(quote).lower()
    lines = [normal(line).lower() for line in _split(message)]
    alone = False  # a line of its own said "from next month"
    for line in lines:
        at = line.find(words) if words else -1
        found = _phrases(line, today)
        if at >= 0:
            return alone or any(
                _belongs(line, phrase, (at, at + len(words))) for phrase in found
            )
        alone = alone or any(_only(line, phrase) for phrase in found)
    # a quote of more than one line: it is later when any of its own words say so
    return (
        bool(words)
        and words in normal(message).lower()
        and (alone or bool(_phrases(words, today)))
    )


def says_later(text: str) -> bool:
    """The text says a start, whatever today is: for a stored quote, whose time may have
    come since."""
    plain = normal(text).lower()
    return any(p.search(plain) is not None for p in (_NEXT, _DATE, _NAMED))


def _split(message: str) -> list[str]:
    return [part for part in _LINE_END.split(message) if part.strip()]


def _phrases(text: str, today: datetime.date) -> list[tuple[int, int]]:
    """Where in `text` something is said to begin after `today`."""
    found = [m.span() for m in _NEXT.finditer(text)]
    for m in _DATE.finditer(text):
        if _is_later(int(m["month"]), int(m["day"]), m["year"], today):
            found.append(m.span())
    for m in _NAMED.finditer(text):
        name = m["name"] or m["name_en"]
        month = next(i for i, n in enumerate(numbers.MONTH_NAMES, 1) if name in n)
        day = int(m["day"] or m["day_en"] or 1)
        if _is_later(month, day, m["year"] or m["year_en"], today):
            found.append(m.span())
    return found


def _is_later(month: int, day: int, year: str | None, today: datetime.date) -> bool:
    if year is None:
        coming = numbers.next_date(month, day, today)
        return coming is not None and today < coming <= today + _HALF_A_YEAR
    try:
        return datetime.date(int(year) % 100 + 2000, month, day) > today
    except ValueError:
        return False


def _belongs(line: str, phrase: tuple[int, int], words: tuple[int, int]) -> bool:
    if phrase[0] < words[1]:
        return True
    between = _CLAUSE_END.search(line, words[1], phrase[0])
    if between is None:
        return True
    after = _CLAUSE_END.search(line, phrase[1])
    clause = line[between.end() : after.start() if after else len(line)]
    return _only(clause, (phrase[0] - between.end(), phrase[1] - between.end()))


def _only(text: str, phrase: tuple[int, int]) -> bool:
    """Nothing but the phrase, a word or two aside ("שימו לב, מהחודש הבא:")."""
    rest = text[: phrase[0]] + " " + text[phrase[1] :]
    return len(re.findall(r"\w+", rest)) <= 2 and not re.search("[0-9]", rest)
