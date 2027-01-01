"""What a quote says in numbers, and whether a fact's values are in it (T206 review S7,
T1, C2). Pure. ONE copy: `verify.py` (a document's facts) and `onboarding/said.py` (what
an owner typed) both use it, so the two stop drifting. Every function takes a quote
already in the form the caller compares in (NFC, invisible marks out, one space between
words).

A price is compared with its cents ("120.99" is not "120"); a time with its minutes
("09:45" is not "9:00"); a duration by its minutes, in numbers, hours or words; a phone
as one run of digits ("054-123 4567" is "0541234567"); a dated day by its day AND its
month (a number or a month's name).
"""

import datetime
import re
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation
from typing import Any

DURATION_WORDS = (
    ("שלושת רבעי שעה", 45),
    ("שעתיים וחצי", 150),
    ("שעה וחצי", 90),
    ("רבע שעה", 15),
    ("חצי שעה", 30),
    ("שעתיים", 120),
    ("שעה", 60),
)
CLOSED_WORDS = ("סגור", "סגורה", "סגורים", "סגורות", "לא עובדים", "חופש", "closed")
TIMES = ("opens_at", "closes_at", "break_starts_at", "break_ends_at")
# Month names as salons write them, with a prefix letter or without ("בדצמבר"); the
# index is the month. Compared by containment, lower-cased.
MONTH_NAMES = (
    ("ינואר", "january", "jan"),
    ("פברואר", "february", "feb"),
    ("מרץ", "מרס", "march", "mar"),
    ("אפריל", "april", "apr"),
    ("מאי", "may"),
    ("יוני", "june", "jun"),
    ("יולי", "july", "jul"),
    ("אוגוסט", "august", "aug"),
    ("ספטמבר", "september", "sep"),
    ("אוקטובר", "october", "oct"),
    ("נובמבר", "november", "nov"),
    ("דצמבר", "december", "dec"),
)

_HOURS = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*(?:שעות|שעה|hours?)")
_DIGITS = re.compile(r"[0-9]+")
_THOUSANDS = re.compile(r"(?<![0-9])[0-9]{1,3}(?:,[0-9]{3})+(?![0-9])")
_DECIMAL = re.compile(r"(?<![0-9.])[0-9]+\.[0-9]{1,2}(?![0-9])")
_CLOCK_IN_TEXT = re.compile(r"(?<![0-9])([01]?[0-9]|2[0-4])[:.]([0-5][0-9])(?![0-9])")
_PHONE_SEPARATORS = re.compile(r"[\s\-–./()]")
# A phone number in running text: a leading 0 (or +972), then digits grouped with
# spaces or dashes, nine or ten digits in all.
_PHONE = re.compile(r"(?<![0-9])(?:\+972|0)(?:[\s\-]?[0-9]){8,9}(?![0-9])")


def integers(quote: str) -> set[int]:
    """The whole numbers a quote holds. A comma is a separator ("120,45" in a CSV row is
    120 and 45) and, between groups of three digits, a thousands mark ("1,200" is 1200
    as well as 1 and 200)."""
    found = {int(n) for n in _DIGITS.findall(quote)}
    found |= {int(m.replace(",", "")) for m in _THOUSANDS.findall(quote)}
    return found


def amounts(quote: str) -> set[Decimal]:
    """The prices a quote can state: a number with its cents ("120.50"), or a whole
    number. A number that has cents is not also read as its whole part."""
    without = _DECIMAL.sub(" ", quote)
    found = {Decimal(n) for n in _DECIMAL.findall(quote)}
    found |= {Decimal(n) for n in integers(without)}
    return found


def clocks(quote: str) -> set[tuple[int, int]]:
    """The times a quote can state: "9:45" or "9.45" is (9, 45); a bare number up to 24
    is a whole hour ("9-19" is 9:00 and 19:00); 24:00 and 0:00 are midnight, and
    midnight may be stored as 23:59."""
    found: set[tuple[int, int]] = set()
    for hour, minute in _CLOCK_IN_TEXT.findall(quote):
        found.add((int(hour), int(minute)))
    bare = _CLOCK_IN_TEXT.sub(" ", quote)
    found |= {(n, 0) for n in integers(bare) if n <= 24}
    if (0, 0) in found or (24, 0) in found:
        found |= {(0, 0), (23, 59)}
    return found


