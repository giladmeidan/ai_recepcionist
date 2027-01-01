"""What code writes about a move or a cancellation on our own diary, and how it reads
the customer's yes to one (T353).

THE HEBREW IS A DRAFT for the owner, as the booking summary's is. Nobody is addressed as
a man or a woman.

THE YES to a change is stricter than a booking's: one of the booking's yes words
(`_YES`) has to be there, and around it an ALLOWLIST. Thanks and politeness, this
change's own words ("תבטלי אותו", "move it") and the appointment's own details may stand
beside the yes, never instead of it ("כן, תבטלי" is a yes, "תבטלי" alone is not), and
nothing else; beside a cancellation the details only next to a cancel word. So every
word of wishing for, approving or keeping the appointment ("מאשרת את התור", "התור מתאים
לי", "that time works" to a cancellation) is no yes. A move also takes "מתאים" or
"מעולה", since its summary offers the new time. When in doubt it is no yes: the message
is the model's, and she shows the summary again. An earlier message with no reply must
change nothing by the same list."""

import datetime
import re
import unicodedata
from collections.abc import Iterable
from typing import Final
from zoneinfo import ZoneInfo

from aibos_api.modules.tools.confirmation import (
    _ENGLISH_WEEKDAY,
    _GREETING,
    _LETTER_DAY,
    _PARTS,
    _QUESTION,
    _RELATIVE,
    _SAD,
    _WEEKDAYS,
    _YES,
    HARMLESS_EMOJI,
    YES_EMOJI,
    _Booking,
    _changes_nothing,
    _drop_dates,
    _fin,
    _message,
    _read_times,
    _words,
    normalised,
)
from aibos_api.modules.tools.contracts import Change, ToolContext
from aibos_api.modules.tools.diary_summary import _slot, _value

__all__ = [
    "accepts_change",
    "asks_for_change",
    "change_text",
    "done_text",
    "left_text",
    "reads_yes",
    "refusal_text",
    "shown_language",
    "standing_text",
    "unchanged_text",
]

