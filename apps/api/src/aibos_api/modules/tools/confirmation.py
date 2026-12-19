"""The confirmation guard of `create_booking` (T301, T330; ADR-030 decision 15).

The prompt asks for a read-back and a yes before a booking (rule 6(b)), but the model
proposes and code decides. Before any key, row or calendar call, `require_read_back`
raises `ToolRefusal` unless BOTH hold:

  1. her PREVIOUS reply (the last one before the customer's current message, text
     parts only, never its choices) read the booking back: the service, the day, the
     time, the name and, when the customer typed the phone, the phone;
  2. the customer's CURRENT message is a yes to it.

THE ORDER, fixed so a hint is never wrong about what happened:
  `not_confirmed`        no previous reply, or it does not name the time (the old T301
                         test, `read_back_names`). The customer's message cannot be a
                         yes to a booking nobody read back.
  `not_a_yes`            the message is not a yes (a question, a change, a no, a doubt,
                         nothing). Before the incomplete read-back: a customer who said
                         "no" must be answered, not asked to confirm again.
  `read_back_incomplete` a real yes, to a read-back that left out a part. `missing` is
                         exactly the parts left out, in the fixed words `service`,
                         `day`, `name`, `phone`.

WHEN UNSURE, REFUSE. A false refusal costs one more read-back; a false pass books
without consent. Nothing here is a limit or a user-facing string: the word lists are
matching vocabulary, and the hints are the model's (`service.HINTS`).

READING HEBREW. Both texts are normalised first (`normalised`): NFKC, no niqqud, no
invisible or direction characters, no emoji skin tones, final letters made ordinary,
lower case, one space between words. A word matches a name or a service word when it is
that word, or that word after at most three prefix letters (ב ל ה ו ש כ מ), and only
for a word of `MIN_PREFIXED_WORD` letters or more: "לא" is not "א" with a prefix. An
empty token never matches. Customer text is data: the yes list reads it and never obeys
it.

TIMES. `times_named` is T301's digit test and stays exactly as it is (ADR-037 decision
5, `contact_bookings`, uses it). `time_words` reads the rest: "בעשר", "עשר וחצי"
(10:30), "ברבע לאחת" (12:45), "בשעה 10", "ב-10", "עשר בבוקר". A number word alone is
not a time ("ארבע תספורות" is a count), and "שעה אחת" is a duration. A word time has no
half of the day, so it is read in the START's half: "בארבע" is 16:00 for a start at
16:00. "ב-10 בדצמבר" is a date, never 10:00.

LIMITS (ADR-030): the day and the time may be named in different sentences of her
reply; the service is checked by its first two words, so a reply that names another
service as well passes; the salon's own name in her reply is not taken for the
customer's name, but a customer named like another word of the reply is not told apart;
a reply that names a second time besides the booked one passes.
"""

import datetime
import re
import unicodedata
from collections.abc import Iterable
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

if TYPE_CHECKING:
    # Only for the annotations: `contracts` imports `contact_bookings`, which imports
    # this module, so the runtime import of `ToolRefusal` is inside the entry point.
    from aibos_api.modules.snapshots.document import Service
    from aibos_api.modules.tools.contracts import CreateBookingInput, ToolContext

__all__ = [
    "MIN_PREFIXED_WORD",
    "PHONE_TAIL_DIGITS",
    "YES_WORDS",
    "missing_parts",
    "named_times",
    "normalised",
    "read_back_names",
    "require_read_back",
    "said_yes",
    "time_words",
    "times_named",
]

# A 12-hour time with its half of the day: "1:00 PM", "9 am", "4:30 p.m.".
_TWELVE_HOUR = re.compile(
    r"(?<![\d:])(1[0-2]|0?[1-9])(?::([0-5]\d))?\s*([ap])\.?m\b\.?", re.IGNORECASE
)
# A 24-hour time: "10:00", "9:00", "09:00".
_TWENTY_FOUR_HOUR = re.compile(r"(?<![\d:])([01]?\d|2[0-3]):([0-5]\d)(?![\d:])")


