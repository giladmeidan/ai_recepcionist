"""What a reply not yet sent has wrong on our own diary (T352, `tools.reply_check`): it
reads a booking back in the model's own words, or offers a time no look returned."""

import uuid
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest
from aibos_api.modules.tools import reads_back, unlooked_time
from aibos_api.modules.tools.contracts import LookedTime

ZONE = ZoneInfo("Asia/Jerusalem")
TODAY = date(2026, 12, 3)
CUT, COLOUR = uuid.UUID(int=1), uuid.UUID(int=2)
SERVICES = {CUT: "תספורת אישה", COLOUR: "צביעת שורשים"}
SALON = "מספרת דנה"
MICHAL = uuid.UUID(int=9)


def at(hour: int, minute: int = 0) -> LookedTime:
    start = datetime(2026, 12, 8, hour, minute, tzinfo=ZONE)
    return LookedTime(CUT, start, MICHAL, "מיכל")


FULL = "תספורת אישה ביום שלישי 8.12 בשעה 10:00 אצל מיכל, על שם ליה כהן. לקבוע?"


@pytest.mark.parametrize(
    ("reply", "reads"),
    [
        (FULL, True),
        # From the paid runs: other letters, a word the guard misreads, no question.
        (FULL.replace(" לקבוע?", " למספר שממנו נכתבה ההודעה, לקבוע?"), True),
        ("A haircut on Tuesday 8.12 at 10:00 with Michal. Shall I book it?", True),
        (FULL.replace("לקבוע?", "אקבע ברגע שתאשרי."), True),
        (FULL.replace("לקבוע?", "סבבה?"), True),
        ("יום שלישי 8.12 ב-10:00 אצל מיכל פנוי. לקבוע?", True),
        # The salon's question first, a choice of times, another time, a message.
        ("8.12 ב-10:00 אצל מיכל פנוי. לפני שאקבע, מה אורך השיער?", False),
        ("ביום שלישי 8.12 אצל מיכל: 10:00 או 11:00. מה לקבוע?", False),
        ("ביום שלישי 8.12 ב-15:00 אצל מיכל. לקבוע?", False),
        ("אין פנוי ב-10:00 ביום שלישי 8.12. להשאיר הודעה?", False),
        ("ב-10:00 ביום שלישי 8.12 אצל מיכל פנוי. מתאים?", False),
        # It asks for the name.
        ("8.12 ב-10:00 אצל מיכל פנוי. כדי לקבוע, על איזה שם?", False),
        ("8.12 ב-10:00 אצל מיכל פנוי. מה שמך, כדי שאקבע?", False),
        ("8.12 ב-10:00 אצל מיכל. אשמח לקבוע, רק צריך את השם שלכם.", False),
    ],
)
def test_a_booking_read_back_in_her_own_words_is_found(reply: str, reads: bool) -> None:
    own = [*SERVICES.values(), SALON]
    assert reads_back(reply, [], [at(10), at(11)], today=TODAY, own=own) is reads


@pytest.mark.parametrize(
    ("reply", "choices", "time"),
    [
        # The sixth paid run: her own wish offered back, in words and as a choice.
        ("את מי תרצי לקבוע, ואפשר לאשר את יום שלישי 8.12 בשעה 15:00?", [], "15:00"),
        ("את מי תרצי?", ["דנה", "שלישי 8.12, 15:00"], "15:00"),
        ("ביום שלישי ב-15:00 פנוי אצל מיכל.", [], "15:00"),
        ("Tuesday at 15:00 is available.", [], "15:00"),
        # Looked for, on another day.
        ("מתאים?", ["רביעי 9.12, 10:00"], "10:00"),
        ("מתאים?", ["שלישי 8.12, 10:00", "ב-11:00"], None),
        ("ביום שלישי 8.12 יש. לקבוע ב-10:00?", [], None),
        ("יום שלישי 8.12 בשעה 15:00, אצל מיכל, על שם ליה. לקבוע?", [], "15:00"),
        ("אין בעיה, ב-15:00 ביום שלישי פנוי.", [], "15:00"),
        ("יש תור ביום שלישי ב-15:00.", [], "15:00"),
        ("ב-15:00 תפוס, לקבוע ב-16:00 אצל מיכל?", [], "16:00"),
        # Another time is taken, the one she offers was looked for.
        ("ב-15:00 אצל דנה תפוס, לקבוע ב-10:00 אצל מיכל?", [], None),
        ("15:00 כבר לא פנוי, אפשר לקבוע ב-11:00?", [], None),
        ("Dana isn’t free at 15:00, shall I book 10:00 with Michal?", [], None),
        ("ביום שלישי אנחנו פתוחים 09:00-19:00, מתי לקבוע?", [], None),
        # No offer: a refusal, the wish said back, hours, the edge of a stretch.
        ("ב-15:00 ביום שלישי לא פנוי.", [], None),
        ("ביקשת ב-15:00. אצל מי?", [], None),
        ("לשלוח לצוות בקשה ליום שלישי ב-15:00?", [], None),
        ("אנחנו פתוחים מ-09:00 עד 19:00. מתי לקבוע?", [], None),
        ("מתי נוח?", ["אחרי 16:00", "09:00-12:00"], None),
        # The appointment the customer has may be spoken of.
        ("התור שלך ב-13:00. לקבוע תור נוסף?", ["התור ב-13:00"], None),
    ],
)
def test_a_time_no_look_returned_is_found(
    reply: str, choices: list[str], time: str | None
) -> None:
    looked = [at(10), at(11)]
    found = unlooked_time(reply, choices, looked, today=TODAY, booked=[(13, 0)])
    assert found == time