def durations(quote: str) -> set[int]:
    """The minutes the quote says: its numbers, its numbers of hours, its words (the
    longest first)."""
    found: set[int] = {round(float(n) * 60) for n in _HOURS.findall(quote)}
    text = quote
    for words, minutes in DURATION_WORDS:
        if words in text:
            found.add(minutes)
            text = text.replace(words, " ")
    return found | integers(text)


def phone_shown(phone: str, quote: str) -> bool:
    """The digits of `phone`, as one run, are in the quote (separators ignored)."""
    wanted = _digits_only(phone)
    if not wanted:
        return True
    return wanted in _runs(quote)


def _digits_only(text: str) -> str:
    return re.sub(r"[^0-9]", "", text)


def _runs(quote: str) -> list[str]:
    return _DIGITS.findall(_PHONE_SEPARATORS.sub("", quote))


def month_shown(month: int, quote: str, numbers: set[int]) -> bool:
    """The month is in the quote as a number or as a name."""
    lowered = quote.lower()
    return month in numbers or any(name in lowered for name in MONTH_NAMES[month - 1])


def next_date(month: int, day: int, today: datetime.date) -> datetime.date | None:
    """The next time a day and month come, today included (29 February: the next leap
    year). None for a day no month has. The one rule for a date said with no year."""
    for year in range(today.year, today.year + 9):
        try:
            found = datetime.date(year, month, day)
        except ValueError:
            continue
        if found >= today:
            return found
    return None


# What may stand between a day's number and its month's name: other days of a list
# ("24 וב-25 בדצמבר") and prefix letters.
_TO_MONTH = r"[0-9\sובהל,–\-]*"


def _month_words(month: int) -> str:
    return "(?:" + "|".join(re.escape(name) for name in MONTH_NAMES[month - 1]) + ")"


def date_shown(month: int, day: int, quote: str) -> bool:
    """The day AND its month are in the quote as one date: "24.12", "24/12/2026", "24
    בדצמבר", or a list before the month. Stricter than a day and a month anywhere: "ב-24
    לחודש סוגרים ב-12" does not say December."""
    first = rf"(?<![0-9])0?{day}(?![0-9])"
    return bool(
        re.search(rf"{first}{_TO_MONTH}{_month_words(month)}", quote.lower())
        or re.search(
            rf"{first}(?:\s*[-–,ו]\s*ב?-?[0-9]{{1,2}})*[./]0?{month}(?![0-9])", quote
        )
    )


def without_date(month: int, quote: str) -> str:
    """The quote with the dates of this month taken out, so that a date's numbers are
    never read as a time."""
    named = rf"[0-9]{{1,2}}[\sבהל\-]*{_month_words(month)}(?:\s*[0-9]{{4}})?"
    numeric = rf"(?<![0-9])[0-9]{{1,2}}[./]0?{month}(?:[./][0-9]{{2,4}})?(?![0-9])"
    return re.sub(numeric, " ", re.sub(named, " ", quote.lower()))


def years(quote: str) -> set[int]:
    """The years a quote states: "2027", or "24.12.27"."""
    found = {int(y) for y in re.findall(r"(?<![0-9])(20[0-9]{2})(?![0-9])", quote)}
    short = r"(?<![0-9])[0-9]{1,2}[./][0-9]{1,2}[./]([0-9]{2})(?![0-9])"
    return found | {2000 + int(y) for y in re.findall(short, quote)}


_ANY_MONTH = "(?:" + "|".join(re.escape(n) for m in MONTH_NAMES for n in m) + ")"
_YEAR = r"[./](20[0-9]{2}|[0-9]{2})(?![0-9])"
_YEAR_WORDS = r"\s*,?\s*(?:של\s+)?(20[0-9]{2})(?![0-9])"


