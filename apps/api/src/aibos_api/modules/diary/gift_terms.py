"""The terms the gift page suggests (T373): from the salon's own history by code, and
the check of what a model suggests from the same totals. Pure.

The model returns a number of visits and the gift's words. The check keeps a number, a
price, a discount, "free", a link, a phone or a gift at every visit out of the words.
What explains the suggested number on the page is code's, from the history.
"""

import math
import re
import statistics
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from itertools import pairwise
from zoneinfo import ZoneInfo

from aibos_api.core.quotes import loose, normal
from aibos_api.modules.diary.gift import GiftAppointment, visit_days

VISITS = range(3, 11)  # what the owner may set
GIFT_CHARS = 60
_LITTLE_DATA_NUMBER = 5
_LITTLE_DATA_DAYS = 91
_LITTLE_DATA_RETURNING = 10
_HISTORY_DAYS = 365
_RECENT_DAYS, _RECENT_MONTHS = 91, 3
_HALF_A_YEAR = 182


@dataclass(frozen=True)
class GiftTerms:
    """What the history says. Counts only: no customer, no date."""

    suggested: int  # the plain number; 5 with little data
    little_data: bool
    under_a_year: bool  # the numbers will still grow
    gap_days: int | None  # the median gap of a returning customer
    returning: int  # customers who came twice
    visits: int  # in the last 91 days
    gifts: Mapping[int, int]  # by number of visits: the gifts of the last 91 days


def plain_number(gap_days: float) -> int:
    """The visits a returning customer makes in half a year, kept in 3 to 10."""
    half_up = math.floor(_HALF_A_YEAR / gap_days + 0.5)
    return min(max(half_up, VISITS[0]), VISITS[-1])


def gift_terms(
    appointments: Iterable[GiftAppointment],
    zone: ZoneInfo,
    now: datetime,
    *,
    first_visit: date | None,
) -> GiftTerms:
    """From the appointments of the last 365 days (older ones are left out, marks are
    not read) and the local day of the business's first visit ever, which is the
    diary's age; None: it has had no visit."""
    today = now.astimezone(zone).date()
    start = today - timedelta(days=_HISTORY_DAYS - 1)
    history = list(visit_days(appointments, zone, now, start).values())
    gaps = [
        statistics.median((b - a).days for a, b in pairwise(days))
        for days in history
        if len(days) > 1
    ]
    gap = statistics.median(gaps) if gaps else None
    age = 0 if first_visit is None else (today - first_visit).days
    little = age < _LITTLE_DATA_DAYS or len(gaps) < _LITTLE_DATA_RETURNING
    recent = today - timedelta(days=_RECENT_DAYS - 1)
    return GiftTerms(
        suggested=_LITTLE_DATA_NUMBER if little or gap is None else plain_number(gap),
        little_data=little,
        under_a_year=age < _HISTORY_DAYS,
        gap_days=None if gap is None else math.floor(gap + 0.5),
        returning=len(gaps),
        visits=sum(day >= recent for days in history for day in days),
        # The rule replayed from zero: a gift on every nth visit.
        gifts={
            n: sum(day >= recent for days in history for day in days[n - 1 :: n])
            for n in VISITS
        },
    )


def sent_totals(terms: GiftTerms) -> dict[str, int]:
    """The totals the model is sent, beside the replay."""
    totals = {
        "customers_who_came_twice": terms.returning,
        "recent_months": _RECENT_MONTHS,
        "visits_in_recent_months": terms.visits,
    }
    if terms.gap_days is not None:
        totals["median_days_between_visits"] = terms.gap_days
    return totals


# --- numbers in the gift --------------------------------------------------------------


def _words(spec: str) -> dict[str, int]:
    """ "3:a b|4:c" as {"a": 3, "b": 3, "c": 4}."""
    return {
        word: int(number)
        for number, words in (part.split(":") for part in spec.split("|"))
        for word in words.split()
    }


_UNITS = _words(
    "1:אחד אחת one first|2:שניים שתיים שתים שני שתי two|"
    "3:שלוש שלושה שלושת שלש שלשה שלישי שלישית three third|"
    "4:ארבע ארבעה ארבעת רביעי רביעית four fourth|"
    "5:חמש חמשה חמישה חמשת חמישי חמישית five fifth|"
    "6:שש ששה שישה ששת שישי שישית ששית six sixth|"
    "7:שבע שבעה שבעת שביעי שביעית seven seventh|"
    "8:שמונה שמונת שמיני שמינית eight eighth|"
    "9:תשע תשעה תשעת תשיעי תשיעית nine ninth"
)
_OTHER = _words(
    "10:עשר עשרה עשרת עשירי עשירית ten tenth|11:eleven|12:twelve|13:thirteen|"
    "14:fourteen|15:fifteen|16:sixteen|17:seventeen|18:eighteen|19:nineteen"
)
_TENS = _words(
    "20:עשרים twenty|30:שלושים thirty|40:ארבעים forty|50:חמישים fifty|"
    "60:שישים ששים sixty|70:שבעים seventy|80:שמונים eighty|90:תשעים ninety"
)
# A number by itself, whatever follows: hundreds and up, a fraction, a multiple.
_NEVER = frozenset(
    _words("0:מאה מאות מאתיים מאתים אלף אלפי אלפים אלפיים עשרות תריסר רבבה רבבות")
    | _words("0:מיליון מיליוני מיליונים מליון שליש כפול כפולה כפליים")
    | _words("0:יכפיל תכפיל מכפיל להכפיל הכפלה")
    | _words("0:hundred hundreds hundredth thousand thousands thousandth dozen dozens")
    | _words("0:million millions billion billions double doubles doubled")
    | _words("0:triple triples tripled thrice twentieth thirtieth fortieth fiftieth")
    | _words("0:sixtieth seventieth eightieth ninetieth")
)
_NUMBER_WORDS = frozenset((*_UNITS, *_OTHER, *_TENS, *_NEVER))
# What states a number: a word from three up ("one gift" does not), a multiple, a
# fraction.
_COUNTS = _NEVER | frozenset(
    word for word, n in (*_UNITS.items(), *_OTHER.items(), *_TENS.items()) if n >= 3
)
_WORD = re.compile(r"[^\W\d_]+")


