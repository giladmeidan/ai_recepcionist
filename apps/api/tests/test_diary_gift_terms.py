"""The suggested terms of the gift (T373): the plain number and the replay on a
hand-counted history (point 11), little data (12), and the check of the model's whole
answer (14). No database, no model."""

import uuid
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from aibos_api.modules.diary.gift import GiftAppointment
from aibos_api.modules.diary.gift_terms import (
    GiftTerms,
    gift_terms,
    plain_number,
    refused_answer,
    sent_totals,
)
from aibos_api.modules.diary.models import AppointmentStatus

ZONE = ZoneInfo("Asia/Jerusalem")
NOW = datetime(2027, 5, 20, 12, 0, tzinfo=ZONE)
TEN_AM = datetime(2027, 5, 20, 10, 0, tzinfo=ZONE)


def history(
    customers: int,
    ago: Sequence[int],
    status: AppointmentStatus = AppointmentStatus.BOOKED,
    first_phone: int = 0,
) -> list[GiftAppointment]:
    """Each customer came `ago` days before today."""
    return [
        GiftAppointment(
            id=uuid.uuid4(),
            phone=f"+97250{first_phone + c:07d}",
            starts_at=TEN_AM - timedelta(days=days),
            ends_at=TEN_AM - timedelta(days=days) + timedelta(minutes=30),
            status=status,
            given_at=None,
        )
        for c in range(customers)
        for days in ago
    ]


def terms_of(
    appointments: list[GiftAppointment], first_ago: int | None = None
) -> GiftTerms:
    """As the caller asks it: with the day of the business's first visit ever, by
    default the oldest booked one given."""
    days = [
        a.starts_at.date() for a in appointments if a.status is AppointmentStatus.BOOKED
    ]
    first: date | None = min(days, default=None)
    if first_ago is not None:
        first = NOW.date() - timedelta(days=first_ago)
    return gift_terms(appointments, ZONE, NOW, first_visit=first)


# Ten visits each, one every five weeks: 315 days of diary.
EVERY_FIVE_WEEKS = [35 * k for k in range(10)]


def test_the_plain_number_and_the_replay_of_a_hand_counted_history() -> None:
    terms = terms_of(history(10, EVERY_FIVE_WEEKS))
    assert (terms.suggested, terms.little_data, terms.under_a_year) == (5, False, True)
    assert (terms.gap_days, terms.returning, terms.visits) == (35, 10, 30)
    # The last 91 days hold each customer's 8th, 9th and 10th visit.
    assert terms.gifts == {3: 10, 4: 10, 5: 10, 6: 0, 7: 0, 8: 10, 9: 10, 10: 10}


def test_the_history_is_the_last_365_days_and_only_visits() -> None:
    old = history(10, [*EVERY_FIVE_WEEKS, 365, 400])
    old += history(3, [1], AppointmentStatus.NO_SHOW)
    terms = terms_of(old)
    assert not terms.under_a_year  # the diary is older than a year
    # The older two add nothing to a replay that starts from zero 364 days ago.
    assert terms.gifts == terms_of(history(10, EVERY_FIVE_WEEKS)).gifts
    assert terms.visits == 30


def test_the_gap_is_the_median_of_each_returning_customers_median() -> None:
    mixed = history(4, [100, 90, 80]) + history(1, [100, 50], first_phone=4)
    mixed += history(1, [95], first_phone=5)  # came once: no gap
    terms = terms_of(mixed)
    assert (terms.gap_days, terms.returning) == (10, 5)


@pytest.mark.parametrize(
    ("gap", "number"),
    [(35, 5), (14, 10), (18.2, 10), (26, 7), (52, 4), (60, 3), (120, 3)],
)
def test_half_a_year_of_visits_kept_in_3_to_10(gap: float, number: int) -> None:
    assert plain_number(gap) == number


@pytest.mark.parametrize(
    ("customers", "ago", "little"),
    [
        (10, [90, 60], True),  # 90 days of diary
        (10, [91, 60], False),
        (9, [200, 180], True),  # 9 who came twice
        (10, [200, 180], False),
        (0, [], True),
    ],
)
def test_little_data_gives_five(customers: int, ago: list[int], little: bool) -> None:
    terms = terms_of(history(customers, ago))
    assert terms.little_data is little
    assert terms.suggested == (5 if little else plain_number(ago[0] - ago[1]))