_TEXTS: Final = {
    "he": {
        # THE HEBREW IS A DRAFT, as all of it.
        "unchanged": "לא בוצע שינוי.",
        "move": (
            "העברת תור: {service}, על שם {name}.\n"
            "מ{old}, אצל {person}.\n"
            "ל{new}, אצל {new_person}.\n"
            "להעביר את התור?"
        ),
        "cancel": (
            "ביטול תור: {service}, {old}, אצל {person}, על שם {name}.\nלבטל את התור?"
        ),
        "moved": "התור הועבר: {service}, {new}, אצל {new_person}, על שם {name}.",
        "cancelled": "התור בוטל: {service}, {old}, אצל {person}, על שם {name}.",
        "slot_taken": "הזמן הזה כבר לא פנוי, ולכן התור לא הועבר.",
        "others": "זמנים פנויים אחרים:",
        "other": "{slot}, אצל {person}",
        "too_late": (
            "כבר קרוב מדי למועד התור כדי לשנות אותו כאן, ולא בוצע שינוי. "
            "אפשר להשאיר הודעה לצוות."
        ),
        "appointment_changed": "התור השתנה בינתיים, ולא בוצע כאן שינוי.",
        "not_possible": (
            "לא ניתן לבצע את השינוי כאן, ולא בוצע שינוי. אפשר להשאיר הודעה לצוות."
        ),
        "failed": (
            "לא הצלחתי לבצע את השינוי, ולא בוצע שינוי. אפשר להשאיר הודעה לצוות."
        ),
        "unknown": ("לא ידוע כרגע אם השינוי בוצע. אפשר להשאיר הודעה כדי שהצוות יבדוק."),
        "not_made": "לפי היומן, השינוי לא בוצע. אפשר לבקש אותו שוב.",
        "standing": "כרגע התור: {slot}, אצל {person}.",
        # THE HEBREW IS A DRAFT.
        "left": (
            "רשמתי את ההודעה לצוות. התור ב{slot}, אצל {person}, על שם {name}, "
            "עדיין קבוע: לא בוצע בו שינוי. הצוות יחזור אליכם."
        ),
        "gone": "כרגע התור אינו מופיע ביומן כתור פעיל.",
    },
    "en": {
        "unchanged": "Nothing was changed.",
        "move": (
            "Moving your appointment: {service}, under the name {name}.\n"
            "From {old}, with {person}.\n"
            "To {new}, with {new_person}.\n"
            "Shall I move it?"
        ),
        "cancel": (
            "Cancelling your appointment: {service}, {old}, with {person}, under the "
            "name {name}.\nShall I cancel it?"
        ),
        "moved": (
            "Your appointment was moved: {service}, {new}, with {new_person}, under "
            "the name {name}."
        ),
        "cancelled": (
            "Your appointment was cancelled: {service}, {old}, with {person}, under "
            "the name {name}."
        ),
        "slot_taken": "That time is no longer free, so the appointment was not moved.",
        "others": "Other free times:",
        "other": "{slot}, with {person}",
        "too_late": (
            "It is too close to the appointment to change it here, and nothing was "
            "changed. I can take a message for the team."
        ),
        "appointment_changed": (
            "The appointment has changed in the meantime, and nothing was changed here."
        ),
        "not_possible": (
            "That change cannot be made here, and nothing was changed. I can take a "
            "message for the team."
        ),
        "failed": (
            "I could not make the change, and nothing was changed. I can take a "
            "message for the team."
        ),
        "unknown": (
            "It is not known yet whether the change was made. I can take a message so "
            "that the team checks."
        ),
        "not_made": ("The diary does not show that change. You can ask for it again."),
        "standing": "As it stands now: {slot}, with {person}.",
        "left": (
            "I left the message for the team. The appointment on {slot}, with "
            "{person}, under the name {name}, still stands: nothing was changed. "
            "The team will get back to you."
        ),
        "gone": "The diary no longer shows it as an active appointment.",
    },
}
_CHANGE_ASKED: Final = re.compile(
    # Not "בטלפון" (by phone), nor "בטל 050-...".
    r"בטל(?!פונ|\W*[0-9])|ביטול|להזיז|תזיז|הזז|להעביר את התור"
    r"|לדחות|תדח|להקדימ|תקדימ|לשנות את התור"
    r"|\b(?:cancel|move|reschedul|postpone)"
)
# A refusal's code and the line that tells it; any other is "not_possible".
_REFUSALS: Final = {
    "slot_taken": "slot_taken",
    "too_late": "too_late",
    "appointment_changed": "appointment_changed",
    "calendar_unavailable": "failed",
    "change_not_made": "not_made",
    "change_unconfirmed": "unknown",
}


def change_text(change: Change, language: str) -> str:
    """The summary and its one question, in `he` or `en`."""
    return _filled(change, change.action, language)


def done_text(change: Change, language: str) -> str:
    """What code says once the diary has made the change."""
    return _filled(
        change, "moved" if change.action == "move" else "cancelled", language
    )


def _filled(change: Change, key: str, language: str) -> str:
    new = change.new_start
    return _TEXTS[language][key].format(
        service=_value(change.service),
        name=_value(change.name),
        old=_slot(change.start, language),
        person=_value(change.person),
        new="" if new is None else _slot(new, language),
        new_person=_value(change.new_person or ""),
    )


def standing_text(start: datetime.datetime | None, person: str, language: str) -> str:
    """How the appointment stands now; `start` None: not an active one any more."""
    if start is None:
        return _TEXTS[language]["gone"]
    return _TEXTS[language]["standing"].format(
        slot=_slot(start, language), person=_value(person)
    )


def left_text(start: datetime.datetime, person: str, name: str, language: str) -> str:
    """A message was left about an appointment that cannot be changed here: what was
    done, and that the appointment stands."""
    return _TEXTS[language]["left"].format(
        slot=_slot(start, language), person=_value(person), name=_value(name)
    )


def asks_for_change(texts: Iterable[str]) -> bool:
    """Do the customer's own messages speak of moving or cancelling?"""
    return any(_CHANGE_ASKED.search(normalised(t)) for t in texts)


