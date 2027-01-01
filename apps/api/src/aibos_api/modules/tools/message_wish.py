"""Did this chat ever speak of leaving the salon a message (T352)?

Where the salon approves bookings itself, a customer who only asks for an appointment is
OFFERED a message; it is saved once they agree. The prompt says so, and the model still
saved one unasked (the fourth paid run), so code decides: which hint `approval_needed`
carries (`diary_booking.diary_hints`), and that `service.execute` refuses a tool that
saves something for the salon (`message_not_asked`, with its row like every refusal).

It is allowed when the customer, now or earlier, used words of passing something on, or
when an earlier reply of hers offered it: whether "כן" agrees to that offer stays the
model's to read. LIMIT: a list of words, in Hebrew and English. A wish it does not know
costs the customer one more question, as her next reply is the offer; after a reply in
another script nothing is refused. A word used for something else ("קיבלתי הודעה על
מבצע") only leaves the choice to the model, as it was."""

import re
from collections.abc import Iterable

_TO_THEM = r"ל(?:הם|צוות|מספרה|סלון)"
_PASS = r"\bpass (?:it|this|that|on|my|your|the|them)\b"
_ASKED = re.compile(
    r"הודע|תודיע|תעביר|(?<!ל)העביר|תמסר|למסור|יחזרו|שיחזר|תחזרו|לחזור אלי|תתקשרו"
    rf"|יתקשרו|(?:להעביר|להשאיר|תשאיר[יו]?|תכתב[יו]?|תגיד[יו]?) {_TO_THEM}"
    r"|תגיד[יו]? ל(?!י\b)|תשאל[יו]? (?:אותם|את)|דבר[יו] (?:איתם|עם)|תבקש[יו]? מ"
    r"|תרשמ[יו] (?:להם |לי )?בקשה|(?:להשאיר|אשאיר) (?:את ה)?(?:פרטים|מספר)"
    r"|\bmessage|(?<!they )(?<!people )\bcall me\b|\bcall back|\bget back|\bforward"
    r"|\b(?:tell|ask|let) (?:them|the)\b|\bsend (?:it|them|this|that|my)\b"
    rf"|{_PASS}",
    re.IGNORECASE,
)
_OFFERED = re.compile(
    rf"הודע|לרשום|(?:להשאיר|לשמור|לקחת) (?:את ה)?פרטים|להעביר {_TO_THEM}|\bmessage"
    r"|[לא]בקש מה(?:צוות|מספרה|סלון)|לחזור אלי"
    rf"|\b(?:leave|take|keep) (?:your|the) details\b|{_PASS}",
    re.IGNORECASE,
)
# Moving the appointment itself: "תעבירי לי את התור למחר", "להעביר אותו ל-12:00". No
# word of passing something on, where a change is what the chat is about (T353).
_MOVES_IT = re.compile(
    r"(?<![א-ת])[ושל]{0,2}(?:תעביר[יו]?|העביר[יו]?)\s+(?:(?:לי|לנו|בבקשה)\s+)*"
    r"(?:את\s+(?:ה?תור|ה?פגישה|זה)|אות[וה](?![א-ת])"
    r"|ל-?(?:יום|שעה|מחר|היום|ראשון|שני|שלישי|רביעי|חמישי|שישי|[0-9]))"
)
# A letter of neither Hebrew nor Latin (a Russian reply that holds "דנה").
_OTHER_SCRIPT = re.compile(r"[^\W\d_א-תa-zA-Z\u0590-\u05cf\u00c0-\u024f]")


def message_wished(customer: Iterable[str], replies: Iterable[str]) -> bool:
    """`customer`: what the customer wrote in this chat, with the newest message.
    `replies`: hers, before this one."""
    return any(_ASKED.search(text) for text in customer) or any(
        _OFFERED.search(text) or _OTHER_SCRIPT.search(text) for text in replies
    )


def message_wished_of_change(customer: Iterable[str], replies: Iterable[str]) -> bool:
    """The same in a chat about moving or cancelling an appointment (T353)."""
    return message_wished((_MOVES_IT.sub(" ", text) for text in customer), replies)


__all__ = ["message_wished", "message_wished_of_change"]
