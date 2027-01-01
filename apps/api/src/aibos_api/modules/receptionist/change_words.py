"""Words that say an appointment was moved, changed or cancelled, on our own diary
(T353).

Code makes every change and code writes that it was made. A reply of the model's that
says so with nothing behind it never reaches the customer: `loop.correction` sends it
back once, then the turn fails, as for booking words (`booking_words`); where the
customer asked for no change, code says that nothing was changed (`loop.declined`).

A CLAIM is a sentence that says this appointment was changed: hers ("ביטלתי", "העברתי
את התור", "I've cancelled it") or of the appointment ("התור בוטל", "התור הועבר",
"המספרה ביטלה את התור", "your appointment has been moved"). NOT A CLAIM: an offer or
what can be done ("אפשר לבטל", "I can cancel it for you"), a future, a denial, a
question, a condition or a policy ("תור מבוטל באיחור מחויב", "an appointment that is
cancelled late is charged"), what speaks of a message or a request passed on, to the
team or to someone by name, and what was changed of the salon's own (its price, its
policy, an offer). The patterns are narrow on purpose: a false alarm fails a good turn.

WHERE `propose_change` IS SHOWN (`Changes.wide`) any way of saying it is a claim too,
and so is her appointment put at another day or time (`change_families`). Elsewhere the
narrow patterns here alone.

WHAT BACKS ONE (`Changes`). Hers: a change of that kind the system made in this chat.
Of the appointment: that, or the diary itself (an appointment of this customer is no
longer booked, or stands at another time). Nothing backs "cancelled" of a day and time
where an appointment stands."""

import re
from dataclasses import dataclass, replace
from typing import Literal, cast

from aibos_api.modules.receptionist.booking_words import (
    _CLAUSE,
    _CONDITION,
    _EN_CONDITION,
    _EN_NEGATION,
    _HE,
    _QUESTION_WORD,
    _SENTENCE,
    Slot,
    _denied,
    _split,
)
from aibos_api.modules.receptionist.change_families import (
    family_claim,
    placed_elsewhere,
)
from aibos_api.modules.tools.confirmation import times_named
from aibos_api.modules.tools.contact_bookings import days_named

__all__ = [
    "NO_CHANGES",
    "ChangeClaim",
    "Changes",
    "asks_to_change",
    "change_claims",
    "unbacked_change",
    "without_unbacked_change",
]

# "done": sorted, with no word of what; "placed": her appointment put somewhere else.
Kind = Literal["cancelled", "moved", "changed", "done", "placed"]


@dataclass(frozen=True)
class ChangeClaim:
    kind: Kind
    first_person: bool
    clause: str


@dataclass(frozen=True)
class Changes:
    """What code knows of this customer's changes: `made`, what the system moved or
    cancelled in this chat ("moved", "cancelled"); `gone` and `moved`, what the diary
    shows of their appointments, whoever did it; `stands`, when the appointments that
    are still booked are; `things`, the services' names, which a reply may use for the
    appointment. Where `propose_change` is shown (`wide`): `placed`, every day and
    time an appointment of theirs may truly be said to be at (empty: not known), and
    `acted`, that this chat saved something."""

    made: frozenset[str] = frozenset()
    gone: bool = False
    moved: bool = False
    stands: tuple[Slot, ...] = ()
    things: tuple[str, ...] = ()
    wide: bool = False
    placed: tuple[Slot, ...] = ()
    acted: bool = False


NO_CHANGES = Changes()


def _words(alternatives: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![{_HE}])ו?(?:{alternatives})(?![{_HE}])")


