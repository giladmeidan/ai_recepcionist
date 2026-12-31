"""What a reply not yet sent has wrong on our own diary (T352, `tools.reply_check`): the
question to book leaves out a part the guard will look for, or a time is offered that no
look returned."""

import uuid
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest
from aibos_api.modules.tools import summary_fault, unlooked_time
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


NAMED = "אפשר תספורת אישה? שמי ליה כהן"
FULL = "תספורת אישה ביום שלישי 8.12 בשעה 10:00 אצל מיכל, על שם ליה כהן. לקבוע?"
ENGLISH = "A women's haircut on Tuesday 8.12 at 10:00 with מיכל{}. Shall I book it?"


@pytest.mark.parametrize(
    ("reply", "customer", "missing"),
    [
        (FULL, NAMED, []),
        # The sixth paid run.
        (
            "8.12 ב-10:00 אצל מיכל תור פנוי לתספורת אישה. אשמח לקבוע לכם. לאשר?",
            NAMED,
            ["name"],
        ),
        # The salon's own name is not the customer's; another name is not hers.
        ("במספרת דנה: תספורת אישה, 8.12 ב-10:00 אצל מיכל. לקבוע?", NAMED, ["name"]),
        (FULL.replace("ליה כהן", "נועה כהן"), NAMED, ["name"]),
        (FULL.replace("ליה כהן", "ליה"), NAMED, []),
        # No name was given: the reply says whose it is, or the name is to be asked for.
        (FULL, "אפשר תספורת אישה?", []),
        (FULL.replace(", על שם ליה כהן", ""), "אפשר תספורת?", ["name"]),
        (FULL.replace("תספורת אישה ", ""), NAMED, ["service"]),
        (FULL.replace("ביום שלישי 8.12 ", ""), NAMED, ["day"]),
        (ENGLISH.format(""), "My name is Gal Levi", ["name"]),
        (ENGLISH.format(" for Gal Levi"), "My name is Gal Levi", []),
        # A name in other letters is not compared.
        (ENGLISH.format(" for Lia Cohen"), NAMED, []),
        # Not a read-back: the salon's question first, a choice of times, no look.
        ("8.12 ב-10:00 אצל מיכל פנוי. לפני שאקבע, מה אורך השיער?", NAMED, []),
        ("ביום שלישי 8.12 אצל מיכל: 10:00 או 11:00. מה לקבוע?", NAMED, []),
        ("ביום שלישי 8.12 ב-15:00 אצל מיכל. לקבוע?", NAMED, []),
        ("אין פנוי ב-10:00 ביום שלישי 8.12. להשאיר הודעה?", NAMED, []),
        # It asks for the name.
        ("8.12 ב-10:00 אצל מיכל פנוי. כדי לקבוע, על איזה שם?", "היי", []),
        ("8.12 ב-10:00 אצל מיכל פנוי. מה שמך, כדי שאקבע?", "היי", []),
        # A name given bare, and a daughter's.
        (FULL.replace("על שם ליה", "לליה"), "ליה כהן", []),
        (FULL.replace("על שם ליה", "לנועה"), "שמי תמר. זה לבת שלי נועה", []),
        (FULL.replace(", על שם ליה כהן", " ליום"), "שמי ליה, ליום שלישי", ["name"]),
        (FULL, "מה השם של המעצבת?", []),
        (ENGLISH.format(""), "Hi, I'm Maya Cohen, for Tuesday", ["name"]),
        (ENGLISH.format("") + " It is for Tuesday.", "Hi", ["name"]),
    ],
)
def test_what_a_question_to_book_leaves_out(
    reply: str, customer: str, missing: list[str]
) -> None:
    found = summary_fault(
        reply,
        [],
        [at(10), at(11)],
        today=TODAY,
        services=SERVICES,
        business_name=SALON,
        customer_texts=[customer],
        phone_known=True,
    )
    assert list(found.parts) == missing


@pytest.mark.parametrize(
    ("customer", "reply", "missing"),
    [
        (NAMED, FULL, ["phone"]),
        (f"{NAMED}, 050-1234567", FULL, ["phone"]),
        (f"{NAMED}, 050-1234567", FULL.replace(". ל", ", 0501234567. ל"), []),
    ],
)
def test_the_phone_counts_where_the_channel_does_not_give_it(
    customer: str, reply: str, missing: list[str]
) -> None:
    found = summary_fault(
        reply,
        [],
        [at(10)],
        today=TODAY,
        services=SERVICES,
        business_name=SALON,
        customer_texts=[customer],
        phone_known=False,
    )
    assert list(found.parts) == missing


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
