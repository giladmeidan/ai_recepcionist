"""What the owner's words themselves say about days, times and the cancel limit (T351,
design decision 10). Pure: no SQL, no model. The reading keeps a value of the model's
only when it agrees with what is computed here.

A wrong day shown as read is worse than an empty item, so everything here answers
"nothing" when in doubt: a "not", a holiday, every other week, a range with one end, a
letter that may be a day or "and".

Days are 0 = Sunday to 6 = Saturday. A CLAUSE ends at a line break, ";", "!", "?" or a
full stop that is not inside a number.
"""

import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field

from aibos_api.core.quotes import loose, normal, owner_words

_WEEK = frozenset(range(7))
_SATURDAY = 6

_NAMES = {
    "ראשון": 0,
    "שני": 1,
    "שלישי": 2,
    "רביעי": 3,
    "חמישי": 4,
    "שישי": 5,
    "ששי": 5,
    "שבת": 6,
    "שבתות": 6,
}
# "ה" before a weekday's name makes it an ordinal ("the first"), but not before Shabbat.
_NAME = re.compile(r"ו?ש?(מ|ב|ל)?(ראשון|שני|שלישי|רביעי|חמישי|שישי|ששי)")
_SHABBAT = re.compile(r"ו?ש?(מ|ב|ל|ה|מה|בה)?(שבת|שבתות)")
# A day's letter. After "מ", "ב" or "ל", and for "ש", only with a geresh: "מה", "לה" and
# "בה" are words.
_LETTER = re.compile(r"(ו)?([מבל])?([אבגדהוש])(')?")
_LETTERS = "אבגדהוש"


def _set(words: str) -> frozenset[str]:
    return frozenset(words.split())


_DAY_WORDS = _set(
    "יום ימי ימים בימים בימי ביום וביום ובימי ובימים מיום מימי ליום לימי לימים"
)
# Words that change nothing: with only these around the days, the list is plain.
_FILLERS = _DAY_WORDS | _set(
    "עובד עובדת עובדים עובדות מגיע מגיעה מגיעים נמצא נמצאת רק בלבד כל וכל בשבוע "
    "בין מ ל ב בשעות שעות משעה וגם גם אחר אחרי"
)
_LIST = frozenset([",", "+", "&", "/", "וגם", "גם"])
_EXCEPT = _set("חוץ וחוץ מלבד ומלבד למעט ולמעט פרט ופרט")
# Any of these beside a day and the words may mean the opposite, or not every week.
_DOUBT = _set(
    "לא ולא שלא ושלא אין ואין שאין בלי ובלי חופש בחופש ובחופש חופשה בחופשה "
    "ובחופשה מחופשה חופשי החופשי חופשית סגור סגורה לסירוגין לפעמים לעיתים לעתים "
    "אולי כנראה שבועיים בשבועיים לשבועיים בחודש חודש נעדר נעדרת ואילך אילך והלאה "
    "אינה אינו איני אינני אינם ואינה ואינו ללא וללא פחות לבד מינוס או "
    "הפסיקה הפסיק לשעבר בעבר במקום עזבה עזב עסוקה עסוק לומדת לומד לימודים "
    'בלימודים מילואים במילואים חופשת בחופשת לחופשת לחופשה לחופש חל"ת בחל"ת'
)
# "שני" beside these counts something ("two days", "every other week").
_COUNTED = _set("ימים פעמים שעות בחודש")
_COUNTING = _set("שבוע בשבוע פעם")
_EVENING = _set("אחהצ אחה\"צ אחה'צ בערב ובערב בערבים ערבים")
_PART = _EVENING | _set(
    "צהריים צהרים בצהריים הצהריים הצהרים מהצהריים מהצהרים בוקר בבוקר הבוקר "
    "ובבוקר בקרים בבקרים לילה בלילה חצי וחצי לפנות"
)