_HERS_CANCEL = _words(r"ביטלתי|ביטלנו|אני\s+מבטלת")
_HERS_MOVE = _words("העברתי|העברנו|הזזתי|הזזנו|דחיתי|דחינו|הקדמתי|הקדמנו")
_HERS_CHANGE = _words("שיניתי|שינינו|עדכנתי|עדכנו|החלפתי|החלפנו")
_HERS_NOTED = _words("אישרתי|אישרנו|רשמתי|רשמנו|ביצעתי|ביצענו")
_THEIRS_CANCEL = _words("ביטלה|ביטלו|ביטל")
_THEIRS_MOVE = _words("העבירה|העבירו|הזיזה|הזיזו|דחתה|דחו|הקדימה|הקדימו|שינתה|שינו")
_IS_CANCELLED = _words("בוטל|בוטלה|בוטלו|מבוטל|מבוטלת|התבטל|התבטלה|התבטלו")
_IS_MOVED = _words(
    "הועבר|הועברה|הועברו|הוזז|הוזזה|הוזזו|נדחה|נדחתה|הוקדם|הוקדמה"
    # "התור עבר ליום חמישי"; alone "עבר" says that its time has passed.
    r"|עברה?(?=\s+ל(?:יום|שעה|מחר|-?\d))"
)
_IS_CHANGED = _words("שונה|שונתה|עודכן|עודכנה")

# The treatment in place of "the appointment" ("התספורת בוטלה"), also by a word of no
# service's name.
_TREATMENTS = (
    "תספורת",
    "צביעה",
    "צבע",
    "גוונים",
    "טיפול",
    "מניקור",
    "פדיקור",
    "החלקה",
    "תסרוקת",
    "פן",
)


def _as_appointment(clause: str, things: tuple[str, ...]) -> str:
    """`clause` with each treatment (a service's whole name, its first word, a common
    one) written as the appointment it is, its prefix kept."""
    names = [" ".join(t.split()) for t in things if t.strip()]
    hebrew = [n for n in names if re.search(rf"[{_HE}]", n)]
    for name in names:
        if name not in hebrew:
            clause = re.sub(
                rf"\b{re.escape(name)}\b", "appointment", clause, flags=re.IGNORECASE
            )
    words = {*_TREATMENTS, *hebrew, *(n.split()[0] for n in hebrew)}
    longest = "|".join(map(re.escape, sorted(words, key=len, reverse=True)))
    return re.sub(
        rf"(?<![{_HE}])([והלבמכש]{{0,3}}?)(?:{longest})(?![{_HE}])", r"\1תור", clause
    )


_NOUN = re.compile(
    rf"(?<![{_HE}])[הולבמ]{{0,2}}(?:תור|תורך|תורכם|תורכן|תורים|פגישה|פגישתך|פגישתכם)"
    rf"(?![{_HE}])"
)
# "את הביטול", "את השינוי": the change itself as the object of her verb.
_ACT = r"(?:ביטול|שינוי|העברה|הזזה|עדכון)"
_THE_ACT = re.compile(rf"^\s*(?:את\s+)?ה?{_ACT}(?![{_HE}])")
# "הביטול בוצע", "בוצע השינוי", "ביטול התור אושר".
_ACT_DONE = re.compile(
    rf"(?<![{_HE}])[וה]{{0,2}}{_ACT}(?:\s+(?:של\s+)?ה?(?:תור|פגישה))?\s+(?:כבר\s+)?"
    rf"(?:בוצעה?|אושרה?|נקלטה?|הושלמה?|נעשתה|נעשה|עבר)(?![{_HE}])"
    rf"|(?<![{_HE}])ו?(?:בוצעה?|אושרה?)\s+ה?{_ACT}(?![{_HE}])"
)
# Passed on, not done: a message, a request, the team.
_PASSED = re.compile(
    rf"(?<![{_HE}])[וה]{{0,2}}(?:הודעה|בקשה|בקשת|פרטים|פנייה|הערה|צוות|סלון|מספרה)"
    rf"(?![{_HE}])|(?<![{_HE}])ל(?:צוות|סלון|מספרה|בעלת|בעל|מנהלת|מנהל|נציג|נציגה)"
    rf"(?![{_HE}])"
)
# "רשמתי לצוות שהתור (של מחר ב-10:00) בוטל". Not "הבקשה לביטול התור בוטלה".
_CANCELLED_ONE = re.compile(
    rf"(?:^|(?<![{_HE}]))[וש]{{0,2}}ה(?:תור|פגישה)(?![{_HE}])"
    rf"(?!.*(?<![{_HE}])(?:בקשה|הבקשה|ההודעה)(?![{_HE}]))"
)
# A sentence that is nothing but the word: "בוטל.", "זה בוטל בהצלחה".
_BARE = re.compile(
    r"^\W*(?:(?:זה|כן|אכן|כבר|בסדר|אוקיי|סגור|הוא|היא)\W+)*"
    r"(?:בוטל|בוטלה|הוזז|הועבר)(?:\W+(?:בהצלחה|סופית|כבר))*\W*$"
)
_HELD_BY = re.compile(
    rf"(?<![{_HE}])(?:לפני|כדי|במידה|עד|בלי|מבלי|ברגע|במקרה)(?![{_HE}])"
)
_WHEN = re.compile(rf"\d{{1,2}}:\d{{2}}|(?<![{_HE}])ל(?:יום\s|מחר|שעה|-?\d)")
_IT = re.compile(rf"(?<![{_HE}])(?:אותו|אותה)(?![{_HE}])")
_WORD = re.compile(rf"[{_HE}A-Za-z0-9\"'-]+")

