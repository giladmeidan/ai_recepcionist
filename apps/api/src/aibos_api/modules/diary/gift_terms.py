"""The terms the gift page suggests (T373): from the salon's own history by code, and
the check of what a model suggests from the same totals. Pure.

The check keeps a number that is not ours, a price, a discount, "free", a link or a
phone off the owner's page. It cannot catch a true number under a false claim: that is
why the plain figures stand beside the model's words.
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
REASON_CHARS = 200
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
    """The totals the model is sent, beside the replay; its reason may name these."""
    totals = {
        "customers_who_came_twice": terms.returning,
        "recent_months": _RECENT_MONTHS,
        "visits_in_recent_months": terms.visits,
    }
    if terms.gap_days is not None:
        totals["median_days_between_visits"] = terms.gap_days
        weeks = math.floor(terms.gap_days / 7 + 0.5)
        if weeks and abs(terms.gap_days - 7 * weeks) <= 1:  # else "weeks" misleads
            totals["median_weeks_between_visits"] = weeks
    return totals


# --- numbers in the reason ------------------------------------------------------------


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
# Never one of ours: we do not build "five hundred" out of its words, and a fraction or
# a multiple is a claim we did not send.
_NEVER = frozenset(
    _words("0:מאה מאות מאתיים מאתים אלף אלפי אלפים אלפיים עשרות תריסר רבבה רבבות")
    | _words("0:מיליון מיליוני מיליונים מליון שליש כפול כפולה כפליים")
    | _words("0:יכפיל תכפיל מכפיל להכפיל הכפלה")
    | _words("0:hundred hundreds hundredth thousand thousands thousandth dozen dozens")
    | _words("0:million millions billion billions double doubles doubled")
    | _words("0:triple triples tripled thrice twentieth thirtieth fortieth fiftieth")
    | _words("0:sixtieth seventieth eightieth ninetieth")
)
_TEEN = frozenset(("עשר", "עשרה"))
_NUMBER_WORDS = frozenset((*_UNITS, *_OTHER, *_TENS, *_NEVER, "שנים"))
_TOKEN = re.compile(r"\d+(?:[.,]\d+)*|[^\W\d_]+")
_THOUSANDS = re.compile(r"\d{1,3}(?:,\d{3})+")


def _bare(token: str) -> str:
    """A Hebrew number word without the letters written onto it ("וכשלושה")."""
    for cut in range(min(3, len(token) - 1) + 1):
        if token[cut:] in _NUMBER_WORDS:
            return token[cut:]
        if token[cut : cut + 1] not in tuple("ובהלכמש"):
            break
    return token


def _numbers(folded: str) -> list[int | None]:
    """The numbers a text states, in digits or words; None for one we cannot accept.
    A word below three is not a claim ("one gift")."""
    found: list[int | None] = []
    if any(unicodedata.category(c) in ("No", "Nl") for c in folded):
        found.append(None)  # ½, ²
    tokens = _TOKEN.findall(folded)
    index = 0
    while index < len(tokens):
        token = tokens[index]
        index += 1
        if token[0].isdecimal():
            plain = token.replace(",", "") if _THOUSANDS.fullmatch(token) else token
            found.append(int(plain) if plain.isdecimal() else None)
            continue
        word = _bare(token)
        after = tokens[index] if index < len(tokens) else ""
        if word in _NEVER:
            found.append(None)
        elif word in _TENS:
            unit = _UNITS.get(_bare(after), 0)
            index += bool(unit)
            found.append(_TENS[word] + unit)
        elif (word in _UNITS or word == "שנים") and after in _TEEN:
            index += 1
            found.append(10 + _UNITS.get(word, 2))
        else:
            value = _UNITS.get(word, _OTHER.get(word, 0))
            if value >= 3:
                found.append(value)
    return found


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
        _hebrew("בחצי(?![ -]ה?שנה)"),  # "חצי שנה" is half a year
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
    # "assuming that the ...", only where a clause begins
    r"(?:^|(?<=[.,;:!?] ))ו?בהנחה(?= שה(?!יא|וא))",
    r"(?<!\w)שבעים(?= רצון)",  # satisfied
    r"\brounds off\b(?! (?:the |your )?(?:bill|total))",
    r"\btake-off\b",
)


def _in_language(folded: str, language: str) -> bool:
    hebrew = len(re.findall(r"[א-ת]", folded))
    latin = len(re.findall(r"[a-z]", folded))
    return hebrew > latin if language == "he" else latin > hebrew


def refused_answer(
    visits: int, gift: str, reason: str, *, language: str, terms: GiftTerms
) -> str | None:
    """Why the whole answer is dropped, as a code with no text of it; None: it may be
    shown (its texts as `normal` reads them)."""
    if visits not in VISITS:
        return "visits"
    if any(unicodedata.category(c) in ("Cc", "Zl", "Zp") for c in gift.strip()):
        return "gift_line"
    if not 0 < len(normal(gift)) <= GIFT_CHARS:
        return "gift_length"
    if any(unicodedata.category(c).startswith("N") for c in gift):
        return "gift_digit"
    if not 0 < len(normal(reason)) <= REASON_CHARS:
        return "reason_length"
    folded_gift, folded = (
        _INNOCENT.sub(" ", loose(text)[1]) for text in (gift, reason)
    )
    if not _in_language(folded, language):
        return "language"
    # The proposed number, its replay row, and what we sent.
    ours = {visits, terms.gifts.get(visits), *sent_totals(terms).values()}
    if any(number not in ours for number in _numbers(folded)):
        return "number"
    for problem, pattern in _FORBIDDEN.items():
        if pattern.search(folded_gift) or pattern.search(folded):
            return problem
    # The gift states no number of its own: none from three up, in words either.
    if _numbers(folded_gift):
        return "gift_number"
    if not _in_language(folded_gift, language):
        return "language"
    return None
