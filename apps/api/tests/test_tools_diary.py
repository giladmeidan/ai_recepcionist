"""The diary shapes of the booking tools (T352 step 2), the parts that need no database:
which person each free start comes with, how a name is matched, what counts as the
customer's answer, the guard's person part, and what the model is shown. The diary
itself and the two-phase write are `tests/integration/test_receptionist_diary.py`."""

import json
import uuid
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from typing import Any

import pytest
from aibos_api.modules.integrations.calendar_port import (
    CalendarCapabilities,
    PeopleLook,
    PersonTimes,
    knows_people,
)
from aibos_api.modules.integrations.fake_calendar import FakeCalendar
from aibos_api.modules.integrations.zones import business_zone
from aibos_api.modules.tools import (
    HINTS,
    PERMISSION_BOOK,
    LookedTime,
    ToolContext,
    chat_tools,
    describe_booking_tools,
    describe_tools,
    looked_times,
    simple_chat_tools,
)
from aibos_api.modules.tools.confirmation import require_read_back
from aibos_api.modules.tools.contracts import CreateBookingInput, ToolRefusal
from aibos_api.modules.tools.diary_booking import (
    DIARY_HINTS,
    DiaryAnswerInput,
    DiaryCheckAvailabilityInput,
    DiaryCreateBookingInput,
    Offer,
    answers_of,
    asked_time,
    offers,
    other_times,
)
from pydantic import ValidationError

from tests.support.booking_world import HAIRCUT, TUESDAY, at, document

NOA, DANA, MICHAL = (uuid.UUID(int=n) for n in (1, 2, 3))
TEN, ELEVEN, NOON = at(TUESDAY, 10), at(TUESDAY, 11), at(TUESDAY, 12)
SALON = document()  # "מספרת דנה"
SERVICE = next(s for s in SALON.services if s.id == HAIRCUT)
SALON_ZONE = ZONE = business_zone("Asia/Jerusalem")


class PeopleCalendar(FakeCalendar):
    """Only what says it knows people: nothing here calls it."""

    def __init__(self) -> None:
        super().__init__(
            capabilities=CalendarCapabilities(
                provider="diary", refuses_overlap=True, people=True
            )
        )


def person(
    who: uuid.UUID, name: str, *starts: datetime, booked: int = 0
) -> PersonTimes:
    counts = {TUESDAY: booked} if booked else {}
    return PersonTimes(who, name, list(starts), counts)


def look_of(*people: PersonTimes, picks: bool = True) -> PeopleLook:
    return PeopleLook(picks, TUESDAY + timedelta(days=30), people)


def pairs(found: Sequence[Offer]) -> list[tuple[int, str]]:
    return [(offer.start.hour, offer.person) for offer in found]


# --- which person a free start comes with -------------------------------------------


def test_with_no_name_each_start_has_the_one_with_the_fewest_bookings_that_day() -> (
    None
):
    look = look_of(
        person(NOA, "נועה", TEN, ELEVEN, booked=2),
        person(DANA, "דנה", TEN, NOON, booked=1),
        # A tie with Dana: the calendar's own order decides.
        person(MICHAL, "מיכל", TEN, ELEVEN, NOON, booked=1),
    )
    assert pairs(offers(look, None, ZONE)) == [
        (10, "דנה"),
        (11, "מיכל"),
        (12, "דנה"),
    ]


def test_the_count_is_the_start_s_own_local_day() -> None:
    wednesday = TEN + timedelta(days=1)
    look = look_of(
        PersonTimes(NOA, "נועה", [TEN, wednesday], {TUESDAY: 3}),
        PersonTimes(DANA, "דנה", [TEN, wednesday], {wednesday.date(): 1}),
    )
    assert pairs(offers(look, None, ZONE)) == [(10, "דנה"), (10, "נועה")]


