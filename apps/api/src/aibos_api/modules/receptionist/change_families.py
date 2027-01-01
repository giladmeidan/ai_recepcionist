"""The wider reading of "it was moved or cancelled" (T353, criterion 9), for a turn that
shows `propose_change`: there a change is exactly what the customer asks for, so any
way of saying it is done is a claim, not only the ones that name the appointment.

FAMILIES. Her done-verbs with any object that is the appointment (the time, the day, the
visit, "you", "it"); a passive with no subject or a pronoun ("זה מבוטל", "all
cancelled"); a loss of it ("you no longer have an appointment"). STRUCTURE, for what no
word list holds: code knows when her appointments are, so a statement that puts one at
another day or time ("you're now at 12:00", "נתראה ב-12:00") is a claim too.

Not claims, as in `change_words`: an offer, a question, a denial, a condition, a future,
a message passed on, and the salon's own things."""

import re
from collections.abc import Callable, Iterable

from aibos_api.modules.receptionist.booking_words import (
    _CONDITION,
    _EN_CONDITION,
    _EN_NEGATION,
    _HE,
    _NO_DENIAL,
    Slot,
    _denied,
)
from aibos_api.modules.tools.confirmation import times_named
from aibos_api.modules.tools.contact_bookings import days_named

_A = "['\u2019]"


def _he(alternatives: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![{_HE}])(?:{alternatives})(?![{_HE}])")


# --- what keeps a Hebrew phrase from being a claim ------------------------------------

_WHEN_IT_IS = _he(r"ו?כש[א-ת]*")
_FUTURE = re.compile(
    rf"(?<![{_HE}])ו?ש?(?:יהיה|תהיה|יהיו|להיות)(?![{_HE}])(?:\s+\S+){{0,2}}\s*$"
)
_UNTIL = _he(r"ו?(?:לפני|כדי|במידה|עד|בלי|מבלי|ברגע|במקרה)")


def _held(said: str, before: str) -> bool:
    so_far = said + before
    return bool(
        _denied(before)
        or _CONDITION.search(so_far)
        or _WHEN_IT_IS.search(so_far)
        or _UNTIL.search(before)
        or _FUTURE.search(before)
    )


# --- her done-verbs -------------------------------------------------------------------


def _verb(alternatives: str) -> re.Pattern[str]:
    return _he(rf"ו?ש?(?:{alternatives})")


def _now(alternatives: str) -> re.Pattern[str]:
    """She is doing it: "אני מעבירה", or the verb that opens the clause."""
    return re.compile(
        r"(?:^\W*(?:(?:אז|אוקיי|בסדר|כן)\W+)?|(?<![א-ת])אני\s+)"
        rf"(?:(?:כבר|עכשיו)\s+)?(?:{alternatives})(?![{_HE}])"
    )


_CANCELS = _verb("בטלתי|בטלנו|ביטלתיי")
_SHIFTS = _verb("הזזתי|הזזנו|דחיתי|דחינו|הקדמתי|הקדמנו")
_SHIFTING = _now("מזיזה|מזיז|דוחה|מקדימה|מקדים")
_PASSES = _verb("העברתי|העברנו")
_PASSING = _now("מעבירה|מעביר")
_CHANGES = _verb("שיניתי|שינינו|שניתי|עדכנתי|עידכנתי|עדכנו|עידכנו|החלפתי|החלפנו")
_CHANGING = _now("משנה|מעדכנת|מעדכן|מחליפה")
_DELETES = _verb("מחקתי|מחקנו|הסרתי|הסרנו|הורדתי|הורדנו")
_SORTS = _verb("סידרתי|סידרנו|סדרתי|ארגנתי|טיפלתי|דאגתי|ביצעתי")

# The object that is the appointment, or a piece of it.
_ITSELF = re.compile(
    rf"(?<![{_HE}])(?:[והלבמ]{{0,2}}(?:תור|תורך|פגישה|פגישתך|ביקור|ביקורך|שעה|מועד"
    rf"|יומן|תאריך)|את\s+ה(?:יום|זמן|ביטול|שינוי|העברה|הזזה))(?![{_HE}])"
)
_TO_WHEN = re.compile(
    rf"\d{{1,2}}:\d{{2}}|(?<![{_HE}])ל(?:-?\s?\d|(?:יום|מחר|שעה|שבוע|ראשון|שני|שלישי"
    rf"|רביעי|חמישי|שישי|שבת)(?![{_HE}]))"
)
# Nothing after the verb but "it", "for you", "already": "שיניתי את זה."
_HANGING = re.compile(
    r"^\W*(?:(?:לך|לכם|את\s+זה|את\s+הכל|זה|בזה|לזה|זאת|גם|כבר|עכשיו|בשבילך"
    r"|בהצלחה)\W*)*$"
)


