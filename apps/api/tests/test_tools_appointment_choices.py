"""Choices that ask which of the customer's appointments is meant say whose each is
(T353, paid run 2c). No database."""

import uuid
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from aibos_api.modules.receptionist.models import MAX_CHOICE_CHARS
from aibos_api.modules.tools import LookedTime, named_choices
from aibos_api.modules.tools.appointment_choices import _LONGEST
from aibos_api.modules.tools.diary_change import PresentAppointment

ZONE = ZoneInfo("Asia/Jerusalem")
MOTHER, CHILD = "תמר לוי, 13.1, 10:00", "נועם לוי, 15.1, 14:00"


def item(number: int, day: int, hour: int, name: str, person: str) -> object:
    start = datetime(2037, 1, day, hour, tzinfo=ZONE)
    return PresentAppointment(
        number=number,
        booking_id=uuid.uuid4(),
        event_id=str(number),
        name=name,
        service_id=uuid.uuid4(),
        service="תספורת אישה",
        start=start,
        end=start + timedelta(hours=1),
        person_id=uuid.uuid4(),
        person=person,
        changeable=True,
    )


TWO = [item(1, 13, 10, "תמר לוי", "מיכל"), item(2, 15, 14, "נועם לוי", "דנה")]


TODAY = date(2037, 1, 11)  # Sunday
WHICH = "איזה תור לבטל?"
SAVED = (  # paid run 2c, as she wrote it
    "אפשר לעזור בביטול. איזה תור לבטל? יש שני תורים: ביום שלישי 13.1 בשעה 10:00 "
    "עם מיכל, על שם תמר לוי, או ביום חמישי 15.1 בשעה 14:00 עם דנה, על שם נועם לוי."
)


def named(
    *labels: str,
    asks: str = WHICH,
    hers: list[object] = TWO,
    team: tuple[str, ...] = ("מיכל", "דנה"),
    looked: tuple[LookedTime, ...] = (),
) -> list[str]:
    return named_choices(
        labels,
        hers,  # type: ignore[arg-type]
        ZONE,
        asks=asks,
        team=team,
        looked=looked,
        today=TODAY,
    )


RUN_2D = (  # as she wrote it
    "אפשר לעזור בביטול. על איזה תור מדובר? יש שני תורים: תספורת אישה ביום שלישי 13.1 "
    "בשעה 10:00 עם מיכל, על שם תמר לוי, או תספורת אישה ביום חמישי 15.1 בשעה 14:00 עם "
    "דנה, על שם נועם לוי."
)
# This chat was told of a free time, at an hour no appointment is at.
ELSEWHEN = (
    LookedTime(
        uuid.uuid4(), datetime(2037, 1, 14, 9, tzinfo=ZONE), uuid.uuid4(), "מיכל"
    ),
)


def free(day: int, hour: int, person: str = "מיכל") -> LookedTime:
    """A free time a look of this chat returned."""
    start = datetime(2037, 1, day, hour, tzinfo=ZONE)
    return LookedTime(uuid.uuid4(), start, uuid.uuid4(), person)


@pytest.mark.parametrize(
    "labels",
    [
        ("יום שלישי 13.1, 10:00 (מיכל)", "יום חמישי 15.1, 14:00 (דנה)"),  # run 2c
        ("שלישי 13.1, 10:00", "חמישי 15.1, 14:00"),
        ("שלישי ב-10:00 אצל מיכל", "חמישי ב-14:00 אצל דנה"),
        ("התור ביום שלישי 13.1 בשעה 10:00", "התור ביום חמישי 15.1 בשעה 14:00"),
        ("תור ליום שלישי 13.1, 10:00", "תור ליום חמישי 15.1, 14:00"),
        ("תספורת אישה, שלישי 10:00", "תספורת אישה, חמישי 14:00"),
        ("תמר, שלישי 13.1, 10:00", "נועם, חמישי 15.1, 14:00"),
        ("תמר לוי, שלישי 10:00", "נועם לוי, חמישי 14:00"),
        ("תמר לוי, שלישי 13.1, 10:00", "נועם לוי, חמישי 15.1, 14:00"),
        ("תמר לוי (10:00)", "נועם לוי (14:00)"),
        ("לבטל את שלישי 10:00 (מיכל)", "לבטל את חמישי 14:00 (דנה)"),
        ("ביטול התור של תמר, 13.1 10:00", "ביטול התור של נועם, 15.1 14:00"),
        ("13/1 10:00", "15/1 14:00"),
        ("מחרתיים ב-10:00", "חמישי ב-14:00"),
        ("Tuesday 13.1 at 10:00 with מיכל", "Thursday 15.1 at 14:00 with דנה"),
    ],
)
def test_choices_that_name_her_appointments_say_whose_each_is(
    labels: tuple[str, str],
) -> None:
    assert named(*labels) == [MOTHER, CHILD]
    assert named(*labels, "אחר") == [MOTHER, CHILD, "אחר"]
    assert named(*reversed(labels)) == [CHILD, MOTHER]