def test_a_name_gives_that_person_s_starts_only() -> None:
    look = look_of(
        person(NOA, "נועה", TEN, ELEVEN), person(DANA, "דנה לוי", NOON, booked=5)
    )
    assert pairs(offers(look, "דנה", ZONE)) == [(12, "דנה לוי")]
    assert pairs(offers(look, " דנה  לוי ", ZONE)) == [(12, "דנה לוי")]
    assert pairs(offers(look, "נועה", ZONE)) == [(10, "נועה"), (11, "נועה")]


@pytest.mark.parametrize("name", ["רותם", "מיכל", "ה", "נו"])
def test_a_name_nobody_or_two_people_have_is_refused_with_the_names(name: str) -> None:
    look = look_of(
        person(NOA, "נועה", TEN),
        person(DANA, "מיכל כהן", TEN),
        person(MICHAL, "מיכל לוי", TEN),
    )
    with pytest.raises(ToolRefusal) as refused:
        offers(look, name, ZONE)
    assert refused.value.code == "unknown_person"
    assert refused.value.extra == {"people": ["נועה", "מיכל כהן", "מיכל לוי"]}


def test_a_full_name_wins_over_a_first_name_two_share() -> None:
    look = look_of(person(NOA, "מיכל", ELEVEN), person(DANA, "מיכל לוי", TEN))
    assert pairs(offers(look, "מיכל", ZONE)) == [(11, "מיכל")]


def test_where_customers_do_not_pick_a_name_is_ignored() -> None:
    look = look_of(
        person(NOA, "נועה", TEN, booked=1), person(DANA, "דנה", TEN), picks=False
    )
    assert pairs(offers(look, "נועה", ZONE)) == [(10, "דנה")]
    assert pairs(offers(look, "מישהי", ZONE)) == [(10, "דנה")]


def test_other_times_are_someone_else_at_that_hour_then_the_same_person_s_next() -> (
    None
):
    one, two = at(TUESDAY, 13), at(TUESDAY, 14)
    look = look_of(
        person(NOA, "נועה", ELEVEN, NOON, one, two, at(TUESDAY, 15)),
        person(DANA, "דנה", TEN, booked=1),
        person(MICHAL, "מיכל", TEN),
    )
    found = other_times(look, NOA, TEN, ZONE)
    assert pairs(found) == [(10, "מיכל"), (11, "נועה"), (12, "נועה"), (13, "נועה")]


def test_other_times_offer_nobody_else_where_customers_do_not_pick() -> None:
    look = look_of(
        person(NOA, "נועה", at(TUESDAY, 9), ELEVEN),
        person(DANA, "דנה", TEN),
        picks=False,
    )
    # And nothing before the taken time.
    assert pairs(other_times(look, NOA, TEN, ZONE)) == [(11, "נועה")]


# --- what a look left in the chat ----------------------------------------------------


def stored_read(*slots: tuple[datetime, uuid.UUID, str], **more: Any) -> dict[str, Any]:
    return {
        "tool": "check_availability",
        "service_id": str(HAIRCUT),
        "slots": [start.isoformat() for start, _, _ in slots],
        "people": [{"id": str(who), "name": name} for _, who, name in slots],
        **more,
    }


def test_the_looked_times_are_read_from_the_chat_s_stored_reads() -> None:
    google = {"tool": "check_availability", "service_id": str(HAIRCUT), "slots": ["x"]}
    found = looked_times(
        [google, stored_read((TEN, NOA, "נועה")), stored_read((ELEVEN, DANA, "דנה"))]
    )
    assert found == (
        LookedTime(HAIRCUT, TEN, NOA, "נועה"),
        LookedTime(HAIRCUT, ELEVEN, DANA, "דנה"),
    )


def test_only_a_start_and_person_a_look_returned_is_accepted() -> None:
    looked = looked_times(
        [
            stored_read((TEN, NOA, "נועה"), (ELEVEN, DANA, "דנה לוי")),
            stored_read((TEN, DANA, "דנה לוי")),
        ]
    )
    utc = TEN.astimezone(at(TUESDAY, 0).tzinfo)
    assert asked_time(looked, HAIRCUT, utc, "נועה").person_id == NOA
    assert asked_time(looked, HAIRCUT, TEN, "דנה").person_id == DANA
    for start, name, service in (
        (ELEVEN, "נועה", HAIRCUT),  # her, at an hour only Dana was offered
        (NOON, "נועה", HAIRCUT),
        (TEN, "מיכל", HAIRCUT),
        (TEN, "נועה", uuid.UUID(int=102)),
    ):
        with pytest.raises(ToolRefusal) as refused:
            asked_time(looked, service, start, name)
        assert refused.value.code == "time_not_offered"


