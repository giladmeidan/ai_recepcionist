"""Words that say an appointment was made, or is being made (T313, owner's yes
2026-12-19; fix pass after the security and AI reviews).

The model proposes, code decides: rule 6(e) of the prompt forbids "נקבע", "קבעתי"
and "רשמתי" before `create_booking` said booked, and Haiku still writes them ("בשמחה
נקבע לכם תור", "נקבע תור: ... לאשר?"). `unbacked_claim` reads a reply's text,
sentence by sentence, and says what it claims that nothing backs, so the loop
(`loop.correction`) can hold the reply back. The patterns are the app's own and
narrow: they are NOT shared with the eval checker in `scripts/`, which is the
independent judge of this guard.

TWO KINDS. `past`: it says it is done ("קבעתי לך", "התור נקבע", "נקבע: ...", "נקבע
לך תור ... בשעה 10:00"): it must never reach the customer. `future`: the ambiguous
"we will set" ("בשמחה נקבע לכם תור", "נקבע תור: ... לאשר?"): the noun after the
verb, and either a "?" anywhere in the reply or no clock time in the verb's own
clause. After one correction a `future` goes out rather than fail the turn; a `past`
fails it.

NOT A CLAIM: a denial (it stops at אז, לכן, אבל, אך, כי and does not count after
"אין בעיה"), a question (a "?" and an interrogative or "או" in the sentence; "לדעת
באיזה שם נקבע"), a condition or policy ("אם", "אחרי", "ברגע", "שכבר"; English if,
once, when), a price, "שנקבע", "רשמתי את ההודעה / הפרטים", "קבעתי להודיע", and a
read-back with no verb.

WHAT BACKS A CLAIM (`Known`; `create_booking` booked in this turn backs all, in the
loop), judged PER SENTENCE: (2) the sentence names the day AND time of a booking
this customer already has, no other clock time, and none of נוסף / חדש / עוד /
another / new; (3) it names no day, no time and no such word, is not first person, a
booking was made in this chat and no calendar look came since. "Still upcoming" is
not checked: nothing the receptionist module may read has the start of a booking
made in this chat (T330's `tools`); an own booking's day and time come from her own
earlier `booked` replies.

The windows below ("within three words") are the shape of a pattern, not a limit on
behaviour.
"""

import datetime
import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from aibos_api.modules.tools.confirmation import times_named
from aibos_api.modules.tools.contact_bookings import DayNamed, days_named

_HE = "\u0590-\u05ff"

# A whole Hebrew word, with an optional "ו" (and) in front. "שנקבע", "כשנקבע" and
# "לקבוע" are other words and do not match.
_START = rf"(?<![{_HE}])(?:ו)?"
_END = rf"(?![{_HE}])"


def _word(alternatives: str) -> re.Pattern[str]:
    return re.compile(f"{_START}(?:{alternatives}){_END}")


def _plain(alternatives: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![{_HE}])(?:{alternatives}){_END}")


# The verb says it is done whatever follows.
_MADE = _word("קבעתי|קבענו")
# These need an appointment noun in the same clause ("רשמתי את ההודעה" is not a claim).
_MADE_WITH_NOUN = _word(
    "רשמתי|רשמנו|סגרתי|סגרנו|שריינתי|שרייננו|אישרתי|אישרנו|נרשם|נרשמה|נרשמת|נרשמתם"
)
_FIRST_PERSON = frozenset(
    [
        "קבעתי",
        "קבענו",
        "רשמתי",
        "רשמנו",
        "סגרתי",
        "סגרנו",
        "שריינתי",
        "שרייננו",
        "אישרתי",
        "אישרנו",
    ]
)
_SET = _word("נקבע")
_SET_FEMININE_OR_PLURAL = _word("נקבעה|נקבעו")

