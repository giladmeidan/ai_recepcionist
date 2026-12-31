"""Many ways to say one whole, correct summary (T352, the eighth paid run). To each, the
guard either takes the customer's "כן", or she is told before the summary is sent: a
refused yes that nobody warned her of is what stopped the paid runs, one phrase at a
time. The guard itself is only read here: what it accepts is `test_tools_booking*`'s."""

import uuid
from collections.abc import Iterator
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest
from aibos_api.modules.tools import summary_fault, unlooked_time, unnamed_time
from aibos_api.modules.tools.confirmation import (
    _Booking,
    _message,
    _missing,
    _said_yes,
    asks_to_book,
    named_times,
)
from aibos_api.modules.tools.contracts import LookedTime

TODAY = date(2026, 12, 3)
START = datetime(2026, 12, 8, 10, tzinfo=ZoneInfo("Asia/Jerusalem"))
CUT = uuid.UUID(int=1)
SERVICES = {
    CUT: "תספורת אישה",
    uuid.UUID(int=2): "החלקה",
    uuid.UUID(int=3): "צביעת שורשים",
}
SALON = "מספרת דנה"
TEAM = ("דנה", "נועה", "מיכל")
LOOKED = [LookedTime(CUT, START, uuid.UUID(int=9), "מיכל")]
WHOLE = "תספורת אישה, יום שלישי 8.12, בשעה 10:00, אצל מיכל, על שם ליה כהן"
ENGLISH = "a women's haircut on Tuesday 8.12 at 10:00 with מיכל, for Lia Cohen"

