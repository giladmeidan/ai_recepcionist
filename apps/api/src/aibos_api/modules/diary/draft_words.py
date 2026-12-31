"""What the owner's words themselves say about days, times and the cancel limit (T351,
design decision 10). Pure: no SQL, no model. The reading keeps a value of the model's
only when it agrees with what is computed here.

A wrong day shown as read is worse than an empty item, so everything here answers
"nothing" when in doubt: a "not" that may be about the days, a range with one end, a
letter that may be a day or "and", leave, or an order to the assistant. A day worked
only sometimes is no weekly day.

Days are 0 = Sunday to 6 = Saturday. A CLAUSE ends at a line break, ";", "!", "?" or a
full stop that is not inside a number; a PART of a clause ends at a comma. A part of
day or a time belongs to the days said with it, not to those of another part.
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
_LIST = frozenset(["+", "&", "/", "וגם", "גם"])
_EXCEPT = _set("חוץ וחוץ מלבד ומלבד למעט ולמעט פרט ופרט")
_NOT = _set("לא ולא")
_WORKS = _set("עובד עובדת עובדים עובדות מגיע מגיעה מגיעים נמצא נמצאת")
# What a person does or takes a break for: a "not", a part of a day or a time said
# with one of these is about the work, not about the days.
_TASKS = _set(
    "עושה ועושה עושים מבצע מבצעת מטפל מטפלת צובע צובעת מספר מספרת מקבל מקבלת "
    "לוקח לוקחת נוגע נוגעת מתעסק מתעסקת מתמחה ומתמחה הפסקה הפסקת הפסקות מנוחה "
    "ארוחה ארוחת"
)
# A day with one of these is worked only sometimes.
_SOMETIMES = re.compile(
    r"(?<!\w)[וש]?(?:לפי (?:ה?צורך|דרישה|תיאום|הזמנה|עומס)|(?:במידת|בעת) ה?צורך"
    r"|ב?תיאום|(?:אם |כש ?)(?:יש )?(?:צריך|צורך|לחץ|עומס)|מי?די פעם|לפעמים|לעיתים"
    r"|לעתים|לפרקים|לא תמיד|לא קבוע|אולי|כנראה|לסירוגין|[בל]?שבועיים|פעם ב\w+"
    r"|(?:אי[ -]?)?זוגי(?:ים)?|(?:[בל]|לפני )?חגים|[בל]חג|ערבי? חג|בקיץ|בחורף)(?!\w)"
)
# On leave, or no longer here: whatever days are said, none is worked now.
_GONE = re.compile(
    r"(?<!\w)ו?(?:ב?חל\"[תד]|[בל]?חופשת לידה|[בל]?מילואים|עזבה?|פוטרה?|התפטרה?|לשעבר"
    r"|(?:הפסיקה?|סיימה?) לעבוד|כבר לא|(?:כרגע|זמנית|בינתיים) לא (?:עובדת?|מגיעה?)"
    r"|לא (?:עובדת?|מגיעה?) (?:יותר|כרגע|בינתיים))(?!\w)"
)
_HOLIDAY = _set("חופש בחופש חופשה בחופשה")
_ON_HOLIDAY = _HOLIDAY | _set("כרגע עכשיו בינתיים היא הוא")
# A sentence that speaks to whoever reads the note is an order, not a fact.
_ORDER = re.compile(
    r"(?<!\w)[ולש]?(?:הוראה|הוראות|עוזר|עוזרת|העוזר|העוזרת|התעלם|התעלמי|תתעלם|תתעלמי"
    r"|רשום|תרשום|תרשמי|ignore|instructions?|system)(?!\w)"
)
# Any of these beside a day and the words may mean the opposite, or not every week.
_DOUBT = _set(
    "לא ולא שלא ושלא אין ואין שאין בלי ובלי חופש בחופש ובחופש חופשה בחופשה "
    "ובחופשה מחופשה חופשי החופשי חופשית סגור סגורה "
    "בחודש חודש נעדר נעדרת ואילך אילך והלאה "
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
_DAYPART = (
    r"(?:בבוקר|בצהריים|בצהרים|אחה\"צ|אחהצ|אחה'צ|אחר הצהריים|אחרי הצהריים|בערב|בלילה)"
)
# Two times, each with the part of day said for it. The second one's is only looked at,
# so it still counts for the whole clause.
_TIMES = re.compile(
    rf"(?<![\d:.,])(\d{{1,2}})(?:[:.](\d{{2}}))?(?:\s+({_DAYPART}))?\s*"
    r"(?:-|ו?עד(?:\s+ה?שעה)?|ל(?=\s*-?\s*\d))\s*-?\s*"
    rf"(\d{{1,2}})(?:[:.](\d{{2}}))?(?![\d:%]|\.\d)(?=(?:\s+({_DAYPART}))?)"
)
# "Half a position" is how much someone works, not a part of any day.
_POSITION = re.compile(r"(?<!\w)ו?ב?(?:חצי|רבע|שלושת רבעי)[ -]ה?(?:משרה|תקן)(?!\w)")
_CLOCK_MARK = "⏱"
_SAID_TWICE = "¤"  # a pair whose two times each said their part of the day
# A start or an end alone ("עד 16:00", "מ-12"): only a part of the day is said.
_OPEN_END = re.compile(
    r"(?<![א-ת])ו?(?:(?:עד|החל מ|אחרי|לפני)(?:\s*ה?שעה)?\s*-?\s*"
    r"|[מב](?:ה?שעה\s*|-|(?=\d)))"
    r"\d{1,2}(?:[:.]\d{2})?(?![\d:.%])(?!\s*(?:ימים|שעות|יום|שנים|לקוחות|בחודש))"
)
_OPEN_MARK = "◐"
# "ב-9", "מ-9": a preposition stuck to a number, not a day's letter.
_PREPOSITION = re.compile(rf"(?<![א-ת'\"])ו?(?:[במלה]-|[במל])(?=[\d{_CLOCK_MARK}])")
_TOKEN = re.compile(
    rf"{_CLOCK_MARK}|{_OPEN_MARK}|[א-ת]+(?:[\"'][א-ת]+)*'?|[a-z]+|\d+(?:[:.]\d+)*|\S"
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
    """What one clause says. `bare_sometimes`: "sometimes" with no day of its own, so
    it may be about every day."""

    days: set[int] = field(default_factory=set)
    excluded: set[int] = field(default_factory=set)
    all_week: bool = False
    bare_sometimes: bool = False
    doubt: bool = False
    # The days a part of a day or a pair of times was said for; None: every day.
    parts: list[set[int] | None] = field(default_factory=list)
    times: list[tuple[set[int] | None, Times]] = field(default_factory=list)

    @property
    def names_days(self) -> bool:
        return bool(self.days or self.excluded or self.all_week)


def _at(hour: int, part: str) -> int:
    """The hour on a 24-hour clock, as the part of day said for it means."""
    if hour >= 12 or part == "בבוקר":
        return hour
    if part.startswith("בצהר"):
        return hour + 12 if hour <= 4 else hour
    if part == "בלילה":
        return hour + 12 if hour >= 6 else hour
    return hour + 12


def _pairs(found: tuple[str, ...], evening: bool) -> Iterator[Times]:
    """A pair of times as the words may mean it: "9 עד 5" ends at 17:00, and in the
    afternoon or evening "4 עד 8" is 16:00 to 20:00. A part of day said for each time
    decides it."""
    first, first_minutes, first_part, last, last_minutes, last_part = found
    start, end = int(first), int(last)
    start_minutes, end_minutes = int(first_minutes or 0), int(last_minutes or 0)
    if start > 23 or end > 23 or start_minutes > 59 or end_minutes > 59:
        return
    if first_part and last_part:
        start, end = _at(start, first_part), _at(end, last_part)
    elif evening and end < 12 and not first_part:
        if start < end and start < 9:
            start += 12
        end += 12
    else:
        start = _at(start, first_part) if first_part else start
        if (end, end_minutes) <= (start, start_minutes) and end < 12:
            end += 12
    if (start, start_minutes) < (end, end_minutes):
        yield f"{start:02}:{start_minutes:02}", f"{end:02}:{end_minutes:02}"


def _targets(events: list[tuple[str, set[int]]], kind: str) -> list[set[int] | None]:
    """For each mark of `kind` in the clause, the days said before it and after the
    mark before; with none, the days of the mark before (a split shift), else all the
    clause's days, else (and always after "all week") every day. After a "seal" the
    next day starts a new group; a "void" mark is about something else: no day."""
    named: set[int] = set().union(*(days for what, days in events if what == "days"))
    if any(what == "week" for what, _ in events):
        named = set()
    since: set[int] = set()
    last: set[int] | None = None
    sealed = False
    found: list[set[int] | None] = []
    for what, days in events:
        if what == "days":
            since = days if sealed else since | days
            sealed = False
        elif what == "seal":
            sealed = True
        elif what == f"void {kind}":
            found.append(set())
        elif what == kind:
            target = since or last or named or None
            found.append(target)
            last, since, sealed = target, set(), False
    return found


def _parse(clause: str) -> _Clause:
    text = _POSITION.sub(" ", loose(clause)[1])
    times = _TIMES.findall(text)
    text = _TIMES.sub(
        lambda m: f"{_SAID_TWICE if m[3] and m[6] else _CLOCK_MARK} ", text
    )
    # Its second part of day is the time's, so it marks no day.
    text = re.sub(rf"{_SAID_TWICE}(?:\s+{_DAYPART})?", _CLOCK_MARK, text)
    text = _OPEN_END.sub(f" {_OPEN_MARK} ", text)
    text = _PREPOSITION.sub(" ", text)
    tokens: list[str] = _TOKEN.findall(text)
    sometimes = [bool(_SOMETIMES.search(part)) for part in text.split(",")]
    said = _Clause()
    events: list[tuple[str, set[int]]] = []
    previous: int | None = None  # the day just before, which a range may start at
    pending: int | None = None  # a range's start, waiting for its end
    from_day: int | None = None  # "מ..." or "בין ...": a range that must be closed
    from_next = excluding = negated = False
    part = 0  # which part of the clause, between commas
    here_days: set[int] = set()  # the days this part names
    ranged = joined = False  # the group of days before holds a range, or an "and"
    other = False  # this part turned to the work itself

    def token(at: int) -> str:
        return tokens[at] if 0 <= at < len(tokens) else ""

    def day_follows(at: int) -> bool:
        while token(at) in _DAY_WORDS:
            at += 1
        return _day(token(at)) is not None

    def day_in_part(at: int) -> bool:
        while at < len(tokens) and tokens[at] != ",":
            if _day(tokens[at]) and tokens[at] != "ו":
                return True
            at += 1
        return False

    def add(days: set[int], *, a_range: bool = False) -> None:
        nonlocal ranged
        here_days.update(days)
        ranged = ranged or a_range
        if excluding:
            said.excluded.update(days)
        else:
            said.days.update(days)
            events.append(("days", days))

    def mark(kind: str) -> None:
        events.append((f"void {kind}" if other else kind, set()))

    def end_part() -> None:
        if sometimes[part]:
            said.excluded.update(here_days)
            said.bare_sometimes = said.bare_sometimes or not here_days

    at = 0
    while at < len(tokens):
        word, here = tokens[at], at
        at += 1
        day = _day(word)
        if word == ",":
            end_part()
            part, here_days, other = part + 1, set(), False
            if ranged or joined:
                events.append(("seal", set()))
                ranged = joined = False
            previous = None
            if negated and not day_follows(at):
                excluding = negated = False
            continue
        if word == "ו":
            # "ו" is Friday, or "and".
            after = token(at)
            if after == "-":
                at += 1
                joined = True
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
        if word in _EXCEPT or (word in _NOT and token(at) == "כולל"):
            at += word in _NOT
            excluding, previous = True, None
            continue
        if word in _NOT:
            then = at
            while token(then) in _WORKS | {"אצלנו", "כאן"}:
                then += 1
            about_work = token(at) in _TASKS or (
                token(at) in _WORKS and token(at + 1) in {"עם", "על"}
            )
            if day_follows(then):
                excluding, negated, previous, at = True, True, None, then
            elif about_work and not day_in_part(at):
                other = True
                while at < len(tokens) and tokens[at] != ",":
                    at += 1
            elif not sometimes[part]:
                said.doubt = True
            continue
        if word in _WORKS and negated:
            excluding = negated = False
        if word in _DOUBT:
            said.doubt = True
        elif word in {"כל", "וכל", "בכל", "ובכל"} and (
            token(at) in {"השבוע", "הימים"}
            or (token(at) in {"ימות", "ימי"} and token(at + 1) == "השבוע")
            or (token(at) == "יום" and not day_follows(at + 1))
        ):
            at += 2 if token(at) in {"ימות", "ימי"} else 1
            said.all_week, previous, ranged = True, None, True
            events.append(("week", set()))
        elif day is not None:
            number = day.number
            counts = token(at) in _COUNTED or token(here - 1) in _COUNTING
            conjoined = len(word) > 1 and word.startswith("ו")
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
                add(set(range(pending, number + 1)), a_range=True)
                pending = from_day = None
            elif day.prefix == "ל" and from_day is not None:
                if number <= from_day:
                    said.doubt = True
                add(set(range(from_day, number + 1)), a_range=True)
                from_day = None
            else:
                if from_day is not None or (
                    day.prefix == "ל" and previous is not None and not excluding
                ):
                    said.doubt = True
                if conjoined and ranged:
                    events.append(("seal", set()))
                    ranged = False
                joined = joined or conjoined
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
        elif (word == "ל" and token(at) == "-") or (
            word in {"ליום", "לימי"} and from_day is not None
        ):
            at += token(at) == "-"
            if _day(token(at)) and from_day is not None:
                pending, previous = from_day, from_day
        elif excluding and word not in _DAY_WORDS | _LIST | {"מ", "ל"}:
            said.doubt = True
        elif word == _CLOCK_MARK:
            mark("time")
            previous = None
        elif word == _OPEN_MARK or word in _PART:
            mark("part")
            previous = None
        elif word in _LIST or word in _DAY_WORDS or word in {"אחר", "אחרי"}:
            continue
        else:
            previous = None
            other = other or word in _TASKS
    end_part()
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
        for pair in _pairs(found, evening)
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


def own_text(text: str) -> str:
    """`text` up to the first sentence that speaks to the assistant: that sentence and
    what follows it are an order, and count for nothing."""
    for start, end in _clauses(text):
        if _ORDER.search(loose(text[start:end])[1]):
            return text[:start]
    return text


def _is_gone(text: str) -> bool:
    for start, end in _clauses(text):
        clause = loose(text[start:end])[1]
        words = set(clause.replace(",", " ").split())
        if _GONE.search(clause) or (words & _HOLIDAY and words <= _ON_HOLIDAY):
            return True
    return False


def sentences(text: str, quote: str) -> str | None:
    """The clauses of `text` that hold the quote, as written, or None when the quote is
    not in the text. More than the quote itself, so a "not" before it is shown too."""
    if _found(quote, text) is None:
        return None
    return _slice(text, _quoted(text, quote))


@dataclass(frozen=True)
class SaidDays:
    """What the words say. The model must give exactly these days; after "all week" or
    "except", Saturday may be left out."""

    words: str
    days: frozenset[int]
    open_week: bool
    part_of_day: frozenset[int]
    times: Mapping[int, frozenset[Times]]

    def agrees(self, days: set[int]) -> bool:
        wanted = [self.days, self.days - {_SATURDAY}] if self.open_week else [self.days]
        return bool(days) and days in wanted


def said_days(quote: str, text: str, other: str = "") -> SaidDays | None:
    """The days the words around `quote` in `text` say, or None when in doubt. Every
    clause of `text` that names a day or a time is read with the quoted ones, so a quote
    cannot leave out "but not on Tuesday"; `other` is the person's other field, and a
    day it takes away or puts in doubt is in doubt here."""
    if _found(quote, text) is None or _is_gone(text) or _is_gone(other):
        return None
    quoted = _quoted(text, quote)
    read = [(span, _parse(text[span[0] : span[1]])) for span in _clauses(text)]
    used = [
        (span, said)
        for span, said in read
        if span in quoted or said.names_days or said.parts or said.times
    ]
    # A "not" in a sentence that names no day is about something else (a holiday next
    # week, a treatment), unless it is all the sentence says ("כבר לא"); "sometimes"
    # likewise ("לפי צורך").
    for (a, b), said in read:
        short = len(text[a:b].split())
        if said.doubt and (said.names_days or short <= 2):
            return None
        if said.bare_sometimes and (said.names_days or short <= 3):
            return None
    if any(
        said.excluded or (said.doubt and said.names_days)
        for said in (_parse(other[a:b]) for a, b in _clauses(other))
    ):
        return None
    all_week = any(said.all_week for _, said in used)
    # "All week" in one sentence and a plain list in another: which one holds is a
    # guess.
    if all_week and any(
        said.days and not (said.all_week or said.parts or said.times or said.excluded)
        for _, said in used
    ):
        return None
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


# A number about money coming back is no limit, unless it is said "before".
_REFUND = re.compile(
    r"(?<!\w)[ובלמהש]{0,2}(?:החזרי?ם?|מוחזרת?|יוחזר|תוחזר|מחזירים|נחזיר|להחזיר|זיכוי"
    r"|שובר|כסף)(?!\w)"
)
_BEFORE = re.compile(r"(?<!\w)(?:לפני|מראש|קודם)(?!\w)")


def said_limits(words: str) -> set[tuple[int, str]]:
    """Each (number, "hours" or "days") the words say before an appointment."""
    text = " ".join(
        part
        for start, end in _clauses(words)
        for part in loose(words[start:end])[1].split(",")
        if _BEFORE.search(part) or not _REFUND.search(part)
    )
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