def test_a_choice_to_move_one_of_them_is_named_where_she_asks_which_to_move() -> None:
    labels = ("להעביר את שלישי 10:00 (מיכל)", "להעביר את חמישי 14:00 (דנה)")
    assert named(*labels, asks="איזה תור להעביר?") == [MOTHER, CHILD]
    assert named(*labels) == list(labels)  # she asked which to cancel


@pytest.mark.parametrize(
    "label",
    [
        "שלישי 13.1, 10:00 (מיכל)",
        "תמר, שלישי 10:00",
        "לבטל את שלישי 10:00 אצל מיכל",
    ],
)
def test_one_alone_is_named_only_where_she_asks_about_cancelling(label: str) -> None:
    assert named(label, "לא") == [MOTHER, "לא"]
    for asks in ("", "מתי נוח?", "לקבוע?", "להעביר את התור?", "לבטל או להעביר?"):
        assert named(label, "לא", asks=asks) == [label, "לא"]
    for other in ("זמן אחר", "יום אחר", "שלישי 13.1, 13:00", "שעה אחרת"):
        assert named(label, other) == [label, other]


@pytest.mark.parametrize(
    "labels",
    [
        ("התור על שם תמר לוי", "התור על שם נועם לוי"),
        ("תור ליום שלישי 13.1", "תור ליום חמישי 15.1"),
        ("כן", "לא"),
        (),
        ("שלישי 13.1, 10:00", "לא"),  # one alone may be an offer
        ("תספורת אישה, שלישי 13.1, 10:00", "לא"),  # or another person's time
        ("שלישי 13.1, 10:00 (דנה)", "לא"),
        ("שלישי 13.1, 10:00", "שלישי 13.1, 13:00"),  # free times of a move
        ("שלישי 13.1, 10:00 (דנה)", "חמישי 15.1, 14:00 (דנה)"),  # another person
        ("תמר כהן, שלישי 10:00", "חמישי 14:00"),  # another customer
        ("נועם, שלישי 10:00", "תמר, חמישי 14:00"),
        ("רביעי 10:00", "חמישי 14:00"),
        ("מחר 10:00", "חמישי 14:00"),
        ("14.1, 10:00", "15.1, 14:00"),
        ("להעביר ל-13.1, 10:00", "להעביר ל-15.1, 14:00"),  # where to
        ("ל-13.1, 10:00", "ל-15.1, 14:00"),
        ("לשלישי ב-10:00", "לחמישי ב-14:00"),
        ("לא ב-13.1, 10:00", "15.1, 14:00"),
        ("לא לבטל את שלישי 10:00", "לבטל את חמישי 14:00"),
        ("לבטל את שלישי 10:00", "להעביר את חמישי 14:00"),
        ("לבטל את שלישי 10:00", "לבטל את חמישי 14:00", "להעביר תור"),
        ("לבטל את שלישי 10:00", "חמישי 14:00"),
        ("שלישי 13.1, 10:00 פנוי", "חמישי 15.1, 14:00"),
        ("שלישי 13.1, 10:00", "שלישי 10:00 (מיכל)"),  # the same one twice
        ("13.1, 10:00 או 11:00", "15.1, 14:00"),
    ],
)
def test_any_other_choices_are_as_she_wrote_them(labels: tuple[str, ...]) -> None:
    assert named(*labels) == list(labels)


@pytest.mark.parametrize("asks", ["הזמנים הפנויים:", "מתי לקבוע?", "These are free:"])
def test_under_words_that_offer_nothing_is_named(asks: str) -> None:
    labels = ("שלישי 13.1, 10:00 (מיכל)", "חמישי 15.1, 14:00 (דנה)")
    assert named(*labels, asks=asks) == list(labels)


@pytest.mark.parametrize(
    "asks",
    [
        "",
        "לאיזה זמן להעביר?",
        "לאיזה תור להעביר?",
        "מה מתאים?",
        "איזה תור מתאים לכם?",
        "איזה תור תעדיפו במקום זה שלבטל?",
        "אפשר להעביר את התור. איזה תור תרצו?",
        "איזה מהם תרצו, כדי להעביר את התור?",
        "איזה יום נוח להעביר את התור?",
        "מתי להעביר את התור?",
        "When should I move it to?",
        "Which appointment works better to move to?",
    ],
)
def test_only_a_question_which_appointment_names_them(asks: str) -> None:
    for labels in (
        ("שלישי 10:00", "חמישי 14:00"),
        ("שלישי 13.1, 10:00 (מיכל)", "חמישי 15.1, 14:00 (דנה)"),
    ):
        assert named(*labels, asks=asks, looked=ELSEWHEN) == list(labels)


@pytest.mark.parametrize(
    "asks",
    [
        SAVED,
        "אילו מהתורים האלה לבטל?",
        "איזה תור להעביר?",
        "Which of your two appointments should I cancel?",
    ],
)
def test_such_a_question_does(asks: str) -> None:
    assert named("שלישי 10:00", "חמישי 14:00", asks=asks) == [MOTHER, CHILD]


