"""Every Hebrew sentence the receptionist's code writes, in one file for the owner.

THESE ARE DRAFTS (T105). The wording is ours; the owner reviews tone and phrasing
before the pilot. The Hebrew the model writes to a customer comes from the owner's own
wishes (the Brain's `tone` and `greeting`) and from the rules in `prompt.py`. The
sentences here are the ones code chooses from a code: the default greeting, and the
instructions a `reply_length` or a `languages` code stands for. The English rules (and
the language sentence, which is one of them) are for the model and never reach a
customer.
"""

# The greeting of a chat whose salon has set none. `{name}` is the salon's name.
DEFAULT_GREETING_HE = "שלום, אני העוזרת הדיגיטלית של {name}. איך אפשר לעזור?"

# What each `reply_length` code stands for, as an instruction to the model.
REPLY_LENGTH_HE = {
    "short": "ענו בקצרה: משפט אחד או שניים, בלי הקדמות.",
    "balanced": "ענו בקצרה ובבהירות: עד שלושה-ארבעה משפטים.",
    "detailed": "ענו בפירוט כשצריך, אבל בלי להאריך מעבר לנדרש.",
}

# The salon's languages (`languages`); `{names}` lists their English names.
# THE ONE LANGUAGE RULE, in English like the rules: a Hebrew sentence let a reply to an
# English customer drift back into Hebrew (T105 F2), and the model must be told that the
# Hebrew chat and data around it do not decide the language of a reply.
LANGUAGES = (
    "Language. The salon's customers write in: {names}. Write the whole reply in the "
    "language of the customer's LAST message when it is one of those, even when the "
    "chat so far, the greeting and the salon data are in Hebrew; a customer who "
    "changes language gets the new one. A Hebrew message with English words in it is "
    "Hebrew. For any other language, reply in Hebrew."
)
LANGUAGE_NAMES = {
    "he": "Hebrew",
    "en": "English",
    "ar": "Arabic",
    "ru": "Russian",
    "fr": "French",
    "es": "Spanish",
}