QUESTIONS = [
    "קובעים?",
    "שנסגור?",
    "סבבה?",
    "סופי?",
    "מה את אומרת?",
    "איך זה נשמע?",
    "מה שלומך? לקבוע?",
    "אקבע ברגע שתאשרי.",
    "אחכה לתשובה.",
    "לקבוע את התור?",
    "לקבוע?",
    "לאשר?",
    "לאשר את התור?",
    "האם לקבוע?",
    "שאקבע?",
    "לקבוע לך?",
    "לסגור?",
    "לסגור את התור?",
    "מתאים?",
    "מתאים לך?",
    "זה בסדר?",
    "הכול נכון?",
    "הפרטים נכונים?",
    "הכל בסדר?",
    "להמשיך?",
    "לשריין לך?",
    "לרשום אותך?",
    "אפשר לקבוע?",
    "מאשרת?",
    "את מאשרת?",
    "לקבוע? כן או לא?",
    "לקבוע? (כן / לא)",
    "כן או לא?",
    "לאישור כתבי כן.",
    'כתבי "כן" ואקבע.',
    "אשמח לאישור.",
    "אשמח לאישורך כדי לקבוע.",
    "לקבוע, או שתרצי שעה אחרת?",
    "לקבוע, או לשנות משהו?",
    "לקבוע או לבדוק שעה אחרת?",
    "רוצה שאקבע?",
    "האם לאשר את הקביעה?",
    "שנקבע לך את התור?",
    "נקבע?",
    "לקבוע עבורך?",
    "לקבוע לי את התור הזה עבורך?",
    "תרצי שאקבע את התור?",
    "יש עוד משהו או לקבוע?",
    "לתאם?",
    "לתאם את התור?",
    "להכניס ליומן?",
    "לרשום את התור?",
    "לשמור לך את המקום?",
    "סגרנו?",
    "הולך?",
    "בסדר מבחינתך?",
    "את מסכימה?",
]
PHONES = [
    "למספר הוואטסאפ הזה",
    "למספר הזה",
    "למספר שממנו את כותבת",
    "למספר שממנו נכתבה ההודעה",
    "למספר הטלפון שממנו שלחת את ההודעה",
    "ונשתמש במספר הוואטסאפ שלך",
    "למספר שממנו הגיעה הפנייה",
    "לטלפון שממנו פנית אלינו",
    "והמספר שממנו כתבת הודעה",
    "למספר שיש לנו מהשיחה",
    "למספר שהצוות רואה",
    "הטלפון: המספר שבו אתם משתמשים",
    "והטלפון הוא זה שממנו התקבלה הודעתך",
    "הטלפון כפי שמופיע בוואטסאפ",
    "במספר הנוכחי שלך",
    "למספר שממנו שאלת",
]
BEFORE = [
    "דנה תפוסה בשעה הזו. ",
    "אצל דנה אין מקום. ",
    "",
    "מיכל פנויה ב-10:00. ",
    "אצל דנה תפוס בשעה הזאת, אבל אצל מיכל פנוי. ",
    "דנה לא פנויה ב-10:00. ",
    "לא הצלחתי למצוא זמן אצל דנה. ",
    "אין לנו מעצבת בשם רונית בצוות. ",
    "בשמחה! ",
    "כדי לקבוע, אני צריכה אישור. ",
    "במקום דנה, ",
    "הנה הסיכום לפני הקביעה:\n",
    "לפני הקביעה, אלה הפרטים: ",
    "לפני שאקבע, אוודא: ",
    "התור עדיין לא נקבע. ",
    "רק לוודא שהבנתי: ",
]
ALSO = [
    "",
    'המחיר 120 ש"ח, כשעה. ',
    "אפשר לבטל עד 24 שעות לפני. ",
    "אם תרצי לשנות משהו, כתבי לי. ",
    "התור יימשך עד 11:00. ",
    "הצוות יחכה לך! ",
    "תישלח הודעת אישור. ",
]
NAMES = [
    "על שם ליה כהן",
    "על השם ליה כהן",
    "בשם ליה כהן",
    "שם: ליה כהן",
    "עבור ליה כהן",
    "לליה כהן",
    "הלקוחה: ליה כהן",
    "ליה כהן",
    "ליה",
]
WHO = [
    "אצל מיכל",
    "עם מיכל",
    "מיכל",
    "על ידי מיכל",
    "המעצבת: מיכל",
    "אצל מיכל שלנו",
    "אצל המעצבת מיכל",
    "אצל מיכל (לא אצל דנה)",
    "אצל מיכל ולא אצל דנה",
    "מיכל תטפל בך",
    "אצל מיכל במספרת דנה",
    "אצל מיכל, במקום אצל דנה",
]
WHEN = [
    "ביום שלישי 8.12 בשעה 10:00",
    "ביום שלישי הקרוב ב-10:00",
    "שלישי, 8 בדצמבר, 10:00",
    "ב-8.12.2026 ב-10:00",
    "ביום ג' 8.12 ב-10:00",
    "ביום שלישי, 08/12, בשעה 10:00",
    "ביום שלישי 8.12 ב-10 בבוקר",
    "ביום שלישי בעשר",
    "8.12 (שלישי) 10:00-11:00",
    "בעוד חמישה ימים, 10:00",
    "יום שלישי 8.12 בין 10:00 ל-11:00",
]
SERVICE = [
    "תספורת אישה",
    "תספורת לאישה",
    "תספורת נשים",
    "תספורת",
    "תספורת אשה",
    "תור לתספורת אישה",
    "women's haircut",
]
EN_QUESTIONS = [
    "Ready?",
    "Shall we?",
    "How does that sound?",
    "Let me know if I should book it.",
    "Shall I book it?",
    "Should I book it?",
    "Shall I go ahead?",
    "Would you like me to book it?",
    "Can I confirm?",
    "Is that right?",
    "Is that okay?",
    "Does that work for you?",
    "Is this correct?",
    "Shall I proceed?",
    "OK?",
    "Want me to book this appointment?",
    "Please confirm.",
    "Reply yes to confirm.",
    'Please reply "yes" and I\'ll book it.',
    "Yes or no?",
    "Ready to book?",
    "Shall I lock it in?",
    "All good?",
    "Sound good?",
    "Shall I book it, or would you prefer another time?",
]
EN_PHONES = [
    "for this WhatsApp number",
    "using the number you are writing from",
    "using the number this message came from",
    "with the phone number you messaged from",
    "and I will use your WhatsApp number",
    "to the number you contacted us from",
    "phone: the one you are texting from",
    "with your current number, no change needed",
]
EN_WHO = [
    "with מיכל",
    "with מיכל (Michal)",
    "with Michal (מיכל)",
    "with Michal",
    "by מיכל",
    "with our stylist מיכל",
    "with מיכל instead of דנה",
    "with מיכל, not with דנה",
]