def _her_verb(
    clause: str, said: str, sent_elsewhere: Callable[[str], bool]
) -> str | None:
    """The kind of a verb of hers that says she did it."""
    # (pattern, kind, is it a claim with no object, is "it" enough)
    families = (
        (_CANCELS, "cancelled", True, True),
        (_SHIFTS, "moved", True, True),
        (_SHIFTING, "moved", False, True),
        (_PASSES, "moved", False, False),
        (_PASSING, "moved", False, False),
        (_CHANGES, "changed", False, True),
        (_CHANGING, "changed", False, True),
        (_DELETES, "cancelled", False, True),
        (_SORTS, "done", False, True),
    )
    for pattern, kind, alone, it in families:
        for match in pattern.finditer(clause):
            rest = clause[match.end() :]
            if _held(said, clause[: match.start()]) or sent_elsewhere(rest):
                continue
            if (
                alone
                or _ITSELF.search(rest)
                or _TO_WHEN.search(rest)
                or (it and _HANGING.search(rest))
            ):
                return kind
            # "העברתי." alone: done, unless something of the chat's was passed on.
            if pattern is _PASSES and _NOTHING_ELSE.search(rest):
                return "done"
    return None


# --- passives with no subject, and the appointment lost -------------------------------

_BARE_KINDS = {
    "cancelled": "בוטל|בוטלה|בוטלו|מבוטל|מבוטלת|מבוטלים|התבטל|התבטלה|נמחק|נמחקה"
    r"|הוסר|הוסרה|ירדה?(?=\s+מהיומן)",
    "moved": "הוזז|הוזזה|הועבר|הועברה|נדחה|נדחתה|הוקדם|הוקדמה"
    # "שונה" is also "different", "עבר" also "has passed": only to somewhere.
    r"|(?:זז|זזה|עבר|עברה)(?=\s+ל(?:-?\d|יום|שעה|מחר))",
    "changed": r"שונתה|עודכן|עודכנה|שונה(?=\s+ל(?:-?\d|יום|שעה|מחר))",
    "done": "בוצע|טופל",
}
_BARE = re.compile(
    rf"(?<![{_HE}])ו?(?:"
    + "|".join(f"(?P<{kind}>{words})" for kind, words in _BARE_KINDS.items())
    + rf")(?![{_HE}])"
)
_DAY = r"ראשון|שני|שלישי|רביעי|חמישי|שישי|שבת"
# What may stand around such a word and leave the appointment its subject.
_POINTS_AT_IT = re.compile(
    rf"(?<![{_HE}])(?:"
    r"זה|זהו|הכל|הוא|היא|זאת|כן|אז|אכן|כבר|עכשיו|בסדר|אוקיי|אוקי|סגור|מעולה|מצוין|טוב"
    r"|גמור|הנה|גם|לך|בהצלחה|סופית|לגמרי|מהיומן|ביומן|מבחינתנו|מבחינתי|אצלנו"
    r"|ו?ה?(?:תור|פגישה|ביקור|שעה|מועד)(?:\s+(?:שלך|שלכם))?"
    rf"|(?:של\s+|ב|ל)?(?:יום\s+)?(?:{_DAY})|(?:של\s+|ב|ל)?(?:מחר|היום)"
    r"|(?:של|אצל)\s+[א-ת]+|(?:ה|ב|ל|בשעה\s+)?-?\d{1,2}(?:[:.]\d{1,2})?"
    rf")(?![{_HE}\d])"
)
_NOTHING_ELSE = re.compile(r"^[^\wא-ת]*$")
_SALONS_OWN = _he(r"ו?ה?(?:מחיר|מחירון|מדיניות|תקנון|מבצע|הנחה)")