_CLAUSE_END = re.compile(r"[;!?\n\r]+|(?<!\d)\.|\.(?!\d)")
_TIMES = re.compile(
    r"(?<![\d:.,])(\d{1,2})(?:[:.](\d{2}))?\s*"
    r"(?:-|ו?עד(?:\s+ה?שעה)?|ל(?=\s*-?\s*\d))\s*-?\s*"
    r"(\d{1,2})(?:[:.](\d{2}))?(?![\d:%]|\.\d)"
)
_CLOCK_MARK = "⏱"
# "ב-9", "מ-9": a preposition stuck to a number, not a day's letter.
_PREPOSITION = re.compile(rf"(?<![א-ת'\"])ו?(?:[במלה]-|[במל])(?=[\d{_CLOCK_MARK}])")
_TOKEN = re.compile(
    rf"{_CLOCK_MARK}|[א-ת]+(?:[\"'][א-ת]+)*'?|[a-z]+|\d+(?:[:.]\d+)*|\S"
)

Times = tuple[str, str]


@dataclass(frozen=True)
class _Day:
    number: int
    prefix: str  # "", "מ", "ל" ...
    geresh: bool


def _day(token: str) -> _Day | None:
    found = _NAME.fullmatch(token) or _SHABBAT.fullmatch(token)
    if found:
        prefix = found[1] or ""
        if found[2] == "שבת" and prefix == "ל":
            return None  # "לשבת" is "to sit"
        return _Day(_NAMES[found[2]], prefix, False)
    letter = _LETTER.fullmatch(token)
    if letter is None:
        return None
    _, prefix, name, geresh = letter.groups()
    if (prefix or name == "ש") and not geresh:
        return None
    return _Day(_LETTERS.index(name), prefix or "", bool(geresh))


@dataclass
class _Clause:
    """What one clause says. `plain`: nothing in it but days and harmless words."""

    days: set[int] = field(default_factory=set)
    excluded: set[int] = field(default_factory=set)
    all_week: bool = False
    plain: bool = True
    doubt: bool = False
    # The days a part of a day or a pair of times was said for; None: every day.
    parts: list[set[int] | None] = field(default_factory=list)
    times: list[tuple[set[int] | None, Times]] = field(default_factory=list)

    @property
    def names_days(self) -> bool:
        return bool(self.days or self.excluded or self.all_week)


def _pairs(found: list[tuple[str, ...]], evening: bool) -> Iterator[Times]:
    """Each pair of times as the words may mean it: "9 עד 5" ends at 17:00, and in the
    afternoon or evening "4 עד 8" is 16:00 to 20:00."""
    for first, first_minutes, last, last_minutes in found:
        start, end = int(first), int(last)
        start_minutes, end_minutes = int(first_minutes or 0), int(last_minutes or 0)
        if start > 23 or end > 23 or start_minutes > 59 or end_minutes > 59:
            continue
        if evening and end < 12:
            if start < end and start < 9:
                start += 12
            end += 12
        elif (end, end_minutes) <= (start, start_minutes) and end < 12:
            end += 12
        if (start, start_minutes) < (end, end_minutes):
            yield f"{start:02}:{start_minutes:02}", f"{end:02}:{end_minutes:02}"


def _targets(events: list[tuple[str, set[int]]], kind: str) -> list[set[int] | None]:
    """For each mark of `kind` in the clause, the days said before it and after the
    mark before; with none, the days of the mark before (a split shift), else all the
    clause's days, else (and always after "all week") every day."""
    named: set[int] = set().union(*(days for what, days in events if what == "days"))
    if any(what == "week" for what, _ in events):
        named = set()
    since: set[int] = set()
    last: set[int] | None = None
    found: list[set[int] | None] = []
    for what, days in events:
        if what == "days":
            since |= days
        elif what == kind:
            target = since or last or named or None
            found.append(target)
            last, since = target, set()
    return found


