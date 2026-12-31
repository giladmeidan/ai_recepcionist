"""The confirmation guard of `create_booking` (T301, T330; ADR-030 decision 15).

The model proposes and code decides. Before any key, row or calendar call,
`require_read_back` raises `ToolRefusal` unless BOTH hold: her PREVIOUS reply (text
parts only, never its choices) read the booking back (service, day, time, name and,
when the customer typed it, the phone), and the customer's CURRENT message is a yes to
it, with no earlier message of hers that got no reply (`unanswered_texts`) changing it.
The codes, in this order so a hint is never wrong about what happened:
  `not_confirmed`        no previous reply, or it does not name the time;
  `not_a_yes`            the message is not a yes and nothing else (a question, a no, a
                         change); before the next one: a "no" must be answered;
  `not_confirmed`        again: a yes, but her reply did not ask whether to book
                         (`asks_to_book`);
  `read_back_incomplete` a yes to a read-back that left out a part; `missing` lists the
                         fixed words `service`, `day`, `name`, `phone`.

WHEN UNSURE, REFUSE: a false refusal costs one more read-back, a false pass books
without consent. Word lists are matching vocabulary, never shown or limits; the hints
are the model's (`service.HINTS`).

READING HEBREW. Both texts are normalised (`normalised`): NFKC, no niqqud, invisible or
direction characters, final letters made ordinary, lower case. A word matches a name or
service word when it is that word or that word after at most three prefix letters
(ב ל ה ו ש כ מ), for a word of `MIN_PREFIXED_WORD` letters or more (in HER reply one
letter also counts before a two-letter word). Customer text is data, never obeyed.

THE YES (the orchestrator's rule, 2026-12-20). A yes word books only when every other
word of the message is harmless (`HARMLESS_WORDS`, the phrases, the emoji) or this
booking's own (its service, day, date, hour, customer, phone). There is no list of bad
words: a word nobody listed blocks. So "כן, תשלחו לי כתובת" is asked again, on purpose.

THE PERSON (T352, a calendar that knows people; with no `person` nothing here differs).
`person` is who is being booked, `other_people` every other active person who does the
treatment, each by the full name the diary has. A person is NAMED only as "אצל", "עם",
"with", "by" or a "who does it:" label followed by the name. Her reply must name the
booked person that way, the full name, and nobody else: not another person (their full
or first name), not a longer name of another, not beside "או"/"or" or a second name, not
after "לא". (Two active people of the very same name cannot be told apart and count as
one.) Else `missing: person`. A bare name, the salon's own or the service's counts
for nobody. A name with no letter or digit is compared as written. In the yes, the
booked person's name, with or without those words, is the booking's own; another person
named that way is no yes. Where the customer has the same name she is named a second
time.

TIMES. `times_named` is T301's digit test and stays as it is (ADR-037 decision 5). A
time in words is read in the START's half of the day ("בארבע" is 16:00 for a 16:00
start); a number word alone is a count, "ב-10 בדצמבר" a date. The customer's message is
read strictly: what is this booking's own is taken out, and any number, half, quarter or
hour word left refuses.

LIMITS (ADR-030): a reply that also names another service or a second time passes; the
service is checked by its first two words; a customer named like another word of her
reply is not told apart.
"""

import datetime
import html
import re
import unicodedata
import uuid
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from functools import cached_property
from typing import TYPE_CHECKING, NamedTuple
from zoneinfo import ZoneInfo

if TYPE_CHECKING:
    # Only for the annotations: `contracts` imports `contact_bookings`, which imports
    # this module, so the runtime import of `ToolRefusal` is inside the entry point.
    from aibos_api.modules.snapshots.document import Service
    from aibos_api.modules.tools.contracts import (
        CreateBookingInput,
        LookedTime,
        ToolContext,
    )