# --- the salon's questions -----------------------------------------------------------

QUESTIONS = ("מה אורך השיער?", "יש רגישות?", "פעם ראשונה?")


def given(*pairs: tuple[int, str | None]) -> list[DiaryAnswerInput]:
    """The model's items: which question, and the words it says were written."""
    return [DiaryAnswerInput(question=QUESTIONS[i], answer=a) for i, a in pairs]


def answered(items: list[DiaryAnswerInput] | None, *said: str) -> list[str | None]:
    found = answers_of(QUESTIONS, items, said)
    assert [a.question for a in found] == list(QUESTIONS)
    return [a.answer for a in found]


def test_an_answer_counts_only_in_words_the_customer_wrote() -> None:
    long = "אצלי השיער ארוך מאוד, עד המותניים"
    said = (long, "אין לי רגישות", "כן")
    assert answered(given((0, "ארוך מאוד"), (1, "אין לי רגישות")), *said) == [
        long,
        "אין לי רגישות",
        None,
    ]
    # Invented, reworded, joined across two messages, or a part of a word.
    invented = given((0, "קצר"), (1, "ארוך ואין רגישות"), (2, "אצל"))
    assert answered(invented, *said) == [None, None, None]
    assert answered(given((0, "המותניים אין")), *said) == [None, None, None]


def test_the_whole_message_is_kept_so_a_fragment_cannot_turn_it_around() -> None:
    assert answered(given((1, "רגישות")), "אין לי  רגישות", "כן") == [
        None,
        "אין לי רגישות",
        None,
    ]
    # The newest message that holds the words, and the yes itself only if no other.
    assert answered(given((1, "כן")), "כן, לצבע", "כן")[1] == "כן, לצבע"
    assert answered(given((1, "כן")), "לא", "כן, לצבע")[1] == "כן, לצבע"
    assert answered(given((0, "ארוך")), "ארוך", "בעצם לא ארוך", "כן")[0] == (
        "בעצם לא ארוך"
    )
    # Cut at the limit, and what a person could not read is taken out.
    assert answered(given((0, "ארוך")), "ארוך " * 100)[0] == ("ארוך " * 60).strip()
    assert answered(given((0, "ארוך")), "ארוך\u202e מאוד\nנכון")[0] == "ארוך מאוד נכון"


def test_an_answer_goes_to_the_question_it_names_never_to_a_place() -> None:
    said = ("השיער ארוך", "כן")
    # Out of order, without the mark, and escaped as the block shows a text.
    swapped = [DiaryAnswerInput(question="יש רגישות", answer="ארוך")]
    assert answered(swapped, *said) == [None, "השיער ארוך", None]
    # A question the salon no longer asks: the owner edited the list mid-chat.
    gone = [DiaryAnswerInput(question="מה הגיל?", answer="ארוך")]
    assert answered(gone, *said) == [None, None, None]
    (shown,) = answers_of(
        ("A<B?",), [DiaryAnswerInput(question="A&lt;B?", answer="yes")], ("yes",)
    )
    assert shown.answer == "yes"


def test_a_missing_long_or_blank_answer_is_not_answered() -> None:
    long = "ארוך " * 241
    assert answered(None, "ארוך") == [None, None, None]
    assert answered(given((0, "ארוך")), "ארוך") == ["ארוך", None, None]
    assert answered(given((0, long), (1, "👍"), (2, None)), long, "👍") == [
        None,
        None,
        None,
    ]
    assert answered(given((0, "  ארוך \n מאוד ")), "ארוך מאוד")[0] == "ארוך מאוד"
    # Exactly 300 characters is kept.
    most = "א" * 300
    assert answered(given((0, most)), most)[0] == most