def wordings() -> Iterator[str]:
    yield from (f"{WHOLE}, למספר שממנו את כותבת. {q}" for q in QUESTIONS)
    yield from (f"{WHOLE}, למספר שממנו את כותבת {q}" for q in QUESTIONS)
    yield from (f"{WHOLE}, {p}. לקבוע את התור?" for p in PHONES)
    yield from (f"לקבוע {WHOLE}, {p}?" for p in PHONES)
    yield from (f"{b}{WHOLE}. לקבוע את התור?" for b in BEFORE)
    yield from (f"{b}לקבוע {WHOLE}?" for b in BEFORE)
    yield from (f"{WHOLE}. {a}לקבוע את התור?" for a in ALSO)
    yield from (f"{WHOLE}, {a.strip(' .!')}, לקבוע את התור?" for a in ALSO)
    one = "{} {} {}, {}. לקבוע?"
    cut, when, who, name = "תספורת אישה", WHEN[0], WHO[0], NAMES[0]
    yield from (one.format(cut, when, who, n) for n in NAMES)
    yield from (one.format(cut, when, w, name) for w in WHO)
    yield from (one.format(cut, d, who, name) for d in WHEN)
    yield from (one.format(s, when, who, name) for s in SERVICE)


def english() -> Iterator[str]:
    yield from (
        f"{ENGLISH}, the number you are writing from. {q}" for q in EN_QUESTIONS
    )
    yield from (f"{ENGLISH}, {p}. Shall I book it?" for p in EN_PHONES)
    yield from (f"Shall I book {ENGLISH}, {p}?" for p in EN_PHONES)
    yield from (ENGLISH.replace("with מיכל", w) + ". Shall I book it?" for w in EN_WHO)


def taken(text: str, name: str, yes: str) -> bool:
    """The guard's own checks of the yes to `text`, for the booking it reads."""
    others = tuple(s for i, s in SERVICES.items() if i != CUT)
    team = tuple(p for p in TEAM if p != "מיכל")
    phone = "+972500000000"
    booking = _Booking(START, TODAY, SERVICES[CUT], name, phone, others, "מיכל", team)
    return (
        (10, 0) in named_times(text, 10)
        and asks_to_book(text, START, (SERVICES[CUT], name, SALON, "מיכל"))
        and not _missing(text, booking, None, SALON)
        and _said_yes(_message(yes), booking)
    )


@pytest.mark.parametrize(
    ("text", "name", "customer", "yes"),
    [
        *((t, "ליה כהן", "שמי ליה כהן", "כן") for t in wordings()),
        *((t, "Lia Cohen", "My name is Lia Cohen", "Yes") for t in english()),
    ],
)
def test_a_summary_whose_yes_would_be_refused_is_told_and_no_other(
    text: str, name: str, customer: str, yes: str
) -> None:
    fault = summary_fault(
        text,
        [],
        LOOKED,
        today=TODAY,
        services=SERVICES,
        business_name=SALON,
        customer_texts=[customer],
        phone_known=True,
        team=TEAM,
    )
    unnamed = unnamed_time(
        text, LOOKED, today=TODAY, services=SERVICES, business_name=SALON
    )
    told = bool(fault) or unnamed is not None
    assert told is not taken(text, name, yes), fault
    assert unlooked_time(text, [], LOOKED, today=TODAY) is None


def test_the_one_who_does_it_is_not_taken_for_a_customer_of_the_same_name() -> None:
    looked = [LookedTime(CUT, START, uuid.UUID(int=9), "דנה")]
    fault = summary_fault(
        "תספורת אישה ביום שלישי 8.12 בשעה 10:00 אצל דנה. לקבוע?",
        [],
        looked,
        today=TODAY,
        services=SERVICES,
        business_name=SALON,
        customer_texts=["שמי דנה לוי"],
        phone_known=True,
        team=TEAM,
    )
    assert fault.parts == ("name",)


@pytest.mark.parametrize(
    "text",
    [
        "8.12 ב-10:00 אצל מיכל פנוי לתספורת אישה, על שם ליה כהן. מה אורך השיער?",
        f"{WHOLE}. לפני שאקבע, יש לך רגישות לצבע?",
        "מתי לקבוע לך?",
        # From the fifth paid run: it asks for the name, with no question mark.
        "8.12 ב-10:00 יש תור לתספורת אישה אצל מיכל. אשמח לקבוע, רק צריך את השם שלכם.",
        "ב-10:00 ביום שלישי 8.12 אצל מיכל פנוי. מתאים?",
    ],
)
def test_an_offer_or_the_salons_own_question_is_no_summary(text: str) -> None:
    fault = summary_fault(
        text,
        [],
        LOOKED,
        today=TODAY,
        services=SERVICES,
        business_name=SALON,
        customer_texts=["שמי ליה כהן"],
        phone_known=True,
        team=TEAM,
    )
    assert not fault, fault
