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
from dataclasses import dataclass

from aibos_api.modules.tools.confirmation import (
    _ASKS_ELSE,
    _COULD_NOT,
    _QUESTION,
    _SENTENCE_END,
    _Booking,
    _Days,
    _mentions,
    _missing,
    _names_day,
    _words,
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


# A question of hers that means "shall I book it", in words the guard may not read so.
_BOOKING = re.compile(
    r"קבע|קבוע|קביע|קובע|אשר|אישור|שריין|לשמור|להזמין|נכון|\b(?:book|booking|confirm"
    r"|reserve|schedule|correct|go ahead)\b",
    re.IGNORECASE,
)
_AGREED = re.compile(
    r"(?<![א-ת])(?:מתאי(?:ם|מה)|בסדר|להמשיך|להתקדם|ש?[לנא]סגור|סגור|"
    r"סוגר(?:ת|ים|ות)?|סבבה|סופי|נשמע|אומר(?:ת|ים|ות)?|מסכי(?:ם|מה)|"
    r"מקובל|טוב|הולך|סגרנו|ל?רשום|לתאם|להכניס|מוכנ(?:ה|ים)|כן)(?![א-ת])"
    r"|\b(?:ok|okay|proceed|agree|good|right|suits?|works?|lock|ready|sounds?"
    r"|shall we|yes)\b",
    re.IGNORECASE,
)
# "To confirm, write yes": it asks with no question mark, which the guard reads as no
# question at all.
_SAY_YES = re.compile(
    r"(?:כתב|תכתב|השב|תשיב|ענ|תענ|של[חי]|תשלח|אשר|תאשר)[ויאהםןת]*[^.?!\n]{0,20}(?<![א-ת])כן(?![א-ת])"
    r"|(?<![א-ת])(?:לאשר|אשר[יו]?|תאשר[יו]|ל?אישור(?:ך|כם|כן)?)(?![א-ת])"
    r"|\b(?:reply|say|answer|write|type)\s+[\"“']?yes\b|\bplease\s+confirm\b",
    re.IGNORECASE,
)
_ASKS_ELSE_OPEN = re.compile(
    r"(?<![א-ת])(?:מה|מהו|איזה|איזו|אילו|מי|מתי|איך|כמה|האם יש|יש לך|יש לכם)(?![א-ת])"
    r"|\b(?:what|which|who|when|how|do you have|any)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class SummaryFault:
    """What the guard would refuse in a question to book after a "yes" to it. `parts`
    it leaves out (`PARTS`); `unclear`: the guard would not read its question as one to
    book, `words` are those that make it so where code can name them; `others`: it also
    names another member of the team; `person`: who does it is there, but not led to
    as the guard needs ("מיכל תטפל בך")."""

    parts: tuple[str, ...] = ()
    unclear: bool = False
    words: tuple[str, ...] = ()
    others: bool = False
    person: str | None = None

    def __bool__(self) -> bool:
        return bool(self.parts or self.unclear or self.others or self.person)


def _questions(text: str) -> list[str]:
    """Her questions, cut as the guard cuts them (`asks_to_book`): "8.12" ends none."""
    return [
        q for q in _SENTENCE_END.split(text) if _QUESTION.search(q) and q.strip(" ?؟")
    ]


def _means_to_book(text: str) -> bool | None:
    """Does a reply the guard reads as no question to book mean to be one? True with a
    word of booking, None where it only asks for a yes, False when it asks something
    else ("how long is the hair?")."""
    questions = _questions(text)
    if not questions:  # "I will book it as soon as you confirm."
        return True if _SAY_YES.search(text) else None
    # "When shall I book?" is another question; "how does that sound?" is not.
    if any(_BOOKING.search(q) and not _ASKS_ELSE_OPEN.search(q) for q in questions):
        return True
    return None if all(_AGREED.search(q) for q in questions) else False


def summary_fault(
    reply: str,
    choices: Iterable[str],
    looked: Sequence[LookedTime],
    *,
    today: datetime.date,
    services: Mapping[uuid.UUID, str],
    business_name: str,
    customer_texts: Sequence[str],
    phone_known: bool,
    team: Iterable[str] = (),
) -> SummaryFault:
    """What a reply that asks to book a looked time has that the guard would refuse the
    customer's yes for; who does it, where nobody is named, is `unnamed_time`'s. Empty
    when it asks for no such booking. The name is the one the customer wrote; where code
    found none, the reply must at least say whose booking it is. A reply that offers
    several times, or asks for the name, reads no booking back."""
    text = html.unescape(reply)
    if _ASKS_THE_NAME.search(text) or len(_offered(text, choices)) > 1:
        return SummaryFault()
    asked = _BEFORE_IT.sub(" ", text)
    means = _means_to_book(asked)
    days = days_in(normalised(text))
    said = [
        n
        for t in customer_texts
        for n in (*_MY_NAME.findall(t), *_I_AM.findall(t.replace("’", "'")))
    ]
    phones = [p for t in customer_texts for p in _PHONE.findall(t)]
    # A name written in other letters ("Gal" for גל) is not compared.
    names = [n for n in said if bool(re.search("[א-ת]", n)) is _hebrew(text)]
    people = {*team, *(t.person for t in looked)}
    best: SummaryFault | None = None
    for time in looked:
        start = time.start
        service = services.get(time.service_id, "")
        own = (service, business_name, time.person, *said)
        if (start.hour, start.minute) not in named_times(text, start.hour):
            continue
        if not _fits_day(days, start.date(), today):
            continue
        asks = asks_to_book(asked, start, own)
        if not asks and means is False:
            continue
        others = tuple(n for i, n in services.items() if i != time.service_id)
        missing: set[str] = set()
        for n, name in enumerate(names or [""]):
            booking = _Booking(start, today, service, name, None, others, time.person)
            phone = None if phone_known else (phones or [""])[-1]
            parts = set(_missing(text, booking, phone, business_name)) - {"person"}
            # Said under any of the names the customer gave: it is there.
            missing = parts if n == 0 else missing & parts
        if (not names and _FOR_A_NAME.search(text)) or _for_somebody(
            text,
            customer_texts,
            (*services.values(), business_name, time.person, *DAY_WORDS),
        ):
            missing.discard("name")
        # An offer is no read-back: only one that says it all, or all but one part.
        if not asks and len(missing) > (means is True):
            continue
        booking = _Booking(
            start,
            today,
            person=time.person,
            other_people=tuple(p for p in people if p != time.person),
        )
        named, another = _mentions(
            normalised(text),
            booking,
            (_words(normalised(business_name)), _words(normalised(service))),
        )
        found = SummaryFault(
            tuple(p for p in PARTS if p in missing),
            not asks,
            () if asks else _read_as_else(asked, start, own),
            named and another,
            None if named or another or missing else time.person,
        )
        if best is None or _weight(found) < _weight(best):
            best = found
    return best or SummaryFault()


def _weight(fault: SummaryFault) -> int:
    return len(fault.parts) + fault.unclear + fault.others + (fault.person is not None)


_FINAL = dict(zip("כמנפצ", "ךםןףץ", strict=True))


def _read_as_else(
    text: str, start: datetime.datetime, own: Sequence[str]
) -> tuple[str, ...]:
    """The words for which the guard reads her question as another one ("ההודעה")."""
    mine = {w for name in own for w in _words(normalised(name))}
    return tuple(
        dict.fromkeys(
            word
            for q in _questions(text)
            for word in re.findall(r"[^\W\d_]+", q)
            if _ASKS_ELSE.search(normalised(word)) and normalised(word) not in mine
        )
    ) + tuple(
        re.sub(r"[כמנפצ](?![א-ת])", lambda c: _FINAL[c[0]], m[0])
        for m in [_COULD_NOT.search(normalised(text))]
        if m
    )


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


__all__ = ["SummaryFault", "summary_fault", "unlooked_time"]