# Reported to someone by name: "העברתי לנועה שאת רוצה לבטל". Not "העברתי לשלישי".
_REPORTED = re.compile(
    rf"^\s*(?:(?:את\s+זה|זאת|הכל)\s+)?(?:גם\s+)?(?:אל\s+|ל)"
    rf"(?!(?:יום|שעה|מחר|ראשון|שני|שלישי|רביעי|חמישי|שישי|שבת)(?![{_HE}]))"
    rf"[{_HE}]+(?:\s+(?!ש)[{_HE}]+)?\s+"
    rf"(?:ש(?:את|אתה|אתם|אתן|ה|ביקשת|רצית|תרצ|צריך|צריכה)|כי(?![{_HE}]))"
)
# Told someone: "עדכנתי את נועה לגבי התור". What is updated is a person or a role.
_TOLD = re.compile(
    rf"^\s*את\s+(?!(?:ה?(?:תור|פגישה|שעה|מועד|יום|תאריך|שם)|זה)(?![{_HE}]))"
    rf"(?!ה(?!(?:מעצבת|מעצב|ספרית|ספר|מטפלת|מטפל|בעלת|מנהלת)(?![{_HE}])))"
    rf"[{_HE}]+(?:\s+(?!(?:על|לגבי)(?![{_HE}])|ש|ה?(?:תור|פגישה))[{_HE}]+)?\s+"
    rf"(?:לגבי|בנוגע|על(?![{_HE}])|ש[{_HE}])"
)
# The salon's own things, which are not the appointment.
_SALONS = (
    r"(?:מחיר|מחירון|מחירי|עלות|מדיניות|תקנון|מבצע|הנחה|אתר|תפריט|שעות\s+ה?פתיחה"
    r"|רשימת\s+ה?מחירים)"
)
_OF_THE_SALON = re.compile(
    rf"^\s*(?:(?:לך|לכם|לנו)\s+)?(?:את\s+)?ה?{_SALONS}(?![{_HE}])"
)
# "המחיר של התור עודכן": the salon's thing is the subject. Not "לפי המדיניות" or
# "בלי עלות", which say how.
_SALONS_SUBJECT = re.compile(rf"(?<![{_HE}])ו?ה?{_SALONS}(?![{_HE}])")
_BY_THE_RULE = re.compile(
    rf"(?<![{_HE}])ו?(?:לפי|על\s+פי|בגלל|עקב|בלי|ללא)\s+ה?{_SALONS}(?![{_HE}])"
)
# "כשתור מבוטל": when any one is, a rule.
_WHENEVER = re.compile(rf"(?<![{_HE}])ו?כש(?:תור|פגישה|ביטול)(?![{_HE}])")
# Any appointment, not this one ("תור מבוטל", "על תור מבוטל"), with what a rule says
# of it: "תור מבוטל." alone is still a claim.
_SOME_ONE = re.compile(rf"(?<![{_HE}])ו?[בלמכ]?(?:תור|תורים|פגישה|פגישות)\s+$")
_SOME_ONE_S_ACT = re.compile(
    rf"^ו?(?:ביטול|שינוי|העברת|הזזת)\s+(?:תור|פגישה)(?![{_HE}])"
)
_A_RULE = re.compile(
    rf"(?<![{_HE}])ו?(?:פחות\s+מ|אחרי|לאחר|בתוך|תוך|באיחור|ברגע|ביום|בזמן|בפחות|עד|רק"
    rf"|מחויב|מחוייב|מחויבת|חייב|כרוך|יחויב|חיוב|בתשלום|עולה|יעלה|משלמים|משלם|משלמת)"
)