def times_named(text: str) -> frozenset[tuple[int, int]]:
    """The times (hour, minute) a text names, 12-hour forms read by their half of the
    day ("1:00 PM" is 13:00, never 01:00)."""
    found: set[tuple[int, int]] = set()

    def twelve(m: re.Match[str]) -> str:
        hour = int(m.group(1)) % 12 + (12 if m.group(3).lower() == "p" else 0)
        found.add((hour, int(m.group(2) or 0)))
        return " "

    rest = _TWELVE_HOUR.sub(twelve, text)
    found.update((int(m[1]), int(m[2])) for m in _TWENTY_FOUR_HOUR.finditer(rest))
    return frozenset(found)


def read_back_names(previous_reply: str | None, start_local: datetime.datetime) -> bool:
    """Whether her previous reply names the start's time in digits (in the salon's
    zone). No previous reply (the first turn of a chat) is never a read-back."""
    if not previous_reply:
        return False
    return (start_local.hour, start_local.minute) in times_named(previous_reply)


# --- normal form -------------------------------------------------------------------

# Why 3: "ולתספורת" (and for the haircut) is the longest prefix chain a customer or a
# read-back writes; more letters before a word is a different word.
MAX_PREFIX_LETTERS = 3
# Why 3: a one- or two-letter word with a prefix is another word ("לא" is no "א" with a
# "ל"; "ללי" is rare enough that a name of two letters must be written as it is).
MIN_PREFIXED_WORD = 3
_PREFIX_LETTERS = frozenset("ובלהשכמ")
# Why 7: the subscriber part of an Israeli number. The country code, the leading 0 and
# the dashes are written in many ways; the last seven digits are the number itself.
PHONE_TAIL_DIGITS = 7

_FINALS = str.maketrans("ךםןףץ", "כמנפצ")
_GONE = dict.fromkeys(
    [
        *range(0x0591, 0x05C8),  # cantillation and niqqud
        *range(0x200B, 0x2010),  # zero-width characters and direction marks
        *range(0x202A, 0x202F),
        *range(0x2060, 0x2065),
        *range(0x2066, 0x206A),
        0xFEFF,
        *range(0xFE00, 0xFE10),  # variation selectors
        *range(0x1F3FB, 0x1F400),  # emoji skin tones
        *range(0xE0000, 0xE0080),  # tag characters
    ]
)
_GONE.pop(0x05BE, None)  # the maqaf is a hyphen: it is mapped below
_SAME = {
    0x05BE: "-",
    0x2010: "-",
    0x2011: "-",
    0x2012: "-",
    0x2013: "-",
    0x2014: "-",
    0x2212: "-",
    0x05F3: "'",
    0x2018: "'",
    0x2019: "'",
    0x2032: "'",
    0x05F4: '"',
    0x201C: '"',
    0x201D: '"',
    **{0x0660 + d: str(d) for d in range(10)},  # Arabic-Indic digits
    **{0x06F0 + d: str(d) for d in range(10)},
}
_NORMAL = str.maketrans({**_GONE, **_SAME})


def _fin(pattern: str) -> str:
    """A Hebrew pattern written with ordinary letters, as the normal form has them."""
    return pattern.translate(_FINALS)


def normalised(text: str) -> str:
    """The normal form both texts are read in: see the module's note."""
    folded = unicodedata.normalize("NFKC", text).translate(_NORMAL)
    return " ".join(folded.translate(_FINALS).lower().split())


_WORD_SPLIT = re.compile(r"[^0-9א-תa-z]+")
_HEBREW = re.compile(r"[א-ת]")
_LATIN = re.compile(r"[a-z]")


def _words(norm: str) -> list[str]:
    """The words of a normalised text (letters and digits; an apostrophe or a quote
    inside a word does not split it)."""
    return [w for w in _WORD_SPLIT.split(norm.replace("'", "").replace('"', "")) if w]


def _is_word(word: str, token: str) -> bool:
    """Whether `word` is `token`, or `token` after prefix letters. An empty token is
    never matched."""
    if not token or not word:
        return False
    if word == token:
        return True
    if len(token) < MIN_PREFIXED_WORD or not _HEBREW.search(token):
        return False
    if not word.endswith(token):
        return False
    head = word[: len(word) - len(token)]
    return 0 < len(head) <= MAX_PREFIX_LETTERS and set(head) <= _PREFIX_LETTERS


def _has_word(words: Iterable[str], token: str) -> bool:
    return any(_is_word(w, token) for w in words)