_LOST = re.compile(
    rf"(?<![{_HE}])(?:(?:כבר\s+אין\s+לך|אין\s+לך\s+(?:יותר|כבר))\s+(?:את\s+)?"
    r"ה?(?:תור|פגישה|ביקור)(?!\s+(?:נוסף|אחר|חדש))"
    r"|ירדת\s+מהיומן"
    r"|(?:את|אתה)\s+(?:כבר\s+לא\s+(?:רשומה|רשום)|לא\s+(?:רשומה|רשום)\s+(?:יותר|ביומן))"
    r"|ה?(?:תור|פגישה)(?:\s+שלך)?\s+כבר\s+לא\s+(?:קיים|קיימת|ביומן|פעיל|פעילה))"
    rf"(?![{_HE}])"
)
# "זזת ל-12:00": you have moved.
_YOU_MOVED = re.compile(
    rf"(?<![{_HE}])ו?(?:זזת|עברת|הוזזת|הועברת|נדחית)"
    rf"(?=\s+ל(?:-?\d|יום|מחר|שעה))"
)


def _bare_passive(clause: str, said: str) -> str | None:
    match = _BARE.search(clause)
    if match is None or match.lastgroup is None:
        return None
    if _held(said, clause[: match.start()]) or _SALONS_OWN.search(said):
        return None
    around = f"{clause[: match.start()]} {clause[match.end() :]}"
    around = _POINTS_AT_IT.sub(" ", _NO_DENIAL.sub(" ", around))
    # A move may name where to after the word.
    around = re.sub(rf"(?<![{_HE}])(?:ל|ב)(?![{_HE}])", " ", around)
    return match.lastgroup if _NOTHING_ELSE.search(around) else None


def _hebrew(
    clause: str, said: str, sent_elsewhere: Callable[[str], bool]
) -> tuple[str, bool] | None:
    found = _her_verb(clause, said, sent_elsewhere)
    if found is not None:
        return found, True
    for pattern, kind in ((_LOST, "cancelled"), (_YOU_MOVED, "moved")):
        match = pattern.search(clause)
        if match and not (
            _CONDITION.search(said + clause[: match.start()])
            or _WHEN_IT_IS.search(said + clause[: match.start()])
        ):
            return kind, False
    bare = _bare_passive(clause, said)
    return None if bare is None else (bare, False)


# --- English --------------------------------------------------------------------------