_NOUNS = "תור|תורך|תורכם|תורכן|תורים|פגישה|פגישתך|פגישתכם"
# "התור", "תור", "ותור": the appointment itself. "בתור", "לתור", "מתור" can be "in
# line" or "for a visit", so they are the noun only for the verbs that take an object.
_NOUN = re.compile(rf"(?<![{_HE}])[הו]{{0,2}}(?:{_NOUNS}){_END}")
_NOUN_ANY = re.compile(rf"(?<![{_HE}])[הוכלבמש]{{0,2}}(?:{_NOUNS}){_END}")
# "את התור נקבע": the noun is the object ("we will set the appointment"), not the
# subject.
_OBJECT_MARK = re.compile(rf"(?<![{_HE}])את\s+$")
_CLOCK = re.compile(r"\d{1,2}:\d{2}|בשעה\s*\d|(?<![\d:.])ב-?\d{1,2}(?![\d:.])")
_CLOCK_OR_DAY = re.compile(
    rf"\d{{1,2}}:\d{{2}}|(?<![{_HE}])(?:ל|ב)?יום\s+[{_HE}]+"
    rf"|(?<![{_HE}])(?:ל|ב)?(?:מחר|מחרתיים|היום){_END}"
)
_YOU = _plain("אותך|אתכם|אתכן|אותנו")
# What "רשמתי" writes down when it is not an appointment ("רשמתי הודעה לצוות על התור").
_NOT_AN_APPOINTMENT = _plain("ה?הודעה|פרטים|ה?פרטים|בקשה|הבקשה|הערה|ה?הערה")
# "קבעתי להודיע לצוות": "I arranged to tell the team", not an appointment.
_INFINITIVE = re.compile(
    rf"^\s*ל(?:הודיע|העביר|שלוח|התקשר|עדכן|השאיר|בדוק|חזור|ספר)(?![{_HE}])"
)
_WORD = re.compile(rf"[{_HE}A-Za-z0-9\"'-]+")

# A denial governs the rest of its clause up to the verb ("לא יכולה לאשר שהתור נקבע"),
# but not past a word that turns the sentence round ("אין מקום, אז קבעתי לך"), and
# "אין בעיה" is no denial at all.
_NEGATION = re.compile(
    rf"(?<![{_HE}])(?:[וש]?לא|טרם|אין|בלי|איני|אי)(?![{_HE}])(?:\s+[^\s]+){{0,8}}\s*$"
)
_TURNS_ROUND = re.compile(
    rf"(?<![{_HE}])(?:ו?אז|ו?לכן|אבל|אך|כי|ולכן)(?![{_HE}])(?!.*(?<![{_HE}])"
    rf"(?:ו?אז|ו?לכן|אבל|אך|כי)(?![{_HE}]))"
)
_NO_DENIAL = re.compile(
    rf"(?<![{_HE}])(?:אין|בלי)\s+(?:שום\s+)?בעיה(?![{_HE}])|לא\s+צריך\s+לדאוג"
    rf"|(?<![{_HE}])אין\s+צורך(?![{_HE}])"
)
_QUESTION_WORD = _plain("מתי|איזה|איזו|באיזה|באיזו|למי|מי|איפה|כמה|האם|מה|למה|איך")
_INDIRECT = _plain("לדעת|לשאול|לברר|לוודא")
_OR = re.compile(rf"(?<![{_HE}])או(?![{_HE}])")
_PRICE = re.compile(
    rf"(?<![{_HE}])(?:ה)?(?:מחיר|עלות|תשלום|תוספת|סכום)(?:\s+[^\s]+){{0,2}}\s*$"
)
_DONE_WORDS = _plain("בהצלחה|כבר|סופית")
# A condition or a policy, not a statement that it was done ("אם התור נקבע דרך
# הטלפון", "תור שכבר נקבע").
_CONDITION = _plain("אם|אחרי|לאחר|ברגע|כאשר")
_ALREADY = re.compile(rf"(?<![{_HE}])שכבר\s*$")
# Another or a new one: it is not the booking the customer already has.
_NEW = re.compile(
    rf"(?<![{_HE}])ה?(?:נוסף|נוספת|חדש|חדשה|עוד)(?![{_HE}])"
    r"|\b(?:another|new|additional|extra|second)\b",
    re.IGNORECASE,
)

# A sentence ends at a line break, "!", "?", ";" or a full stop that is not inside a
# number ("8.12" is a date); a clause at a comma, a semicolon, a line break, ": " (not
# the colon of "10:00") or a dash between spaces.
_SENTENCE = re.compile(r"([\n!?;]+|\.(?=\s|$))")
_CLAUSE = re.compile(r"([,;\n]|:(?=\s)|\s[-–—]\s)")