def unchanged_text(
    appointment: tuple[datetime.datetime, str] | None, language: str
) -> str:
    """Nothing was changed; with the start and the person of their one appointment, how
    it stands."""
    said = str(_TEXTS[language]["unchanged"])
    if appointment is None:
        return said
    return f"{said} {standing_text(*appointment, language)}"


def refusal_text(
    code: str,
    language: str,
    others: tuple[tuple[datetime.datetime, str], ...] = (),
) -> str:
    """What code says when nothing was changed, or (`change_unconfirmed`) when that is
    not known. `others` are other free times of a taken one, each with its person."""
    words = _TEXTS[language]
    lines = [words[_REFUSALS.get(code, "not_possible")]]
    if others:
        lines.append(words["others"])
        lines += [
            words["other"].format(slot=_slot(at, language), person=_value(person))
            for at, person in others
        ]
    return "\n".join(lines)


def shown_language(change: Change, reply: str | None) -> str | None:
    """The language of the summary of `change` that `reply` ends with and asks nothing
    else beside; None where it does not."""
    if reply is None:
        return None
    for language in _TEXTS:
        asked = change_text(change, language)
        before = reply.removesuffix(asked)
        if before != reply and "?" not in before and "؟" not in before:
            return language
    return None


def accepts_change(change: Change, reply: str) -> bool:
    """Would a "כן" after this reply be read as a yes to the change?"""
    return shown_language(change, reply) is not None


def _w(text: str) -> frozenset[str]:
    return frozenset(map(normalised, text.split()))


def _p(*patterns: str) -> re.Pattern[str]:
    """Whole phrases of a normalised text, written with ordinary Hebrew letters."""
    return re.compile(
        _fin(r"(?<![א-תa-z0-9])ו?(?:" + "|".join(patterns) + r")(?![א-תa-z0-9])")
    )