def _parse(clause: str) -> _Clause:
    text = loose(clause)[1]
    times = _TIMES.findall(text)
    text = _PREPOSITION.sub(" ", _TIMES.sub(f"{_CLOCK_MARK} ", text))
    tokens: list[str] = _TOKEN.findall(text)
    said = _Clause()
    events: list[tuple[str, set[int]]] = []
    previous: int | None = None  # the day just before, which a range may start at
    pending: int | None = None  # a range's start, waiting for its end
    from_day: int | None = None  # "מ..." or "בין ...": a range that must be closed
    from_next = excluding = False

    def token(at: int) -> str:
        return tokens[at] if 0 <= at < len(tokens) else ""

    def day_follows(at: int) -> bool:
        while token(at) in _DAY_WORDS:
            at += 1
        return _day(token(at)) is not None

    def add(days: set[int]) -> None:
        if excluding:
            said.excluded.update(days)
        else:
            said.days.update(days)
            events.append(("days", days))

    at = 0
    while at < len(tokens):
        word, here = tokens[at], at
        at += 1
        day = _day(word)
        if word == "ו":
            # "ו" is Friday, or "and".
            after = token(at)
            if after == "-":
                at += 1
                continue
            if pending is None and _day(after):
                said.doubt = True
                continue
            if pending is None:
                if previous is None and not said.days:
                    continue
                if after.isalpha() and after not in _PART | _EXCEPT | {"בלבד", "רק"}:
                    said.doubt = True
                    continue
        if word in _EXCEPT or (word in {"לא", "ולא"} and token(at) == "כולל"):
            at += word in {"לא", "ולא"}
            excluding, previous = True, None
        elif word in _DOUBT:
            said.doubt = True
        elif word in {"כל", "וכל", "בכל", "ובכל"} and (
            token(at) in {"השבוע", "הימים"}
            or (token(at) in {"ימות", "ימי"} and token(at + 1) == "השבוע")
            or (token(at) == "יום" and not day_follows(at + 1))
        ):
            at += 2 if token(at) in {"ימות", "ימי"} else 1
            said.all_week, previous = True, None
            events.append(("week", set()))
        elif day is not None:
            number = day.number
            counts = token(at) in _COUNTED or token(here - 1) in _COUNTING
            if "שני" in word and counts:
                said.doubt = True
            elif number == 0 and token(at) == "לציון":
                continue
            elif word == "ב" and token(at) == "-":
                # "ב-ג'" is "on Tuesday", "ב-ד" is Monday to Wednesday.
                last = _day(token(at + 1))
                said.doubt = said.doubt or bool(last and last.geresh)
            if pending is not None:
                if number <= pending:
                    said.doubt = True
                add(set(range(pending, number + 1)))
                pending = from_day = None
            elif day.prefix == "ל" and from_day is not None:
                if number <= from_day:
                    said.doubt = True
                add(set(range(from_day, number + 1)))
                from_day = None
            else:
                if from_day is not None or (
                    day.prefix == "ל" and previous is not None and not excluding
                ):
                    said.doubt = True
                add({number})
                if (day.prefix == "מ" or from_next) and not excluding:
                    from_day = number
            previous, from_next = number, False
        elif word in {"עד", "ועד", "-"}:
            if day_follows(at):
                if previous is not None:
                    pending = previous
                elif word != "-":
                    said.doubt = True
        elif word in {"בין", "מיום", "מימי"} or (
            word == "מ" and (token(at) == "-" or day_follows(at))
        ):
            from_next = True
            if token(at) == "-":
                at += 1
        elif word == "ל" and token(at) == "-":
            at += 1
            following = _day(token(at))
            if following and from_day is not None:
                pending, previous = from_day, from_day
        elif excluding and word not in _DAY_WORDS | _LIST | {"מ", "ל"}:
            said.doubt = True
        elif word == _CLOCK_MARK:
            events.append(("time", set()))
            previous = None
        elif word in _PART:
            events.append(("part", set()))
            previous = None
        elif word in _LIST or word in _DAY_WORDS or word in {"אחר", "אחרי"}:
            continue
        elif word in _FILLERS or word.isdigit():
            previous = None
        else:
            previous = None
            if word[0].isalpha():
                said.plain = False
    if from_day is not None or (from_next and not said.days):
        said.doubt = True
    evening = any(word in _EVENING for word in tokens) or any(
        word in {"אחר", "אחרי"} and token(at + 1) in _PART
        for at, word in enumerate(tokens)
    )
    said.parts = _targets(events, "part")
    said.times = [
        (target, pair)
        for target, found in zip(_targets(events, "time"), times, strict=False)
        for pair in _pairs([found], evening)
    ]
    return said