def years_of(month: int, day: int, quote: str) -> set[int]:
    """The years a quote states for THIS day and month. A year written on another date
    ("ב-31.12 וב-1.1.2027") is not this one's; a year on no date at all is."""
    text = quote.lower()
    first = rf"(?<![0-9])0?{day}(?![0-9])"
    listed = r"(?:\s*[-–,ו]\s*ב?-?[0-9]{1,2})*"
    own = re.findall(rf"{first}{listed}[./]0?{month}{_YEAR}", text)
    own += re.findall(rf"{first}{_TO_MONTH}{_month_words(month)}{_YEAR_WORDS}", text)
    if own:
        return {int(y) + (2000 if len(y) == 2 else 0) for y in own}
    rest = re.sub(rf"(?<![0-9])[0-9]{{1,2}}[./][0-9]{{1,2}}{_YEAR}", " ", text)
    return years(re.sub(rf"{_ANY_MONTH}{_YEAR_WORDS}", " ", rest))


_RANGE = re.compile(
    rf"(?<![0-9])([0-9]{{1,2}})(?:[./]([0-9]{{1,2}})(?:[./][0-9]{{2,4}})?"
    rf"|\s*[בל]?-?({_ANY_MONTH})(?:\s*20[0-9]{{2}})?)?"
    r"\s*(?:ו?עד|[-–]|ל)\s*[הבל]?-?\s*([0-9]{1,2})\s*"
    rf"(?:[./](0?[1-9]|1[0-2])(?![0-9])|[בל]?-?({_ANY_MONTH}))"
)


def _month_of(number: str, name: str) -> int | None:
    if number:
        return int(number)
    return next((i for i, names in enumerate(MONTH_NAMES, 1) if name in names), None)


def in_a_range(month: int, day: int, text: str) -> bool:
    """The day is in a range of more than two days the text says ("מ-1.8 עד 10.8",
    "24–26 בדצמבר")."""
    for d1, m1, name1, d2, m2, name2 in _RANGE.findall(text.lower()):
        last = _month_of(m2, name2)
        first = _month_of(m1, name1) or last
        if first is None or last is None:
            continue
        start, end, one = (first, int(d1)), (last, int(d2)), (month, day)
        if first == last and int(d2) - int(d1) in (0, 1):
            continue
        if (
            start <= one <= end
            if start <= end
            else first != last and (one >= start or one <= end)
        ):
            return True
    return False


def text_digits_shown(value: str, quote: str) -> bool:
    """Every run of digits in a piece of text a fact states (a policy's statement, an
    answer, a description, a name) is in the quote; a phone number is one run, and must
    be in the quote as one."""
    numbers = integers(quote)
    rest = value
    for phone in _PHONE.findall(value):
        if not phone_shown(phone, quote):
            return False
        rest = rest.replace(phone, " ")
    return all(int(n) in numbers for n in _DIGITS.findall(rest))


def structured_digits_shown(fields: Mapping[str, Any], quote: str) -> bool:
    """The numbers of the fields that are numbers (price, times, duration, phone) are in
    the quote, and a day said closed has a word of closing."""
    amount = fields.get("price_amount")
    if amount is not None:
        try:
            if Decimal(str(amount)) not in amounts(quote):
                return False
        except InvalidOperation:
            return False
    wanted = clocks(quote)
    for name in TIMES:
        value = fields.get(name)
        if value is not None:
            hour, _, minute = str(value).partition(":")
            if (int(hour), int(minute or 0)) not in wanted:
                return False
    minutes = fields.get("duration_minutes")
    if minutes is not None and int(minutes) not in durations(quote):
        return False
    phone = fields.get("phone")
    if phone is not None and not phone_shown(str(phone), quote):
        return False
    if fields.get("is_closed") is True:
        return any(word in quote for word in CLOSED_WORDS)
    return True
