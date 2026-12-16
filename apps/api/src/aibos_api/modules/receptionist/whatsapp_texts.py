"""The sentences a WhatsApp customer reads that code writes, in one file for the
owner, beside `texts.py` (T315). THESE ARE DRAFTS (the brief's list, Q5): the wording
is ours and the owner reviews it before the pilot. Each has `he` and `en`; `fixed`
picks by the customer's own letters (`language.reply_language`), Hebrew when in doubt.
A customer who writes in another language gets the English line, never a Hebrew one by
mistake.

They are fixed on purpose: a failure, a day's spend cap and a voice note are answered
without asking the model, so the words cannot be anything else.
"""

from collections.abc import Sequence
from typing import Final

from aibos_api.modules.receptionist.language import reply_language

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


def language_of(customer_texts: Sequence[str]) -> str:
    """`he` or `en`, from the customer's letters."""
    return "en" if reply_language(customer_texts, _CODES) == "English" else "he"


def fixed(table: dict[str, str], customer_texts: Sequence[str]) -> str:
    return table[language_of(customer_texts)]
