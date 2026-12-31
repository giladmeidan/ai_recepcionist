"""What code writes about a move or a cancellation on our own diary, and how it reads
the customer's yes to one (T353).

THE HEBREW IS A DRAFT for the owner, as the booking summary's is. Nobody is addressed as
a man or a woman.

THE YES is read as a booking's (`confirmation`): a question, a number, a day or a name
that is not this change's, or any word nobody listed, is no yes. Only the change's own
words may stand beside it ("כן, תבטלי"), never the other change's. On top of that, words
that are harmless beside a booking but say something else here are refused: another one
("גם", "בנוסף"), and beside a cancellation a booking or a coming ("אגיע", "נתראה",
"תקבעי"). Every difference from a booking's reading refuses more, except the change's
own words. An earlier message with no reply must change nothing either."""

import datetime
import re
from typing import Final
from zoneinfo import ZoneInfo

from aibos_api.modules.tools.confirmation import (
    _YES,
    _Booking,
    _changes_nothing,
    _message,
    _stems,
    _words,
    normalised,
)
from aibos_api.modules.tools.contracts import Change, ToolContext
from aibos_api.modules.tools.diary_summary import _slot, _value

__all__ = [
    "accepts_change",
    "change_text",
    "done_text",
    "reads_yes",
    "refusal_text",
    "shown_language",
    "standing_text",
]

_TEXTS: Final = {
    "he": {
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
        "standing": "כרגע התור: {slot}, אצל {person}.",
        "gone": "כרגע התור אינו מופיע ביומן כתור פעיל.",
    },
    "en": {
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
        "standing": "As it stands now: {slot}, with {person}.",
        "gone": "The diary no longer shows it as an active appointment.",
    },
}
# A refusal's code and the line that tells it; any other is "not_possible".
_REFUSALS: Final = {
    "slot_taken": "slot_taken",
    "too_late": "too_late",
    "appointment_changed": "appointment_changed",
    "calendar_unavailable": "failed",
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


# The words of each change that may stand beside a yes to it.
_OWN_WORDS: Final = {
    "cancel": _w("תבטלי תבטל תבטלו לבטל בטלי בטל בטלו ביטול cancel"),
    "move": _w(
        "תעבירי תעביר תעבירו להעביר העבירי העביר להזיז תזיזי תזיז תזיזו "
        "לשנות תשני תשנה move change reschedule"
    ),
}
# Harmless beside a booking, not beside any change: they speak of another appointment.
_ANOTHER: Final = _w("גם וגם בנוסף נוסף נוספת additional also")
_NOT_INSTEAD: Final = re.compile(
    r"(?<![א-ת])" + normalised("במקום") + r"(?![א-ת])|not\s+instead"
)
# Beside a cancellation also: a booking, or the customer coming after all.
_KEEPS: Final = _w(
    "קבע קבעי קבעו תקבע תקבעי תקבעו לקבוע נקבע אגיע נגיע אבוא נבוא אהיה נהיה "
    "מחכה מחכים מחכות לראות אתכם נתראה ניפגש book booking there see forward wait"
)


def _says_nothing_else(message: str, booking: _Booking, action: str) -> bool:
    """Whether a (normalised) message holds nothing but harmless words, this change's
    details and its own words."""
    refused = _ANOTHER | (_KEEPS if action == "cancel" else frozenset())
    if _NOT_INSTEAD.search(message) or any(
        not refused.isdisjoint(_stems(word)) for word in _words(message)
    ):
        return False
    own = "|".join(map(re.escape, _OWN_WORDS[action]))
    rest = re.sub(rf"(?<![א-תa-z0-9])ו?(?:{own})(?![א-תa-z0-9])", " ", message)
    return _changes_nothing(rest, booking)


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
    message = _message(context.customer_texts[-1])
    return (
        _YES.search(message) is not None
        and _says_nothing_else(message, booking, change.action)
        and all(
            _says_nothing_else(_message(text), booking, change.action)
            for text in context.unanswered_texts
        )
    )