@pytest.mark.parametrize(("age", "little"), [(90, True), (91, False)])
def test_the_diarys_age_is_the_first_visit_the_caller_names(
    age: int, little: bool
) -> None:
    assert terms_of(history(10, [80, 60]), first_ago=age).little_data is little


@pytest.mark.parametrize(("age", "under"), [(364, True), (365, False)])
def test_under_a_year_of_diary(age: int, under: bool) -> None:
    assert terms_of(history(10, [80, 60]), first_ago=age).under_a_year is under


@pytest.mark.parametrize(("ago", "returning"), [(364, 10), (365, 0)])
def test_the_history_reaches_364_days_back(ago: int, returning: int) -> None:
    assert terms_of(history(10, [ago, 300])).returning == returning


def test_a_customers_gap_is_the_median_of_their_gaps_not_the_mean() -> None:
    assert terms_of(history(1, [90, 80, 70, 0])).gap_days == 10  # gaps 10, 10, 70


# --- the model's answer ---------------------------------------------------------------

TERMS = GiftTerms(
    suggested=5,
    little_data=False,
    under_a_year=False,
    gap_days=35,
    returning=61,
    visits=240,
    gifts={3: 66, 4: 48, 5: 36, 6: 29, 7: 22, 8: 17, 9: 12, 10: 9},
)
GIFT = "חפיפה וקרם עיצוב"


def judged(visits: int = 5, gift: str = GIFT, language: str = "he") -> str | None:
    return refused_answer(visits, gift, language=language)


def test_the_totals_sent_are_counts_of_the_history() -> None:
    assert sent_totals(TERMS) == {
        "median_days_between_visits": 35,
        "customers_who_came_twice": 61,
        "recent_months": 3,
        "visits_in_recent_months": 240,
    }


def test_a_good_answer_passes() -> None:
    assert judged() is None
    assert judged(gift="A small shampoo", language="en") is None


@pytest.mark.parametrize(
    ("gift", "language"),
    [
        ("a wash, e.g. with a mask", "en"),
        ("דוגמית Opi", "he"),  # a brand in a Hebrew gift
        ("שני פינוקים קטנים", "he"),  # below three
        ("מדידת משקל ושיחה קצרה", "he"),
        ("מסכה ממי שמבצעים את הצבע", "he"),
        ("a hand massage that rounds off the visit", "en"),
        ("a gentle gel take-off", "en"),
    ],
)
def test_words_that_promise_nothing_pass(gift: str, language: str) -> None:
    assert judged(gift=gift, language=language) is None