_EN_VERB = r"(?:cancell?ed|moved|rescheduled|changed|updated|switched)"
_EN_NOUN = r"appointment|booking|visit|reservation|haircut|slot"
_EN_THING = rf"(?:{_EN_NOUN}|it|that|this|everything|one)"
_APOSTROPHE = "['\u2019]"
_EN_HERS = re.compile(
    rf"\b(?:I|we)(?:{_APOSTROPHE}ve|\s+have)?"
    r"(?:\s+(?:just|now|already|also|successfully|gone\s+ahead\s+and))*\s+"
    r"(?:(?P<alone>cancell?ed|rescheduled)\b"
    r"|(?P<moved>moved|changed|updated|switched)\s+"
    rf"(?:(?:your|the|that|this|my)\s+(?:\w+\s+)?)?{_EN_THING}\b)",
    re.IGNORECASE,
)
_EN_IS = re.compile(
    rf"\b(?:appointment|booking|visit|reservation|haircut|treatment|slot|it|that|this"
    rf"|one)"
    rf"(?:\s+(?:on|at|for|with)\s+[^,.;!?]{{1,40}}?)?"
    rf"(?:{_APOSTROPHE}s(?:\s+been)?|\s+is|\s+has\s+been|\s+was|\s+has|\s+got)"
    r"(?:\s+(?:now|already|successfully|been))*\s+"
    rf"(?P<verb>{_EN_VERB})\b",
    re.IGNORECASE,
)
_EN_THEIRS = re.compile(
    r"\b(?:salon|team|they|owner)(?:\s+(?:has|have))?(?:\s+(?:already|just))?\s+"
    rf"(?P<verb>{_EN_VERB})\s+(?:your|the|that|this|it)\b",
    re.IGNORECASE,
)
# A rule of any appointment ("an appointment that is cancelled late is charged").
_EN_ANY = re.compile(
    r"\b(?P<which>an?|any|each|every)\s+(?:(?:late|missed)\s+)?"
    rf"(?:(?:{_EN_NOUN})\s+)?(?:(?:that|which)\s+)?$",
    re.IGNORECASE,
)
_EN_RULE = re.compile(
    r"\b(?:policy|only|charged?|fee|late|less\s+than|more\s+than|within)\b",
    re.IGNORECASE,
)
_EN_SALONS = r"(?:polic(?:y|ies)|prices?|cost|fees?|list|rules?|hours|menu|website)"
# "The price of your appointment was updated", "we changed that policy".
_EN_SALONS_BEFORE = re.compile(
    rf"\b{_EN_SALONS}\s+(?:of|for|on)\s+(?:(?:your|the|this|that|my)\s+)?(?:\w+\s+)?$",
    re.IGNORECASE,
)
_EN_SALONS_AFTER = re.compile(
    rf"^\s+(?:(?:appointment|booking|visit|haircut|slot|service)\s+)?{_EN_SALONS}\b",
    re.IGNORECASE,
)
_EN_DONE = re.compile(
    r"\b(?:cancellation|reschedul\w+|change)\s+(?:is|has\s+been|was)\s+(?:now\s+)?"
    r"(?:confirmed|complete[d]?|done|processed|made)\b"
    r"|^\W*(?:(?:all|done|okay|ok|sure)\W+)*(?P<verb>cancell?ed|moved|rescheduled)"
    r"(?:\s+(?:it|that|successfully|for\s+you))*\W*$",
    re.IGNORECASE,
)


def _kind(word: str) -> Kind:
    word = word.lower()
    if word.startswith("cancel"):
        return "cancelled"
    return "moved" if word in ("moved", "rescheduled", "switched") else "changed"