# The words of agreement that may stand in a yes to either change, and those only a
# move's summary takes (it offers the new time). One of them that is no yes to a booking
# ("great", "מאשרים") is none here by itself either (`_read`).
_YES_EITHER: Final = _w(
    "כן בטח אשר אשרי אשרו מאשר מאשרת מאשרים לאשר אישור סגור סבבה יאללה אוקיי אוקי "
    "בסדר נכון בהחלט yes yeah yep sure confirm confirmed ok okay correct"
)
_YES_WORDS: Final = {
    "cancel": _YES_EITHER,
    "move": _YES_EITHER
    | _w("מעולה יופי מושלם מצוין מצוינת אחלה מתאים מתאימה perfect great"),
}
# Allowed beside a yes, never one by itself.
_POLITE: Final = _w(
    "תודה תודות רבה המון מאוד מראש בבקשה היי הי שלום ביי להתראות אלופה אלוף מהממת "
    "מקסימה מותק ברור כמובן לגמרי בטוח בטוחה אני את זה טוב אז נו please thanks thank "
    "thx you so much very many cheers hi hello hey bye definitely absolutely certainly "
    "i im am do"
)
_POLITE_PHRASES: Final = _p(
    r"על\s+(?:העזרה|השירות|הסבלנות|היחס|המענה(?:\s+המהיר)?)",
    r"(?:אין|בלי)\s+בעיה",
    r"no\s+(?:problem|worries)",
)
# Phrases of agreement, by the same rule.
_YES_PHRASES: Final = {
    "cancel": _p(r"go\s+ahead(?:\s+and)?", r"that'?s\s+(?:right|correct)"),
    "move": _p(
        r"go\s+ahead(?:\s+and)?",
        r"that'?s\s+(?:right|correct)",
        # "The new time works": never "the appointment works".
        r"(?:that|this|the\s+new)\s+(?:time|day)\s+(?:works|(?:is|sounds)\s+"
        r"(?:good|fine|great|perfect|ok|okay))(?:\s+for\s+me)?",
        r"(?:(?:that|this|it)\s+)?(?:works|sounds\s+(?:good|great|perfect|fine))"
        r"(?:\s+for\s+me)?",
        r"(?:זה\s+)?(?:ה?(?:שעה|מועד|זמן)\s+(?:ה?חדשה?\s+)?)?"
        r"(?:מתאים|מתאימה|נשמע\s+(?:טוב|מצוין|מעולה))(?:\s+לי)?",
    ),
}
_CANCEL_VERB = r"(?:תבטלי|תבטל|תבטלו|לבטל|בטלי|בטל|בטלו)"
_MOVE_VERB = (
    r"(?:תעבירי|תעביר|תעבירו|להעביר|העבירי|העביר|"
    r"להזיז|תזיזי|תזיז|תזיזו|לשנות|תשני|תשנה)"
)
_THE_ONE = r"(?:את\s+ה?תור(?:\s+(?:שלי|הזה))?|ה?תור(?:\s+(?:שלי|הזה))?)"
_OBJECT = rf"(?:\s+(?:אותו|אותה|את\s+זה|{_THE_ONE}))?"
_BEFORE = (
    rf"(?:{_THE_ONE}\s+|אותו\s+)?"
    r"(?:(?:אני\s+)?(?:רוצה|אשמח|צריכה|צריך)\s+|(?:אפשר|ניתן|את\s+יכולה)\s+)?"
)
_APPROVE = r"(?:(?:אני\s+)?(?:מאשרת|מאשר|מאשרים|אשר|אשרי|אשרו|לאשר)\s+(?:את\s+)?)"
_EN_LEAD = (
    r"(?:(?:i\s+(?:want|would\s+like)\s+to|i'?d\s+like\s+to|you\s+can|confirm)\s+)?"
)
_EN_OBJECT = (
    r"(?:\s+(?:it|this|that|(?:the|my|that|this)\s+(?:appointment|booking|visit)))?"
)
# The change's own words, with what may be said around them. The other change's are not
# here, so they refuse.
_OWN_PHRASES: Final = {
    "cancel": _p(
        rf"{_APPROVE}?ה?ביטול(?:\s+ה?תור(?:\s+(?:שלי|הזה))?)?",
        rf"{_BEFORE}{_CANCEL_VERB}{_OBJECT}",
        rf"{_EN_LEAD}cancel{_EN_OBJECT}",
        r"(?:(?:i\s+)?confirm\s+)?(?:the\s+)?cancell?ation",
    ),
    "move": _p(
        rf"{_APPROVE}ה?(?:העברה|הזזה|שינוי)(?:\s+(?:של\s+)?ה?תור)?",
        rf"{_BEFORE}{_MOVE_VERB}{_OBJECT}(?:\s+(?:לשם|לשעה\s+(?:הזאת|החדשה)|למועד\s+החדש))?",
        rf"{_EN_LEAD}(?:move|reschedule|change){_EN_OBJECT}",
        r"(?:(?:i\s+)?confirm\s+)(?:the\s+)?(?:move|change)",
    ),
}
# "Cancel the cancellation" keeps the appointment.
_UNDOES: Final = _p(
    rf"(?:{_CANCEL_VERB}|ביטול)\s+(?:את\s+)?ה?ביטול",
    r"cancel(?:l?ing)?\s+(?:the\s+|that\s+|my\s+)?cancell?ation",
)

# Where a day or a time stands once it was checked, and what may lead to it.
_MARK = "\u00a7"
_DAY_NAMES = "|".join((*_WEEKDAYS, _fin("שבת")))
_HEBREW_DAY = re.compile(
    _fin(r"(?<![א-ת])(?:[ובלמ]{0,2}יום\s+ה?|[ובמל])(?:") + _DAY_NAMES + r")(?![א-ת])"
)
_CLOCK = re.compile(
    _fin(
        r"(?:(?<![א-ת])ו?[בל]?(?:שעה\s+)?-?|(?<![a-z])at\s+)?"
        r"(?<![0-9:])[0-9]{1,2}:[0-9]{2}(?![0-9])(?:\s*[ap]\.?m\b\.?)?"
    )
)
_LED_MARK = re.compile(
    _fin(
        r"(?:(?<![א-ת])ו?[בלמ]?(?:יום|שעה|תאריך|ב|ל)|(?<![a-z])(?:on|at))"
        rf"\s*-?\s*(?={_MARK})"
    )
)
_UNDER_NAME = re.compile(
    _fin(
        r"(?:(?<![א-ת])(?:ו?על\s+שם|בשם)|(?<![a-z])under(?:\s+the)?\s+name(?:\s+of)?)"
        rf"\s*(?={_MARK})"
    )
)
# Beside the details only: "של יום שלישי", "on the", "with".
_JOINS: Final = _w("של על עם אצל on at to with the my for of")


