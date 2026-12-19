"""Words that say an appointment was made, or is being made (T313, owner's yes
2026-12-19).

The model proposes, code decides: rule 6(e) of the prompt forbids "נקבע", "קבעתי" and
"רשמתי" before `create_booking` said booked, and Haiku still writes them ("בשמחה נקבע
לכם תור", "נקבע תור: ... לאשר?"). `booking_claim` reads a reply's text and says
whether it states a booking, so the loop (`loop.correction`) can hold the reply back
until a booking backs it. The patterns are the app's own and narrow: they are NOT
shared with the eval checker in `scripts/`, which is the independent judge of this
guard.

TWO KINDS. A `past` claim says it is done ("קבעתי לך תור", "התור שלך נקבע", "הפגישה
נקבעה", "נקבע ליום שלישי ב-10:00"): it must never reach the customer. A `future` claim
is the form that is ambiguous ("בשמחה נקבע לכם תור", "ואז נקבע את התור", "נקבע תור:
... לאשר?": "we will set", with the noun after the verb): the loop asks once, and if
it comes back the same it lets the text through rather than fail the whole turn
(`loop.converse`).

WHAT IS NOT A CLAIM: a denial ("עוד לא קבעתי", "לא נקבע תור"), a question that opens
with an interrogative ("מתי נקבע התור?"), a price ("המחיר נקבע אחרי בדיקה"), "שנקבע"
(a relative: the word is another one), and "רשמתי את ההודעה / הפרטים" (no appointment
noun). A read-back with no verb ("תספורת אישה ביום שלישי ב-10:00 על שם דנה, לאשר?") is
none either. Whether a booking backs a claim is for the caller (`backed` in the loop).

The windows below ("up to two words", "within three words") are the shape of a
pattern, not a limit on behaviour.
"""

import re
from dataclasses import dataclass
from typing import Literal

_HE = "\u0590-\u05ff"

# A whole Hebrew word, with an optional "ו" (and) in front. "שנקבע", "כשנקבע" and
# "לקבוע" are other words and do not match.
_START = rf"(?<![{_HE}])(?:ו)?"
_END = rf"(?![{_HE}])"


def _word(alternatives: str) -> re.Pattern[str]:
    return re.compile(f"{_START}(?:{alternatives}){_END}")


# The verb says it is done whatever follows.
_MADE = _word("קבעתי|קבענו")
# These need an appointment noun in the same clause ("רשמתי את ההודעה" is not a claim).
_MADE_WITH_NOUN = _word(
    "רשמתי|רשמנו|סגרתי|סגרנו|שריינתי|שרייננו|אישרתי|אישרנו|נרשם|נרשמה|נרשמת|נרשמתם"
)
_SET = _word("נקבע")
_SET_FEMININE_OR_PLURAL = _word("נקבעה|נקבעו")

_NOUNS = "תור|תורך|תורכם|תורכן|תורים|פגישה|פגישתך|פגישתכם"
# "התור", "תור", "ותור": the appointment itself. "בתור", "לתור", "מתור" can be "in
# line",
# "for a visit", so they are the noun only for the verbs that take an object.
_NOUN = re.compile(rf"(?<![{_HE}])[הו]{{0,2}}(?:{_NOUNS}){_END}")
_NOUN_ANY = re.compile(rf"(?<![{_HE}])[הוכלבמש]{{0,2}}(?:{_NOUNS}){_END}")
# "את התור נקבע": the noun is the object ("we will set the appointment"), not the
# subject.
_OBJECT_MARK = re.compile(rf"(?<![{_HE}])את\s+$")
_CLOCK_OR_DAY = re.compile(
    rf"\d{{1,2}}:\d{{2}}|(?<![{_HE}])(?:ל|ב)?יום\s+[{_HE}]+|(?<![{_HE}])(?:ל|ב)?(?:מחר|מחרתיים|היום)"
    rf"{_END}"
)
_YOU = re.compile(rf"(?<![{_HE}])(?:אותך|אתכם|אתכן|אותנו){_END}")
# What "רשמתי" writes down when it is not an appointment ("רשמתי הודעה לצוות על התור").
_NOT_AN_APPOINTMENT = re.compile(rf"(?<![{_HE}])[הו]?(?:הודעה|פרטים|בקשה|הערה){_END}")
_WORD = re.compile(rf"[{_HE}A-Za-z0-9\"'-]+")

# A denial governs the rest of its clause up to the verb ("לא יכולה לאשר שהתור נקבע").
_NEGATION = re.compile(
    rf"(?<![{_HE}])(?:[וש]?לא|טרם|אין|בלי|איני|אי)(?![{_HE}])(?:\s+[^\s]+){{0,8}}\s*$"
)
_QUESTION_WORD = re.compile(
    rf"(?<![{_HE}])(?:מתי|איזה|איזו|באיזה|באיזו|למי|מי|איפה|כמה|האם|מה|למה|איך)"
    rf"{_END}"
)
_PRICE = re.compile(
    rf"(?<![{_HE}])(?:ה)?(?:מחיר|עלות|תשלום|תוספת|סכום)(?:\s+[^\s]+){{0,2}}\s*$"
)
_DONE_WORDS = re.compile(rf"(?<![{_HE}])(?:בהצלחה|כבר|סופית){_END}")