@pytest.mark.parametrize(
    "asks",
    [
        RUN_2D,
        "באיזה תור מדובר?",
        "לאיזה תור הכוונה?",
        "יש שני תורים. מה לבטל?",
        "על מי מהם?",
        "",
    ],
)
def test_where_no_free_time_was_looked_up_the_way_she_asks_does_not_matter(
    asks: str,
) -> None:
    labels = ("יום שלישי 13.1, 10:00", "יום חמישי 15.1, 14:00")
    assert named(*labels, asks=asks) == [MOTHER, CHILD]
    assert named(*labels, asks=asks, looked=ELSEWHEN) == list(labels)
    for about_time in ("מה מתאים?", "לאיזה זמן להעביר?", "מתי לקבוע?"):
        assert named(*labels, asks=about_time) == list(labels)


def test_a_free_time_of_another_week_is_not_hers() -> None:
    """The Mac's read of 44cbf5dc, 1: a weekday and an hour say no week."""
    hers = [item(1, 20, 10, "תמר לוי", "מיכל"), item(2, 22, 14, "נועם לוי", "דנה")]
    looked = (free(13, 10), free(15, 14, "דנה"))
    for asks in ("לאיזה זמן להעביר?", "מה מתאים?", WHICH):
        for labels in (
            ("שלישי 10:00", "חמישי 14:00"),
            ("שלישי 10:00 (מיכל)", "חמישי 14:00 (דנה)"),
        ):
            assert named(*labels, asks=asks, hers=hers, looked=looked) == list(labels)
    # One that says its date is no other week's.
    labels = ("שלישי 20.1, 10:00", "חמישי 22.1, 14:00")
    written = ["תמר לוי, 20.1, 10:00", "נועם לוי, 22.1, 14:00"]
    assert named(*labels, hers=hers, looked=looked) == written


def test_a_free_time_with_another_person_is_not_hers() -> None:
    """The Mac's read of 44cbf5dc, 2."""
    looked = (free(13, 10, "דנה"), free(15, 14, "מיכל"))
    labels = ("שלישי 13.1, 10:00", "חמישי 15.1, 14:00")
    assert named(*labels, looked=looked) == list(labels)
    assert named(*labels, looked=looked[:1]) == list(labels)
    # Each says who does it: not the one who is free.
    assert named("שלישי 10:00 (מיכל)", "חמישי 14:00 (דנה)", looked=looked) == [
        MOTHER,
        CHILD,
    ]


def test_a_name_the_team_has_too_is_not_the_customer_s() -> None:
    """The Mac's read of 44cbf5dc, 3."""
    hers = [item(1, 13, 10, "דנה לוי", "מיכל"), item(2, 15, 14, "נועם לוי", "מיכל")]
    alone = ("שלישי 13.1, 10:00 (דנה)", "לא")
    both = ("שלישי 13.1, 10:00 (דנה)", "חמישי 15.1, 14:00 (מיכל)")
    for labels in (alone, both):
        assert named(*labels, hers=hers) == list(labels)
    full = ("דנה לוי, שלישי 10:00", "נועם לוי, חמישי 14:00")
    assert named(*full, hers=hers) == ["דנה לוי, 13.1, 10:00", CHILD]


def test_two_at_one_time_are_told_apart_or_left() -> None:
    both: list[object] = [
        item(1, 13, 10, "תמר לוי", "מיכל"),
        item(2, 13, 10, "נועם לוי", "דנה"),
    ]

    def of(*labels: str) -> list[str]:
        return named(*labels, hers=both)

    written = ["תמר לוי, 13.1, 10:00", "נועם לוי, 13.1, 10:00"]
    assert of("10:00 אצל מיכל", "10:00 אצל דנה") == written
    assert of("תמר, 10:00", "נועם, 10:00") == written
    assert of("שלישי 10:00", "10:00 אצל דנה") == ["שלישי 10:00", "10:00 אצל דנה"]


def test_a_name_that_is_a_weekday_is_never_read_as_the_day_or_over_it() -> None:
    hers = [item(1, 13, 10, "שני לוי", "מיכל"), item(2, 15, 14, "נועם לוי", "דנה")]

    def of(*labels: str) -> list[str]:
        return named(*labels, hers=hers)

    assert of("שני לוי, 10:00", "נועם לוי, 14:00") == ["שני לוי, 13.1, 10:00", CHILD]
    assert of("שני 10:00", "חמישי 14:00") == ["שני 10:00", "חמישי 14:00"]  # Monday


def test_a_long_name_is_left_as_she_wrote_it() -> None:
    long = [item(1, 13, 10, "א" * 30, "מיכל"), item(2, 15, 14, "נועם לוי", "דנה")]
    labels = ["שלישי 13.1, 10:00", "חמישי 15.1, 14:00"]
    assert named(*labels, hers=long) == labels


def test_the_longest_choice_is_the_receptionists() -> None:
    assert _LONGEST == MAX_CHOICE_CHARS