__all__ = [
    "HARMLESS_WORDS",
    "MIN_PREFIXED_WORD",
    "PHONE_TAIL_DIGITS",
    "YES_EMOJI",
    "YES_WORDS",
    "asks_to_book",
    "missing_parts",
    "named_times",
    "normalised",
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


# --- normal form -------------------------------------------------------------------

# Why 3: "ולתספורת" (and for the haircut) is the longest prefix chain a customer or a
# read-back writes; more letters before a word is a different word.
MAX_PREFIX_LETTERS = 3
# Why 3: "לא" is no "א" with a "ל"; in HER reply one letter before a two-letter word
# counts ("לטל").
MIN_PREFIXED_WORD = 3
_PREFIX_LETTERS = frozenset("ובלהשכמ")
# Why 7: the subscriber part of an Israeli number. The country code, the leading 0 and
# the dashes are written in many ways; the last seven digits are the number itself.
PHONE_TAIL_DIGITS = 7
# Why 7: from the 7th day on a weekday alone is next week's too.
WEEKDAY_ALONE_DAYS = 7

_FINALS = str.maketrans("ךםןףץ", "כמנפצ")
_GONE = dict.fromkeys(
    [
        *range(0x0591, 0x05C8),  # cantillation and niqqud
        *range(0x200B, 0x2010),  # zero-width characters and direction marks
        *range(0x202A, 0x202F),
        *range(0x2060, 0x2065),
        *range(0x2066, 0x206A),
        0xFEFF,
        *range(0x064B, 0x0660),  # Arabic marks and the tatweel
        0x0640,
        0x0670,
        *range(0xFE00, 0xFE10),  # variation selectors
        *range(0x1F3FB, 0x1F400),  # emoji skin tones
        *range(0xE0000, 0xE0080),  # tag characters
    ]
)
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


def _w(text: str, sep: str | None = None) -> tuple[str, ...]:
    """Words written in one string."""
    return tuple(text.split(sep))


def _fin(pattern: str) -> str:
    """A Hebrew pattern written with ordinary letters, as the normal form has them."""
    return pattern.translate(_FINALS)


NFKC_GROWTH = 4  # the widest everyday character ("…") becomes three


def normalised(text: str) -> str:
    """The normal form both texts are read in: see the module's note."""
    # NFKC can make 18 characters of one ("…" is three), so what is read has a ceiling.
    # A text past it was not read to its end: the "?" makes it no yes.
    folded = unicodedata.normalize("NFKC", text)
    if len(folded) > NFKC_GROWTH * len(text):
        folded = folded[: NFKC_GROWTH * len(text)] + " ?"
    folded = folded.translate(_NORMAL)
    return " ".join(folded.translate(_FINALS).lower().split())


_WORD_SPLIT = re.compile(r"[\W_]+")  # a word is Unicode letters and digits
_HEBREW = re.compile(r"[א-ת]")
_LATIN_LETTER = re.compile(r"[a-z]")


def _words(norm: str) -> list[str]:
    """The words of a normalised text (letters and digits of any script; an apostrophe
    or a quote inside a word does not split it)."""
    return [w for w in _WORD_SPLIT.split(norm.replace("'", "").replace('"', "")) if w]


def _is_word(word: str, token: str, *, reply: bool = False) -> bool:
    """Whether `word` is `token`, or `token` after prefix letters. An empty token is
    never matched. In HER reply one prefix letter also counts before a two-letter token
    ("לפן", "לטל"); the customer's text keeps the strict rule."""
    if not token or not word:
        return False
    if word == token:
        return True
    if not word.endswith(token) or not _HEBREW.search(token):
        return False
    head = word[: len(word) - len(token)]
    if len(token) < MIN_PREFIXED_WORD and not (reply and len(head) == 1):
        return False
    return 0 < len(head) <= MAX_PREFIX_LETTERS and set(head) <= _PREFIX_LETTERS


def _stems(word: str) -> Iterator[str]:
    """The word and what is left of it after one to three prefix letters (the
    forms `_is_word` matches against a token of a longer word)."""
    yield word
    for k in range(1, MAX_PREFIX_LETTERS + 1):
        if len(word) - k < MIN_PREFIXED_WORD or not set(word[:k]) <= _PREFIX_LETTERS:
            return
        if _HEBREW.search(word[k:]):
            yield word[k:]


def _has_word(words: Iterable[str], token: str, *, reply: bool = False) -> bool:
    return any(_is_word(w, token, reply=reply) for w in words)


# --- time words ---------------------------------------------------------------------

_HOUR_WORDS = {
    word: hour
    for words, hour in (
        ("אחת עשרה|אחד עשר", 11),
        ("שתים עשרה|שתיים עשרה|שנים עשר|שניים עשר", 12),
        ("אחת", 1),
        ("שתיים|שתים", 2),
        ("שלוש", 3),
        ("ארבע", 4),
        ("חמש", 5),
        ("שש", 6),
        ("שבע", 7),
        ("שמונה", 8),
        ("תשע", 9),
        ("עשר", 10),
    )
    for word in _w(words, "|")
}
_MINUTE_WORDS = {
    "חצי": 30,
    "רבע": 15,
    "עשרה": 10,
    "עשרים וחמש": 25,
    "עשרים": 20,
    "חמישה": 5,
}
_TO_WORDS = {w: m for w, m in _MINUTE_WORDS.items() if w != "חצי"}
_EN_HOURS = {
    word: hour
    for hour, word in enumerate(
        _w("one two three four five six seven eight nine ten eleven twelve"), 1
    )
}


def _alternation(words: Iterable[str]) -> str:
    return "|".join(
        w.replace(" ", r"\s+") for w in sorted(words, key=len, reverse=True)
    )


_HOUR = "(?P<h>" + _alternation(_HOUR_WORDS) + ")(?![א-ת])"
_PART_OF_DAY = (
    "בבוקר|בצהריים|בצהרים|אחר הצהריים|אחרי הצהריים|בערב|בלילה|לפנות בוקר"
).replace(" ", r"\s+")
_MONTH_NUMBER = {
    name: number
    for number, names in enumerate(
        (
            "ינואר january jan",
            "פברואר february feb",
            "מרץ מרס march mar",
            "אפריל april apr",
            "מאי may",
            "יוני june jun",
            "יולי july jul",
            "אוגוסט august aug",
            "ספטמבר september sept sep",
            "אוקטובר october oct",
            "נובמבר november nov",
            "דצמבר december dec",
        ),
        1,
    )
    for name in _w(names)
}
_MONTHS = "|".join(n for n in _MONTH_NUMBER if not n.isascii())
_MONTHS_EN = "|".join(
    sorted((n for n in _MONTH_NUMBER if n.isascii()), key=len, reverse=True)
)
_MONTH_TAIL = r"(?:[בל]-?)?(?:" + _MONTHS + "|" + _MONTHS_EN + r")(?![א-תa-z])"
# What after a bare number says it is no hour: a price, a duration, a count, a date.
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
_NUM = _fin(
    r"(?P<n>[0-9]{1,2})(?![0-9:])(?![.,/][0-9])(?:\s+ו-?(?P<m>חצי|רבע)(?![א-ת]))?"
)
_MARKED_NUMBER = re.compile(
    _fin(r"(?<![א-תa-z0-9])(?:[ובלכ]{0,2}שעה\s*|[בכ]-?|at\s+|@\s*)") + _NUM
)
_DAYPART_NUMBER = re.compile(
    _fin(r"(?<![0-9:.,/])(?P<n>[0-9]{1,2})(?![0-9:])\s*(?:" + _PART_OF_DAY + ")")
)
# A customer's message is read more loosely than her reply (`loose`): a bare number or
# hour word, with or without a ל or ב, a time written "10.30" and an English hour word
# are all a time she may be asking for.
_BARE_NUMBER = re.compile(r"(?<![0-9:.,/])" + _NUM)
_BARE_HOUR_WORD = re.compile(_fin(r"(?<![א-ת])[ובלכ]{0,2}" + _HOUR))
_DOTTED = re.compile(
    r"(?<![0-9:.,/])(?P<n>[0-9]{1,2})\.(?P<mi>[0-5][0-9])(?![0-9:.,/])"
)
# "one" is a word of its own ("that one"): an hour only after "at", "by", "to"...
_EN_HOUR = re.compile(
    r"(?<![a-z])(?:(?P<h>"
    + "|".join(w for w in _EN_HOURS if w != "one")
    + r")|(?:at|by|around|past|to)\s+(?P<h1>one))(?![a-z])"
)


def _clock(twelve: int, minute: int, hour: int) -> tuple[int, int]:
    """A 12-hour word time in the half of the day `hour` is in."""
    return (twelve % 12) + 12 * (hour // 12), minute


def _read_times(
    norm: str, hour: int, loose: bool = False
) -> tuple[frozenset[tuple[int, int]], str]:
    """The times a normalised text names in words or as a bare hour, read in the half of
    the day `hour` is in, and the text with the words that named them taken out."""
    found: set[tuple[int, int]] = set()
    rest = norm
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

    def number(m: re.Match[str]) -> str:
        n = int(m["n"])
        if n > 23 or _NOT_AN_HOUR.match(m.string, m.end("n")):
            return m[0]  # a price, a duration, a date: not an hour
        more = m.groupdict().get("m")
        minute = int(m["mi"]) if "mi" in m.groupdict() else 0
        if more is not None:
            minute = _MINUTE_WORDS[_key(more)]
        found.add((n, minute) if n == 0 or n > 12 else _clock(n, minute, hour))
        return " "

    def english(m: re.Match[str]) -> str:
        found.add(_clock(_EN_HOURS[m["h"] or m["h1"]], 0, hour))
        return " "

    # The longer forms first and taken out of the text, so "בעשר וחצי" is 10:30 and
    # never also 10:00.
    rest = _TO_HOUR.sub(before, rest)
    rest = _PAST_HOUR.sub(past, rest)
    for pattern in (_ATTACHED_HOUR, _SHAA_HOUR, _DAYPART_HOUR):
        rest = pattern.sub(plain, rest)
    if loose:
        rest = _DOTTED.sub(number, rest)
    for pattern in (_MARKED_NUMBER, _DAYPART_NUMBER):
        rest = pattern.sub(number, rest)
    if loose:
        rest = _BARE_NUMBER.sub(number, rest)
        rest = _BARE_HOUR_WORD.sub(plain, rest)
        rest = _EN_HOUR.sub(english, rest)
    return frozenset(found), rest


def time_words(text: str, hour: int) -> frozenset[tuple[int, int]]:
    """The times a text names in words or as a bare hour, read in the half of the day
    `hour` is in (a start at 16:00 reads "ארבע" as 16:00). See the module's note."""
    return _read_times(normalised(text), hour)[0]


def _key(words: str) -> str:
    """A matched word group as the table has it (spaces collapsed, ordinary final
    letters on both sides)."""
    return _table_key[" ".join(words.split())]


_table_key = {
    _fin(w): w for table in (_HOUR_WORDS, _MINUTE_WORDS, _TO_WORDS) for w in table
}


_TIME_THEN_PART = re.compile(
    _fin(
        r"(?<![0-9:.,/])[0-9]{1,2}(?::[0-9]{2})?\s*(?P<p>" + _PART_OF_DAY + ")"
        r"|(?<![א-ת])[בכ]?" + _HOUR + r"\s+(?P<q>" + _PART_OF_DAY + ")"
    )
)


def named_times(text: str, hour: int) -> frozenset[tuple[int, int]]:
    """Every time a text names: `times_named`'s digits and `time_words`'s words. A time
    with a part of the day beside it that cannot be the start's ("ב-8 בערב" for 08:00)
    is no time of the start."""

    def fits(m: re.Match[str]) -> str:
        parts = _parts_of_day(m["p"] or m["q"])
        return m[0] if all(_fits(p, hour) for p in parts) else " "

    norm = _TIME_THEN_PART.sub(fits, normalised(text))
    return times_named(norm) | time_words(norm, hour)


_RUN = re.compile(r"[0-9][0-9 ()+.\-]*")
# What an explained time, date or phone may not leave: a number, a half, a quarter.
_STRAY = re.compile(
    _fin(
        r"\d|(?<![א-ת])[ובלכמש]{0,2}(?:רבע|חצי|עשרים|שלושים|ארבעים|חמישים|דקות|דקה)(?![א-ת])"
        r"|(?<![a-z])(?:half|quarter|thirty|fifteen|forty|twenty|fifty)(?![a-z])"
    )
)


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
    _fin(name): number
    for number, name in enumerate(_w("שני שלישי רביעי חמישי שישי שבת ראשון"))
}
_HEBREW_WEEKDAY = re.compile(
    _fin(
        r"(?<![א-ת])(?P<pre>[ובלמה]{0,2})(?P<name>"
        + "|".join(_WEEKDAYS)
        + r")(?![א-ת])"
    )
)
_YOM_WINDOW = 12  # "ובליום " is the longest thing _AFTER_YOM looks for
_AFTER_YOM = re.compile(_fin(r"(?<![א-ת])[ובלמ]{0,2}יום\s+$"))
_BEFORE_DATE = re.compile(r"\s*,?\s*[0-9]{1,2}[./][0-9]{1,2}(?![0-9:])")
_LETTER_DAYS = {"א": 6, "ב": 0, "ג": 1, "ד": 2, "ה": 3, "ו": 4, "ש": 5}
_LETTER_DAY = re.compile(
    _fin(r"(?<![א-ת])[ובלמ]{0,2}יום\s+(?P<l>[א-ו]|ש)(?:'|(?![א-ת\-]))")
)
_ENGLISH_WEEKDAYS = {
    **{
        d: i
        for i, d in enumerate(
            _w("monday tuesday wednesday thursday friday saturday sunday")
        )
    },
    **{d: i for i, d in enumerate(_w("mon tue wed thu fri sat sun"))},
    "tues": 1,
    "thur": 3,
    "thurs": 3,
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
    **{_fin(w): n for w, n in (("היום", 0), ("מחר", 1), ("מחרתיים", 2), ("מחרתים", 2))},
    "today": 0,
    "tomorrow": 1,
    "the day after tomorrow": 2,
}

type _Date = tuple[int, int, int | None]  # day, month, year or None


@dataclass
class _Days:
    """The days a text names: dates, weekdays, relative days (offsets from today)."""

    dates: set[_Date] = field(default_factory=set)
    weekdays: set[int] = field(default_factory=set)
    offsets: set[int] = field(default_factory=set)


def _year(value: str | None) -> int | None:
    return None if value is None else int(value) + (2000 if len(value) == 2 else 0)


# A greeting is no part of the day, no weekday and no wish for another time.
_GREETING = re.compile(
    _fin(
        r"(?<![א-ת])ו?(?:בוקר|ערב|לילה|צהריים|צהרים|שבוע|חודש|חג|שבת)\s+"
        r"(?:טוב|טובים|שלום|שמח|נעים|נפלא|אור)(?![א-ת])(?!\s+(?:לי|לנו|יותר))"
        r"|(?<![a-z])(?:good\s+(?:morning|afternoon|evening|night|day)"
        r"|have\s+a\s+(?:(?:great|good|nice|lovely|wonderful|beautiful|fantastic|amazing)\s+)?"
        r"(?:day|week|weekend|evening|night|morning))(?![a-z])"
    )
)
# Phrases that are harmless as a whole, though a word of theirs alone is not listed: "לא
# במקום" says the booking stays (an additional one), "ללא בעיה" is "no problem".
_HARMLESS_PHRASES = re.compile(
    _fin(
        r"(?<![א-ת])(?:לא\s+במקום(?:\s+התור)?(?:\s+ה(?:קודם|ראשון))?|"
        r"(?:אין|[לב]לא|בלי)\s+(?:שום\s+)?(?:בעיה|ספק)|למה\s+לא|סוף\s+סוף|"
        r"בעזרת\s+השם|שנה\s+טובה|איזה\s+(?:כיף|יופי)|"
        r"(?:ה?תור\s+)?(?<!יום\s)(?<!שעה\s)נוסף|"
        r"נראה\s+(?:לי|טוב|מצוין|מעולה|נהדר|יפה|בסדר|מושלם|אחלה))(?![א-ת])"
        r"|(?<![a-z])(?:i(?:'?m|\s+am)\s+(?:happy|glad|sure)|additional(?!\s+(?:day|time))|"
        r"not\s+instead|no\s+(?:problem|worries)|why\s+not|"
        r"can'?t\s+wait(?:\s+to\s+see\s+you)?|i(?:'?ll|\s+will)\s+be\s+there|"
        r"(?:i(?:'?ll|\s+will)\s+)?see\s+you(?:\s+(?:all|guys))?(?:\s+(?:there|then|soon))?|"
        r"looking\s+forward(?:\s+to\s+(?:it|seeing\s+you))?)(?![a-z])"
    )
)


def days_in(text: str, *, strict: bool = False) -> _Days:
    """The days a text names (see the module's note on ordinals: "שני תורים" is no
    Monday). `strict` reads a customer's message: every Hebrew weekday word is a day,
    "שני" and "לשלישי" included. "שבת שלום" is a greeting, never Saturday."""
    norm = _GREETING.sub(" ", normalised(text))
    days = _Days()
    for m in _ISO_DATE.finditer(norm):
        days.dates.add((int(m["d"]), int(m["m"]), int(m["y"])))
    rest = _ISO_DATE.sub(" ", norm)
    for pattern in (_DAY_MONTH, _MONTH_DAY):
        for m in pattern.finditer(rest):
            year = _year(m.groupdict().get("y"))
            days.dates.add((int(m["d"]), _MONTH_NUMBER[m["month"]], year))
    rest = _DAY_MONTH.sub(" ", _MONTH_DAY.sub(" ", rest))
    for m in _DATE.finditer(rest):
        day, month = int(m["d"]), int(m["m"])
        if 1 <= day <= 31 and 1 <= month <= 12:
            days.dates.add((day, month, _year(m["y"])))
    for m in _HEBREW_WEEKDAY.finditer(norm):
        if strict or _is_weekday(m, norm):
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
    before = text[max(0, m.start() - _YOM_WINDOW) : m.start()]
    return bool(_AFTER_YOM.search(before) or _BEFORE_DATE.match(text, m.end()))


def _on(date: _Date, day: datetime.date) -> bool:
    return (date[0], date[1]) == (day.day, day.month) and date[2] in (None, day.year)


def _names_day(days: _Days, start: datetime.date, today: datetime.date) -> bool:
    """Whether a text's days include the start's. A date written out decides: one of
    them must be the start's. Else a relative day ("מחר") of the start's, or a weekday
    alone when the start is within a week (a weekday alone could be next week's)."""
    if days.dates:
        return any(_on(d, start) for d in days.dates)
    soon = 0 <= (start - today).days < WEEKDAY_ALONE_DAYS
    return (soon and start.weekday() in days.weekdays) or any(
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

# What counts as a yes. The judge (scripts/booking_evals.py) keeps its own copy; a test
# pins that it takes every word here and none more.
YES_WORDS = (
    *_w("כן בטח אשר אשרי אשרו מאשר מאשרת קבע קבעי קבעו סגור סבבה יאללה אוקיי אוקי"),
    *_w("yes sure confirm ok okay אישור בסדר מעולה יופי"),
    # the owner's, 2026-12-19
    *_w("נכון מושלם מצוין אחלה בהחלט לאשר yeah yep perfect correct"),
    "go ahead",
    "book it",
    *_w("תקבע תקבעי תקבעו מתאים"),
)
YES_EMOJI = ("👍", "✅", "👌")
_YES = re.compile(
    _fin(
        r"(?<![א-תa-z0-9])(?:"
        + "|".join(w.replace(" ", r"\s+") for w in YES_WORDS)
        + r")(?![א-תa-z0-9])"
        # "please correct my name" asks for a correction
        + r"(?<!please\scorrect)(?!(?<=correct)\s+(?:my|the|it|this|that|name)\b)"
        + "|"
        + "|".join(YES_EMOJI)
    )
)
# The words that may stand beside a yes. Add a word only when it can NEVER ask for
# something else, refuse, doubt, name a time or name another person, next to any other
# word here. Matching vocabulary, not a limit.
HARMLESS_WORDS = (
    # thanks, greetings, politeness
    *_w("תודה תודות רבה המון מאוד מראש בבקשה היי הי שלום ביי להתראות נתראה ניפגש"),
    *_w("על העזרה השירות הסבלנות המענה המהיר היחס מותק אלופה אלוף מהממת מקסימה"),
    # an agreement said again
    *_w("לקבוע תאשר תאשרי תאשרו מאשרים מסכים מסכימה סגרנו סגורה סופי ברור כמובן"),
    *_w("לגמרי ממש בדיוק בטוח גמור קדימה אפשר רוצה רוצים מעוניינת אשמח נשמח בשמחה"),
    *_w("בכיף כיף טוב טובים נהדר נהדרת נפלא מדהים מצוינת וואו וואלה נשמע מתאימה"),
    *_w("מחכה מחכים מחכות כבר לראות אתכם אגיע נגיע אבוא נבוא אהיה נהיה"),
    # the booking and its details
    *_w("אני אנחנו אתם אתן לי לנו לך לכם שלי שלנו אותי את זה זו זאת הזה הזו הזאת הוא"),
    *_w("התור תור בנוסף גם עם אז כל הכל הכול הפרטים פרטים נכונים נכונה מדויק"),
    *_w("שם שמי השם קוראים הטלפון טלפון המספר מספר התאריך המועד תרשום תרשמי תרשמו"),
    # English
    *_w("please thanks thank thx you so much very many great good nice lovely cool"),
    *_w("awesome amazing fantastic wonderful excellent super hi hello hey bye cheers"),
    *_w("sounds looks works right exactly absolutely definitely certainly totally of"),
    *_w(
        "course deal agreed confirmed happy glad all everything that thats this it its"
    ),
    *_w("is a an the and i me my for to with on lets do then there book"),
    *_w("booking appointment day time name phone number details"),
)
_HARMLESS = frozenset(map(normalised, HARMLESS_WORDS))
HARMLESS_EMOJI = frozenset(
    "👍✅👌🙏😊☺🙂😀😃😄😁😎😍🥰😘🤩😉🤗❤♥🧡💛💚💙💜🤍💕💖💗🌸🌹🌺🌷💐✨⭐🌟🎉🥳💪👏🙌💯💇💅💋🔥"
)
_QUESTION = re.compile(r"[?؟]")
# "תודהההה", "yesss": three of a letter or more are one.
_STRETCHED = re.compile(r"([א-תa-z])\1{2,}")
# ":(", a doubt written as a face.
_SAD = re.compile(r"[:;=]['\-]?[(\[]")
# A lone Hebrew letter is a weekday ("ב-ה'") unless it stands before a number ("ב-10").
_LONE_LETTER = re.compile(r"(?<![א-ת0-9])[א-ת](?![א-ת])(?!\s*-?\s*[0-9])")
# After "under the name of" only the booking's own name (taken out by then) or a word
# about the name: "על שם אשר" is another customer, though "אשר" is a yes word.
_OTHER_NAME = re.compile(
    _fin(
        r"(?<![א-ת])(?:ו?על\s+ה?שם|בשם|ו?השם|ו?שמי|קוראים\s+לי)\s+"
        r"(?!(?:תודה|בבקשה|נכון|מדויק|הוא|שלי)(?![א-ת]))[א-ת]"
    )
)
# Never the booking's own when alone, whatever name the model wrote or service the salon
# has: "לא נמסר" as a name must not take the "לא" out of "בסדר, לא".
NEVER_OWN_WORDS = frozenset(
    map(
        normalised,
        _w("לא אל בלי ללא אין רגע ביטול בטל בטלי לבטל no not cancel stop wait"),
    )
)
# What follows one of these in a name of a service is its opposite without it: "פן" of
# "תספורת ללא פן" is the booking's only together with the "ללא".
_TURNS_AROUND = frozenset(map(normalised, _w("לא ללא בלי no not without")))
_CHANGE_WORDS = frozenset(
    map(normalised, _w("לפני אחרי שינוי החלפה החלפת without before after change"))
)
# The words before a name that say who does the treatment, and the labels that say it
# when a colon follows them.
_WITH_WORDS = _w(_fin("אצל עם with by"))
_LABEL_WORDS = _w(_fin("מטפלת מטפל מעצבת מעצב ספרית ספר stylist"))
# Around a mention, each makes it unclear who does it (`_mentions`).
_OR_WORDS = frozenset(_w(_fin("או or")))
_AND_WORDS = frozenset(_w(_fin("ו וגם גם and")))
_NOT_WORDS = frozenset(_w(_fin("לא ולא not")))
_TOKEN = re.compile(r"[^\W_]+")
_WITH = r"(?<![א-תa-z0-9])ו?(?:" + "|".join(_WITH_WORDS) + r")[\W_]+"
# Day words left once the days and times were checked against the booking's.
_DAYISH = re.compile(
    _fin(
        r"(?<![א-ת])[ובלמה]{0,2}(?:יום|שעה|"
        + "|".join((*_WEEKDAYS, *_RELATIVE_OFFSET))
        + r")(?![א-ת])|(?<![a-z])(?:in\s+the|at|"
        + "|".join(w for w in _ENGLISH_WEEKDAYS if w.endswith("day"))
        + "|today|tomorrow)(?![a-z])"
    )
)

# The parts of the day a customer may name and the start hours each could fit, from the
# hour it begins to the hour it ends (night wraps past midnight). A matching rule for
# "could this fit the start", not a limit of the product: when one could fit, it passes.
PARTS_OF_DAY = {
    "dawn": (3, 8),
    "morning": (5, 12),
    "noon": (11, 18),
    "afternoon": (12, 19),
    "evening": (17, 24),
    "night": (21, 29),
}
_PART_PATTERNS = {
    "afternoon": r"אחר\s+הצהריים|אחרי\s+הצהריים|אחר\s+הצהרים|afternoon",
    "dawn": r"לפנות\s+בוקר",
    "morning": r"לפני\s+הצהריים|בבוקר|בוקר|morning",
    "noon": r"בצהריים|צהריים|בצהרים|צהרים|noon|midday",
    "evening": r"בערב|ערב|evening",
    "night": r"בלילה|לילה|night",
}
_PARTS = [
    (name, re.compile(_fin(r"(?<![א-תa-z])(?:" + pattern + r")(?![א-תa-z])")))
    for name, pattern in _PART_PATTERNS.items()
]


def _parts_of_day(norm: str) -> set[str]:
    """The parts of the day a text names; the longer phrases first and taken out
    ("אחר הצהריים" is not also noon)."""
    found: set[str] = set()
    for name, pattern in _PARTS:
        if pattern.search(norm):
            found.add(name)
            norm = pattern.sub(" ", norm)
    return found


def _fits(part: str, hour: int) -> bool:
    low, high = PARTS_OF_DAY[part]
    return low <= hour < high or low <= hour + 24 < high


class _Name(NamedTuple):
    """A person's name as texts are compared with it."""

    words: list[str]  # none for a name with no letter or digit
    written: str  # the normal form, for such a name


def _name(name: str) -> _Name:
    written = normalised(name)
    return _Name(_words(written), written)


@dataclass(frozen=True)
class _Booking:
    """What the guard knows of one booking: the arguments every check takes, and what is
    worked out once per call."""

    start: datetime.datetime
    today: datetime.date
    service_name: str = ""
    name: str = ""
    phone: str | None = None  # the number it is booked for; None: not known
    others: tuple[str, ...] = ()  # the salon's other services
    person: str = ""  # who does it, on a calendar that knows people (T352)
    other_people: tuple[str, ...] = ()  # the others who do the treatment

    @cached_property
    def person_words(self) -> list[str]:
        return _words(normalised(self.person))

    @cached_property
    def with_person(self) -> re.Pattern[str] | None:
        """ "אצל <the person>": the whole name or its first words."""
        words = self.person_words
        runs = [
            r"[\W_]+".join(map(re.escape, words[:size]))
            for size in range(len(words), 0, -1)
            if (NEVER_OWN_WORDS - {"אל"}).isdisjoint(words[:size])
        ]
        if not runs:
            return None
        return re.compile(_WITH + "(?:" + "|".join(runs) + r")(?![א-תa-z0-9])")

    @cached_property
    def other_words(self) -> list[list[str]]:
        return [_significant(other) for other in self.others]

    def _says_more(self, run: tuple[str, ...]) -> bool:
        """Whether a run holds a word that is no day, hour, part of the day, number or
        "no": only then is it the name of something."""
        text = " ".join(w for w in run if w not in NEVER_OWN_WORDS | _CHANGE_WORDS)
        text = _STRAY.sub(" ", _read_times(text, self.start.hour, loose=True)[1])
        return any(len(word) > 1 for word in _words(_without_days(text)))

    @cached_property
    def own(self) -> re.Pattern[str] | None:
        """The words of the booking's own service and name, alone or as a run in their
        order. Not a run of nothing but a day, an hour or a "no" (a customer called שני,
        "ערב" of "איפור ערב"): alone that is a request. Nor any run of the name, which
        the model writes, that holds a "no" ("לא נמסר"; "בן אל" is a name)."""
        runs: set[tuple[str, ...]] = set()
        for text, refused in (
            (self.service_name, frozenset[str]()),
            (self.name, NEVER_OWN_WORDS - {"אל"}),
            (self.person, NEVER_OWN_WORDS - {"אל"}),
        ):
            phrase = _words(normalised(text))
            turn = next(
                (k for k, w in enumerate(phrase) if w in _TURNS_AROUND), len(phrase)
            )
            for i in range(min(turn + 1, len(phrase))):
                for j in range(i + 1, len(phrase) + 1):
                    words = tuple(phrase[i:j])
                    if self._says_more(words) and refused.isdisjoint(words):
                        runs.add(words)
        if not runs:
            return None

        def run(words: tuple[str, ...]) -> str:
            body = r"[\W_]+".join("['\"]?".join(map(re.escape, w)) for w in words)
            return (
                r"[ובלהשכמ]{0,3}" if len(words[0]) >= MIN_PREFIXED_WORD else ""
            ) + body

        longest_first = sorted(runs, key=lambda r: (-len(r), -len("".join(r))))
        return re.compile(
            r"(?<![א-תa-z0-9])(?:"
            + "|".join(map(run, longest_first))
            + r")(?![א-תa-z0-9])"
        )


def _without_days(text: str) -> str:
    """The text without its day words and parts of the day, once they were checked."""
    for pattern in (_LETTER_DAY, _DAYISH, _ENGLISH_WEEKDAY, *(p for _, p in _PARTS)):
        text = pattern.sub(" ", text)
    return text


def _is_harmless(rest: str) -> bool:
    """Whether every word (with its prefix letters or without) and every emoji left of a
    message is a yes or a harmless one. A lone Hebrew letter was checked before
    (`_LONE_LETTER`). "כש" before a word is "when": no prefix of a harmless one."""
    rest = _YES.sub(" ", rest)
    return all(
        (len(w) == 1 and w in _PREFIX_LETTERS)
        or any(x in _HARMLESS and "כש" not in w.removesuffix(x) for x in _stems(w))
        for w in _words(rest)
    ) and all(
        c.isascii() or c in HARMLESS_EMOJI
        for c in rest
        if unicodedata.category(c).startswith("S")
    )


def _drop_dates(text: str) -> str:
    """The text without its dates (a day and a month that can be real: "10.30" is no
    date and stays, to be read as a time)."""

    def real(m: re.Match[str]) -> str:
        return " " if 1 <= int(m["d"]) <= 31 and 1 <= int(m["m"]) <= 12 else m[0]

    for pattern in (_ISO_DATE, _DAY_MONTH, _MONTH_DAY):
        text = pattern.sub(" ", text)
    return _DATE.sub(real, text)


_NEXT_WEEK = re.compile(
    _fin(r"(?<![א-ת])[בל]?שבוע\s+הבא(?![א-ת])|(?<![a-z])next\s+week")
)


def _in_next_week(start: datetime.date, today: datetime.date) -> bool:
    """Whether `start` is in the calendar week (Sunday to Saturday) after today's
    (ordinal 7, a Sunday, begins a week)."""
    return start.toordinal() // 7 - today.toordinal() // 7 == 1


def _message(text: str) -> str:
    """A customer's message in its normal form, stretched letters made one."""
    return _STRETCHED.sub(r"\1", normalised(text))


def _changes_nothing(norm: str, b: _Booking) -> bool:
    """Whether the (normalised) message holds nothing but harmless words and this
    booking's own details: the one place that rule is written. `_said_yes` (the current
    message) and the unanswered ones both read through it."""
    start = b.start
    if _QUESTION.search(norm) or _SAD.search(norm):
        return False
    norm = _HARMLESS_PHRASES.sub(" ", _GREETING.sub(" ", norm))
    if _in_next_week(start.date(), b.today):  # "see you next week", for next week's
        norm = _NEXT_WEEK.sub(" ", norm)
    if b.person:
        if _mentions(norm, b)[1]:
            return False
        if b.with_person is not None:
            norm = b.with_person.sub(" ", norm)
    if b.own is not None:
        norm = b.own.sub(" ", norm)
    if _OTHER_NAME.search(norm) or _LONE_LETTER.search(_LETTER_DAY.sub(" ", norm)):
        return False
    if _names_other_day(days_in(norm, strict=True), start.date(), b.today):
        return False
    rest = _drop_dates(norm)
    found = set(times_named(rest))
    rest = _TWENTY_FOUR_HOUR.sub(" ", _TWELVE_HOUR.sub(" ", rest))
    own = re.sub(r"\D", "", b.phone or "")[-PHONE_TAIL_DIGITS:]
    foreign = False

    def number(m: re.Match[str]) -> str:
        nonlocal foreign
        digits = re.sub(r"\D", "", m[0])
        if len(digits) < PHONE_TAIL_DIGITS:
            return m[0]
        foreign = foreign or bool(own and digits[-PHONE_TAIL_DIGITS:] != own)
        return " "

    rest = _RUN.sub(number, rest)
    more, rest = _read_times(rest, start.hour, loose=True)
    if foreign or (found | more) - {(start.hour, start.minute)} or _STRAY.search(rest):
        return False
    if not all(_fits(p, start.hour) for p in _parts_of_day(norm)):
        return False
    return _is_harmless(_without_days(rest))


def _said_yes(norm: str, b: _Booking) -> bool:
    return bool(_YES.search(norm)) and _changes_nothing(norm, b)


def said_yes(
    message: str,
    start: datetime.datetime,
    today: datetime.date,
    *,
    service_name: str | None = None,
    name: str | None = None,
    phone: str | None = None,
) -> bool:
    """Whether the customer's message is a yes to THIS booking (`start` in the salon's
    zone) and nothing else: see THE YES in the module's note."""
    booking = _Booking(start, today, service_name or "", name or "", phone)
    return _said_yes(_message(message), booking)


# --- what the read-back has to hold ---------------------------------------------------


# Why 2: AC 1 asks a read-back to hold a service's first two words.
SERVICE_WORDS_CHECKED = 2


def _significant(name: str) -> list[str]:
    """The words of a name that count: a one-letter word is a prefix or a conjunction,
    so it counts only when nothing longer is there."""
    words = _words(normalised(name))
    return [w for w in words if len(w) > 1] or words


def _name_named(norm: str, words: list[str], name: str) -> bool:
    """Whether a read-back names the customer: her first word. A name with no letter or
    digit (an emoji) is looked for as it is; nothing is never found."""
    given = _words(normalised(name))
    if given:
        return _has_word(words, given[0], reply=True)
    raw = normalised(name)
    return bool(raw) and raw in norm


# The day and the part of it a read-back says ("ביום שלישי", "יום ג'", "בערב"), not the
# words of a service ("איפור ערב").
_DAY_SAID = re.compile(
    _fin(
        r"(?<![א-ת])(?:[ובלמה]{0,2}יום\s+ה?(?:"
        + "|".join(_WEEKDAYS)
        + r"|[א-ו]'|[0-9])|[ובלמ]{0,2}(?:ב|ה)(?:יום|ערב|בוקר|צהריים|לילה)(?![א-ת]))"
    )
)


def _service_named(
    norm: str, words: list[str], plain_words: list[str], b: _Booking
) -> bool:
    """Whether a read-back names the service: its first two words, or as many as tell
    it from another service of the salon that starts with the same ones (all of them
    when one name contains the other, and then the longer name's extra words must not
    all be there: that read-back is the other service's). The extra words are looked
    for in `plain_words`, the reply without the salon's own name and without its day:
    "איפור ביום שלישי בערב" names neither "איפור יום" nor "איפור ערב"."""
    mine = _significant(b.service_name)
    if not mine:  # no letter or digit (an emoji): its text itself, never nothing
        raw = normalised(b.service_name)
        return bool(raw) and raw in norm
    need = min(SERVICE_WORDS_CHECKED, len(mine))
    extras: list[list[str]] = []
    for other in b.other_words:
        if other[:need] != mine[:need]:
            continue
        i = need
        while i < len(mine) and i < len(other) and mine[i] == other[i]:
            i += 1
        if i < len(mine):
            need = max(need, i + 1)
        elif len(other) > len(mine):
            extras.append(other[len(mine) :])
    if not all(_has_word(words, token, reply=True) for token in mine[:need]):
        return False
    return not any(
        all(_has_word(plain_words, t, reply=True) for t in extra) for extra in extras
    )


def _without(words: list[str], gone: list[str]) -> list[str]:
    """`words` with the run `gone` taken out (the salon's own name in the reply is not
    the customer's name); the run may have prefixes ("במספרת דנה")."""
    size = len(gone)
    if not size:
        return words
    for i in range(len(words) - size + 1):
        if all(
            _is_word(w, g, reply=True)
            for w, g in zip(words[i : i + size], gone, strict=True)
        ):
            return words[:i] + words[i + size :]
    return words


def _run_at(words: list[str], run: list[str], at: int) -> bool:
    """Whether `run` stands in her reply's `words` from `at`, prefixes allowed."""
    return at + len(run) <= len(words) and all(
        _is_word(w, g, reply=True)
        for w, g in zip(words[at : at + len(run)], run, strict=True)
    )


def _cut(words: list[str], run: list[str], after: tuple[str, ...] = ()) -> list[str]:
    """`words` without every `run` of them; with `after`, only a run that follows one
    of those words, which goes with it."""
    out: list[str] = []
    i = 0
    while i < len(words):
        lead = 1 if after else 0
        led = not after or any(_is_word(words[i], w, reply=True) for w in after)
        if run and led and _run_at(words, run, i + lead):
            i += lead + len(run)
        else:
            out.append(words[i])
            i += 1
    return out


def _mentions(
    norm: str, b: _Booking, apart: Iterable[list[str]] = ()
) -> tuple[bool, bool]:
    """Of a normalised text: is the booked person named, and is somebody else named,
    or may somebody else be meant (the module's note, THE PERSON). A word of `apart`
    (the salon's own name, the service's) leads to nobody."""
    text = norm.replace("'", "").replace('"', "")
    found = list(_TOKEN.finditer(text))
    words = [m[0] for m in found]
    ends = [*(m.start() for m in found[1:]), len(text)]
    seps = [text[m.end() : end] for m, end in zip(found, ends, strict=True)]
    inside = {
        i + k
        for run in apart
        if run
        for i in range(len(words))
        if _run_at(words, run, i)
        for k in range(len(run))
    }
    me = _name(b.person)
    # Two of the very same name cannot be told apart by any summary: not another.
    people = [
        (True, me),
        *((False, n) for n in map(_name, b.other_people) if n.written != me.written),
    ]
    firsts = {n.words[0] for mine, n in people if not mine and n.words}
    named = another = False
    for at, word in enumerate(words):
        labelled = ":" in seps[at] and any(
            _is_word(word, label, reply=True) for label in _LABEL_WORDS
        )
        if at in inside or not (labelled or word.removeprefix("ו") in _WITH_WORDS):
            continue
        first = at + 1
        rest = text[found[at].end() :].lstrip(" :")
        matched = (
            [  # (how long, whether the booked one, how many words)
                (len(" ".join(n.words)), mine, len(n.words))
                for mine, n in people
                if n.words and words[first : first + len(n.words)] == n.words
            ]
            + [
                (len(n.written), mine, 0)
                for mine, n in people
                if not n.words and n.written and rest.startswith(n.written)
            ]
        )
        if not matched:  # a part of another's name: not clear who
            another = another or (first < len(words) and words[first] in firsts)
            continue
        longest = max(length for length, _, _ in matched)
        best = [(mine, size) for length, mine, size in matched if length == longest]
        if not all(mine for mine, _ in best):  # also two of one name
            another = True
            continue
        named = True
        end = first + best[0][1]
        then = end
        while then < len(words) and words[then] in _AND_WORDS:
            then += 1
        if (
            (at > 0 and words[at - 1] in _OR_WORDS | _NOT_WORDS)
            or (end < len(words) and words[end] in _OR_WORDS)
            or "/" in seps[end - 1]
            or (then < len(words) and words[then].removeprefix("ו") in firsts)
        ):
            another = True
    return named, another


def _phone_read_back(reply_norm: str, phone: str) -> bool:
    digits = re.sub(r"[^0-9]", "", phone)
    if not digits:
        return False
    tail = digits[-PHONE_TAIL_DIGITS:]
    return any(tail in re.sub(r"[^0-9]", "", run) for run in _RUN.findall(reply_norm))


# HER QUESTION (T330, the verifier's V3). Five true parts in a reply that asks something
# else ("לא הצלחתי לקבוע ... לרשום הודעה?") are no question to book: the "כן" that comes
# is to what she asked. Every question of the reply must be about booking (one of
# `_ASKS_TO_BOOK`, or the booked time in it), and none about `_ASKS_ELSE`.
_SENTENCE_END = re.compile(r"(?<=[?؟])|[.!](?=\s|$)|\n")
_ASKS_TO_BOOK = re.compile(
    _fin(
        r"קבע|קבוע|קביע|[לתנמאי]אשר|אישור|מאושר|שריין|לשמור|להזמין|נוסף|נוספת|נכון"
        r"|\b(?:book|booking|confirm|reserve|schedule|correct|right)\b"
        r"|\b(?:another|additional)\s+appointment\b|\bgo\s+ahead\b"
        r"|\bmake\s+(?:the|this|an)\s+appointment\b"
    )
)
_ASKS_ELSE = re.compile(
    _fin(
        r"הודע|צוות|נציג|בטל(?!פ)|ביטול|להזיז|לדחות|להקדים|לשנות|לבדוק|אבדוק|שאל"
        r"|לחזור|חזרו|נחזור|להעביר|להשאיר|לא\s+(?:הצלחתי|קבעתי|נקבע|אוכל|ניתן)"
        r"|לבקש|משהו|(?:מועד|שעה|יום|זמן|תאריך)\s+אחר|במקום|\binstead\b"
        r"|\b(?:another|different)\s+(?:time|day|slot)\b"
        r"|\b(?:ask|message|team|cancel|move|change|check|question|questions|call|not"
        r"|unable|couldn|can't|anything)\b"
    )
)


# A reply that says she could not do it is the report of a failure, whatever it asks
# ("רוצה שיתקשרו אלייך לקביעת התור?"): no list of other questions is complete.
# This one is a list too (ADR-030 decision 15): the past forms, the present ones
# tied to booking ("לא יכולה לקבוע", "התור לא נקבע"), and a failure. A bare
# "לא ניתן" is left out: a read-back may quote the salon's own rule
# ("לא ניתן לבטל פחות מ-24 שעות").
_COULD_NOT = re.compile(
    _fin(
        r"לא\s+(?:הצלחתי|הצלחנו|הצליח|יכולתי|יכלתי|ניתן\s+היה)"
        r"|לא\s+(?:יכולה|יכול|מצליחה|מצליח|אוכל|נוכל)\s+(?:\S+\s+)?לקבוע"
        r"|(?:התור|הקביעה)\s+(?:\S+\s+)?לא\s+נקבע|לא\s+נקבע\s+(?:התור|תור)"
        r"|אין\s+לי\s+(?:אפשרות|דרך)\s+לקבוע|נכשל|תקלה"
    )
    + r"|\b(?:could\s+not|couldn'?t|unable|(?:not|wasn'?t)\s+able|can'?t\s+book"
    r"|cannot\s+book|(?:booking|it)\s+failed|failed\s+to\s+book)\b"
)
# "Shall I book it? Yes or no?": the second question asks nothing new. Alone it is no
# question to book.
_YES_OR_NO = frozenset(map(normalised, _w("כן לא או yes no or")))


def asks_to_book(reply: str, start: datetime.datetime, own: Iterable[str] = ()) -> bool:
    """Does her reply ask whether to make this booking, and nothing else? `own` are the
    names in it (the service, the customer, the salon): a salon called "הצוות של דנה"
    is no question about the team."""
    questions = [
        p
        for p in _SENTENCE_END.split(reply)
        if _QUESTION.search(p) and not _YES_OR_NO.issuperset(_words(normalised(p)))
    ]
    names = "|".join(re.escape(n) for n in map(normalised, own) if n)
    mine = re.compile(rf"(?<!\w)[ובלהשכמ]{{0,3}}(?:{names})(?!\w)") if names else None

    def asks_else(norm: str) -> bool:
        return bool(_ASKS_ELSE.search(mine.sub(" ", norm) if mine else norm))

    if _COULD_NOT.search(normalised(reply)):
        return False
    return bool(questions) and all(
        not asks_else(normalised(q))
        and (
            _ASKS_TO_BOOK.search(normalised(q)) is not None
            or (start.hour, start.minute) in named_times(q, start.hour)
        )
        for q in questions
    )


def _missing(
    reply: str, b: _Booking, phone: str | None, business_name: str | None
) -> list[str]:
    norm = normalised(reply)
    words = _words(norm)
    missing: list[str] = []
    # An English read-back (more Latin letters than Hebrew ones, not counting the
    # customer's own name) of a Hebrew service name is not checked (ADR-030, T330).
    theirs = [w for w in words if w not in set(_words(normalised(b.name)))]
    latin = sum(len(_LATIN_LETTER.findall(w)) for w in theirs)
    english = latin > sum(len(_HEBREW.findall(w)) for w in theirs)
    salon = _words(normalised(business_name)) if business_name else []
    apart = _without(words, salon)
    dayless = _without(_words(_DAY_SAID.sub(" ", norm)), salon)
    if not (english and _HEBREW.search(b.service_name)) and not _service_named(
        norm, words, dayless, b
    ):
        missing.append("service")
    if not _names_day(days_in(norm), b.start.date(), b.today):
        missing.append("day")
    first = (_words(normalised(b.name)) or [""])[0]
    if salon and (salon[0] == first or _is_word(salon[0], first)):
        apart = words  # the salon's name starts with the customer's: it may be hers
    mine = b.person_words
    if mine and _words(normalised(b.name))[:1] == mine[:1]:
        # One name for both: the person's mention is not the customer's.
        leads = (*_WITH_WORDS, *_LABEL_WORDS)
        if len(mine) > 1:
            apart = _cut(_cut(apart, mine, leads), mine)
        apart = _cut(apart, mine[:1], leads)
    if not _name_named(norm, apart, b.name):
        missing.append("name")
    if phone is not None and not _phone_read_back(norm, phone):
        missing.append("phone")
    if b.person:
        named, another = _mentions(  # her reply may escape a name, as a result does
            normalised(html.unescape(reply)),
            b,
            (salon, _words(normalised(b.service_name))),
        )
        if another or not named:
            missing.append("person")
    return missing


def missing_parts(
    reply: str,
    *,
    service: "Service",
    name: str,
    phone: str | None,
    start: datetime.datetime,
    today: datetime.date,
    business_name: str | None = None,
    other_services: Iterable[str] = (),
) -> list[str]:
    """The parts of the booking her `reply` did not read back, in the fixed order
    `service`, `day`, `name`, `phone`. `phone` is None when the channel knows it (a
    verified number need not be read back). `other_services` are the names of the
    salon's other services."""
    booking = _Booking(start, today, service.name, name, None, tuple(other_services))
    return _missing(reply, booking, phone, business_name)


_LETTER = re.compile(r"[א-תa-z]")


def unnamed_time(
    reply: str,
    looked: Sequence["LookedTime"],
    *,
    today: datetime.date,
    services: Mapping[uuid.UUID, str],
    business_name: str,
) -> "LookedTime | None":
    """For a reply not yet sent, on a calendar that knows people: the looked time it
    asks to book, with whom the newest look returned it, when it does not name them as
    the salon does ("with Michal" for מיכל), which `require_read_back` would refuse
    after the yes. None when the name is written, when it asks for no booking of a
    looked time, and when it names times of different people (a choice, not a
    read-back). It accepts nothing and refuses nothing: that guard stays the only one.
    """
    norm = normalised(html.unescape(reply))
    days = days_in(norm)
    here = [
        t
        for t in looked
        if (t.start.hour, t.start.minute) in named_times(reply, t.start.hour)
        and _names_day(days, t.start.date(), today)
    ]
    names = tuple(dict.fromkeys(t.person for t in here))
    own = (*services.values(), business_name, *names)
    if not here or not asks_to_book(reply, here[-1].start, own):
        return None
    if len({person for person in {t.start: t.person for t in here}.values()}) > 1:
        return None
    # In Hebrew a name that is there in its own letters is not this mistake, whatever
    # leads to it. In another language it must be the one led to: "with Michal (מיכל)"
    # is refused after the yes.
    hebrew = 2 * len(_HEBREW.findall(norm)) > len(_LETTER.findall(norm))
    words = _without(_words(norm), _words(normalised(business_name)))
    for time in here:
        booking = _Booking(time.start, today, person=time.person)
        if _mentions(norm, booking)[0] or (
            hebrew and _name_named(norm, words, time.person)
        ):
            return None
    return here[-1]


def agreed_time(
    reply: str,
    message: str,
    unanswered: Sequence[str],
    looked: Sequence["LookedTime"],
    *,
    today: datetime.date,
    services: Mapping[uuid.UUID, str],
    business_name: str,
) -> "LookedTime | None":
    """On a calendar that knows people: the looked time her last reply asked to book and
    named the person of, when the customer's message is a yes to it, read with the same
    functions as `require_read_back`. So that she is told to book it and does not ask a
    second time (the fifth paid run). It allows nothing: that guard still judges the
    call, with all it checks and this does not (the name, the phone, a stale tap)."""
    norm = normalised(html.unescape(reply))
    days = days_in(norm)
    found: dict[tuple[datetime.datetime, uuid.UUID, uuid.UUID], LookedTime] = {}
    people = tuple(dict.fromkeys(t.person for t in looked))
    for time in looked:
        start = time.start
        booking = _Booking(
            start,
            today,
            services.get(time.service_id, ""),
            person=time.person,
            other_people=tuple(p for p in people if p != time.person),
        )
        own = (*services.values(), business_name, time.person)
        if (
            (start.hour, start.minute) in named_times(reply, start.hour)
            and _names_day(days, start.date(), today)
            and _mentions(norm, booking) == (True, False)
            and asks_to_book(reply, start, own)
            and _said_yes(_message(message), booking)
            and all(_changes_nothing(_message(t), booking) for t in unanswered)
        ):
            # Two treatments looked for at one time: which one is not known.
            found[start, time.person_id, time.service_id] = time
    return next(iter(found.values())) if len(found) == 1 else None


def require_read_back(
    context: "ToolContext",
    given: "CreateBookingInput",
    service: "Service",
    zone: ZoneInfo,
    *,
    person: str = "",
    other_people: tuple[str, ...] = (),
) -> None:
    """Raises `ToolRefusal` unless the booking was read back and the customer said yes
    to it. See the module's note for the order of the three codes. `person` and
    `other_people` are for a calendar that knows people (the module's note)."""
    from aibos_api.modules.tools.contracts import ToolRefusal

    start = given.start.astimezone(zone)
    reply, now = context.previous_reply, context.now
    if (
        now is None
        or not reply
        or (start.hour, start.minute) not in named_times(reply, start.hour)
    ):
        raise ToolRefusal("not_confirmed")
    document = context.document
    booking = _Booking(
        start,
        now.astimezone(zone).date(),
        service.name,
        given.name,
        context.contact_phone or given.phone or None,  # the number it is booked for
        ()
        if document is None
        else tuple(s.name for s in document.services if s.id != service.id),
        person,
        other_people,
    )
    texts = context.customer_texts
    if (
        context.stale_tap
        or not _said_yes(_message(texts[-1] if texts else ""), booking)
        or not all(
            _changes_nothing(_message(t), booking) for t in context.unanswered_texts
        )
    ):
        raise ToolRefusal("not_a_yes")
    salon = () if document is None else (document.business.name,)
    own = (service.name, given.name, *salon, person)
    if not asks_to_book(reply, start, own):
        raise ToolRefusal("not_confirmed")
    missing = _missing(
        reply,
        booking,
        None if context.contact_phone is not None else given.phone or "",
        None if document is None else document.business.name,
    )
    if missing:
        raise ToolRefusal("read_back_incomplete", extra={"missing": missing})
