"""What a reply not yet sent has wrong, on a calendar that knows people (T352): it asks
whether to book, or reads a booking back, in the model's own words, where code writes
that message (`diary_summary`); or it offers a time that no look of the chat returned.

It accepts nothing and refuses nothing. The guard (`confirmation`) stays the only judge
of a booking, and these read with its own functions."""

import datetime
import html
import re
from collections.abc import Iterable, Sequence

from aibos_api.modules.tools.confirmation import (
    _QUESTION,
    _SENTENCE_END,
    _Days,
    _names_day,
    asks_to_book,
    days_in,
    named_times,
    normalised,
    times_named,
)
from aibos_api.modules.tools.contracts import LookedTime

# Her reply says whose booking it is.
_FOR_A_NAME = re.compile(
    r"(?<![א-ת])(?:על ה?שם|בשם|ה?שם)[\s:]|\b[Nn]ame\b"
    r"|\bfor\s+(?!(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun|The|A)[a-z]*\b)[A-Z]"
)
_ASKS_THE_NAME = re.compile(
    r"(?:איזה|מה|מהו)\s+ה?שם(?![א-ת])|(?<![א-ת])את השם של(?:ך|כם|כן)(?![א-ת])"
    r"|(?<![א-ת])(?<!על )(?:ל?שמך|השם המלא)(?![א-ת])"
    r"|(?<![א-ת])[ול]?ה?שם(?:\s+(?:מלא|שלך|שלכם))*\s*\?"
    r"|\b(?:what|which|(?<!under )your)\s+(?:full\s+|is\s+your\s+)?name\b",
    re.IGNORECASE,
)
# "Before I book it, how long is the hair?" asks the salon's question, not to book.
_BEFORE_IT = re.compile(
    r"(?<![א-ת])ו?לפני ש[^,?.\n]*|\bbefore (?:i|we) (?:book|confirm)[^,?.\n]*",
    re.IGNORECASE,
)


def _fits_day(days: _Days, start: datetime.date, today: datetime.date) -> bool:
    """May the text mean this day: it names it, names no day, or names only its
    weekday."""
    if _names_day(days, start, today):
        return True
    return (
        not days.dates
        and not days.offsets
        and (not days.weekdays or start.weekday() in days.weekdays)
    )


# A question of hers that means "shall I book it", in words the guard may not read so.
_BOOKING = re.compile(
    r"קבע|קבוע|קביע|קובע|אשר|אישור|שריין|לשמור|להזמין|נכון|\b(?:book|booking|confirm"
    r"|reserve|schedule|correct|go ahead)\b",
    re.IGNORECASE,
)
_ASKS_ELSE_OPEN = re.compile(
    r"(?<![א-ת])(?:מה|מהו|איזה|איזו|אילו|מי|מתי|איך|כמה|האם יש|יש לך|יש לכם)(?![א-ת])"
    r"|\b(?:what|which|who|when|how|do you have|any)\b",
    re.IGNORECASE,
)


def _means_to_book(text: str) -> bool:
    """Does a question of hers mean "shall I book it?", in words the guard may not read
    so? "When shall I book?" is another question."""
    return any(
        _BOOKING.search(q) and not _ASKS_ELSE_OPEN.search(q)
        for q in _SENTENCE_END.split(text)
        if _QUESTION.search(q)
    )


def reads_back(
    reply: str,
    choices: Iterable[str],
    looked: Sequence[LookedTime],
    *,
    today: datetime.date,
    own: Sequence[str],
) -> bool:
    """Does a reply ask whether to book a looked time, or read one back as whose it
    is? Code writes that message (`diary_summary`), so she is told once to call
    `propose_booking`. Not a reply that offers several times, or asks for the name.
    `own`: the services' names and the salon's."""
    text = html.unescape(reply)
    if _ASKS_THE_NAME.search(text) or len(_offered(text, choices)) > 1:
        return False
    asked = _BEFORE_IT.sub(" ", text)
    days = days_in(normalised(text))
    return any(
        (t.start.hour, t.start.minute) in named_times(text, t.start.hour)
        and _fits_day(days, t.start.date(), today)
        and (
            asks_to_book(asked, t.start, (*own, t.person))
            or _means_to_book(asked)
            # "... on the name of Lia. All good?", or no question at all.
            or _FOR_A_NAME.search(text) is not None
        )
        for t in looked
    )


# "Michal is free on Tuesday at 10:00. Does that suit you?" asks for the yes too.
_AGREES = re.compile(
    r"(?<![א-ת])(?:מתאים|מתאימה|נוח|בסדר|להמשיך|להתקדם|סגור|מאשרת?|טוב)(?![א-ת])"
    r"|\b(?:suits?|works?|ok|okay|good|fine|proceed|sounds?)\b",
    re.IGNORECASE,
)


def _asks_only_to_agree(text: str) -> bool:
    """Is every question of hers one that only wants a "fine"? Not about a message."""
    questions = [q for q in _SENTENCE_END.split(text) if _QUESTION.search(q)]
    return not _A_REQUEST.search(text) and all(
        _AGREES.search(q) and not _ASKS_ELSE_OPEN.search(q) for q in questions
    )