def _after(clause: str, end: int, words: int = 4) -> str:
    return " ".join(_WORD.findall(clause[end:])[:words])


def _hebrew(clause: str, *, strict: bool = False) -> ChangeClaim | None:
    """`strict` (where `propose_change` is shown): "ביטלתי" is a claim whatever it is
    said of ("ביטלתי את הבקשה", "ביטלתי את התור ורשמתי הודעה"), and so is "the
    appointment is cancelled" with a message beside it: the customer may read either as
    done (T353, paid run 2d)."""

    def claim(kind: Kind, hers: bool) -> ChangeClaim:
        return ChangeClaim(kind, hers, clause)

    if _BARE.search(clause):
        return claim("moved" if "בוטל" not in clause else "cancelled", False)
    verbs: list[tuple[re.Match[str], str, Kind]] = []
    patterns: tuple[tuple[re.Pattern[str], str, Kind], ...] = (
        (_HERS_CANCEL, "cancel", "cancelled"),
        (_HERS_MOVE, "move", "moved"),
        (_HERS_CHANGE, "change", "changed"),
        (_HERS_NOTED, "noted", "changed"),
        (_THEIRS_CANCEL, "theirs", "cancelled"),
        (_THEIRS_MOVE, "theirs", "moved"),
        (_IS_CANCELLED, "is cancelled", "cancelled"),
        (_IS_MOVED, "is moved", "moved"),
        (_IS_CHANGED, "is changed", "changed"),
        (_ACT_DONE, "act", "changed"),
    )
    for pattern, family, kind in patterns:
        verbs += [(m, family, kind) for m in pattern.finditer(clause)]
    for match, family, kind in verbs:
        before, rest = clause[: match.start()], clause[match.end() :]
        if _denied(before) or _CONDITION.search(before) or _HELD_BY.search(before):
            continue
        if _of_something_else(match, family, before, rest):
            continue
        window = _after(clause, match.end())
        noun = _NOUN.search(clause) is not None
        passed = _PASSED.search(window) is not None
        if family == "cancel":
            if strict or not passed:
                return claim("cancelled", True)
        elif family == "move":
            to_somewhere = _WHEN.search(rest) is not None
            if not passed and (noun or to_somewhere or _IT.search(window)):
                return claim("moved", True)
        elif family == "change":
            if noun and not passed:
                return claim("changed", True)
        elif family == "noted":
            if _THE_ACT.search(rest):
                return claim("cancelled" if "ביטול" in window else "changed", True)
        elif family == "theirs":
            if (noun or _IT.search(window)) and not passed:
                return claim(kind, False)
        elif family == "act":
            return claim("cancelled" if "ביטול" in match[0] else "changed", False)
        else:
            told = strict and family == "is cancelled" and _CANCELLED_ONE.search(before)
            if not told and (
                _PASSED.search(before) or passed or rest.lstrip().startswith("מ")
            ):
                continue
            if family == "is changed":
                # "שונה" also means "different": the appointment right beside it only.
                beside = " ".join(_WORD.findall(before)[-2:] + _WORD.findall(rest)[:2])
                if _NOUN.search(beside):
                    return claim("changed", False)
            elif noun or told or (family == "is moved" and _WHEN.search(rest)):
                return claim(kind, False)
    return None


def _of_something_else(
    match: re.Match[str], family: str, before: str, rest: str
) -> bool:
    """Is the Hebrew verb's sentence about something else than this appointment: a
    rule, the salon's own thing, or what was told to someone?"""
    if _WHENEVER.search(before + match[0]):
        return True
    some = _SOME_ONE.search(before) or _SOME_ONE_S_ACT.search(match[0])
    if some and _A_RULE.search(rest):
        return True
    if _OF_THE_SALON.search(rest):
        return True
    if family.startswith("is ") or family == "act":
        return _SALONS_SUBJECT.search(_BY_THE_RULE.sub(" ", before)) is not None
    if family == "move":
        return _REPORTED.search(rest) is not None
    if family == "change":
        return bool(_REPORTED.search(rest) or _TOLD.search(rest))
    return False


