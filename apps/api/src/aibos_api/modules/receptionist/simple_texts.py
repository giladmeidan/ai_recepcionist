"""The sentences the second receptionist's customer reads that code writes (T344,
ADR-045): the booking card and its question, "booked", "not booked yet" and "not
confirmed". THE HEBREW IS A DRAFT for the owner; each has `he` and `en`, picked from
the customer's own letters (`whatsapp_texts.language_of`). No gendered address to the
customer, no Markdown. The card's two answers are `tools.CARD_ANSWERS`, the same ones
code reads the yes with.

A name or a service on the card is data: one line, no markup, no tag, no question mark,
so it can add neither a line nor a second question.
"""

import re
import unicodedata
from datetime import datetime
from typing import Final

from aibos_api.modules.receptionist.prompt import WEEKDAYS
from aibos_api.modules.receptionist.replies import strip_markdown
from aibos_api.modules.tools import Proposal, display_phone, is_unsafe_character

_DAYS: Final = {
    "he": ("שני", "שלישי", "רביעי", "חמישי", "שישי", "שבת", "ראשון"),
    "en": WEEKDAYS,
}
_TEXTS: Final = {
    "he": {
        "slot": "יום {day} {date} בשעה {time}",
        "head": "התור עדיין לא נקבע. אלה הפרטים לאישור:",
        "service": "טיפול: {}",
        "when": "מועד: {}",
        "name": "שם: {}",
        "phone": "טלפון: {}",
        "own_phone": "המספר שממנו נשלחה ההודעה",
        "earlier": "תור קיים משיחה קודמת: {service}, {slot}. זה תור נוסף.",
        "this_chat": "תור שנקבע בשיחה הזו: {service}, {slot}. זה תור נוסף.",
        "ask": "לקבוע את התור?",
        "booked": "התור נקבע: {service}, {slot}.",
        "not_yet": "התור עדיין לא נקבע.",
        "unknown": (
            "לא התקבל אישור מהיומן, ולכן לא ידוע אם התור נקבע. הצוות יבדוק את זה."
        ),
    },
    "en": {
        "slot": "{day} {date} at {time}",
        "head": "Not booked yet. Please check the details:",
        "service": "Service: {}",
        "when": "When: {}",
        "name": "Name: {}",
        "phone": "Phone: {}",
        "own_phone": "the number you write from",
        "earlier": (
            "You also have a booking from an earlier chat: {service}, {slot}. This "
            "one is in addition."
        ),
        "this_chat": (
            "You also have a booking made in this chat: {service}, {slot}. This one "
            "is in addition."
        ),
        "ask": "Book this appointment?",
        "booked": "Your appointment is booked: {service}, {slot}.",
        "not_yet": "The appointment is not booked yet.",
        "unknown": (
            "The calendar did not confirm, so it is not known whether the appointment "
            "was booked. The team will check."
        ),
    },
}
_MARKUP: Final = frozenset("<>*`")
# After a sentence's end and the spaces behind it: nothing is lost in the split.
_SENTENCES: Final = re.compile(r"(?<=[.!?\u061f\uff1f]\s)|(?<=\n)")


def has_question(text: str) -> bool:
    """Is there a question mark, in any of the forms a reader sees as one?"""
    return any(c in "?؟" for c in unicodedata.normalize("NFKC", text))


def before_a_question(text: str) -> str:
    """The text up to its first sentence that asks something. An answer ("it costs
    180") stays; whatever comes with or after a question goes."""
    kept: list[str] = []
    for sentence in _SENTENCES.split(text):
        if has_question(sentence):
            break
        kept.append(sentence)
    return "".join(kept).strip()


def _value(written: str) -> str:
    """A stored value as the card shows it."""
    flat = " ".join(written.split())
    readable = "".join(c for c in flat if not is_unsafe_character(c))
    return " ".join(
        "".join(
            c
            for c in strip_markdown(readable)
            if c not in _MARKUP and not has_question(c)
        ).split()
    )


def slot(start: datetime, language: str) -> str:
    """The weekday, the date and the time of a start, at the business's own clock."""
    return _TEXTS[language]["slot"].format(
        day=_DAYS[language][start.weekday()],
        date=f"{start.day}.{start.month}",
        time=f"{start:%H:%M}",
    )


def card_text(proposal: Proposal, language: str) -> str:
    """The card: what `confirm_booking` would book, and one question."""
    words = _TEXTS[language]
    phone = (
        words["own_phone"] if proposal.phone_verified else display_phone(proposal.phone)
    )
    lines = [
        words["head"],
        words["service"].format(_value(proposal.service)),
        words["when"].format(slot(proposal.start, language)),
        words["name"].format(_value(proposal.name)),
        words["phone"].format(phone),
        *(
            words["this_chat" if e.this_chat else "earlier"].format(
                service=_value(e.service), slot=slot(e.start, language)
            )
            for e in proposal.earlier
        ),
        words["ask"],
    ]
    return "\n".join(lines)


def is_code_line(line: str) -> bool:
    """One of the lines code writes beside the card ("booked", "not booked yet", "not
    confirmed"), in either language. For the evals' judge: they are not her words."""
    return "\n" not in line and any(
        line in (words["not_yet"], words["unknown"])
        or line.startswith(words["booked"].partition("{")[0])
        for words in _TEXTS.values()
    )


def booked_line(proposal: Proposal, language: str) -> str:
    """Said only of a booking the calendar confirmed."""
    return _TEXTS[language]["booked"].format(
        service=_value(proposal.service), slot=slot(proposal.start, language)
    )


def not_yet_line(language: str) -> str:
    return _TEXTS[language]["not_yet"]


def unknown_line(language: str) -> str:
    return _TEXTS[language]["unknown"]


__all__ = [
    "before_a_question",
    "booked_line",
    "card_text",
    "has_question",
    "is_code_line",
    "not_yet_line",
    "slot",
    "unknown_line",
]