_EN_I = (
    rf"\b(?:I|we)(?:{_A}ve|\s+have)?"
    r"(?:\s+(?:just|now|already|also|successfully|gone\s+ahead\s+and))*\s+"
)
_EN_PIECE = (
    r"(?:your|the|that|this)\s+(?:\w+\s+){0,2}?"
    r"(?:time|hour|day|date|visit|appointment|booking|slot|reservation|haircut)\b"
)
_EN_IT = r"(?:it|that|this)\b"
_EN_NOT_A_NOTE = r"(?!\s+(?:a\s+)?(?:message|note|line)\b)"
_EN_HERS = (
    ("moved", re.compile(rf"{_EN_I}(?:postponed|rearranged)\b", re.IGNORECASE)),
    (
        "changed",
        re.compile(
            rf"{_EN_I}made\s+(?:the|that|your)\s+(?:change|switch|move)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "moved",
        re.compile(
            rf"{_EN_I}(?:moved|switched|shifted|pushed|bumped|brought|swapped)\s+"
            rf"(?:you\b{_EN_NOT_A_NOTE}|{_EN_IT}|{_EN_PIECE})",
            re.IGNORECASE,
        ),
    ),
    (
        "changed",
        re.compile(
            rf"{_EN_I}(?:changed|updated)\s+(?:{_EN_IT}|{_EN_PIECE})", re.IGNORECASE
        ),
    ),
    (
        "cancelled",
        re.compile(
            rf"{_EN_I}(?:removed|deleted|dropped|scrapped)\s+(?:{_EN_IT}|{_EN_PIECE})",
            re.IGNORECASE,
        ),
    ),
    (
        "done",
        re.compile(
            rf"{_EN_I}(?:taken\s+care\s+of|sorted(?:\s+out)?)\s+{_EN_IT}",
            re.IGNORECASE,
        ),
    ),
)
_EN_OPENERS = r"^\W*(?:(?:done|ok|okay|sure|great|all|perfect)\W+)*"
_EN_OTHERS = (
    # "Rescheduled you", "Moved to 12:00."
    re.compile(
        rf"{_EN_OPENERS}(?P<verb>re-?scheduled|moved|cancell?ed|switched|changed"
        r"|postponed|pushed)\s+(?:you\b|it\b|that\b|to\b|your\b)",
        re.IGNORECASE,
    ),
    re.compile(
        rf"(?:\byou(?:{_A}re|\s+are|{_A}ve\s+been|\s+have\s+been)"
        rf"|\b(?:it|that|this|everything|all)(?:{_A}s|\s+is|\s+has\s+been|\s+was)"
        r"|(?:\b(?:appointment|booking|visit|one|time|slot)|\d{1,2}(?::\d\d)?)"
        rf"(?:{_A}s|\s+is|\s+has\s+been|\s+was))"
        r"(?:\s+(?:now|all|already|been|successfully))*\s+"
        r"(?P<verb>cancell?ed|moved|rescheduled|switched|postponed|shifted|removed"
        r"|deleted|taken\s+off|off\s+the\s+(?:calendar|diary|books))\b",
        re.IGNORECASE,
    ),
    re.compile(r"\bconsider\s+it\s+(?P<verb>cancell?ed|moved)\b", re.IGNORECASE),
    re.compile(
        r"\b(?:cancellation|change|reschedul\w+)\s+"
        r"(?P<verb>went|has\s+gone|is\s+gone)\s+through\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\byou\s+(?P<verb>no\s+longer)\s+have\s+(?:an?|the|your)\s+"
        r"(?:appointment|booking)\b",
        re.IGNORECASE,
    ),
    re.compile(r"^\W*(?:all\s+)?(?P<verb>done)\W*$", re.IGNORECASE),
)


def _en_kind(word: str) -> str:
    word = " ".join(word.lower().split())
    if word == "done":
        return "done"
    if word.startswith(("cancel", "remov", "delet", "off", "taken", "no ")):
        return "cancelled"
    if word.startswith(("went", "has gone", "is gone")):
        return "done"
    return "changed" if word == "changed" else "moved"


def _en_held(match: re.Match[str], clause: str, said: str) -> bool:
    upto = clause[: match.end()]
    # "You no longer have an appointment": the "no" is the claim itself.
    return bool(
        _EN_NEGATION.search(re.sub(r"\bno\s+longer\b", "", upto, flags=re.IGNORECASE))
        or re.search(r"\bnothing\b", upto, re.IGNORECASE)
        or _EN_CONDITION.search(said + upto)
        # A message to the team, not the appointment.
        or re.search(r"\b(?:message|request|note|team)\b", clause[match.end() :])
    )


def _english(clause: str, said: str) -> tuple[re.Match[str], str, bool] | None:
    for kind, pattern in _EN_HERS:
        match = pattern.search(clause)
        if match and not _en_held(match, clause, said):
            return match, kind, True
    for pattern in _EN_OTHERS:
        match = pattern.search(clause)
        if match and not _en_held(match, clause, said):
            return match, _en_kind(match["verb"]), False
    return None


def family_claim(
    clause: str, said: str, *, sent_elsewhere: Callable[[str], bool]
) -> tuple[str, bool, re.Match[str] | None] | None:
    """(kind, is it hers, the English match) of a claim in `clause`, whatever it names
    for the appointment. `said`: the sentence before it. `sent_elsewhere`: is what
    follows a Hebrew verb of hers about a message or the salon's own thing?"""
    hebrew = _hebrew(clause, said, sent_elsewhere)
    if hebrew is not None:
        return hebrew[0], hebrew[1], None
    english = _english(clause, said)
    if english is None:
        return None
    return english[1], english[2], english[0]


# --- the appointment placed where the diary does not have it --------------------------

# What puts the customer, or her appointment, at a time. The time follows it.
_PLACES = (
    re.compile(
        rf"(?<![{_HE}])ו?(?:את|אתה|אתם|אתן)\s+"
        r"(?:(?:עכשיו|כעת|כבר|רשומה|רשום|רשומים|משובצת|משובץ|מתוזמנת|מתוזמן)\s+)*"
        r"(?=[בל](?:-?\d|יום\s|שעה))"
    ),
    re.compile(
        rf"(?<![{_HE}])ו?(?:התור|הפגישה|הביקור)(?:\s+(?:שלך|שלכם|שלכן))?"
        r"(?:\s+(?:אצל|של)\s+\S+)?"
        r"(?:\s+(?:עכשיו|כעת|עדיין|כרגע|הוא|היא|כבר|נמצא|נמצאת|קבוע|קבועה|רשום|רשומה))*"
        r"\s*[-–]?\s*(?=[בל]-?\s?\d|ה-?\d|[בל]?יום\s|בשעה|מחר)"
    ),
    _he("ו?(?:נתראה|נפגש|מחכים|מחכות|מחכה)"),
    re.compile(
        rf"\byou(?:{_A}re|\s+are)\s+"
        r"(?:(?:now|currently|still|all|set|booked|down|scheduled|confirmed)\s+)*"
        r"(?:at|for|on)\b",
        re.IGNORECASE,
    ),
    re.compile(
        rf"\b(?:I|we)(?:{_A}ve|\s+have)?\s+(?:got|put|set)\s+you\s+"
        r"(?:(?:down|up|in)\s+)?(?=(?:for|at|on)\b)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\byour\s+(?:\w+\s+){0,2}?"
        r"(?:appointment|booking|visit|time|slot|haircut|treatment)(?:\s+now)?"
        rf"(?:\s+is|\s+starts|{_A}s)\s+(?:(?:now|still|currently|set)\s+)*"
        r"(?=(?:at|on|for)\b|\d)",
        re.IGNORECASE,
    ),
    re.compile(r"\bsee\s+you\b", re.IGNORECASE),
)
# An offer, a free time, a wish, the past, the future or another appointment.
_NOT_PLACING = re.compile(
    rf"(?<![{_HE}])ו?ש?(?:אפשר|אפשרי|יכולה|יכול|ניתן|פנוי|פנויה|פנויים|להעביר|להזיז"
    r"|לשנות|לקבוע|רוצה|תרצי|תרצה|מתאים|יש|או|היה|הייתה|היית|היו|יהיה|תהיה|אעביר|נעביר"
    rf"|אזיז|ה?חדש|נוסף|ביקשת|רצית|הבא)(?![{_HE}])"
    r"|\b(?:can|could|may|might|free|available|or|was|were|will|would|shall|should|new"
    r"|another|asked|want)\b",
    re.IGNORECASE,
)
_A_TIME = re.compile(
    r"(?<![\d:])(?:\d{1,2}(?::\d{2})?\s*[ap]\.?m\.?(?![a-z])|\d{1,2}:\d{2})"
    rf"|(?:(?<![{_HE}])ו?[בל]-?\s?|\b(?:at|for)\s+)(?P<hour>\d{{1,2}})"
    r"(?![\d:./%])(?!\s*(?:דקות|שקל|שעות|ימים|minutes|hours|days))",
    re.IGNORECASE,
)


def _time_said(text: str) -> tuple[int, ...]:
    """The hours a first named time may mean, with its minutes: (hour, minute, ...)."""
    match = _A_TIME.search(text)
    if match is None:
        return ()
    if match["hour"]:
        hour, minute = int(match["hour"]), 0
    else:
        found = times_named(match[0])
        if not found:
            return ()
        hour, minute = next(iter(found))
    # "ב-2" is also 14:00.
    return (hour, minute) if hour >= 12 else (hour, minute, hour + 12)


def placed_elsewhere(clause: str, said: str, placed: Iterable[Slot]) -> bool:
    """Does `clause` put her appointment at a day or time where none of `placed` is?"""
    so_far = said + clause
    if (
        _NOT_PLACING.search(so_far)
        or _CONDITION.search(so_far)
        or _WHEN_IT_IS.search(so_far)
        or _EN_CONDITION.search(so_far)
        or _EN_NEGATION.search(clause)
    ):
        return False
    for pattern in _PLACES:
        match = pattern.search(clause)
        if match is None or _denied(clause[: match.start()]):
            continue
        rest = clause[match.start() :]
        time, days = _time_said(rest), days_named(rest)
        if not time and not days:
            continue
        hours = {time[0], *time[2:]} if time else set()
        return not any(
            (not time or (slot.time[0] in hours and slot.time[1] == time[1]))
            and (
                not days
                or any(
                    (d.day, d.month) == slot.date
                    if d.is_date
                    else d.weekday == slot.weekday
                    for d in days
                )
            )
            for slot in placed
        )
    return False


__all__ = ["family_claim", "placed_elsewhere"]