def _english_of_something_else(match: re.Match[str], clause: str, said: str) -> bool:
    """The same for an English claim: a rule of any appointment, or the salon's own
    thing."""
    before, rest = clause[: match.start()], clause[match.end() :]
    any_one = _EN_ANY.search(before)
    if any_one and (
        any_one["which"].lower() not in ("a", "an") or _EN_RULE.search(said + rest)
    ):
        return True
    return bool(_EN_SALONS_BEFORE.search(before) or _EN_SALONS_AFTER.search(rest))


def _english(clause: str, *, sentence_so_far: str) -> ChangeClaim | None:
    for pattern, hers in (
        (_EN_HERS, True),
        (_EN_IS, False),
        (_EN_THEIRS, False),
        (_EN_DONE, False),
    ):
        match = pattern.search(clause)
        if match is None:
            continue
        if re.search(r"\bhas\s+changed$", match[0], re.IGNORECASE):
            continue  # "it has changed" says that it did, not who changed it
        said = sentence_so_far + clause[: match.end()]
        if _EN_NEGATION.search(clause[: match.end()]) or _EN_CONDITION.search(said):
            continue
        if _english_of_something_else(match, clause, said):
            continue
        groups = match.groupdict()
        word = groups.get("alone") or groups.get("moved") or groups.get("verb")
        if word is None:
            word = "cancelled" if "cancel" in match[0].lower() else "changed"
        return ChangeClaim(_kind(word), hers, clause)
    return None


def _of_the_treatment(clause: str, things: tuple[str, ...]) -> ChangeClaim | None:
    """The claim of a clause that names the treatment for the appointment. Not
    "שונה" said of a treatment ("a different one"), only of what she did."""
    said = _as_appointment(clause, things)
    claim = (
        None if said == clause else _hebrew(said) or _english(said, sentence_so_far="")
    )
    if claim is None or (claim.kind == "changed" and not claim.first_person):
        return None
    return replace(claim, clause=clause)


def _sent_elsewhere(rest: str) -> bool:
    """Is what follows her verb a message passed on, someone told, or the salon's own
    thing?"""
    return bool(
        _REPORTED.search(rest)
        or _TOLD.search(rest)
        or _OF_THE_SALON.search(rest)
        or _PASSED.search(_after(rest, 0))
    )


def _of_any_family(clause: str, said: str) -> ChangeClaim | None:
    found = family_claim(clause, said, sent_elsewhere=_sent_elsewhere)
    if found is None:
        return None
    kind, hers, english = found
    if english is not None and _english_of_something_else(english, clause, said):
        return None
    return ChangeClaim(cast(Kind, kind), hers, clause)


# A reply that is still settling a time: it asks for the go-ahead, or for what a
# booking needs. A time it names is proposed, not where an appointment is.
_PROPOSING = re.compile(
    rf"(?<![{_HE}])(?:לקבוע|אקבע|על\s+שם)(?![{_HE}])|\bbook\b|\byour\s+name\b",
    re.IGNORECASE,
)


def _proposes(text: str) -> bool:
    return bool(_PROPOSING.search(text)) or any(
        end.startswith("?") and _GO_AHEAD.search(sentence)
        for sentence, end in _split(_SENTENCE, text)
    )


def change_claims(
    text: str,
    things: tuple[str, ...] = (),
    *,
    wide: bool = False,
    placed: tuple[Slot, ...] = (),
) -> list[ChangeClaim]:
    """Every claim of a change in `text` (nothing is judged to be backed here).
    `things`: the services' names, which stand for the appointment. `wide`, `placed`:
    see `Changes`."""
    found: list[ChangeClaim] = []
    if placed and _proposes(text):
        placed = ()
    for sentence, end in _split(_SENTENCE, text):
        if not sentence.strip():
            continue
        question = end.startswith("?")
        if question and _QUESTION_WORD.search(sentence):
            continue
        clauses = _split(_CLAUSE, sentence)
        said = ""
        for position, (clause, _) in enumerate(clauses):
            # "ביטלתי את התור, צריך עוד משהו?": only the last clause is the question.
            if not (question and position == len(clauses) - 1):
                claim = (
                    _hebrew(clause, strict=wide)
                    or _english(clause, sentence_so_far=said)
                    or _of_the_treatment(clause, things)
                )
                if claim is None and wide:
                    claim = _of_any_family(clause, said)
                    if (
                        claim is None
                        and placed
                        and placed_elsewhere(clause, said, placed)
                    ):
                        claim = ChangeClaim("placed", False, clause)
                if claim is not None:
                    found.append(claim)
            said += clause + " "
    return found


