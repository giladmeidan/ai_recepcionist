"""The booking summary code writes on our own diary (T352, `tools.diary_summary`): the
guard as it is takes a yes to every one of them, in Hebrew and in English, whatever the
people, the salon and the services are called; and when a question counts as asked."""

import itertools
import uuid
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from aibos_api.modules.tools import is_asked, summary_text
from aibos_api.modules.tools.confirmation import require_read_back
from aibos_api.modules.tools.contracts import (
    BookingSummary,
    CreateBookingInput,
    ToolContext,
    ToolRefusal,
)
from aibos_api.modules.tools.diary_summary import _guard, readable

from tests.support.booking_world import HAIRCUT, TUESDAY, document

ZONE = ZoneInfo("Asia/Jerusalem")
TEN = datetime(TUESDAY.year, TUESDAY.month, TUESDAY.day, 10, tzinfo=ZONE)
OWN_PHONE = "+972500000000"


def made(
    *,
    name: str = "ליה כהן",
    person: str = "מיכל",
    others: tuple[str, ...] = ("דנה", "נועה"),
    salon: str = "מספרת דנה",
    service: str = "תספורת אישה",
    phone: str | None = None,
    start: datetime = TEN,
    earlier: tuple[tuple[str, datetime], ...] = (),
) -> BookingSummary:
    base = document()
    services = [
        s.model_copy(update={"name": service}) if s.id == HAIRCUT else s
        for s in base.services
    ]
    business = base.business.model_copy(update={"name": salon})
    shaped = base.model_copy(update={"services": services, "business": business})
    context = ToolContext(
        business_id=uuid.uuid4(),
        conversation_id=uuid.uuid4(),
        turn=3,
        customer_texts=("היי",),
        permissions=frozenset(),
        contact_phone=None if phone else OWN_PHONE,
        document=shaped,
        now=start - timedelta(days=5),
    )
    given = CreateBookingInput(service_id=HAIRCUT, start=start, name=name, phone=phone)
    chosen = next(s for s in services if s.id == HAIRCUT)
    return BookingSummary(
        service=service,
        start=start,
        person=person,
        name=name,
        phone=phone,
        earlier=earlier,
        accepts=_guard(context, given, chosen, ZONE, person, others),
    )


CASES: list[dict[str, Any]] = [
    {},
    {"phone": "050-1234567"},
    # The customer, the one who does it and the salon share a name.
    {"name": "דנה לוי", "person": "דנה", "others": ("מיכל",)},
    {"name": "מיכל", "salon": "מיכל"},
    {"name": "דנה כהן", "person": "דנה כהן", "others": (), "salon": "דנה כהן"},
    {"person": "דנה לוי", "others": ("דנה כהן",)},
    {"name": "דנה", "person": "מיכל", "others": ("דנה",)},
    # Other letters, both ways; a long name; letters beside marks.
    {"name": "Lia Cohen"},
    {"name": "גל", "person": "Michal", "others": ("Dana",)},
    {"name": "Анна Петрова"},
    {"name": "ליה-רות בן אל", "person": "ז'קלין"},
    {"name": "O'Neil <b>Pat</b>?"},
    {"name": "לא נמסר"},
    {"name": "שני", "person": "שבת"},
    {"name": "מוטי", "person": "בן אל"},
    # Words of a "no", a message or a team, as names.
    {"salon": "הצוות של דנה"},
    {"salon": "ההודעה", "service": "ייעוץ: מה לשנות?"},
    {"service": "איפור ערב"},
    {"service": "Balayage"},
    {"service": "החלקה (3 שעות)"},
    # A date and an hour that read as other things.
    {"start": TEN.replace(hour=20, minute=30)},
    {"start": TEN.replace(month=7, day=10, hour=9, minute=5)},
    {"earlier": (("פן", TEN + timedelta(days=1, hours=3)),)},
    {"earlier": (("תספורת אישה", TEN + timedelta(days=7)),)},
]