def test_a_salon_with_no_questions_stores_nothing() -> None:
    assert answers_of((), given((0, "ארוך")), ["ארוך"]) == ()


# --- the guard's person part ---------------------------------------------------------


def guard(
    reply: str,
    said: str = "כן",
    *,
    who: str = "נועה",
    name: str = "אורית כהן",
    others: tuple[str, ...] = ("מיכל", "דנה"),
    unanswered: tuple[str, ...] = (),
) -> tuple[str, list[str]] | None:
    """The guard on a booking of TEN with `who`: None, or the refusal."""
    context = ToolContext(
        business_id=uuid.UUID(int=9),
        conversation_id=uuid.UUID(int=8),
        turn=2,
        customer_texts=(said,),
        unanswered_texts=unanswered,
        previous_reply=reply,
        permissions=frozenset({PERMISSION_BOOK}),
        contact_phone="+972501234567",
        document=SALON,
        now=TEN - timedelta(days=1),
    )
    given = CreateBookingInput(service_id=HAIRCUT, start=TEN, name=name, phone=None)
    try:
        require_read_back(
            context,
            given,
            SERVICE,
            SALON_ZONE,
            person=who,
            other_people=others,
        )
    except ToolRefusal as refusal:
        return refusal.code, list((refusal.extra or {}).get("missing", []))
    return None


def read_back(person_part: str, name: str = "אורית") -> str:
    return f"לקבוע תספורת אישה ביום שלישי 1.6 בשעה 10:00{person_part} על שם {name}?"


@pytest.mark.parametrize(
    "part",
    [" אצל נועה", " עם נועה", ", מטפלת: נועה", " אצל נועה במספרת דנה"],
)
def test_a_read_back_that_names_the_person_books(part: str) -> None:
    assert guard(read_back(part)) is None


@pytest.mark.parametrize(
    ("reply", "who", "name"),
    [
        (read_back(""), "נועה", "אורית"),
        (read_back(" אצל מיכל"), "נועה", "אורית"),
        # The salon's own name is not the person's.
        (read_back(" במספרת דנה"), "דנה", "אורית"),
        (read_back(" אצלנו במספרת דנה, מספרת דנה"), "דנה", "אורית"),
        # A customer of the same name is not the person.
        (read_back("", "דנה"), "דנה", "דנה"),
        (read_back("", "דנה כהן"), "דנה", "דנה כהן"),
    ],
)
def test_a_read_back_that_left_the_person_out_is_refused(
    reply: str, who: str, name: str
) -> None:
    others = tuple(n for n in ("נועה", "מיכל", "דנה") if n != who)
    assert guard(reply, who=who, name=name, others=others) == (
        "read_back_incomplete",
        ["person"],
    )


def test_a_customer_and_a_person_of_one_name_are_each_named() -> None:
    both = read_back(" אצל דנה", "דנה")
    assert guard(both, who="דנה", name="דנה") is None
    only_person = "לקבוע תספורת אישה ביום שלישי 1.6 בשעה 10:00 אצל דנה?"
    assert guard(only_person, who="דנה", name="דנה") == (
        "read_back_incomplete",
        ["name"],
    )


def test_two_of_one_first_name_need_what_tells_them_apart() -> None:
    others = ("מיכל כהן",)
    assert guard(read_back(" אצל מיכל"), who="מיכל לוי", others=others) == (
        "read_back_incomplete",
        ["person"],
    )
    assert guard(read_back(" אצל מיכל לוי"), who="מיכל לוי", others=others) is None


@pytest.mark.parametrize(
    "said",
    [
        "כן, אצל נועה",
        "כן אצל נועה בבקשה",
        "כן, עם נועה",
        "כן לנועה",
        "yes, with נועה",
        "כן, אצל נועה, תודה",
    ],
)
def test_the_person_s_name_in_a_yes_is_the_booking_s_own_word(said: str) -> None:
    assert guard(read_back(" אצל נועה"), said) is None