# --- asking whether to, in her own words ----------------------------------------------

# "Which one", "to when", "what": it asks for something, not whether to do it.
_WHICH = re.compile(
    rf"(?<![{_HE}])ו?[בלמ]?(?:איזה|איזו|אילו|מתי|מי|איפה|לאן|כמה|מה|למה|איך)(?![{_HE}])"
    r"|\b(?:which|what|when|where|who|how|why)\b",
    re.IGNORECASE,
)
# "Book the new one and then cancel?": the booking goes first, so it is not sent back.
_BOOKS = re.compile(
    rf"(?<![{_HE}])ו?ש?(?:לקבוע|אקבע|נקבע)(?![{_HE}])|\bbook\b", re.IGNORECASE
)
_EITHER = re.compile(rf"(?<![{_HE}])או(?![{_HE}])|\bor\b", re.IGNORECASE)
_EN_PASSED = re.compile(r"\b(?:message|request|note|team)\b", re.IGNORECASE)
# "אם כך, לבטל את התור?": "if so" is no condition.
_IF_SO = re.compile(rf"(?<![{_HE}])אם\s+(?:כך|כן)(?![{_HE}])")


def _to(alternatives: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![{_HE}])ו?ש?(?:{alternatives})(?![{_HE}])")


_TO_CANCEL = _to("לבטל|אבטל|נבטל|מבטל|מבטלת|מבטלים|מבטלות")
_TO_MOVE = _to(
    "להעביר|אעביר|נעביר|מעביר|מעבירה|מעבירים|להזיז|אזיז|נזיז|מזיז|מזיזה|מזיזים"
    "|לדחות|אדחה|להקדים|אקדים"
)
_TO_CHANGE = _to("לשנות|אשנה|נשנה|משנים")
_TO_DO_IT = re.compile(
    rf"(?<![{_HE}])(?:לאשר|לבצע|לעשות|מאשר|מאשרת|מאשרים)\s+(?:את\s+)?"
    rf"ה?(?:ביטול|העברה|הזזה|שינוי)(?![{_HE}])"
)
# "ביטול התור של שלישי 10:00, נכון?": the change named as a thing, and asked about.
_ACT_OF_IT = re.compile(
    rf"^\W*(?:(?:אז|אוקיי|בסדר)\W+)?ה?(?:ביטול|העברת|הזזת)\s+(?:של\s+)?"
    rf"ה?(?:תור|פגישה)(?![{_HE}])"
)
# What makes such a sentence a rule of the salon's instead.
_OF_A_RULE = re.compile(
    rf"(?<![{_HE}])ו?(?:עד|אפשר|אפשרי|אפשרית|מדיניות|חיוב|בתשלום|עולה|תלוי)(?![{_HE}])"
)
_THIS = re.compile(rf"(?<![{_HE}])את\s+זה(?![{_HE}])")
_EN_ASKS = re.compile(
    r"\b(?:shall|should|may|can)\s+(?:I|we)\b[^?]{0,30}?\b(?:cancel|move|reschedule)\b"
    r"|\b(?:do|would)\s+you\s+(?:want|like)\s+(?:(?:me|us)\s+)?to\s+"
    r"(?:cancel|move|reschedule)\b"
    r"|\bsure\b[^?]{0,30}?\b(?:cancel|move|reschedule)\b"
    r"|^\W*(?:(?:so|ok|okay)\W+)?(?:cancel|move|reschedule)\s+(?:it|the|your|this|that)\b"
    r"|\bconfirm\s+(?:the\s+|your\s+)?(?:cancellation|change|move)\b",
    re.IGNORECASE,
)
_EN_NAMED = re.compile(
    r"\b(?:cancel|move|reschedule)\s+(?:it|the|your|this|that)\b", re.IGNORECASE
)
# A question that only asks for the go-ahead of what the reply said before it.
_GO_AHEAD = re.compile(
    r"^\W*(?:(?:אז|so)\W+)?(?:מתאים|לאשר|מאשרת|מאשרים|נכון|בסדר|סגור|shall\s+i|should\s+i"
    r"|ok|okay|sound\s+good|is\s+that\s+(?:right|ok|okay))(?:\s+לך)?\W*$",
    re.IGNORECASE,
)