@pytest.mark.parametrize("language", ["he", "en"])
@pytest.mark.parametrize("case", CASES, ids=str)
def test_the_guard_takes_the_yes_to_every_summary(
    case: dict[str, Any], language: str
) -> None:
    summary = readable(made(**case))
    assert summary is not None
    text = summary_text(summary, language)
    assert summary.accepts(text), text
    assert text.count("?") == 1 and text.endswith("?")


def test_any_customer_team_and_salon_of_common_names() -> None:
    names = ["דנה", "מיכל לוי", "נועה", "אור", "שני", "יום טוב", "רון", "טל כהן"]
    for name, person, salon in itertools.product(names, names, names):
        others = tuple(n for n in names if n != person)
        summary = readable(
            made(name=name, person=person, salon=f"סטודיו {salon}", others=others)
        )
        assert summary is not None
        for language in ("he", "en"):
            text = summary_text(summary, language)
            assert summary.accepts(text), text


def test_the_guard_refuses_a_summary_of_something_else() -> None:
    summary, text = made(), summary_text(made(), "he")
    for wrong in (
        text.replace("מיכל", "דנה"),
        text.replace("ליה", "רות"),
        text.replace("10:00", "11:00"),
        text.replace("1.6", "2.6").replace("שלישי", "רביעי"),
        text.replace("לקבוע את התור?", "להשאיר הודעה?"),
    ):
        assert not summary.accepts(wrong), wrong
    assert not made(phone="050-1234567").accepts(text)


def test_only_a_yes_books_what_the_summary_says() -> None:
    """`accepts` asks the guard with a "כן"; the guard itself still reads the words."""
    text = summary_text(made(), "he")
    base = document()
    service = next(s for s in base.services if s.id == HAIRCUT)
    given = CreateBookingInput(
        service_id=HAIRCUT, start=TEN, name="ליה כהן", phone=None
    )
    for said, books in (
        ("כן", True),
        ("כן, תודה", True),
        ("לא", False),
        ("אבל ב-11:00", False),
    ):
        context = ToolContext(
            business_id=uuid.uuid4(),
            conversation_id=uuid.uuid4(),
            turn=3,
            customer_texts=(said,),
            permissions=frozenset(),
            contact_phone=OWN_PHONE,
            document=base,
            now=TEN - timedelta(days=5),
            previous_reply=text,
        )
        try:
            require_read_back(context, given, service, ZONE, person="מיכל")
            agreed = True
        except ToolRefusal:
            agreed = False
        assert agreed is books, said


@pytest.mark.parametrize(
    ("question", "reply", "asked"),
    [
        ("מה אורך השיער?", "מה אורך השיער?", True),
        ("מה אורך השיער?", "הזמן פנוי. מה אורך השיער שלך, ואיך קוראים לך?", True),
        ("מה אורך השיער?", "השיער שלך ארוך. לקבוע?", False),
        ("מה אורך השיער?", "אורך השיער חשוב לנו.", False),
        ("יש רגישות לצבע או לחומרים?", "יש לך רגישות לצבע?", True),
        ("יש רגישות לצבע או לחומרים?", "לקבוע תספורת?", False),
        ("מה הגיל", "מה הגיל שלך?", True),
        ("מה אורך השיער?", "How long is your hair?", False),
    ],
)
def test_when_a_question_of_the_salons_counts_as_asked(
    question: str, reply: str, asked: bool
) -> None:
    assert is_asked(question, [reply]) is asked
    assert is_asked(question, []) is False


def test_two_questions_of_the_salons_that_sound_alike_are_two() -> None:
    long, colour = "מה אורך השיער?", "מה צבע השיער?"
    for one, other in ((long, colour), (colour, long)):
        assert is_asked(one, [one], others=(long, colour)) is True
        assert is_asked(other, [one], others=(long, colour)) is False
    assert is_asked(long, ["תור לתספורת או לצביעת השיער?"]) is False
    first, second = "יש רגישות לחומרים?", "יש רגישות לריחות?"
    assert is_asked(second, [first], others=(first, second)) is False
