"""What a reply not yet sent has wrong, on a calendar that knows people (T352, the
sixth paid run): the question to book leaves out a part `require_read_back` will look
for after the yes, or a time is offered that no look of the chat returned.

It accepts nothing and refuses nothing. The guard (`confirmation`) stays the only judge
of a booking, and these read with its own functions, so she is told before the customer
answers what that guard would say after it."""

import datetime
import html
import re
import uuid
from collections.abc import Iterable, Mapping, Sequence

from aibos_api.modules.tools.confirmation import (
    _Booking,
    _Days,
    _missing,
    _names_day,
    asks_to_book,
    days_in,
    named_times,
    normalised,
    times_named,
)
from aibos_api.modules.tools.contracts import LookedTime

# The customer says a name to book under: the word after these.
_MY_NAME = re.compile(
    r"(?:(?<![א-ת])ו?(?:שמי|קוראים ל[יוה]|השם(?: של[יוה])?(?: הוא)?|על ה?שם)[\s:]+"
    r"|\b(?:my name is|my name's|under the name(?: of)?|name:)[\s:]*)"
    r"(?!(?:של|מי|מה|הוא|היא|of|is|or)\b)([^\W\d_]+)",
    re.IGNORECASE,
)
_I_AM = re.compile(r"\b(?:I'm|I am|[Tt]his is)\s+([A-Z][a-z]+)")
# Her reply says whose booking it is, where the customer's name is not known to code.
_FOR_A_NAME = re.compile(
    r"(?<![א-ת])(?:על ה?שם|בשם|ה?שם)[\s:]|\b[Nn]ame\b"
    r"|\bfor\s+(?!(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun|The|A)[a-z]*\b)[A-Z]"
)
_ASKS_THE_NAME = re.compile(
    r"(?:איזה|מה|מהו)\s+ה?שם(?![א-ת])|(?<![א-ת])(?:ל?שמך|השם המלא)(?![א-ת])"
    r"|(?<![א-ת])[ול]?ה?שם(?:\s+(?:מלא|שלך|שלכם))*\s*\?"
    r"|\b(?:what|which|your)\s+(?:full\s+|is\s+your\s+)?name\b",
    re.IGNORECASE,
)
# "Before I book it, how long is the hair?" asks the salon's question, not to book.
_BEFORE_IT = re.compile(
    r"(?<![א-ת])ו?לפני ש[^,?.\n]*|\bbefore (?:i|we) (?:book|confirm)[^,?.\n]*",
    re.IGNORECASE,
)
PARTS: tuple[str, ...] = ("service", "day", "name", "phone")
_PHONE = re.compile(r"\+?\d[\d ()\-]{5,}\d")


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


def left_out(
    reply: str,
    choices: Iterable[str],
    looked: Sequence[LookedTime],
    *,
    today: datetime.date,
    services: Mapping[uuid.UUID, str],
    business_name: str,
    customer_texts: Sequence[str],
    phone_known: bool,
) -> list[str]:
    """The parts (`service`, `day`, `name`, `phone`) a reply that asks to book a looked
    time does not say, as the guard reads it; the person is `unnamed_time`'s. Empty when
    it asks for no such booking. The name is the one the customer wrote; where code
    found none, the reply must at least say whose booking it is. A reply that offers
    several times, or asks for the name, reads no booking back."""
    text = html.unescape(reply)
    if _ASKS_THE_NAME.search(text):
        return []
    if len(times_named(" ; ".join((text, *choices)))) > 1:
        return []
    asked = _BEFORE_IT.sub(" ", text)
    days = days_in(normalised(text))
    said = [
        n
        for t in customer_texts
        for n in (*_MY_NAME.findall(t), *_I_AM.findall(t.replace("’", "'")))
    ]
    phones = [p for t in customer_texts for p in _PHONE.findall(t)]
    # A name written in other letters ("Gal" for גל) is not compared.
    names = [n for n in said if bool(re.search("[א-ת]", n)) is _hebrew(text)]
    best: list[str] | None = None
    for time in looked:
        start = time.start
        own = (*services.values(), business_name, time.person, *said)
        if (
            (start.hour, start.minute) not in named_times(text, start.hour)
            or not _fits_day(days, start.date(), today)
            or not asks_to_book(asked, start, own)
        ):
            continue
        service = services.get(time.service_id, "")
        others = tuple(n for i, n in services.items() if i != time.service_id)
        missing: set[str] = set()
        for n, name in enumerate(names or [""]):
            booking = _Booking(start, today, service, name, None, others)
            phone = None if phone_known else (phones or [""])[-1]
            parts = set(_missing(text, booking, phone, business_name))
            # Said under any of the names the customer gave: it is there.
            missing = parts if n == 0 else missing & parts
        if (not names and _FOR_A_NAME.search(text)) or _for_somebody(
            text,
            customer_texts,
            (*services.values(), business_name, time.person, *DAY_WORDS),
        ):
            missing.discard("name")
        found: list[str] = [
            p for p in ("service", "day", "name", "phone") if p in missing
        ]
        if best is None or len(found) < len(best):
            best = found
    return best or []


# After a ל, and nobody's name: "ליום שלישי", "לכם".
DAY_WORDS = ("יום שעה תור שני שלישי רביעי חמישי שישי שבת ראשון מחר היום בוקר ערב",)


def _for_somebody(
    reply: str, customer_texts: Sequence[str], others: Iterable[str]
) -> bool:
    """ "לליה כהן", "לנועה": for a word the customer wrote that is no word of `others`
    (a service, the salon, who does it, a day). A name given bare, or a daughter's."""
    theirs = set(re.findall(r"[א-ת]{3,}", " ".join(customer_texts)))
    theirs -= {w for text in others for w in re.findall(r"[א-ת]+", text)}
    return any(w in theirs for w in re.findall(r"(?<![א-ת])ל([א-ת]{3,})", reply))


def _hebrew(text: str) -> bool:
    return len(re.findall("[א-ת]", text)) >= len(re.findall("[a-z]", text.lower()))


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
    # The clauses that may offer their time; the others are left alone.
    clauses = [
        c
        for c in _CLAUSE.split(text)
        if times_named(c) and not _EDGE.search(c) and not _NOT.search(c)
    ]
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


__all__ = ["left_out", "unlooked_time"]