def leaves_it_open(
    reply: str, choices: Iterable[str], looked: Sequence[LookedTime]
) -> bool:
    """Free times are known, and a reply waits for the summary without calling for it:
    it asks whether to book with no time beside it, asks only whether one time suits, or
    asks nothing at all ("Michal is free on Tuesday at 10:00.")? Not one that offers
    several times, or asks for the name."""
    text, labels = html.unescape(reply), list(choices)
    if not looked or _ASKS_THE_NAME.search(text) or len(_offered(text, labels)) > 1:
        return False
    if _QUESTION.search(text):
        asked = _BEFORE_IT.sub(" ", text)
        return _asks_only_to_agree(asked) or (
            not times_named(text) and _means_to_book(asked)
        )
    return not labels


def offers_a_time(sentence: str) -> bool:
    """May a sentence offer a time, in digits or words? One that says a single time is
    taken does not. Read widely: it only decides what stands above a summary."""
    found = [(c, named_times(c, 12)) for c in _CLAUSE.split(sentence.replace("’", "'"))]
    if len({t for _, times in found for t in times}) > 1:
        return True
    return any(times and not _NOT.search(c) for c, times in found)


# A clause says one thing of a time: "10:00 is taken, shall I book 10:30?" is two.
_CLAUSE = re.compile(
    r"(?<=[?؟!])|[,;](?=\s)|\.(?=\s|$)|\n|\s(?=(?:אבל|אך|but)\s)", re.IGNORECASE
)
# "Until 19:00", "after 16:00", "09:00-19:00", "we are open": no start is offered.
_EDGE = re.compile(
    r"(?<![א-ת])ו?(?:עד|אחרי|לפני|בין|החל|ה?פתוח(?:ה|ים|ות)?|ה?סגור(?:ה|ים|ות)?)(?![א-ת])"
    r"|\b(?:until|till|after|before|between|from|open|opens|closed?|closes)\b"
    r"|\d\d:\d\d\s*[-–—]\s*\d\d:\d\d",
    re.IGNORECASE,
)
_FREE = re.compile(
    r"(?<![א-ת])ו?(?:פנוי(?:ה|ים|ות)?|יש(?: לנו)? (?:תור|מקום)"
    r"|אפשר(?= (?:ביום|ב-|בשעה)))(?![א-ת])|\b(?:free|available|works)\b",
    re.IGNORECASE,
)
_NOT = re.compile(
    r"(?<![א-ת])ו?(?:לא|אין|אינו|אינה|ה?תפוס(?:ה|ים|ות)?|נתפסה?)(?![א-ת])"
    r"|\b(?:no|not|taken|booked)\b|n't\b",
    re.IGNORECASE,
)


# She offers to pass a wish on to the salon, which approves its bookings: no offer.
_A_REQUEST = re.compile(r"הודעה|בקשה|לצוות|\b(?:message|request|team)\b", re.IGNORECASE)


def _may_offer(text: str) -> list[str]:
    """The clauses that may offer the time they name; the others say it is taken, name
    the opening hours, or the edge of a stretch."""
    return [
        c
        for c in _CLAUSE.split(text.replace("’", "'"))
        if times_named(c) and not _EDGE.search(c) and not _NOT.search(c)
    ]


def _offered(text: str, choices: Iterable[str]) -> set[tuple[int, int]]:
    """The clock times a reply may be offering."""
    return {t for c in (*_may_offer(text), *choices) for t in times_named(c)}


def unlooked_time(
    reply: str,
    choices: Iterable[str],
    looked: Sequence[LookedTime],
    *,
    today: datetime.date,
    booked: Iterable[tuple[int, int]] = (),
    own: Iterable[str] = (),
) -> str | None:
    """The first time (HH:MM) a reply offers that no look of this chat returned on the
    day it names: in a choice, in a question whether to book, or said to be free. The
    customer's own wish given back as if it were free is one. `booked`: the clock times
    of the customer's bookings, which may be spoken of. Digits only."""
    allowed = set(booked)
    whole = days_in(html.unescape(reply))
    names = tuple(own)

    def unknown(text: str, days: _Days) -> str | None:
        for clock in sorted(times_named(text) - allowed):
            if not any(
                (t.start.hour, t.start.minute) == clock
                and _fits_day(days, t.start.date(), today)
                for t in looked
            ):
                return f"{clock[0]:02d}:{clock[1]:02d}"
        return None

    for label in choices:
        times = times_named(label)
        if len(times) == 1 and not _EDGE.search(label):
            found = unknown(label, days_in(label))
            if found is not None:
                return found
    text = html.unescape(reply).replace("’", "'")
    if _A_REQUEST.search(text):
        return None
    clauses = _may_offer(text)
    spoken = {clock for c in clauses for clock in times_named(c)}
    asked = _BEFORE_IT.sub(" ", text)
    for clause in clauses:
        hour, minute = min(times_named(clause))
        start = datetime.datetime.combine(today, datetime.time(hour, minute))
        if (
            _FREE.search(clause)
            or asks_to_book(clause, start, names)
            # "Tuesday at 15:00 with Michal. Shall I book it?": its one time.
            or (len(spoken) == 1 and asks_to_book(asked, start, names))
        ):
            days = days_in(clause)
            if not (days.dates or days.weekdays or days.offsets):
                days = whole if len(whole.dates) == 1 else days
            found = unknown(clause, days)
            if found is not None:
                return found
    return None


__all__ = ["leaves_it_open", "offers_a_time", "reads_back", "unlooked_time"]
