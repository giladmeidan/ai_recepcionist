"""The sentences a WhatsApp customer reads that code writes, in one file for the
owner, beside `texts.py` (T315). THESE ARE DRAFTS (the brief's list, Q5): the wording
is ours and the owner reviews it before the pilot. Each has `he` and `en`; `fixed`
picks by the customer's own letters (`language.spoken_language`) among the languages the
salon answers in, Hebrew when in doubt (T386: a salon that answers only in Hebrew says
these in Hebrew too).

They are fixed on purpose: a failure, a day's spend cap and a voice note are answered
without asking the model, so the words cannot be anything else.
"""

from collections.abc import Sequence
from typing import Final

from aibos_api.modules.receptionist.language import reply_language, spoken_language

# The customer sent something that is not text (a voice note, a picture): she reads
# written messages only (ADR-021 decision 11).
NON_TEXT: Final = {
    "he": (
        "אני יכולה לקרוא רק הודעות כתובות. אפשר לכתוב לי כאן במילים, "
        "ואם תרצו, אשאיר הודעה לצוות."
    ),
    "en": (
        "I can only read written messages. You can write to me here in words, "
        "and if you like, I will leave a message for the team."
    ),
}
# A turn that failed (the model, a tool, our own error): once, never repeated (RC-5).
FAILURE: Final = {
    "he": "מצטערת, משהו השתבש אצלי. אפשר לכתוב לי שוב בעוד רגע.",
    "en": (
        "Sorry, something went wrong on my side. Please write to me again in a moment."
    ),
}
# A fault that may pass (T381: the model down or slow): said once, at the first failure
# of the chat's outage. The message is tried again by code, so nobody need write again.
HOLDING: Final = {
    "he": (
        "קיבלתי את ההודעה, ויש לי כרגע תקלה קצרה. אענה כאן בהקדם, אין צורך לכתוב שוב."
    ),
    "en": (
        "I got your message, and I have a short problem right now. I will answer here "
        "soon, no need to write again."
    ),
}
# She gave up (T381: after an hour, a second failure, or a second try that is not safe):
# said as the chat is handed to a person, who is asked in the same transaction.
TEAM_WILL_ANSWER: Final = {
    "he": "לא הצלחתי לענות כאן כרגע. העברתי את השיחה לצוות, ונחזור אליך בהקדם.",
    "en": (
        "I could not answer here just now. I have passed the chat to the team, "
        "and we will get back to you soon."
    ),
}
# The business's daily spend cap on WhatsApp turns was reached (Q2): no model is asked.
CAP_REACHED: Final = {
    "he": "מצטערת, אני לא זמינה כרגע. אפשר לנסות שוב מאוחר יותר.",
    "en": "Sorry, I am not available right now. Please try again later.",
}
# One customer used her day's share (spend, messages or replies; T320, owner's Q3): said
# once per roll, then silence. It does not say she is limited. It promises the team will
# read her messages, which is true (they are stored; T309 shows them). "אליך" reads for
# anyone, a man or a woman.
CONTACT_LIMIT: Final = {
    "he": "קיבלתי את ההודעות שלך ואעביר אותן לצוות. נחזור אליך בהקדם.",
    "en": (
        "I have received your messages and will pass them on to the team. "
        "We will get back to you soon."
    ),
}
# The button of a list (at most 20 characters).
LIST_BUTTON: Final = {"he": "בחירה", "en": "Choose"}
# Above a numbered list of choices, when they do not fit buttons or a list.
NUMBERED_INTRO: Final = {
    "he": "אפשר לענות במספר:",
    "en": "You can reply with a number:",
}
# The body of buttons or a list when her reply had no words of its own (it always has;
# a body cannot be empty on WhatsApp).
CHOOSE: Final = {"he": "אפשר לבחור:", "en": "You can choose:"}

# For the model, never for a customer: what the chat's log holds in place of a message
# that was not text, so the next turn's history reads true.
NON_TEXT_MARKER: Final = "[The customer sent a message that is not text.]"

# The same, for messages that arrived after the provider's 24-hour window closed.
WINDOW_CLOSED_MARKER: Final = (
    "[The customer's message arrived after the window closed.]"
)

_CODES = ("he", "en")


def language_of(
    customer_texts: Sequence[str], allowed: Sequence[str] | None = None
) -> str:
    """`he` or `en`, from the customer's letters. `allowed`: the salon's languages,
    None where nobody could read them (then the letters alone decide)."""
    codes = [c for c in _CODES if allowed is None or c in allowed]
    return "en" if spoken_language(customer_texts, codes) == "English" else "he"


def simple_language_of(customer_texts: Sequence[str]) -> str:
    """The same for the second receptionist's card, which goes into her next requests:
    the newest letters alone decide, as its prompt says."""
    return "en" if reply_language(customer_texts, _CODES) == "English" else "he"