# English, for a customer who writes English (the receptionist is Hebrew first).
_APOSTROPHE = "['\u2019]"
_EN_MADE = re.compile(
    rf"\b(?:I(?:{_APOSTROPHE}ve| have)?\s+(?:just\s+)?"
    r"(?:booked|scheduled|reserved|set up)"
    rf"|you(?:{_APOSTROPHE}re| are| have been| were)\s+(?:now\s+|all\s+)?"
    rf"(?:booked|scheduled|confirmed)"
    r"|(?:[\w'\u2019]+\s+){0,5}?(?:is|has been|was)\s+(?:now\s+)?(?:successfully\s+)?"
    r"(?:booked|scheduled)"
    r"|(?:appointment|booking)\s+(?:is|has been|was)\s+(?:now\s+)?(?:successfully\s+)?"
    r"(?:confirmed|set|made))\b",
    re.IGNORECASE,
)
_EN_NEGATION = re.compile(
    rf"\b(?:not|never|no|can{_APOSTROPHE}t|cannot|couldn{_APOSTROPHE}t)\b|n{_APOSTROPHE}t\b",
    re.IGNORECASE,
)
_EN_CONDITION = re.compile(
    r"\b(?:if|once|when|whenever|after|until|before)\b", re.IGNORECASE
)

Kind = Literal["past", "future"]


@dataclass(frozen=True)
class BookingClaim:
    """The text says an appointment was made (`past`) or may be read as being made
    (`future`); `first_person` when the verb is hers ("קבעתי", "I've booked")."""

    kind: Kind
    first_person: bool = False


def _strongest(a: BookingClaim | None, b: BookingClaim | None) -> BookingClaim | None:
    if a is None or b is None:
        return a or b
    if a.kind != b.kind:
        return a if a.kind == "past" else b
    return BookingClaim(a.kind, a.first_person or b.first_person)


def _split(pattern: re.Pattern[str], text: str) -> list[tuple[str, str]]:
    """`text` cut at `pattern`, each piece with the mark that ended it ("" for the
    last)."""
    parts = pattern.split(text)
    return [
        (parts[i], parts[i + 1] if i + 1 < len(parts) else "")
        for i in range(0, len(parts), 2)
    ]


def _words_after(clause: str, end: int) -> str:
    """The next three words of the clause (a pattern window, not a limit)."""
    return " ".join(_WORD.findall(clause[end:])[:3])


def _nouns_before(before: str) -> tuple[bool, bool]:
    """Whether the appointment noun stands before the verb as its subject ("התור נקבע"),
    and whether it stands there as an object ("את התור נקבע": we will set it)."""
    subject = obj = False
    for m in _NOUN.finditer(before):
        if _OBJECT_MARK.search(before[: m.start()]):
            obj = True
        else:
            subject = True
    return subject, obj


def _denied(before: str) -> bool:
    turned = list(_TURNS_ROUND.finditer(before))
    tail = before[turned[-1].end() :] if turned else before
    return _NEGATION.search(_NO_DENIAL.sub(" ", tail)) is not None