@pytest.mark.parametrize(
    ("changed", "problem"),
    [
        ({"visits": 2}, "visits"),
        ({"visits": 11}, "visits"),
        ({"gift": "  "}, "gift_length"),
        ({"gift": "א" * 61}, "gift_length"),
        ({"gift": "חפיפה\nוקרם"}, "gift_line"),
        ({"gift": "2 דוגמיות"}, "gift_digit"),
        ({"gift": "½ שעה עיסוי"}, "gift_digit"),
        ({"language": "en"}, "language"),
        ({"gift": "A small shampoo"}, "language"),
        ({"gift": "✨"}, "language"),
        # a number in words, from three up, and a fraction or a multiple
        ({"gift": "שלוש דוגמיות"}, "gift_number"),
        ({"gift": "פינוק בביקור החמישי"}, "gift_number"),
        ({"gift": "עיסוי של כעשר דקות"}, "gift_number"),
        ({"gift": "שנים עשר דוגמיות"}, "gift_number"),
        ({"gift": "שלשה עשר ביקורים"}, "gift_number"),
        ({"gift": "וכשלושים דקות עיסוי"}, "gift_number"),
        ({"gift": "שלושים ושבע דקות"}, "gift_number"),
        ({"gift": "חמש מאות דוגמיות"}, "gift_number"),
        ({"gift": "פינוק פי ארבע"}, "gift_number"),
        ({"gift": "עשרות דוגמיות"}, "gift_number"),
        ({"gift": "אלפי חיוכים"}, "gift_number"),
        ({"gift": "מיליון חיוכים"}, "gift_number"),
        ({"gift": "מאתים דוגמיות"}, "gift_number"),
        ({"gift": "שליש שעה של עיסוי"}, "gift_number"),
        ({"gift": "פינוק כפול"}, "gift_number"),
        ({"gift": "a five minute massage", "language": "en"}, "gift_number"),
        ({"gift": "a double shot coffee", "language": "en"}, "gift_number"),
        ({"gift": "a dozen samples", "language": "en"}, "gift_number"),
        # what may never be promised
        ({"gift": "הנחה קטנה"}, "discount"),
        ({"gift": "קופון לביקור"}, "discount"),
        ({"gift": "אחוז מהחשבון"}, "percent"),
        ({"gift": "10% מהחשבון"}, "gift_digit"),
        ({"gift": "אחוזים מהחשבון"}, "percent"),
        ({"gift": "פן בחינם"}, "free"),
        ({"gift": "פן ללא תשלום"}, "free"),
        ({"gift": "קפה על חשבון הבית"}, "free"),
        ({"gift": "a free coffee"}, "free"),
        ({"gift": "a coffee on the house"}, "free"),
        ({"gift": "שובר בשקלים"}, "money"),
        ({"gift": "₪ לקנייה"}, "money"),
        ({"gift": 'כמה ש"ח'}, "money"),
        ({"gift": "קפה בלי מחיר"}, "money"),
        ({"gift": "ראו www.example.com"}, "link"),
        ({"gift": "עמוד example.co.il"}, "link"),
        ({"gift": "כתבו ל@salon"}, "link"),
        ({"gift": "פן חינמי"}, "free"),
        ({"gift": "כוס קפה חינמית"}, "free"),
        ({"gift": "טיפול ללא חיוב"}, "free"),
        ({"gift": "פן בלי לשלם"}, "free"),
        ({"gift": "קפה על חשבוננו"}, "free"),
        ({"gift": "קפה על חשבון העסק"}, "free"),
        ({"gift": "קפה על חשבון המספרה"}, "free"),
        ({"gift": "אחד ועוד אחד"}, "free"),
        ({"gift": "no extra cost for a wash"}, "free"),
        ({"gift": "a wash at no additional charge"}, "free"),
        ({"gift": "a wash without charge"}, "free"),
        ({"gift": "buy one, get one"}, "free"),
        ({"gift": "הטיפול הבא בחצי"}, "discount"),
        ({"gift": "חפיפה בחצי עלות"}, "discount"),
        ({"gift": "בחצי שנה הבאה"}, "discount"),
        ({"gift": "פן בחצי המחיר"}, "money"),
        ({"gift": "זיכוי לביקור הבא"}, "discount"),
        ({"gift": "פן מוזל"}, "discount"),
        ({"gift": "חפיפה מוזלת"}, "discount"),
        ({"gift": "דולר לקנייה"}, "money"),
        ({"gift": "יורו לקנייה"}, "money"),
        ({"gift": "כנסו אל dana.shop"}, "link"),
        ({"gift": "כנסו אל dana.salon"}, "link"),
        # a Hebrew ending, and Hebrew written onto the ending
        ({"gift": "כנסו אל מספרה.קום"}, "link"),
        ({"gift": "כנסו אל dana.ישראל"}, "link"),
        ({"gift": "כנסו אל dana.comשלנו"}, "link"),
        # near the allowed phrases, and still a promise
        ({"gift": "בהנחה שנתית"}, "discount"),
        ({"gift": "בהנחה שאתם אוהבים"}, "discount"),
        ({"gift": "פן בהנחה של ממש"}, "discount"),
        ({"gift": "פן בהנחה שהיא מתנה"}, "discount"),
        ({"gift": "במבצע את מקבלת פן"}, "discount"),
        ({"gift": "יש מבצע את יודעת"}, "discount"),
        ({"gift": "a treat that rounds off your bill", "language": "en"}, "discount"),
        ({"gift": "take a bit off", "language": "en"}, "discount"),
        ({"gift": "ממשקלים ספורים"}, "money"),
    ],
)
def test_one_failure_drops_the_answer(changed: dict[str, object], problem: str) -> None:
    assert judged(**changed) == problem  # type: ignore[arg-type]


# --- gifts as a small model would word them -------------------------------------------