def _hebrew_change(sentence: str) -> bool:
    """Does the sentence speak of moving or cancelling as a thing to do: not denied,
    not on a condition, and not of a message passed to the team?"""
    sentence = _IF_SO.sub(" ", sentence)
    if _PASSED.search(sentence):
        return False
    if _ACT_OF_IT.search(sentence) and not _OF_A_RULE.search(sentence):
        return True
    of_it = any(p.search(sentence) for p in (_NOUN, _IT, _THIS))
    found = [*_TO_CANCEL.finditer(sentence), *_TO_DO_IT.finditer(sentence)]
    if of_it or _WHEN.search(sentence):
        found += _TO_MOVE.finditer(sentence)
    if of_it:
        found += _TO_CHANGE.finditer(sentence)
    return any(
        not _denied(sentence[: m.start()])
        and not _CONDITION.search(sentence[: m.start()])
        for m in found
    )


def _english_change(sentence: str) -> bool:
    """The same of an English sentence: "I can move it to 12:00"."""
    named = _EN_NAMED.search(sentence)
    return bool(
        named
        and not _EN_PASSED.search(sentence)
        and not _EN_NEGATION.search(sentence[: named.end()])
        and not _EN_CONDITION.search(sentence[: named.end()])
    )


def asks_to_change(text: str) -> bool:
    """Does `text` ask, in her own words, whether to move or cancel? A question that
    asks which appointment, when, or one of two things is another question, and so is
    one about a message to the team or one that also books."""
    named_before = False
    for sentence, end in _split(_SENTENCE, text):
        if not sentence.strip():
            continue
        other = any(p.search(sentence) for p in (_WHICH, _EITHER, _BOOKS))
        if end.startswith("?") and not other:
            english = _EN_ASKS.search(sentence) and not _EN_PASSED.search(sentence)
            if english or _hebrew_change(sentence):
                return True
            if named_before and _GO_AHEAD.search(sentence):
                return True
        named_before |= _hebrew_change(sentence) or _english_change(sentence)
    return False


def _says_one_that_stands(clause: str, stands: tuple[Slot, ...]) -> bool:
    """Does the clause name the day and time of an appointment that is still booked?"""
    times, days = times_named(clause), days_named(clause)
    if not times or not days:
        return False
    return any(
        slot.time in times
        and any(
            (d.day, d.month) == slot.date if d.is_date else d.weekday == slot.weekday
            for d in days
        )
        for slot in stands
    )


def _backed(claim: ChangeClaim, changes: Changes) -> bool:
    if claim.kind == "placed":
        return False
    if claim.kind == "done":
        return bool(changes.made) or changes.acted
    if claim.kind == "cancelled":
        if _says_one_that_stands(claim.clause, changes.stands):
            return False
        return "cancelled" in changes.made or (not claim.first_person and changes.gone)
    if claim.kind == "moved":
        return "moved" in changes.made or (not claim.first_person and changes.moved)
    return bool(changes.made) or (
        not claim.first_person and (changes.gone or changes.moved)
    )


def unbacked_change(text: str, changes: Changes) -> bool:
    """Does `text` say a change was made that nothing of `changes` shows?"""
    claimed = change_claims(
        text, changes.things, wide=changes.wide, placed=changes.placed
    )
    return any(not _backed(c, changes) for c in claimed)


def without_unbacked_change(text: str, changes: Changes) -> str:
    """`text` without the sentences that say a change nothing of `changes` shows."""
    if changes.placed and _proposes(text):
        changes = replace(changes, placed=())
    pieces = (sentence + end for sentence, end in _split(_SENTENCE, text))
    return "".join(p for p in pieces if not unbacked_change(p, changes)).strip()