def _hebrew_clause(
    clause: str, mark: str, rest: str, *, asks: bool
) -> BookingClaim | None:
    found: BookingClaim | None = None
    verbs = [(m, "made") for m in _MADE.finditer(clause)]
    verbs += [(m, "noun") for m in _MADE_WITH_NOUN.finditer(clause)]
    verbs += [(m, "set") for m in _SET.finditer(clause)]
    verbs += [(m, "feminine") for m in _SET_FEMININE_OR_PLURAL.finditer(clause)]
    for match, family in verbs:
        before = clause[: match.start()]
        if _denied(before) or _CONDITION.search(before) or _ALREADY.search(before):
            continue
        after = clause[match.end() :]
        window = _words_after(clause, match.end())
        subject_before, object_before = _nouns_before(before)
        noun_after = _NOUN.search(window) is not None
        first = match.group(0).lstrip("ו") in _FIRST_PERSON
        kind: Kind | None
        if family == "made":
            kind = None if _INFINITIVE.match(after) else "past"
        elif family == "noun":
            any_noun = _NOUN_ANY.search(clause) is not None
            if _NOT_AN_APPOINTMENT.search(window):
                any_noun = False
            you_and_time = _YOU.search(after) and _CLOCK_OR_DAY.search(after)
            kind = "past" if any_noun or you_and_time else None
        elif family == "feminine":
            if _PRICE.search(before):
                continue
            noun = _NOUN_ANY.search(clause) or _CLOCK_OR_DAY.search(clause)
            kind = "past" if noun else None
        else:  # "נקבע"
            if _PRICE.search(before):
                continue
            bare = clause.strip().lstrip("ו") == "נקבע"
            if subject_before or _DONE_WORDS.search(window):
                kind = "past"
            elif bare and mark in (":", "!", "."):
                # "נקבע: ..." / "נקבע!": a finished booking, unless the reply asks.
                kind = "future" if asks else "past"
            elif noun_after or object_before:
                # The ambiguous "we will set", unless a clock time after the verb in
                # its sentence and no question anywhere make it a finished booking.
                kind = "past" if _CLOCK.search(rest) and not asks else "future"
            elif _CLOCK_OR_DAY.search(window):
                kind = "past"
            else:
                kind = None
        if kind is not None:
            found = _strongest(found, BookingClaim(kind, first))
    return found


def _english_clause(clause: str, *, asks_here: bool) -> BookingClaim | None:
    match = _EN_MADE.search(clause)
    if match is None or asks_here:
        return None
    said = clause[: match.end()]
    if _EN_NEGATION.search(said) or _EN_CONDITION.search(said):
        return None
    return BookingClaim("past", first_person=match.group(0).lower().startswith("i"))


def _sentence_claim(sentence: str, end: str, *, asks: bool) -> BookingClaim | None:
    question = end.startswith("?")
    has_question_word = _QUESTION_WORD.search(sentence) is not None
    # "מתי נקבע התור?", "התור נקבע ל-10:00 או ל-11:00?", "אשמח לדעת באיזה שם נקבע":
    # the sentence asks, it does not say.
    if question and (has_question_word or _OR.search(sentence)):
        return None
    if has_question_word and _INDIRECT.search(sentence):
        return None
    found: BookingClaim | None = None
    clauses = _split(_CLAUSE, sentence)
    for position, (clause, mark) in enumerate(clauses):
        last = position == len(clauses) - 1
        here = end if last else mark
        rest = sentence[sentence.index(clause) :]
        found = _strongest(found, _hebrew_clause(clause, here, rest, asks=asks))
        found = _strongest(found, _english_clause(clause, asks_here=question and last))
    return found


def claims_in(text: str) -> list[tuple[str, BookingClaim]]:
    """Every sentence of `text` that says an appointment was or is being made, with what
    it says (nothing is judged to be backed here)."""
    asks = "?" in text
    found: list[tuple[str, BookingClaim]] = []
    for sentence, end in _split(_SENTENCE, text):
        if not sentence.strip():
            continue
        claim = _sentence_claim(sentence, end, asks=asks)
        if claim is not None:
            found.append((sentence, claim))
    return found


def booking_claim(text: str) -> BookingClaim | None:
    """The strongest claim in `text`, backed or not."""
    strongest: BookingClaim | None = None
    for _, claim in claims_in(text):
        strongest = _strongest(strongest, claim)
    return strongest


@dataclass(frozen=True)
class Slot:
    """A booking's start as a sentence names it: a clock time and a day, as a weekday
    and/or a date (day, month)."""

    time: tuple[int, int]
    weekday: int | None = None
    date: tuple[int, int] | None = None


def slot_of(local: datetime.datetime) -> Slot:
    """The slot of a start, read in the salon's own zone."""
    return Slot((local.hour, local.minute), local.weekday(), (local.day, local.month))


def starts_then(slots: Iterable[Slot], local: datetime.datetime) -> bool:
    """Whether one of the slots is this start, read in the salon's own zone."""
    slot = slot_of(local)
    return any(
        s.time == slot.time
        and s.weekday in (None, slot.weekday)
        and s.date in (None, slot.date)
        for s in slots
    )