def _without_details(message: str, booking: _Booking) -> str:
    """The message without the appointment's own day, time, names and person. That they
    are its own was checked before (`_changes_nothing`)."""
    rest = message
    if booking.with_person is not None:
        rest = booking.with_person.sub(f" {_MARK} ", rest)
    if booking.own is not None:
        rest = booking.own.sub(f" {_MARK} ", rest)
    rest = _UNDER_NAME.sub(" ", rest)
    rest = _CLOCK.sub(f" {_MARK} ", _drop_dates(rest))
    for pattern in (
        _LETTER_DAY,
        _HEBREW_DAY,
        _ENGLISH_WEEKDAY,
        _RELATIVE,
        *(part for _, part in _PARTS),
    ):
        rest = pattern.sub(f" {_MARK} ", rest)
    rest = _read_times(rest, booking.start.hour, loose=True)[1]
    return _LED_MARK.sub(" ", rest).replace(_MARK, " ")


def _read(message: str, booking: _Booking, action: str) -> tuple[bool, bool]:
    """Of a (normalised) message: does it hold nothing but what the change's allowlist
    takes, and is one of a booking's yes words in it. The change's own word is none, and
    neither is one that only the appointment's name holds ("אשר")."""
    no = (False, False)
    if _QUESTION.search(message) or _SAD.search(message) or _UNDOES.search(message):
        return no
    rest = _POLITE_PHRASES.sub(" ", _GREETING.sub(" ", message))
    own = [m[0] for m in _OWN_PHRASES[action].finditer(rest)]
    rest = _OWN_PHRASES[action].sub(" ", rest)
    phrases = [m[0] for m in _YES_PHRASES[action].finditer(rest)]
    rest = _YES_PHRASES[action].sub(" ", rest)
    words = _POLITE | _YES_WORDS[action]
    if own or action == "move":
        if not _changes_nothing(rest, booking, lambda _: True):
            return no  # another day, time, person or number
        rest = _without_details(rest, booking)
        words |= _JOINS
    said = [w if w in words else w.removeprefix("ו") for w in _words(rest)]
    symbols = [c for c in rest if unicodedata.category(c).startswith("S")]
    if any(w and w not in words for w in said) or any(
        not c.isascii() and c not in HARMLESS_EMOJI for c in symbols
    ):
        return no
    yes = _YES.search(" ".join((*own, *phrases, *said)))
    return True, bool(yes) or any(c in YES_EMOJI for c in symbols)


def reads_yes(
    context: ToolContext,
    change: Change,
    zone: ZoneInfo,
    others: tuple[str, ...] = (),
) -> bool:
    """Is the customer's message a yes to this change and nothing else? `others` are the
    salon's other people. The reply that asked is the caller's to check
    (`shown_language`)."""
    if context.stale_tap or context.now is None or not context.customer_texts:
        return False
    moving = change.action == "move"
    start = (change.new_start or change.start) if moving else change.start
    booking = _Booking(
        start.astimezone(zone),
        context.now.astimezone(zone).date(),
        change.service,
        change.name,
        context.contact_phone,
        (),
        (change.new_person if moving else None) or change.person,
        others,
    )
    nothing_else, yes = _read(
        _message(context.customer_texts[-1]), booking, change.action
    )
    return (
        nothing_else
        and yes
        and all(
            _read(_message(text), booking, change.action)[0]
            for text in context.unanswered_texts
        )
    )
