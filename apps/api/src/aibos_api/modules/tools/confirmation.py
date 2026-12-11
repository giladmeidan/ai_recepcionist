"""The confirmation guard of `create_booking` (T301, ADR-030).

The prompt asks for a read-back and a yes before a booking (rule 6(b)), but the model
proposes and code decides: on the first run with receptionist-v7 a front-loaded message
("name, phone, a haircut on Tuesday at ten, if there is room book me") still booked in
the first turn, with no read-back and no yes. So code refuses a `create_booking` unless
her PREVIOUS reply, the last one before the customer's current message, names the time
being booked. The customer's current message is then the yes (or a no or a change,
which the model sees and does not book on).

A heuristic, with its limits (ADR-030): it checks the TIME only, in the salon's zone, in
the text of her previous reply (not in its choices: a time offered as a choice is not a
read-back). Not the service, the day, the name or the phone, and not that the customer's
message is a yes: those stay with the prompt and the evals. It reads digits: "10:00",
"9:00", "09:00" and 12-hour forms ("10 AM", "1:00 PM", "4:30 p.m."), whatever the
language around them. A read-back that spells the time in words is not recognised; the
refusal's hint tells her to write it with digits.
"""

import datetime
import re

# A 12-hour time with its half of the day: "1:00 PM", "9 am", "4:30 p.m.".
_TWELVE_HOUR = re.compile(
    r"(?<![\d:])(1[0-2]|0?[1-9])(?::([0-5]\d))?\s*([ap])\.?m\b\.?", re.IGNORECASE
)
# A 24-hour time: "10:00", "9:00", "09:00".
_TWENTY_FOUR_HOUR = re.compile(r"(?<![\d:])([01]?\d|2[0-3]):([0-5]\d)(?![\d:])")


def times_named(text: str) -> frozenset[tuple[int, int]]:
    """The times (hour, minute) a text names, 12-hour forms read by their half of the
    day ("1:00 PM" is 13:00, never 01:00)."""
    found: set[tuple[int, int]] = set()

    def twelve(m: re.Match[str]) -> str:
        hour = int(m.group(1)) % 12 + (12 if m.group(3).lower() == "p" else 0)
        found.add((hour, int(m.group(2) or 0)))
        return " "

    rest = _TWELVE_HOUR.sub(twelve, text)
    found.update((int(m[1]), int(m[2])) for m in _TWENTY_FOUR_HOUR.finditer(rest))
    return frozenset(found)


def read_back_names(previous_reply: str | None, start_local: datetime.datetime) -> bool:
    """Whether her previous reply names the start's time (in the salon's zone). No
    previous reply (the first turn of a chat) is never a read-back."""
    if not previous_reply:
        return False
    return (start_local.hour, start_local.minute) in times_named(previous_reply)