@pytest.mark.parametrize(
    "said",
    [
        "כן, אבל אצל מיכל",
        "כן, אצל מיכל",
        "כן, אבל אצל נועה מחר",
        "כן, לא אצל נועה",
        "כן, אצל",
    ],
)
def test_another_person_or_a_change_is_no_yes(said: str) -> None:
    assert guard(read_back(" אצל נועה"), said) == ("not_a_yes", [])


def test_another_person_named_like_the_customer_is_still_another_person() -> None:
    reply = read_back(" אצל נועה", "דנה")
    assert guard(reply, "כן, עם דנה", name="דנה") == ("not_a_yes", [])
    assert guard(reply, "כן", name="דנה", unanswered=("עם דנה",)) == ("not_a_yes", [])


def test_a_person_named_like_a_weekday() -> None:
    reply = read_back(" אצל שני")
    assert guard(reply, "כן, אצל שני", who="שני") is None
    assert guard(reply, "כן, שני", who="שני") == ("not_a_yes", [])


def test_with_no_person_the_guard_is_as_it_was() -> None:
    assert guard(read_back(""), who="", others=()) is None
    assert guard(read_back(""), "כן, אצל נועה", who="", others=()) == ("not_a_yes", [])


# --- what the model is shown ---------------------------------------------------------


def test_a_people_calendar_shows_the_diary_shapes_under_the_same_names() -> None:
    assert not knows_people(FakeCalendar()) and knows_people(PeopleCalendar())
    plain = {t.name: t for t in chat_tools(SALON, FakeCalendar())}
    diary = {t.name: t for t in chat_tools(SALON, PeopleCalendar())}
    assert list(plain) == list(diary)
    # Any other calendar: exactly what it was.
    everything = sorted(
        [*describe_tools(), *describe_booking_tools()], key=lambda t: t.name
    )
    assert chat_tools(SALON, FakeCalendar()) == tuple(everything)
    for name in ("capture_lead", "handoff_to_human", "take_message"):
        assert diary[name] == plain[name]
    look, book = diary["check_availability"], diary["create_booking"]
    assert set(look.input_schema["properties"]) == {
        "service_id",
        "from_date",
        "to_date",
        "person",
    }
    assert "person" not in look.input_schema.get("required", [])
    assert "person" in book.input_schema["required"]
    assert set(book.input_schema["properties"]) == {
        "service_id",
        "start",
        "name",
        "phone",
        "person",
        "answers",
    }
    for tool in (look, book):
        assert "14 days" not in json.dumps(tool.__dict__, ensure_ascii=False)
    assert not any("14 days" in hint for hint in DIARY_HINTS.values())
    for code in ("time_not_offered", "booking_changed", "approval_needed"):
        assert code in DIARY_HINTS and code not in HINTS


def test_the_simple_receptionist_gets_no_booking_tool_on_a_people_calendar() -> None:
    names = [t.name for t in simple_chat_tools(SALON, PeopleCalendar())]
    assert "propose_booking" not in names and "confirm_booking" not in names


def test_the_google_shapes_take_no_person_and_the_diary_needs_one() -> None:
    given = {"service_id": str(HAIRCUT), "from_date": date(2027, 6, 1).isoformat()}
    assert DiaryCheckAvailabilityInput.model_validate(given).person is None
    booking = {
        "service_id": str(HAIRCUT),
        "start": TEN.isoformat(),
        "name": "אורית",
        "phone": None,
    }
    with pytest.raises(ValidationError):
        DiaryCreateBookingInput.model_validate(booking)
    with pytest.raises(ValidationError):
        CreateBookingInput.model_validate({**booking, "person": "נועה"})
    taken = DiaryCreateBookingInput.model_validate({**booking, "person": "נועה"})
    assert taken.answers is None
    with pytest.raises(ValidationError):
        DiaryCreateBookingInput.model_validate(
            {
                **booking,
                "person": "נועה",
                "answers": [{"question": "ש", "answer": "ת"}] * 4,
            }
        )
