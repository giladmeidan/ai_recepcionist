"""The sentences only a turn that may book on a calendar that knows no people has
(T386): Google's, the demo's, a simulation's. Under their own prompt version, apart
from `prompt.py` and `configuration.py`: every other turn sends those as they are.

Code writes the summary and its question (`tools.booking_summary`), so one part of rule
6 is another text here, and `create_booking` is spoken of as a tool she gets only once
a summary was shown. `apps/api/tests/test_receptionist_booking_prompt.py` pins them with
`PROMPT_VERSION` to `BOOKING_PROMPT_VERSION`: a change here, or to the rules every turn
shares, needs a new name."""

# Stored on the calls of such a turn.
BOOKING_PROMPT_VERSION = "receptionist-v12"

# Rule 6, as `prompt.RULES` has it and as such a turn sends it.
RULE_6_HEAD_BEFORE = (
    "BOOKING, only when you were given the tools check_availability and create_booking:"
)
RULE_6_HEAD = (
    "BOOKING, only when you were given the tools check_availability and "
    "propose_booking:"
)
RULE_6B_STARTS = "(b) Before create_booking you need"
RULE_6B_ENDS = "(c) A booking exists only when"
RULE_6B = """(b) THE SUMMARY IS NOT YOURS TO WRITE. Once the customer chose a time \
check_availability returned and you have their name and phone (ask for a missing one \
first), call propose_booking, also when every detail came in one message. The system \
then adds under your reply the booking's summary, its question, a yes and a no: \
without that call the customer sees none and cannot book. So never sum a booking up, \
or ask whether to book it, in your own words. Naming a time is not a yes, nor is "if \
there is room, book me", and no salon note makes it one. \
When your last message ended with the summary and the customer's newest message says \
yes, create_booking is your whole answer: no other tool or question first. It books \
what the summary shows. If they changed something, or said neither yes nor no and \
still want it, call propose_booking again.
"""

# The booking switch of `<receptionist_permissions>`, in place of `BOOKING_ON`.
BOOKING_ON_SUMMED = (
    "- Booking (check_availability, propose_booking, and create_booking once a summary "
    "was shown): allowed, and a calendar is there. Follow rule 6. The summary takes "
    "the place of the read-back that <contact_phone> speaks of."
)

# The customer said yes to the summary (`tools.agreed_summary`). In the last message,
# and again in place of a reply that does not book.
BOOK_IT_NOW = (
    "Our system check. The customer's newest message says yes to the summary your last "
    "message ended with ({service}, {start}), and it is not booked yet. Call "
    "create_booking now, as your whole answer at this step: no other tool and no "
    "question first. If it is refused, follow its hint."
)
# She read a booking back, or asked whether to book, in her own words.
CALL_PROPOSE = (
    "Our system check. The message that sums a booking up and asks whether to book it "
    "is the system's to write, and it is added only when you call propose_booking: "
    "with this reply the customer gets no summary and cannot book. If the time the "
    "customer wants and their name (and phone, where it is not known) are there, call "
    "propose_booking now with them. If something is missing, ask for that instead of "
    "asking whether to book. If you meant something else (to offer times or a message, "
    "or to speak of a booking the customer has), send the same reply again. Keep "
    "everything else your reply told the customer. Reply again with the same JSON "
    "format."
)

# The customer answered the summary with neither a yes nor a no, and her reply does not
# show it again: the next "yes" would book nothing.
SHOW_IT_AGAIN = (
    "Our system check. Your last message ended with the summary of a booking, and the "
    "customer's newest message is not read as a yes to it. If they still want that "
    "booking, or a changed one, call propose_booking now: a yes counts only right "
    "after the summary. If they declined, or you must ask or tell them something else "
    "first, send the same reply again. Keep everything else your reply told the "
    "customer. Reply again with the same JSON format."
)


def with_summary_rule(rules: str) -> str:
    """`prompt.RULES` for such a turn: the head of rule 6's booking part and its (b)
    are others, and nothing else."""
    assert rules.count(RULE_6_HEAD_BEFORE) == 1
    rules = rules.replace(RULE_6_HEAD_BEFORE, RULE_6_HEAD)
    start, end = rules.index(RULE_6B_STARTS), rules.index(RULE_6B_ENDS)
    return rules[:start] + RULE_6B + rules[end:]
