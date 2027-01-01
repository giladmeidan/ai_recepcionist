"""Choices that ask which of the customer's appointments is meant say whose each is
(T353, paid run 2c). No database."""

import uuid
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from aibos_api.modules.receptionist.models import MAX_CHOICE_CHARS
from aibos_api.modules.tools import named_choices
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


def named(*labels: str, asks: str = WHICH, **more: object) -> list[str]:
    return named_choices(labels, TWO, ZONE, asks=asks, today=TODAY, **more)  # type: ignore[arg-type]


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


def test_a_time_a_look_returned_is_an_offer() -> None:
    labels = ("שלישי 13.1, 10:00", "חמישי 15.1, 14:00")
    free = [datetime(2037, 1, 13, 10, tzinfo=ZONE)]
    assert named(*labels, offered=free) == list(labels)


def test_two_at_one_time_are_told_apart_or_left() -> None:
    both = [item(1, 13, 10, "תמר לוי", "מיכל"), item(2, 13, 10, "נועם לוי", "דנה")]

    def of(*labels: str) -> list[str]:
        return named_choices(labels, both, ZONE, asks=WHICH)  # type: ignore[arg-type]

    written = ["תמר לוי, 13.1, 10:00", "נועם לוי, 13.1, 10:00"]
    assert of("10:00 אצל מיכל", "10:00 אצל דנה") == written
    assert of("תמר, 10:00", "נועם, 10:00") == written
    assert of("שלישי 10:00", "10:00 אצל דנה") == ["שלישי 10:00", "10:00 אצל דנה"]


def test_a_name_that_is_a_weekday_is_never_read_as_the_day_or_over_it() -> None:
    hers = [item(1, 13, 10, "שני לוי", "מיכל"), item(2, 15, 14, "נועם לוי", "דנה")]

    def of(*labels: str) -> list[str]:
        return named_choices(labels, hers, ZONE, asks=WHICH)  # type: ignore[arg-type]

    assert of("שני לוי, 10:00", "נועם לוי, 14:00") == ["שני לוי, 13.1, 10:00", CHILD]
    assert of("שני 10:00", "חמישי 14:00") == ["שני 10:00", "חמישי 14:00"]  # Monday


def test_a_long_name_is_left_as_she_wrote_it() -> None:
    long = [item(1, 13, 10, "א" * 30, "מיכל"), item(2, 15, 14, "נועם לוי", "דנה")]
    labels = ["שלישי 13.1, 10:00", "חמישי 15.1, 14:00"]
    assert named_choices(labels, long, ZONE) == labels  # type: ignore[arg-type]


def test_the_longest_choice_is_the_receptionists() -> None:
    assert _LONGEST == MAX_CHOICE_CHARS
