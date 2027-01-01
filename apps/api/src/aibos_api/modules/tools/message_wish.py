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
# Only in a chat about moving or cancelling an appointment (T353); `message_wished` does
# not read these, so an approval chat is as it was.
# Moving the appointment itself: "תעבירי לי את התור למחר", "להעביר אותו ל-12:00". No
# word of passing something on there; "תעבירי את זה לצוות" and "הלאה" are.
_WHEN = r"ל-?(?:יום|שעה|מחר|היום|ראשון|שני|שלישי|רביעי|חמישי|שישי|[0-9])"
_MOVES_IT = re.compile(
    r"(?<![א-ת])[ושל]{0,2}(?:תעביר[יו]?|העביר[יו]?)\s+(?:(?:לי|לנו|בבקשה)\s+)*"
    rf"(?:את\s+(?:ה?תור|ה?פגישה)|את\s+זה\s+{_WHEN}"
    rf"|אות[וה](?![א-ת])(?!\s+{_TO_THEM})|{_WHEN})"
)
_ASKED_OF_CHANGE = re.compile(
    r"תעדכ(?:ן|נ[יו]) (?:אותם|את (?!ה?(?:תור|פגישה|שעה)|זה))|ת?יידע[יו]? (?:אותם|את )"
    r"|תידע[יו]? (?:אותם|את )|תכתב[יו]? ל(?!י\b|נו\b)|תרשמ[יו]? ל(?:הם|צוות)"
    r"|(?:צר[יו]?|צור|ליצור|תיצר[יו]?|תצר[יו]?) (?:איתי |אתי )?קשר"
    r"|\blet (?!me\b|us\b|you\b)\w+(?: \w+)? know\b|\b(?:notify|inform)\b"
    r"|\bcontact me\b|\btell (?!me\b|us\b)"
    # Something that happened to them: the team should hear of it.
    r"|(?<![א-ת])[ושהכ]{0,2}(?:חולה|חולים|תאונה|נפטר|לוויה|הלוויה)"
    r"|לא מרגיש|\b(?:sick|ill|accident|funeral|passed away|died|unwell)\b",
    re.IGNORECASE,
)
_TEAM = r"(?:צוות|מספרה|סלון|\b(?:team|salon|staff)\b)"
_PASSES = (
    r"(?:עביר|עדכ[נן]|יידע|רשו?ם|רשמ|חזור|יחזר|מסור|בקש|תקשר|צור קשר"
    r"|\b(?:let|tell|ask|contact|reach|notify|inform|update|pass|call|get|send)\b)"
)
# A question of hers that holds the team and a word of passing on, in either order.
_OFFERED_OF_CHANGE = re.compile(
    rf"(?:{_TEAM}[^.!?\n]{{0,60}}{_PASSES}|{_PASSES}[^.!?\n]{{0,60}}{_TEAM})"
    r"[^?]{0,80}\?",
    re.IGNORECASE,
)
_PLAIN_NO = re.compile(
    r"\W*(?:לא|no|nope)(?:\W+(?:תודה|צריך|צריכה|חשוב|משנה|thanks|thank you|need))*\W*",
    re.IGNORECASE,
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
    said = [_MOVES_IT.sub(" ", text) for text in customer]
    hers = [_MOVES_IT.sub(" ", text) for text in replies]
    return (
        message_wished(said, hers)
        or any(_ASKED_OF_CHANGE.search(text) for text in said)
        or any(_OFFERED_OF_CHANGE.search(text) for text in hers)
    )


def plain_no(text: str) -> bool:
    """Is it "לא", "לא תודה", "no thanks", and nothing more?"""
    return _PLAIN_NO.fullmatch(text) is not None


__all__ = ["message_wished", "message_wished_of_change", "plain_no"]