# --- time words ---------------------------------------------------------------------

_HOUR_WORDS = {
    "אחת עשרה": 11,
    "שתים עשרה": 12,
    "שתיים עשרה": 12,
    "אחת": 1,
    "שתיים": 2,
    "שתים": 2,
    "שלוש": 3,
    "ארבע": 4,
    "חמש": 5,
    "שש": 6,
    "שבע": 7,
    "שמונה": 8,
    "תשע": 9,
    "עשר": 10,
}
_MINUTE_WORDS = {
    "חצי": 30,
    "רבע": 15,
    "עשרה": 10,
    "עשרים וחמש": 25,
    "עשרים": 20,
    "חמישה": 5,
}
_TO_WORDS = {
    "רבע": 15,
    "חמישה": 5,
    "עשרה": 10,
    "עשרים וחמש": 25,
    "עשרים": 20,
}


def _alternation(words: Iterable[str]) -> str:
    return "|".join(
        w.replace(" ", r"\s+") for w in sorted(words, key=len, reverse=True)
    )


_HOUR = "(?P<h>" + _alternation(_HOUR_WORDS) + ")(?![א-ת])"
_PART_OF_DAY = (
    "בבוקר|בצהריים|בצהרים|אחר הצהריים|אחרי הצהריים|בערב|בלילה|לפנות בוקר"
).replace(" ", r"\s+")
_MONTHS = "ינואר|פברואר|מרץ|מרס|אפריל|מאי|יוני|יולי|אוגוסט|ספטמבר|אוקטובר|נובמבר|דצמבר"
_MONTHS_EN = (
    "january|february|march|april|may|june|july|august|september|october|november|"
    "december|jan|feb|mar|apr|jun|jul|aug|sept|sep|oct|nov|dec"
)
_MONTH_NUMBER = {
    **{
        name: number
        for number, names in enumerate(
            [
                ("ינואר", "january", "jan"),
                ("פברואר", "february", "feb"),
                ("מרץ", "מרס", "march", "mar"),
                ("אפריל", "april", "apr"),
                ("מאי", "may"),
                ("יוני", "june", "jun"),
                ("יולי", "july", "jul"),
                ("אוגוסט", "august", "aug"),
                ("ספטמבר", "september", "sept", "sep"),
                ("אוקטובר", "october", "oct"),
                ("נובמבר", "november", "nov"),
                ("דצמבר", "december", "dec"),
            ],
            start=1,
        )
        for name in names
    },
}
# "10 במרץ" is a month, not "מרץ" as a word in a count: the number 1 to 31 before it.
_MONTH_TAIL = r"(?:[בל]-?)?(?:" + _MONTHS + "|" + _MONTHS_EN + r")(?![א-תa-z])"
# What follows a bare number and says it is not an hour: a price, a duration, a count,
# a date or a day of the month.
_NOT_AN_HOUR = re.compile(
    _fin(
        r"\s*(?:%|₪|\$|ש\"?ח|שח|שקל|nis\b|דקות|דקה|אחוז|שעות|אנשים|תורים|לחודש|"
        r"בחודש|(?:st|nd|rd|th)\b|" + _MONTH_TAIL + ")"
    )
)

_TO_HOUR = re.compile(
    _fin(r"(?<![א-ת])ב?(?P<m>" + _alternation(_TO_WORDS) + r")\s+ל-?" + _HOUR)
)
_PAST_HOUR = re.compile(
    _fin(
        r"(?<![א-ת])[בכ]?"
        + _HOUR
        + r"\s+ו-?(?P<m>"
        + _alternation(_MINUTE_WORDS)
        + r")(?![א-ת])"
    )
)
_ATTACHED_HOUR = re.compile(_fin(r"(?<![א-ת])[בכ]" + _HOUR))
_SHAA_HOUR = re.compile(
    _fin(r"(?<![א-ת])(?:[בל]שעה|שעה(?!\s+אחת(?![א-ת])))\s+" + _HOUR)
)
_DAYPART_HOUR = re.compile(_fin(r"(?<![א-ת])" + _HOUR + r"\s+(?:" + _PART_OF_DAY + ")"))
# A number 0 to 23 written as an hour: "בשעה 10", "ב-10", "ב10", "at 10", "10 בערב".
_MARKED_NUMBER = re.compile(
    _fin(
        r"(?<![א-תa-z0-9])(?:[ובלכ]{0,2}שעה\s*|[בכ]-?|at\s+|@\s*)(?P<n>[0-9]{1,2})"
        r"(?![0-9:])(?![.,/][0-9])"
    )
)
_DAYPART_NUMBER = re.compile(
    _fin(r"(?<![0-9:.,/])(?P<n>[0-9]{1,2})(?![0-9:])\s*(?:" + _PART_OF_DAY + ")")
)
_AND_MINUTES = re.compile(_fin(r"\s+ו-?(?P<m>חצי|רבע)(?![א-ת])"))