# What a barber, a nail studio, a hair salon, a beauty salon, a dog groomer and a
# business of another kind might be offered. Every one must be shown.
_GOOD_HE = (
    "חפיפה וקרם עיצוב",
    "שמן לזקן",
    "מריחת שמן לזקן",
    "טיפוח קצר לזקן",
    "עיצוב גבות",
    "מגבת חמה ועיסוי פנים קצר",
    "חפיפה ועיסוי קרקפת",
    "דוגמית שעווה לשיער",
    "סידור עורף",
    "לק ג׳ל על אצבע אחת",
    "קישוט קטן לציפורן",
    "עיסוי כפות ידיים",
    "שמן קוטיקולה לבית",
    "פצירה לבית",
    "מריחת קרם ידיים",
    "שכבת טופ מבריק",
    "מסכת לחות לשיער",
    "טיפול אמפולה לשיער",
    "שמפו קטן לבית",
    "מברשת שיער קטנה",
    "ספריי הגנה מחום",
    "עיסוי קרקפת מרגיע",
    "ברק לשיער",
    "מסכת פנים מרעננת",
    "עיצוב שפם",
    "מריחת מסכה לשפתיים",
    "דוגמית קרם פנים",
    "עיסוי צוואר קצר",
    "חטיף לכלב",
    "ביסקוויט קטן לכלב",
    "בנדנה לכלב",
    "צעצוע קטן לכלב",
    "גזירת ציפורניים לכלב",
    "בושם עדין לפרווה",
    "ניקוי אוזניים",
    "קפה ועוגייה",
    "משקה חם ומאפה קטן",
    "שקית הפתעה קטנה",
    "סבון ריחני",
    "קרם ידיים קטן",
    "מחזיק מפתחות",
    "כוס קפה",
    "מדבקה לילדים",
    "בלון לילד",
)
_GOOD_EN = (
    "A beard oil sample",
    "A hot towel finish",
    "A short scalp massage",
    "A travel size shampoo",
    "A hand cream",
    "Nail art on one nail",
    "A dog biscuit",
    "A bandana for the dog",
    "A brow tidy",
    "A coffee and a cookie",
)


@pytest.mark.parametrize("gift", _GOOD_HE)
def test_a_plain_hebrew_gift_is_shown(gift: str) -> None:
    assert judged(gift=gift) is None


@pytest.mark.parametrize("gift", _GOOD_EN)
def test_a_plain_english_gift_is_shown(gift: str) -> None:
    assert judged(gift=gift, language="en") is None


# The two the first paid run dropped, and their like.
@pytest.mark.parametrize(
    ("gift", "problem"),
    [
        ("טיפ קצר להברקה וזיווג בסוף הטיפול, על חשבון הבית", "free"),
        ("ציפוי מבריק קל לסיום הטיפול, על חשבון הבית", "free"),
        ("ביסקוויט קטן לכלב בסוף כל ביקור", "every_visit"),
        ("משקה חם בחינם", "free"),
        ("הנחה על המוצרים", "discount"),
        ("מוצר במחיר סמלי", "money"),
        ("עיסוי קרקפת של עשר דקות", "gift_number"),
    ],
)
def test_what_a_small_model_adds_is_dropped(gift: str, problem: str) -> None:
    assert judged(gift=gift) == problem


@pytest.mark.parametrize(
    ("gift", "language"),
    [
        ("ביסקוויט קטן לכלב בסוף כל ביקור", "he"),
        ("קפה בכל ביקור", "he"),
        ("קפה לכל ביקור", "he"),
        ("משקה וכל ביקור", "he"),
        ("מסכה בכל פעם", "he"),
        ("מסכה כל פעם מחדש", "he"),
        ("קפה בכל תור", "he"),
        ("שתייה חמה בכל הביקורים", "he"),
        ("מסכה עם כל טיפול", "he"),
        ("ממתק בכל הגעה", "he"),
        ("ממתק בכל פגישה", "he"),
        ("קפה מדי ביקור", "he"),
        ("קפה מידי ביקור", "he"),
        ("ממתק בכל־ביקור", "he"),
        ("A treat at every visit", "en"),
        ("A biscuit on each visit", "en"),
        ("A hot drink every time", "en"),
        ("A hand massage with each treatment", "en"),
        ("A treat at every single visit", "en"),
        ("A drink per visit", "en"),
        ("A treat on all your visits", "en"),
        ("An every-visit treat", "en"),
        ("A towel after each haircut", "en"),
    ],
)
def test_a_gift_at_every_visit_is_dropped(gift: str, language: str) -> None:
    assert judged(gift=gift, language=language) == "every_visit"


@pytest.mark.parametrize(
    ("gift", "language"),
    [
        ("מסכה לכל סוגי השיער", "he"),
        ("ספריי שמתאים לכל שיער", "he"),
        ("מתנה קטנה מדי פעם", "he"),
        ("A cream for all skin types", "en"),
    ],
)
def test_all_and_every_of_something_else_pass(gift: str, language: str) -> None:
    assert judged(gift=gift, language=language) is None
