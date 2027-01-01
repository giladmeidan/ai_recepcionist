"""Did the customer ask for a person, complain, or write of something urgent (T353)?

In a turn about moving or cancelling an appointment of our own diary, code holds the
first `handoff_to_human` once where they did none of these: a hand-over pauses the chat,
and a late cancellation is a message for the team, not a pause (paid run 1). Only that
one call waits, and her second goes through, so every doubt here is a yes: a word of
the lists, two exclamation marks, an angry face, a script the lists cannot read. The
lists are Hebrew and English; a wish they do not hold costs one more model call."""

import re
from collections.abc import Iterable

# Hebrew stems and words, each with at most two prefix letters before it.
_HEBREW = (
    # a person, a call
    r"נציג|אנושי|בן אדם|בנאדם|אדם אמיתי|מישהו|מישהי|מנהל|בעלת|בעל העסק|בעלים|אחראי"
    r"|לדבר|מדבר|תדבר|ידבר|דבר[יו] (?:איתי|אתי)|שיחה|טלפון|צלצל|התקשר|תתקשר|יתקשר"
    r"|להתקשר|תחזרו|תחזרי|יחזרו|יחזור|תחזור|שיחזרו|שתחזרו|לחזור אל|תנ[יו] לי (?:את|עם)"
    r"|(?:תעבירי|תעביר|תעבירו|להעביר) אותי|בוט|רובוט"
    # a complaint, anger
    r"|תלונ|להתלונן|מתלונ|כועס|כעס|עצבנ|מעוצבן|מרוגז|מעצבן|מאוכזב|אכזב|גרוע|נורא|זוועה"
    r"|זוועתי|שערורי|חוצפה|בושה|לא מקובל|לא בסדר|לא הגיוני|ייתכן|יתכן|מגוחך|מזעזע|נמאס"
    r"|חייבתם|חויבתי|לא עונים|לא עונה|לא עובד(?![א-ת])"
    r"|שירות|פיצוי|החזר|כסף|עורך דין|עו\"ד|תביעה|לתבוע|חרא|דפוק"
    # something urgent, the body (rule 5's kind of case)
    r"|דחוף|חירום|עזרה|הצילו|אלרג|כווי|כוויה|נכווי|נשרף|שורפ|שורף|צורב|כואב|כאבים"
    r"|מדמם|נפוח|נפיחות|התנפח|פריחה|אדמומי|מגרד|פצע|נפגע|חתך|רופא|בית חולים|מיון"
    r"|תגובה"
)
# Short words that are parts of others ("אדם"): whole.
_HEBREW_WHOLE = r"דם|כאב|מד\"א"
_ENGLISH = (
    r"human|person|people|agent|representative|manager|owner|someone|somebody|speak|talk"
    r"|call|phone|ring|bot|complain\w*|angry|upset|furious|disappoint\w*|unacceptable"
    r"|terrible|awful|horrible|worst|ridiculous|refund|money|lawyer|sue|urgent"
    r"|emergency|help|allerg\w*|burn\w*|hurt\w*|pain\w*|bleed\w*|swollen|swelling|rash"
    r"|doctor|hospital"
)
_WISHED = re.compile(
    rf"(?<![א-ת])[ושהבלמכ]{{0,2}}(?:{_HEBREW}|(?:{_HEBREW_WHOLE})(?![א-ת]))"
    rf"|\b(?:{_ENGLISH})\b|!\s*!|[\U0001F620\U0001F621\U0001F92C\U0001F624]",
    re.IGNORECASE,
)
# A letter of neither Hebrew nor Latin.
_OTHER_SCRIPT = re.compile(r"[^\W\d_א-תa-zA-Z\u0590-\u05cf\u00c0-\u024f]")


def person_wished(customer: Iterable[str]) -> bool:
    """`customer`: what the customer wrote in this chat, with the newest message."""
    return any(_WISHED.search(t) or _OTHER_SCRIPT.search(t) for t in customer)


__all__ = ["person_wished"]
