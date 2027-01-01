"""Choices that ask which of the customer's appointments is meant say whose each is
(T353, paid run 2c). No database."""

import uuid
from datetime import datetime, timedelta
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


def named(*labels: str, **more: object) -> list[str]:
    return named_choices(labels, TWO, ZONE, **more)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "labels",
    [
        ("יום שלישי 13.1, 10:00 (מיכל)", "יום חמישי 15.1, 14:00 (דנה)"),  # run 2c
        ("שלישי 13.1, 10:00", "חמישי 15.1, 14:00"),
        ("שלישי ב-10:00 אצל מיכל", "חמישי ב-14:00 אצל דנה"),
        ("התור ביום שלישי 13.1 בשעה 10:00", "התור ביום חמישי 15.1 בשעה 14:00"),
        ("תספורת אישה, שלישי 10:00", "תספורת אישה, חמישי 14:00"),
        ("תמר לוי, שלישי 10:00", "חמישי 15.1, 14:00"),  # one without its name
        ("Tuesday 13.1 at 10:00 with מיכל", "Thursday 15.1 at 14:00 with דנה"),
    ],
)
def test_choices_that_name_her_appointments_say_whose_each_is(
    labels: tuple[str, str],
) -> None:
    assert named(*labels) == [MOTHER, CHILD]
    assert named(*labels, "אחר") == [MOTHER, CHILD, "אחר"]


@pytest.mark.parametrize(
    "labels",
    [
        ("תמר לוי, שלישי 13.1, 10:00", "נועם לוי, חמישי 15.1, 14:00"),  # named already
        ("התור על שם תמר לוי", "התור על שם נועם לוי"),
        ("תור ליום שלישי 13.1", "תור ליום חמישי 15.1"),
        ("כן", "לא"),
        (),
        ("שלישי 13.1, 10:00", "לא"),  # one alone may be an offer
        ("שלישי 13.1, 10:00", "שלישי 13.1, 13:00"),  # free times of a move
        ("שלישי 13.1, 10:00 (דנה)", "חמישי 15.1, 14:00 (דנה)"),  # another person
        ("רביעי 10:00", "חמישי 14:00"),
        ("14.1, 10:00", "15.1, 14:00"),
        ("להעביר ל-13.1, 10:00", "להעביר ל-15.1, 14:00"),
        ("לא ב-13.1, 10:00", "15.1, 14:00"),
        ("שלישי 13.1, 10:00", "שלישי 10:00 (מיכל)"),  # the same one twice
        ("13.1, 10:00 או 11:00", "15.1, 14:00"),
    ],
)
def test_any_other_choices_are_as_she_wrote_them(labels: tuple[str, ...]) -> None:
    assert named(*labels) == list(labels)


def test_a_time_a_look_returned_is_an_offer() -> None:
    labels = ("שלישי 13.1, 10:00", "חמישי 15.1, 14:00")
    free = [datetime(2037, 1, 13, 10, tzinfo=ZONE)]
    assert named(*labels, offered=free) == list(labels)


def test_a_long_name_is_left_as_she_wrote_it() -> None:
    long = [item(1, 13, 10, "א" * 30, "מיכל"), item(2, 15, 14, "נועם לוי", "דנה")]
    labels = ["שלישי 13.1, 10:00", "חמישי 15.1, 14:00"]
    assert named_choices(labels, long, ZONE) == labels  # type: ignore[arg-type]


def test_the_longest_choice_is_the_receptionists() -> None:
    assert _LONGEST == MAX_CHOICE_CHARS
