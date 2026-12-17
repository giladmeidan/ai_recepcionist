"""Every Hebrew line the tools' code writes into an outside system, in one file for the
owner (T328). The counterpart of `receptionist/texts.py` (`tools` may not import
`receptionist`).

THESE ARE DRAFTS. The wording is ours; the owner reviews it before the pilot. Hebrew
only: a business's first language is always `he` (`brain/models.py`), and the line is
read by the owner in their own calendar. Only code-built text goes into an event (Google
renders HTML in a description): a fixed label and a phone that `normalize_phone` made of
digits.
"""

# The line of a booking's calendar event that carries the customer's phone. `{phone}` is
# the number as the owner dials it (`display_phone`).
EVENT_PHONE_LINE_HE = "טלפון: {phone}"