def slots_in(text: str) -> list[Slot]:
    """The slots her own words name: a sentence with ONE clock time and a day. Used on
    her earlier `booked` replies of this chat (the start of a booking made in this chat
    is not otherwise at hand)."""
    out: list[Slot] = []
    for sentence, _ in _split(_SENTENCE, text):
        times = times_named(sentence)
        days = days_named(sentence)
        if len(times) != 1 or not days:
            continue
        weekday = next((d.weekday for d in days if d.weekday is not None), None)
        date = next(
            ((d.day, d.month) for d in days if d.is_date and d.day and d.month), None
        )
        ((hour, minute),) = times
        out.append(Slot((hour or 0, minute or 0), weekday, date))
    return out


@dataclass(frozen=True)
class Known:
    """What the customer already has, as code knows it: the `slots` of her upcoming
    bookings (made in other chats, and in this one), whether a booking was `own` to
    this chat, and whether a calendar look came after it (`looked`). `unknown`: a
    booking was tried in this chat with an unknown result and none was made since
    (T330): then neither "booked" nor "not booked" is known to be true."""

    slots: tuple[Slot, ...] = ()
    own: bool = False
    looked: bool = False
    unknown: bool = False

    @property
    def has_booking(self) -> bool:
        return bool(self.slots) or self.own


def _names(
    times: frozenset[tuple[int, int]], days: Iterable[DayNamed], slot: Slot
) -> bool:
    if times != {slot.time}:
        return False
    days = list(days)
    dates = [d for d in days if d.is_date]
    if dates:
        return slot.date is not None and any(
            (d.day, d.month) == slot.date for d in dates
        )
    return slot.weekday is not None and any(d.weekday == slot.weekday for d in days)


def _backed(sentence: str, claim: BookingClaim, known: Known, looked: bool) -> bool:
    times, days = times_named(sentence), days_named(sentence)
    new = _NEW.search(sentence) is not None
    if not new and any(_names(times, days, slot) for slot in known.slots):
        return True
    return (
        known.own
        and not (known.looked or looked)
        and not (new or times or days or claim.first_person)
    )


def unbacked_claim(
    text: str, known: Known | None = None, *, looked: bool = False
) -> BookingClaim | None:
    """The strongest claim in `text` that `known` does not back, sentence by sentence;
    `looked`: the receptionist looked at the calendar in this turn."""
    strongest: BookingClaim | None = None
    for sentence, claim in claims_in(text):
        if known is not None and _backed(sentence, claim, known, looked):
            continue
        strongest = _strongest(strongest, claim)
    return strongest


def asks_a_question(text: str) -> bool:
    return "?" in text


_PENDING = re.compile(
    rf"{_START}(?:קבעתי|קבענו|רשמתי|רשמנו|סגרתי|סגרנו|שריינתי|שרייננו|אישרתי|אישרנו"
    rf"|נקבע|נקבעה|נקבעו|נרשם|נרשמה|נרשמת|נרשמתם){_END}(?:\s+[^\s]+){{0,3}}\s*$"
)
_VERBS = (
    "קבעתי",
    "קבענו",
    "רשמתי",
    "רשמנו",
    "סגרתי",
    "סגרנו",
    "שריינתי",
    "שרייננו",
    "אישרתי",
    "אישרנו",
    "נקבע",
    "נקבעה",
    "נקבעו",
    "נרשם",
    "נרשמה",
    "נרשמת",
    "נרשמתם",
)
_LAST_WORD = re.compile(rf"(?<![{_HE}])ו?([{_HE}]{{2,}})$")


def may_become_claim(text: str) -> bool:
    """Whether the text so far ends within three words of one of the verbs, or in the
    start of one ("נק"), so the next words may still turn it into a claim ("רשמתי" ...
    "לך תור"). The stream waits on such a text and sends it when it grows past them;
    `unbacked_claim` decides the rest."""
    if _PENDING.search(text) is not None:
        return True
    tail = _LAST_WORD.search(text)
    return tail is not None and any(v.startswith(tail.group(1)) for v in _VERBS)


__all__ = [
    "BookingClaim",
    "Known",
    "Slot",
    "asks_a_question",
    "booking_claim",
    "claims_in",
    "may_become_claim",
    "slot_of",
    "slots_in",
    "starts_then",
    "unbacked_claim",
]
