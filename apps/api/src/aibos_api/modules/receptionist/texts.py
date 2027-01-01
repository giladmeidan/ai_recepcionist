"""Every Hebrew sentence the receptionist's code writes, in one file for the owner.

THESE ARE DRAFTS (T105). The wording is ours; the owner reviews tone and phrasing
before the pilot. The Hebrew the model writes to a customer comes from the owner's own
wishes (the Brain's `tone` and `greeting`) and from the rules in `prompt.py`. The
sentences here are the ones code chooses from a code: the default greeting, the
instruction a `reply_length` code stands for, and (T386) what goes out in place of a
reply that was twice in another language than the salon's. The English rules are for the
model and never reach a customer. The language of a reply is not here: code decides it
from the customer's letters (`language.py`).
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

# T386, in place of a reply that was twice written in another language than the one code
# chose (`language_lines`). What was done in that turn is said instead of `NO_ANSWER`:
# never an apology over a booking or a message that was made.
NO_ANSWER = {
    "he": (
        "מצטערת, לא הצלחתי לנסח תשובה. אפשר לכתוב לי שוב, ואם תרצו, אשאיר הודעה לצוות."
    ),
    "en": (
        "Sorry, I could not put my answer into words. You can write to me again, and "
        "if you like, I will leave a message for the team."
    ),
}
DONE = {
    "booked": {"he": "התור נקבע: {what}.", "en": "Your appointment is booked: {what}."},
    "message_taken": {
        "he": "רשמתי את ההודעה, והצוות יחזור אליכם.",
        "en": "I noted the message, and the team will get back to you.",
    },
    "lead_captured": {
        "he": "שמרתי את הפרטים, והצוות יחזור אליכם.",
        "en": "I saved your details, and the team will get back to you.",
    },
    # No promise of a call: on WhatsApp there may be no number.
    "handed_off": {
        "he": "העברתי את השיחה לצוות.",
        "en": "I have passed the chat to the team.",
    },
}
# A booking was tried in that turn and refused, or its result is not known.
NOT_BOOKED = {"he": "התור לא נקבע.", "en": "The appointment was not booked."}
NOT_CERTAIN = {
    "he": (
        "לא הצלחתי לוודא אם התור נקבע. אם תרצו, אשאיר הודעה לצוות כדי שיבדקו את זה."
    ),
    "en": (
        "I could not confirm whether the appointment was made. If you like, I will "
        "leave a message for the team so that they check it."
    ),
}