def _bare(token: str) -> str:
    """A Hebrew number word without the letters written onto it ("וכשלושה")."""
    for cut in range(min(3, len(token) - 1) + 1):
        if token[cut:] in _NUMBER_WORDS:
            return token[cut:]
        if token[cut : cut + 1] not in tuple("ובהלכמש"):
            break
    return token


def _states_number(folded: str) -> bool:
    """A digit or another numeral (½, ²), or a number in words."""
    if any(unicodedata.category(c).startswith("N") for c in folded):
        return True
    return any(_bare(word) in _COUNTS for word in _WORD.findall(folded))


# --- the answer -----------------------------------------------------------------------


def _hebrew(words: str) -> str:
    """A Hebrew word, with what is written onto it."""
    return rf"(?<!\w)[ובהלכמש]{{0,3}}(?:{words})(?!\w)"


def _any(*patterns: str) -> re.Pattern[str]:
    return re.compile("|".join(patterns))


_FORBIDDEN = {
    "money": _any(
        r"[₪$€£]",
        _hebrew('שקל|שקלים|שח|ש"ח|אגורות|מחיר|מחירים|מחירון|דולר|דולרים|יורו|אירו'),
        r"\b(?:nis|ils|usd|shekels?|dollars?|euros?|prices?|priced)\b",
    ),
    "percent": _any(r"[%٪％]", _hebrew("אחוז|אחוזים"), r"\bper ?cent(?:age)?\b"),
    "discount": _any(
        _hebrew("הנחה|הנחת|הנחות|מבצע|מבצעים|קופון|קופונים"),
        _hebrew("זיכוי|זיכויים|מוזל|מוזלת|מוזלים|מוזלות"),
        _hebrew("בחצי"),
        r"\b(?:discount(?:s|ed)?|coupons?|off)\b",
    ),
    "free": _any(
        _hebrew("חינם|חינמי|חינמית|חינמיים|חינמיות|גרטיס"),
        _hebrew("(?:ללא|בלי) (?:תשלום|עלות|כסף|חיוב|לשלם|תוספת תשלום)"),
        # "at the expense of", whoever pays
        _hebrew("על ה?חשבו(?:ן|ננו|נו|ני|נם)"),
        _hebrew("אחד ועוד אחד|אחת ועוד אחת"),
        r"\b(?:free|complimentary|gratis|on the house|buy one)\b",
        r"\b(?:no|without)(?: any)?(?: extra| additional)? (?:charge|cost|payment)\b",
    ),
    # The gift is given once, when the number is reached: never at each visit.
    "every_visit": _any(
        _hebrew(
            "כל[ -]ה?"
            "(?:ביקור|ביקורים|פעם|פעמים|תור|תורים|טיפול|טיפולים|הגעה|פגישה|מפגש)"
        ),
        _hebrew("(?:מדי|מידי)[ -](?:ביקור|תור)"),  # "מדי פעם" is now and then
        r"\b(?:every|each)[ -](?:single )?"
        r"(?:visit|time|appointment|booking|treatment|session|haircut|cut)\b",
        r"\bper (?:visit|appointment)\b",
        r"\ball (?:your |their |the )?(?:visits|appointments)\b",
    ),
    # A word, a dot and an ending with no space: never a sentence's full stop. A
    # Latin ending, also with Hebrew written onto it, or one of the two Hebrew ones.
    "link": _any(
        r"https?:|www\.|@",
        r"[^\W_]\.[a-z]{2,}(?![a-z0-9_])",
        r"[^\W_]\.(?:קום|ישראל)(?!\w)",
    ),
}


# Words that look like a promise or a number and are not one. Only what can be told
# apart by the words beside it; anything doubtful stays, and drops the answer.
_INNOCENT = _any(
    _hebrew("משקל"),  # weight
    r"(?<!\w)[ושהכ]{0,3}מבצע(?:ים)?(?= את ה)",  # the one who performs it
    r"\brounds off\b(?! (?:the |your )?(?:bill|total))",
    r"\btake-off\b",
)


def _in_language(folded: str, language: str) -> bool:
    hebrew = len(re.findall(r"[א-ת]", folded))
    latin = len(re.findall(r"[a-z]", folded))
    return hebrew > latin if language == "he" else latin > hebrew


def refused_answer(visits: int, gift: str, *, language: str) -> str | None:
    """Why the whole answer is dropped, as a code with no text of it; None: it may be
    shown (the gift as `normal` reads it)."""
    if visits not in VISITS:
        return "visits"
    if any(unicodedata.category(c) in ("Cc", "Zl", "Zp") for c in gift.strip()):
        return "gift_line"
    if not 0 < len(normal(gift)) <= GIFT_CHARS:
        return "gift_length"
    if any(unicodedata.category(c).startswith("N") for c in gift):
        return "gift_digit"
    folded = _INNOCENT.sub(" ", loose(gift)[1])
    for problem, pattern in _FORBIDDEN.items():
        if pattern.search(folded):
            return problem
    # The gift states no number of its own: none from three up, in words either.
    if _states_number(folded):
        return "gift_number"
    if not _in_language(folded, language):
        return "language"
    return None