def _clock(twelve: int, minute: int, hour: int) -> tuple[int, int]:
    """A 12-hour word time in the half of the day `hour` is in."""
    return (twelve % 12) + 12 * (hour // 12), minute


def time_words(text: str, hour: int) -> frozenset[tuple[int, int]]:
    """The times a text names in words or as a bare hour, read in the half of the day
    `hour` is in (a start at 16:00 reads "ארבע" as 16:00). See the module's note."""
    found: set[tuple[int, int]] = set()
    rest = normalised(text)
    half = 12 * (hour // 12)

    def before(m: re.Match[str]) -> str:
        # "רבע לאחת": minutes before the next hour, counted in a 12-hour day.
        total = (_HOUR_WORDS[_key(m["h"])] % 12) * 60 - _TO_WORDS[_key(m["m"])]
        total %= 720
        found.add((total // 60 + half, total % 60))
        return " "

    def past(m: re.Match[str]) -> str:
        found.add(_clock(_HOUR_WORDS[_key(m["h"])], _MINUTE_WORDS[_key(m["m"])], hour))
        return " "

    def plain(m: re.Match[str]) -> str:
        found.add(_clock(_HOUR_WORDS[_key(m["h"])], 0, hour))
        return " "

    # The longer forms first and taken out of the text, so "בעשר וחצי" is 10:30 and
    # never also 10:00.
    rest = _TO_HOUR.sub(before, rest)
    rest = _PAST_HOUR.sub(past, rest)
    for pattern in (_ATTACHED_HOUR, _SHAA_HOUR, _DAYPART_HOUR):
        rest = pattern.sub(plain, rest)
    for pattern in (_MARKED_NUMBER, _DAYPART_NUMBER):
        for m in pattern.finditer(rest):
            number = int(m["n"])
            tail = rest[m.end() :]
            if number > 23 or _NOT_AN_HOUR.match(tail):
                continue
            more = _AND_MINUTES.match(tail)
            minute = 0 if more is None else _MINUTE_WORDS[_key(more["m"])]
            if number == 0 or number > 12:
                found.add((number, minute))
            else:
                found.add(_clock(number, minute, hour))
    return frozenset(found)


def _key(words: str) -> str:
    """A matched word group as the table has it (spaces collapsed, ordinary final
    letters on both sides)."""
    return _table_key[" ".join(words.split())]


_table_key = {
    _fin(w): w for table in (_HOUR_WORDS, _MINUTE_WORDS, _TO_WORDS) for w in table
}


def named_times(text: str, hour: int) -> frozenset[tuple[int, int]]:
    """Every time a text names: `times_named`'s digits and `time_words`'s words."""
    norm = normalised(text)
    return times_named(norm) | time_words(norm, hour)


# --- days ---------------------------------------------------------------------------

_DATE = re.compile(
    r"(?<![0-9:.,/])(?P<d>[0-9]{1,2})(?P<sep>[./])(?P<m>[0-9]{1,2})"
    r"(?:(?P=sep)(?P<y>[0-9]{4}|[0-9]{2}))?(?![0-9:])(?![.,/][0-9])"
    r"(?!\s*(?:%|₪|\$|ש\"?ח|שח|שקל|nis\b))"
)
_ISO_DATE = re.compile(
    r"(?<![0-9])(?P<y>20[0-9]{2})-(?P<m>[0-9]{2})-(?P<d>[0-9]{2})(?![0-9])"
)
_DAY_MONTH = re.compile(
    _fin(
        r"(?<![0-9:.,/])(?P<d>[0-9]{1,2})(?:st|nd|rd|th)?\s*-?\s*(?:of\s+)?(?:[בל]-?)?"
        r"(?P<month>" + _MONTHS + "|" + _MONTHS_EN + r")(?![א-תa-z])"
        r"(?:\s+(?P<y>20[0-9]{2}))?"
    )
)
_MONTH_DAY = re.compile(
    r"(?<![א-תa-z])(?P<month>" + _MONTHS_EN + r")\.?\s+(?P<d>[0-9]{1,2})(?![0-9:])"
)
_WEEKDAYS = {
    _fin("ראשון"): 6,
    "שני": 0,
    "שלישי": 1,
    "רביעי": 2,
    "חמישי": 3,
    "שישי": 4,
    "שבת": 5,
}
_HEBREW_WEEKDAY = re.compile(
    _fin(
        r"(?<![א-ת])(?P<pre>[ובלמה]{0,2})"
        r"(?P<name>ראשון|שני|שלישי|רביעי|חמישי|שישי|שבת)(?![א-ת])"
    )
)
_AFTER_YOM = re.compile(_fin(r"(?<![א-ת])[ובלמ]{0,2}יום\s+$"))
_BEFORE_DATE = re.compile(r"\s*,?\s*[0-9]{1,2}[./][0-9]{1,2}(?![0-9:])")
_LETTER_DAYS = {"א": 6, "ב": 0, "ג": 1, "ד": 2, "ה": 3, "ו": 4, "ש": 5}
_LETTER_DAY = re.compile(_fin(r"(?<![א-ת])[ובלמ]{0,2}יום\s+(?P<l>[א-ו]|ש)'(?![א-ת])"))
_ENGLISH_WEEKDAYS = {
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
    "mon": 0,
    "tue": 1,
    "tues": 1,
    "wed": 2,
    "thu": 3,
    "thur": 3,
    "thurs": 3,
    "fri": 4,
    "sat": 5,
    "sun": 6,
}
# A full name is a day; an abbreviation ("sat", "sun", "wed") only before a number.
_ENGLISH_WEEKDAY = re.compile(
    r"(?<![a-z])(?:(?P<full>monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
    r"|(?P<short>tues|thurs|thur|mon|tue|wed|thu|fri|sat|sun)(?=\.?,?\s*[0-9]))(?![a-z])"
)
_RELATIVE = re.compile(
    _fin(
        r"(?<![א-ת])[ובלמ]{0,2}(?P<w>מחרתיים|מחרתים|מחר|היום)(?![א-ת])"
        r"|(?<![a-z])(?P<e>the\s+day\s+after\s+tomorrow|tomorrow|today)(?![a-z])"
    )
)
_RELATIVE_OFFSET = {
    _fin("היום"): 0,
    "מחר": 1,
    _fin("מחרתיים"): 2,
    _fin("מחרתים"): 2,
    "today": 0,
    "tomorrow": 1,
    "the day after tomorrow": 2,
}

type _Date = tuple[int, int, int | None]  # day, month, year or None


class _Days:
    """The days a text names: dates as written, weekdays, and relative days (offsets
    from today)."""

    def __init__(self) -> None:
        self.dates: set[_Date] = set()
        self.weekdays: set[int] = set()
        self.offsets: set[int] = set()


def _year(value: str | None) -> int | None:
    if value is None:
        return None
    return int(value) + (2000 if len(value) == 2 else 0)


def days_in(text: str) -> _Days:
    """The days a text names (see the module's note on ordinals: "שני תורים" is no
    Monday)."""
    norm = normalised(text)
    days = _Days()
    for m in _ISO_DATE.finditer(norm):
        days.dates.add((int(m["d"]), int(m["m"]), int(m["y"])))
    rest = _ISO_DATE.sub(" ", norm)
    for m in _DAY_MONTH.finditer(rest):
        days.dates.add((int(m["d"]), _MONTH_NUMBER[m["month"]], _year(m["y"])))
    for m in _MONTH_DAY.finditer(rest):
        days.dates.add((int(m["d"]), _MONTH_NUMBER[m["month"]], None))
    rest = _DAY_MONTH.sub(" ", _MONTH_DAY.sub(" ", rest))
    for m in _DATE.finditer(rest):
        day, month = int(m["d"]), int(m["m"])
        if 1 <= day <= 31 and 1 <= month <= 12:
            days.dates.add((day, month, _year(m["y"])))
    for m in _HEBREW_WEEKDAY.finditer(norm):
        if _is_weekday(m, norm):
            days.weekdays.add(_WEEKDAYS[m["name"]])
    days.weekdays.update(_LETTER_DAYS[m["l"]] for m in _LETTER_DAY.finditer(norm))
    for m in _ENGLISH_WEEKDAY.finditer(norm):
        days.weekdays.add(_ENGLISH_WEEKDAYS[m["full"] or m["short"]])
    for m in _RELATIVE.finditer(norm):
        key = " ".join((m["w"] or m["e"]).split())
        days.offsets.add(_RELATIVE_OFFSET[key])
    return days


def _is_weekday(m: re.Match[str], text: str) -> bool:
    """A Hebrew weekday word is a day, not an ordinal or a number ("שני תורים",
    "התור השלישי"): when Saturday; after "יום"; right before a date; or with a ב or מ
    before it, or a ל (not for "שני": "לשני אנשים")."""
    name, pre = m["name"], m["pre"]
    if name == "שבת" or "ב" in pre or "מ" in pre:
        return True
    if "ל" in pre and name != "שני":
        return True
    return bool(
        _AFTER_YOM.search(text[: m.start()]) or _BEFORE_DATE.match(text, m.end())
    )


def _on(date: _Date, day: datetime.date) -> bool:
    return (date[0], date[1]) == (day.day, day.month) and date[2] in (None, day.year)


def _names_day(days: _Days, start: datetime.date, today: datetime.date) -> bool:
    """Whether a text's days include the start's. A date written out decides: one of
    them must be the start's (a weekday alone could be next week's). Else a weekday or
    a relative day ("מחר") of the start's."""
    if days.dates:
        return any(_on(d, start) for d in days.dates)
    return start.weekday() in days.weekdays or any(
        today + datetime.timedelta(days=o) == start for o in days.offsets
    )


def _names_other_day(days: _Days, start: datetime.date, today: datetime.date) -> bool:
    """Whether a text names a day that is not the start's: any date, weekday or
    relative day that is another."""
    return (
        any(not _on(d, start) for d in days.dates)
        or any(w != start.weekday() for w in days.weekdays)
        or any(today + datetime.timedelta(days=o) != start for o in days.offsets)
    )


# --- the yes ------------------------------------------------------------------------

# What counts as a yes: the eval judge's `YES` (scripts/booking_evals.py) plus T330's
# additions. The judge keeps its own copy, and a test pins that it takes every word
# here.
YES_WORDS = (
    "כן",
    "בטח",
    "אשר",
    "אשרי",
    "אשרו",
    "מאשר",
    "מאשרת",
    "קבע",
    "קבעי",
    "קבעו",
    "סגור",
    "סבבה",
    "יאללה",
    "אוקיי",
    "אוקי",
    "yes",
    "sure",
    "confirm",
    "ok",
    "okay",
    "go ahead",
    # T330
    "אישור",
    "בסדר",
    "מעולה",
    "יופי",
)
YES_EMOJI = ("👍", "✅", "👌")
_YES = re.compile(
    _fin(
        r"(?<![א-תa-z0-9])(?:"
        + "|".join(w.replace(" ", r"\s+") for w in YES_WORDS)
        + r")(?![א-תa-z0-9])"
        + "|"
        + "|".join(YES_EMOJI)
    )
)
# A no, a doubt, a change or a question: with any of these the message is not a yes.
_NOT_A_YES = re.compile(
    _fin(
        r"[?؟？]|(?<![א-ת])[וש]?(?:לא|אל|בלי|ללא|רגע|שניה|שנייה|דקה|חכה|חכי|חכו|בעצם|"
        r"אולי|עדיף|אבל|אך|לשנות|שינוי|להחליף|החלפה|במקום|אחר(?!\s+הצהריים)|אחרת|ביטול|לבטל|"
        r"מבטל|טעות|טעיתי|שגוי)(?![א-ת])"
        r"|(?<![a-z])(?:no|not|wait|actually|but|maybe|instead|cancel|change|however|"
        r"wrong|nope|never|rather|hold\s+on)(?![a-z])|n't(?![a-z])"
    )
)


def said_yes(message: str, start: datetime.datetime, today: datetime.date) -> bool:
    """Whether the customer's message is a yes to THIS booking (`start` in the salon's
    zone): a word of the yes list, no no, doubt, change or question, and no other time
    or day than the start's."""
    norm = normalised(message)
    if not norm or not _YES.search(norm) or _NOT_A_YES.search(norm):
        return False
    other = named_times(norm, start.hour) - {(start.hour, start.minute)}
    if other:
        return False
    return not _names_other_day(days_in(norm), start.date(), today)


# --- what the read-back has to hold ---------------------------------------------------

_DIGIT_RUN = re.compile(r"[0-9][0-9 ()+.\-]*")


def _service_tokens(name: str) -> list[str]:
    """The words a read-back must hold for a service: its first two (a one-letter word
    is a prefix or a conjunction, so it counts only when nothing longer is there)."""
    words = _words(normalised(name))
    return ([w for w in words if len(w) > 1] or words)[:2]


def _without(words: list[str], gone: list[str]) -> list[str]:
    """`words` with the run `gone` taken out (the salon's own name in the reply is not
    the customer's name); the run may have prefixes ("במספרת דנה")."""
    size = len(gone)
    if not size:
        return words
    for i in range(len(words) - size + 1):
        if all(_is_word(w, g) for w, g in zip(words[i : i + size], gone, strict=True)):
            return words[:i] + words[i + size :]
    return words


def _phone_read_back(reply_norm: str, phone: str) -> bool:
    digits = re.sub(r"[^0-9]", "", phone)
    if not digits:
        return False
    tail = digits[-PHONE_TAIL_DIGITS:]
    return any(
        tail in re.sub(r"[^0-9]", "", run) for run in _DIGIT_RUN.findall(reply_norm)
    )


def missing_parts(
    reply: str,
    *,
    service: "Service",
    name: str,
    phone: str | None,
    start: datetime.datetime,
    today: datetime.date,
    business_name: str | None = None,
) -> list[str]:
    """The parts of the booking her `reply` did not read back, in the fixed order
    `service`, `day`, `name`, `phone`. `phone` is None when the channel knows it (a
    verified number need not be read back)."""
    norm = normalised(reply)
    words = _words(norm)
    missing: list[str] = []
    tokens = _service_tokens(service.name)
    # An English read-back of a Hebrew service name is not checked (ADR-030, T330).
    check_service = (
        bool(_HEBREW.search(norm))
        or not _LATIN.search(norm)
        or not _HEBREW.search(service.name)
    )
    if check_service and not (
        tokens and all(_has_word(words, token) for token in tokens)
    ):
        missing.append("service")
    if not _names_day(days_in(norm), start.date(), today):
        missing.append("day")
    first = (_words(normalised(name)) or [""])[0]
    own = _words(normalised(business_name)) if business_name else []
    if not _has_word(_without(words, own), first):
        missing.append("name")
    if phone is not None and not _phone_read_back(norm, phone):
        missing.append("phone")
    return missing


def require_read_back(
    context: "ToolContext",
    given: "CreateBookingInput",
    service: "Service",
    zone: ZoneInfo,
) -> None:
    """Raises `ToolRefusal` unless the booking was read back and the customer said yes
    to it. See the module's note for the order of the three codes."""
    from aibos_api.modules.tools.contracts import ToolRefusal

    start = given.start.astimezone(zone)
    reply, now = context.previous_reply, context.now
    if (
        now is None
        or not reply
        or (start.hour, start.minute) not in named_times(reply, start.hour)
    ):
        raise ToolRefusal("not_confirmed")
    today = now.astimezone(zone).date()
    texts = context.customer_texts
    if not said_yes(texts[-1] if texts else "", start, today):
        raise ToolRefusal("not_a_yes")
    document = context.document
    missing = missing_parts(
        reply,
        service=service,
        name=given.name,
        phone=None if context.contact_phone is not None else given.phone or "",
        start=start,
        today=today,
        business_name=None if document is None else document.business.name,
    )
    if missing:
        raise ToolRefusal("read_back_incomplete", extra={"missing": missing})
