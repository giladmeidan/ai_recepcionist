"""Every Hebrew sentence the receptionist's code writes, in one file for the owner.

THESE ARE DRAFTS (T105). The wording is ours; the owner reviews tone and phrasing
before the pilot. The Hebrew the model writes to a customer comes from the owner's own
wishes (the Brain's `tone` and `greeting`) and from the rules in `prompt.py`. The
sentences here are the ones code chooses from a code: the default greeting, and the
instruction a `reply_length` code stands for. The English rules are for the model and
never reach a customer. The language of a reply is not here: code decides it from the
customer's letters (`language.py`).
"""

# The greeting of a chat whose salon has set none. `{name}` is the salon's name. She has
# one name (owner, 2026-12-04): "המזכירה" on the owner's screens, "המזכירה הדיגיטלית"
# when she introduces herself to a customer.
DEFAULT_GREETING_HE = "שלום, אני המזכירה הדיגיטלית של {name}. איך אפשר לעזור?"

# What each `reply_length` code stands for, as an instruction to the model.
REPLY_LENGTH_HE = {
    "short": "ענו בקצרה: משפט אחד או שניים, בלי הקדמות.",
    "balanced": "ענו בקצרה ובבהירות: עד שלושה-ארבעה משפטים.",
    "detailed": "ענו בפירוט כשצריך, אבל בלי להאריך מעבר לנדרש.",
}