# A clause ends at a sentence mark ("." only when a space or the end follows, so "8.12"
# stays whole), a comma, a semicolon, a line break or ": " (not the colon of "10:00").
_CLAUSE = re.compile(r"([.!?]+(?=\s|$)|[,;\n]|:(?=\s)|\s[-–—]\s)")

# English, for a customer who writes English (kept small: the receptionist is Hebrew
# first).
_EN_MADE = re.compile(
    r"\b(?:I(?:'ve| have)?\s+(?:just\s+)?(?:booked|scheduled|reserved|set up)\b"
    r"|(?:your\s+)?(?:appointment|booking)\s+(?:is|has been|was)\s+"
    r"(?:booked|confirmed|set|scheduled|made)\b)",
    re.IGNORECASE,
)
_EN_NEGATION = re.compile(
    r"\b(?:not|never|no|can't|cannot|couldn't|haven't|hasn't|wasn't|isn't)\b|n't\b",
    re.IGNORECASE,
)

Kind = Literal["past", "future"]


@dataclass(frozen=True)
class BookingClaim:
    """The text says an appointment was made (`past`) or may be read as being made
    (`future`: "נקבע" with the noun after it, no sign that it is done)."""

    kind: Kind


def _clauses(text: str) -> list[tuple[str, str]]:
    parts = _CLAUSE.split(text)
    # `split` with a group alternates clause, mark, clause, mark, ...
    out: list[tuple[str, str]] = []
    for i in range(0, len(parts), 2):
        mark = parts[i + 1] if i + 1 < len(parts) else ""
        out.append((parts[i], mark))
    return out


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


def _hebrew_clause_claim(clause: str, mark: str) -> Kind | None:
    found: Kind | None = None
    verbs = [(m, "made") for m in _MADE.finditer(clause)]
    verbs += [(m, "noun") for m in _MADE_WITH_NOUN.finditer(clause)]
    verbs += [(m, "set") for m in _SET.finditer(clause)]
    verbs += [(m, "feminine") for m in _SET_FEMININE_OR_PLURAL.finditer(clause)]
    for match, family in verbs:
        before = clause[: match.start()]
        if _NEGATION.search(before):
            continue
        # "מתי נקבע התור?": it asks, it does not say. The question word must come first.
        if mark.startswith("?") and _QUESTION_WORD.search(before):
            continue
        after = clause[match.end() :]
        window = _words_after(clause, match.end())
        subject_before, object_before = _nouns_before(before)
        noun_after = _NOUN.search(window) is not None
        if family == "made":
            kind: Kind | None = "past"
        elif family == "noun":
            any_noun = _NOUN_ANY.search(clause) is not None
            if _NOT_AN_APPOINTMENT.search(window):
                any_noun = False
            you_and_time = _YOU.search(after) and _CLOCK_OR_DAY.search(after)
            kind = "past" if any_noun or you_and_time else None
        elif family == "feminine":
            kind = "past" if _NOUN_ANY.search(clause) else None
        else:  # "נקבע"
            if _PRICE.search(before):
                continue
            if subject_before or _DONE_WORDS.search(window):
                kind = "past"
            elif noun_after or object_before:
                kind = "future"
            elif _CLOCK_OR_DAY.search(window):
                kind = "past"
            else:
                kind = None
        if kind == "past":
            return "past"
        if kind == "future":
            found = "future"
    return found


def _english_clause_claim(clause: str, mark: str) -> Kind | None:
    match = _EN_MADE.search(clause)
    if match is None or _EN_NEGATION.search(clause[: match.end()]):
        return None
    if mark.startswith("?"):
        return None
    return "past"


def booking_claim(text: str) -> BookingClaim | None:
    """The strongest claim of a made booking in `text` (a reply's text as the customer
    sees it), or None. Hebrew and, narrowly, English."""
    found: Kind | None = None
    for clause, mark in _clauses(text):
        for read in (_hebrew_clause_claim, _english_clause_claim):
            kind = read(clause, mark)
            if kind == "past":
                return BookingClaim("past")
            if kind == "future":
                found = "future"
    return None if found is None else BookingClaim(found)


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
    `booking_claim` decides the rest."""
    if _PENDING.search(text) is not None:
        return True
    tail = _LAST_WORD.search(text)
    return tail is not None and any(v.startswith(tail.group(1)) for v in _VERBS)


__all__ = ["BookingClaim", "booking_claim", "may_become_claim"]
