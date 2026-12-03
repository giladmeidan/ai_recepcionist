"""Every Hebrew sentence the receptionist's code writes, in one file for the owner.

THESE ARE DRAFTS (T105). The wording is ours; the owner reviews tone and phrasing
before the pilot. The Hebrew the model writes to a customer comes from the owner's own
wishes (the Brain's `tone` and `greeting`) and from the rules in `prompt.py`. The
sentences here are the ones code chooses from a code: the default greeting, and the
instructions a `reply_length` or a `languages` code stands for. The English rules are
for the model and never reach a customer.
"""

# The greeting of a chat whose salon has set none. `{name}` is the salon's name.
DEFAULT_GREETING_HE = "שלום, אני העוזרת הדיגיטלית של {name}. איך אפשר לעזור?"

# What each `reply_length` code stands for, as an instruction to the model.
REPLY_LENGTH_HE = {
    "short": "ענו בקצרה: משפט אחד או שניים, בלי הקדמות.",
    "balanced": "ענו בקצרה ובבהירות: עד שלושה-ארבעה משפטים.",
    "detailed": "ענו בפירוט כשצריך, אבל בלי להאריך מעבר לנדרש.",
}

# The salon speaks these languages (`languages`, Hebrew first); `{names}` is a list.
LANGUAGES_HE = (
    "הלקוחות שלנו מדברים בשפות האלה: {names}. ענו בשפת ההודעה האחרונה של הלקוח; "
    "עברית עם מילים באנגלית נחשבת עברית; אם הלקוח כותב בשפה אחרת, ענו בעברית."
)
LANGUAGE_NAMES_HE = {
    "he": "עברית",
    "en": "אנגלית",
    "ar": "ערבית",
    "ru": "רוסית",
    "fr": "צרפתית",
    "es": "ספרדית",
}