def _clauses(text: str) -> list[tuple[int, int]]:
    """Where each clause of a text starts and ends."""
    spans, start = [], 0
    for end in _CLAUSE_END.finditer(text):
        spans.append((start, end.start()))
        start = end.end()
    spans.append((start, len(text)))
    return [(a, b) for a, b in spans if text[a:b].strip()]


def _found(quote: str, text: str) -> str | None:
    return owner_words(quote, [text], min_words=1, min_chars=2)


def _quoted(text: str, quote: str) -> list[tuple[int, int]]:
    """The clauses that hold the quote; every clause when it runs across them."""
    spans = _clauses(text)
    return [(a, b) for a, b in spans if _found(quote, text[a:b])] or spans


def _slice(text: str, spans: list[tuple[int, int]]) -> str:
    """The owner's text from the first of these clauses to the last, as written."""
    return normal(text[min(a for a, _ in spans) : max(b for _, b in spans)])


def sentences(text: str, quote: str) -> str | None:
    """The clauses of `text` that hold the quote, as written, or None when the quote is
    not in the text. More than the quote itself, so a "not" before it is shown too."""
    if _found(quote, text) is None:
        return None
    return _slice(text, _quoted(text, quote))


@dataclass(frozen=True)
class SaidDays:
    """What the words say. `plain`: the model must give exactly these days (after "all
    week" or "except", Saturday may be left out); otherwise no day outside them."""

    words: str
    days: frozenset[int]
    plain: bool
    open_week: bool
    part_of_day: frozenset[int]
    times: Mapping[int, frozenset[Times]]

    def agrees(self, days: set[int]) -> bool:
        if not days or not days <= self.days:
            return False
        if not self.plain:
            return True
        wanted = [self.days, self.days - {_SATURDAY}] if self.open_week else [self.days]
        return days in wanted


def said_days(quote: str, text: str, other: str = "") -> SaidDays | None:
    """The days the words around `quote` in `text` say, or None when in doubt. Every
    clause of `text` that names a day or a time is read with the quoted ones, so a quote
    cannot leave out "but not on Tuesday"; `other` is the person's other field, and a
    day it puts in doubt is in doubt here."""
    if _found(quote, text) is None:
        return None
    quoted = _quoted(text, quote)
    read = [(span, _parse(text[span[0] : span[1]])) for span in _clauses(text)]
    used = [
        (span, said)
        for span, said in read
        if span in quoted or said.names_days or said.parts or said.times
    ]
    # A "not" in a sentence that names no day is about something else (a holiday next
    # week, a treatment), unless it is all the sentence says ("כבר לא").
    if any(
        said.doubt and (said.names_days or len(text[a:b].split()) <= 2)
        for (a, b), said in read
    ) or any(
        said.doubt and said.names_days
        for said in (_parse(other[a:b]) for a, b in _clauses(other))
    ):
        return None
    all_week = any(said.all_week for _, said in used)
    included = set(_WEEK) if all_week else set().union(*(s.days for _, s in used))
    excluded = set().union(*(s.excluded for _, s in used))
    days = frozenset(included - excluded)
    if not days:
        return None
    part: set[int] = set()
    general: set[Times] = set()  # times said for no day in particular
    times: dict[int, set[Times]] = {}
    for _, said in used:
        for target in said.parts:
            part |= _WEEK if target is None else target
        for target, pair in [] if said.doubt else said.times:
            if target is None:
                general.add(pair)
            for day in target or ():
                times.setdefault(day, set()).add(pair)
    return SaidDays(
        words=_slice(text, [span for span, _ in used]),
        days=days,
        plain=all(said.plain for _, said in used),
        open_week=all_week or bool(excluded),
        part_of_day=frozenset(part),
        times={day: frozenset(times.get(day, general)) for day in days},
    )


# --- the cancel limit ----------------------------------------------------------------

_UNITS = {"שעות": "hours", "שעה": "hours", "ימים": "days", "יום": "days"}
_MINUTES = {"hours": 60, "days": 1440}
_MOST_MINUTES = 20160  # `Rules.cancel_until_minutes`
_COUNTS = {
    "אחת": 1,
    "אחד": 1,
    "שתי": 2,
    "שני": 2,
    "שלוש": 3,
    "שלושה": 3,
    "ארבע": 4,
    "ארבעה": 4,
    "חמש": 5,
    "חמישה": 5,
    "שש": 6,
    "שישה": 6,
    "שבע": 7,
    "שבעה": 7,
    "שמונה": 8,
    "תשע": 9,
    "תשעה": 9,
    "עשר": 10,
    "עשרה": 10,
}
# Before a number word these make a bigger number ("עשרים וארבע"): no limit is read.
_BIGGER = _set(
    "עשרים שלושים ארבעים חמישים שישים שבעים שתים שתיים שנים אחת אחד שלוש ארבע "
    "חמש שש שבע שמונה תשע"
)
_IN_DIGITS = re.compile(
    r"(?<![\d.,:])(?<!\d-)(?<!\d עד )(\d{1,3})(?:\s*-\s*|\s*)(שעות|שעה|ימים|יום)(?!\w)"
)
_IN_WORDS = re.compile(
    rf"(?<!\w)(?:[ובלמה]{{1,2}})?({'|'.join(_COUNTS)})\s+(שעות|ימים)(?!\w)"
)
_TWO = re.compile(r"(?<!\w)(?:[ובלמה]{1,2})?(שעתיים|יומיים)(?!\w)")
# "יום לפני", "שעה מראש": one of them, with no number, and only after one of these
# words: "חצי שעה לפני" is not an hour.
_BEFORE_ONE = frozenset(["", "עד", "ועד", "לפחות", "לבטל", "להודיע", "ביטול"])
_ONE = re.compile(r"(?<!\w)(שעה|יום)(?=\s+(?:לפני|מראש|קודם)(?!\w))")


def said_limits(words: str) -> set[tuple[int, str]]:
    """Each (number, "hours" or "days") the words say before an appointment."""
    text = loose(words)[1]
    if "וחצי" in text or "ורבע" in text:
        return set()  # "שעתיים וחצי" is neither two hours nor a whole number
    found = {(int(n), _UNITS[unit]) for n, unit in _IN_DIGITS.findall(text)}
    for match in _IN_WORDS.finditer(text):
        before = text[: match.start()].split()
        if not before or before[-1] not in _BIGGER:
            found.add((_COUNTS[match[1]], _UNITS[match[2]]))
    found |= {(2, "hours" if w == "שעתיים" else "days") for w in _TWO.findall(text)}
    for match in _ONE.finditer(text):
        before = text[: match.start()].split()
        if (before[-1].strip(",.:;()") if before else "") in _BEFORE_ONE:
            found.add((1, _UNITS[match[1]]))
    return found


def limit_minutes(amount: int, unit: str, words: str, statement: str) -> int | None:
    """The limit in minutes when `words` say this number and unit, and the whole policy
    says one limit only: with two, which one is meant is a guess."""
    if (amount, unit) not in said_limits(words):
        return None
    if len({n * _MINUTES[u] for n, u in said_limits(statement)}) != 1:
        return None
    minutes = amount * _MINUTES[unit]
    return minutes if minutes <= _MOST_MINUTES else None
