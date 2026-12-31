"""The diary shapes of the booking tools (T352 step 2), the parts that need no database:
which person each free start comes with, how a name is matched, what counts as the
customer's answer, the guard's person part, and what the model is shown. The diary
itself and the two-phase write are `tests/integration/test_receptionist_diary.py`."""

import contextlib
import json
import traceback
import uuid
from collections.abc import Sequence
from datetime import date, datetime, time, timedelta
from typing import Any, cast

import pytest
from aibos_api.modules.diary.calendar_adapter import DiaryCalendar
from aibos_api.modules.integrations.calendar_port import (
    CalendarCapabilities,
    CalendarCode,
    CalendarError,
    CalendarEvent,
    PeopleLook,
    PersonTimes,
    TreatmentAsk,
    knows_people,
)
from aibos_api.modules.integrations.calendars import CalendarDirectory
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
from aibos_api.modules.tools.common import MAX_SLOTS
from aibos_api.modules.tools.confirmation import (
    agreed_time,
    require_read_back,
    unnamed_time,
)
from aibos_api.modules.tools.contracts import CreateBookingInput, ToolRefusal
from aibos_api.modules.tools.diary_booking import (
    DIARY_HINTS,
    MAX_DAY_SLOTS,
    DiaryAnswerInput,
    DiaryCheckAvailabilityInput,
    DiaryCreateBookingInput,
    Offer,
    _shown,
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


# --- what one look holds -------------------------------------------------------------

LONG = "נ" * 120  # the longest name the diary takes


def day_of(
    day: int, people: Sequence[str], step: int = 5, hours: tuple[int, int] = (8, 22)
) -> list[Offer]:
    first = at(TUESDAY, hours[0]) + timedelta(days=day)
    count = (hours[1] - hours[0]) * 60 // step
    return [
        Offer(first + timedelta(minutes=i * step), NOA, people[i % len(people)])
        for i in range(count)
    ]


def test_a_long_day_is_spread_from_morning_to_evening_and_said_to_be_partial() -> None:
    found = day_of(0, ["נועה"]) + day_of(1, ["נועה"])
    kept, partial = _shown(found, ZONE, TUESDAY, None)
    assert len(kept) == MAX_DAY_SLOTS and partial == [TUESDAY]
    hours = [o.start.strftime("%H:%M") for o in kept]
    assert (hours[0], hours[-1]) == ("08:00", "21:55")
    assert hours == sorted(hours) and sum(h < "12:00" for h in hours) > 5
    # A normal day at 15 minutes is whole.
    short = day_of(0, ["נועה"], step=15, hours=(9, 18))
    assert _shown(short, ZONE, TUESDAY, None) == (short, [])


def test_from_a_named_time_the_day_starts_there_and_holds_it() -> None:
    found = day_of(0, ["נועה"]) + day_of(1, ["נועה"])
    named = time(16, 5)
    kept, partial = _shown(found, ZONE, TUESDAY, named)
    assert kept[0].start.time() == named
    assert [o.start for o in kept[:40]] == [
        kept[0].start + timedelta(minutes=5 * i) for i in range(40)
    ]
    assert partial == [TUESDAY]  # the earlier times of the day are not in it
    # A day that fits is whole and never partial, whatever time was named: part of it
    # made her look again until the turn failed (the first paid run).
    short = day_of(0, ["נועה"], step=15, hours=(9, 17))
    for clock in (time(9), time(16), time(16, 5), time(23)):
        assert _shown(short, ZONE, TUESDAY, clock) == (short, [])
    # Nothing left that day: it is still said to be partial (its earlier times are
    # free), then the next day from its morning.
    late, rest = _shown(found, ZONE, TUESDAY, time(23, 0))
    assert late[0].start == at(TUESDAY, 8) + timedelta(days=1)
    assert rest == [TUESDAY, TUESDAY + timedelta(days=1)]


def test_the_most_a_look_can_keep_fits_the_chat_s_event() -> None:
    """The column holds 32,768 bytes of the payload's text. The most `_shown` can keep:
    a day of `MAX_SLOTS - 1` times, then a long one; names of 120 four-byte
    characters."""
    name = "𠀀" * 120
    few = day_of(0, [name], step=60, hours=(9, 9 + MAX_SLOTS - 1))
    kept, _ = _shown(few + day_of(1, [name]), ZONE, TUESDAY, None)
    assert len(kept) == MAX_SLOTS - 1 + MAX_DAY_SLOTS
    read = {
        "tool": "check_availability",
        "version": 2,
        "service_id": str(HAIRCUT),
        "service": "𠀀" * 200,
        "first_day": "2027-06-01",
        "last_day": "2027-06-14",
        "slots": [o.start.isoformat() for o in kept],
        "people": [{"id": str(o.person_id), "name": o.person} for o in kept],
        "more": True,
        "partial_days": [TUESDAY.isoformat()] * 14,
    }
    # `json.dumps` separates as `jsonb::text` does.
    assert len(json.dumps({"read": read}, ensure_ascii=False).encode()) < 32768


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
    # The one message that holds the words. The current message, the yes to the
    # summary, answers nothing.
    assert answered(given((1, "כן")), "כן, לצבע", "כן")[1] == "כן, לצבע"
    assert answered(given((1, "כן")), "לא", "כן, לצבע")[1] is None
    assert answered(given((1, "כן")), "לא", "כן ב-10")[1] is None
    assert answered(given((0, "ארוך")), "ארוך", "בעצם לא ארוך", "כן")[0] == (
        "בעצם לא ארוך"
    )
    # Over the limit it is not answered (a cut could drop the end that matters), and
    # what a person could not read is taken out.
    assert answered(given((0, "ארוך")), "ארוך " * 100)[0] is None
    late = "שלום " * 70 + "אני אלרגית לאמוניה"
    assert answered(given((1, "אלרגית לאמוניה")), late, "כן")[1] is None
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


def tied(items: list[DiaryAnswerInput], *chat: str) -> list[str | None]:
    """`answers_of` on a chat written in order: a line that starts with "> " is a
    reply of hers, any other a message of the customer's."""
    said: list[str] = []
    hers: list[tuple[int, str]] = []
    for line in chat:
        if line.startswith("> "):
            hers.append((len(said), line[2:]))
        else:
            said.append(line)
    return [a.answer for a in answers_of(QUESTIONS, items, said, hers)]


def test_an_answer_is_the_message_that_answered_that_question() -> None:
    items = given((1, "כן"), (2, "לא"))
    assert tied(
        items,
        "אפשר תספורת?",
        "> יש רגישות?",
        "כן",
        "> פעם ראשונה?",
        "לא",
        "> באיזו שעה?",
        "כן, 10 בבוקר מתאים, 11 לא",
        "> לקבוע ב-10:00?",
        "כן",
    ) == [None, "כן", "לא"]
    # Both asked in one reply, one message answers both; a prefix on her words.
    both = "קצר. כן, אני רגישה לאמוניה"
    assert tied(
        given((0, "קצר"), (1, "כן")),
        "> מה אורך השיער? ויש רגישות?",
        both,
        "> באיזו שעה?",
        "לא משנה לי, כן",
        "כן",
    ) == [both, both, None]
    # Asked, not answered with those words: another message that has them is not it.
    assert tied(
        given((1, "כן")),
        "> יש רגישות?",
        "לא יודעת",
        "> באיזו שעה?",
        "כן, ב-10",
        "כן",
    ) == [None, None, None]


def test_a_correction_changes_the_answer_it_is_about() -> None:
    chat = ("> מה אורך השיער?", "ארוך", "> באיזו שעה?")
    assert tied(given((0, "ארוך")), *chat, "בעצם לא ארוך", "כן")[0] == "בעצם לא ארוך"
    assert tied(given((0, "קצר")), *chat, "בעצם השיער קצר", "כן")[0] == (
        "בעצם השיער קצר"
    )
    # No "בעצם": not a correction. And a correction of something else.
    assert tied(given((0, "ארוך")), *chat, "ארוך לי לחכות", "כן")[0] == "ארוך"
    assert tied(given((0, "קצר")), *chat, "בעצם תור קצר", "כן")[0] is None


def test_two_messages_no_question_can_be_tied_to_are_not_answered() -> None:
    items = given((1, "כן"))
    assert tied(
        items, "> משהו על רגישויות?", "כן", "> ובאיזו שעה?", "כן, ב-10", "כן"
    ) == [
        None,
        None,
        None,
    ]
    assert tied(items, "> משהו על רגישויות?", "כן, לצבע", "כן")[1] == "כן, לצבע"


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


@pytest.mark.parametrize(
    ("reply", "who", "others"),
    [
        # Somebody else does it: the booked name is only somewhere in the text.
        ("לא אצל דנה. " + read_back(" אצל מיכל"), "דנה", ("מיכל",)),
        (read_back(" אצל נועה או מיכל"), "נועה", ("מיכל",)),
        (read_back(" אצל נועה או מיכל"), "נועה", ()),
        (read_back(" אצל נועה/מיכל"), "נועה", ("מיכל",)),
        (read_back(" אצל נועה, מיכל"), "נועה", ("מיכל",)),
        (read_back(" אצל מיכל או אצל נועה"), "נועה", ("מיכל",)),
        (read_back(" אצל מיכל ולא אצל נועה"), "נועה", ("מיכל",)),
        (read_back(", לא אצל נועה"), "נועה", ()),
        ("נועה לא פנויה. " + read_back(" אצל מיכל"), "נועה", ("מיכל",)),
        ("עברנו מנועה למיכל. " + read_back(" אצל מיכל"), "נועה", ("מיכל",)),
        (read_back(" אצל מיכל, השותפה של נועה"), "נועה", ("מיכל",)),
        # A longer name of another, or a part of one.
        (read_back(" אצל דנה לוי"), "דנה", ("דנה לוי",)),
        (read_back(", מטפלת: דנה לוי"), "דנה", ("דנה לוי",)),
        (read_back(" אצל דנה"), "דנה לוי", ("דנה",)),
        (read_back(" אצל נועה"), "נועה כהן", ()),
        (read_back(" אצל טליה"), "טל", ("טליה",)),
        # A bare name, in the salon's words or as a word of the sentence.
        (read_back(" בסלון דנה"), "דנה", ()),
        (read_back(" במספרה של דנה"), "דנה", ()),
        ("נשמח לראותך, יש אור! " + read_back(""), "אור", ()),
        ("חן חן. " + read_back(""), "חן", ()),
        (read_back(" אצל מספרת דנה"), "דנה", ()),
        # A name with no letter or digit is compared as written, never skipped.
        (read_back(""), "💇", ()),
        (read_back(" אצל 💅"), "💇", ("💅",)),
        (read_back(" אצל 💇 או 💅"), "💇", ("💅",)),
        (read_back(""), "...", ()),
    ],
)
def test_a_summary_that_does_not_say_this_person_does_it_is_refused(
    reply: str, who: str, others: tuple[str, ...]
) -> None:
    assert guard(reply, who=who, others=others) == (
        "read_back_incomplete",
        ["person"],
    )


@pytest.mark.parametrize(
    ("part", "who", "others"),
    [
        (" אצל דנה לוי", "דנה לוי", ("דנה",)),
        (" אצל דנה", "דנה", ("דנה לוי",)),
        (" אצל: נועה", "נועה", ("מיכל",)),
        (", המטפלת: נועה", "נועה", ("מיכל",)),
        (" with נועה", "נועה", ("מיכל",)),
        (" by נועה", "נועה", ("מיכל",)),
        (" אצל 💇", "💇", ("מיכל",)),
        (" אצל דנה במספרת דנה", "דנה", ("מיכל",)),
    ],
)
def test_a_summary_that_names_this_person_the_full_way_books(
    part: str, who: str, others: tuple[str, ...]
) -> None:
    assert guard(read_back(part), who=who, others=others) is None


@pytest.mark.parametrize(
    ("said", "who", "others"),
    [
        ("כן, עם אשר", "דנה", ("אשר",)),  # "אשר" alone is a yes word
        ("כן, עם דנה לוי", "דנה", ("דנה לוי",)),
        ("כן, אצל דנה", "דנה לוי", ("דנה",)),
        ("כן, by אשר", "דנה", ("אשר",)),
    ],
)
def test_a_yes_that_names_another_of_the_team_is_no_yes(
    said: str, who: str, others: tuple[str, ...]
) -> None:
    reply = read_back(f" אצל {who}")
    assert guard(reply, said, who=who, others=others) == ("not_a_yes", [])


@pytest.mark.parametrize("salon", ["דנה", "דנה כהן", "מספרת דנה"])
def test_a_person_named_as_the_salon_can_still_be_booked(
    salon: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    business = SALON.business.model_copy(update={"name": salon})
    monkeypatch.setitem(
        globals(), "SALON", SALON.model_copy(update={"business": business})
    )
    who = salon.removeprefix("מספרת ")
    assert guard(read_back(f" אצל {who}"), who=who, others=("מיכל",)) is None
    # And the salon's name alone still names nobody.
    assert guard(read_back(f" במספרת {who}"), who=who, others=("מיכל",)) == (
        "read_back_incomplete",
        ["person"],
    )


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
        "from_time",
    }
    # Required, null when nobody was asked for: left out, she looked for anyone.
    assert set(look.input_schema["required"]) == {"service_id", "from_date", "person"}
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
    with pytest.raises(ValidationError):
        DiaryCheckAvailabilityInput.model_validate(given)
    looked = DiaryCheckAvailabilityInput.model_validate({**given, "person": None})
    assert looked.person is None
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


@pytest.mark.anyio
async def test_a_booking_the_diary_cannot_hold_quotes_nothing_of_the_customer() -> None:
    """A name over the diary's limit fails its validation, whose error quotes it."""

    def never() -> Any:
        raise AssertionError("no transaction: the values are checked first")

    calendar = DiaryCalendar(never, uuid.UUID(int=9), as_job=True)
    with pytest.raises(CalendarError) as raised:
        await calendar.book(
            TreatmentAsk(HAIRCUT, "תספורת", 60, "Asia/Jerusalem"),
            event_id="e" * 8,
            person_id=NOA,
            start=TEN,
            customer_name="XMARKER" * 20,
            phone="+972501234567",
            answers=(),
            now=TEN,
            verified_phone=None,
        )
    assert raised.value.code is CalendarCode.BAD_REQUEST
    shown = "".join(traceback.format_exception(raised.value))
    assert "XMARKER" not in shown


class OwnMode:
    """A business whose mode is `own`."""

    async def in_use(self, *_: Any) -> bool:
        return True

    def calendar(self, *_: Any) -> Any:
        return PeopleCalendar()


@pytest.mark.anyio
@pytest.mark.parametrize("may", [True, False])
async def test_a_caller_who_may_not_write_the_diary_gets_no_calendar_at_all(
    may: bool,
) -> None:
    """Never the demo calendar (or Google) instead: she would book outside the
    diary."""

    async def load() -> list[CalendarEvent]:
        return []

    directory = CalendarDirectory(lambda _business: FakeCalendar(), diaries=OwnMode())
    found = await directory.prepare(
        uuid.UUID(int=9),
        load,
        scope=lambda: contextlib.nullcontext(cast(Any, None)),
        diary_writer=may,
    )
    assert knows_people(found) if may else found is None


# --- a read-back that names nobody as the salon writes it ----------------------------


@pytest.mark.parametrize(
    ("reply", "asked_again"),
    [
        # The summaries of the third paid run that the guard refused after the "Yes".
        (
            "Tuesday 1.6 at 10:00 with Noa is free. Shall I book it?",
            True,
        ),
        ("יום שלישי 1.6 בשעה 10:00 פנוי. לקבוע לך תספורת?", True),
        # The salon's own name holds נועה: that names nobody.
        ("Tuesday 1.6 at 10:00 at סטודיו נועה with Noa. Shall I book it?", True),
        ("Tuesday 1.6 at 10:00, with נועה. Shall I book it?", False),
        ("Tuesday 1.6 at 10:00, with נועה (Noa). Shall I book it?", False),
        # The name is there, and the guard would still find nobody in it.
        ("Tuesday 1.6 at 10:00 with Noa (נועה). Shall I book it?", True),
        ("נועה is free Tuesday 1.6 at 10:00 with Noa. Shall I book it?", True),
        ("נועה פנויה ביום שלישי 1.6 בשעה 10:00. לקבוע?", False),
        # No booking of a looked time is asked about.
        ("Tuesday 1.6 at 10:00 with Noa is free. Which time suits you?", False),
        ("Tuesday 1.6 at 12:00 with Noa. Shall I book it?", False),
        ("Wednesday 2.6 at 10:00 with Noa. Shall I book it?", False),
        ("Your appointment is booked for Tuesday 1.6 at 10:00 with Noa.", False),
    ],
)
def test_a_read_back_that_writes_no_name_as_the_salon_does_is_found(
    reply: str, asked_again: bool
) -> None:
    looked = looked_times([stored_read((TEN, NOA, "נועה"), (ELEVEN, DANA, "דנה"))])
    found = unnamed_time(
        reply,
        looked,
        today=TUESDAY - timedelta(days=1),
        services={HAIRCUT: "תספורת אישה"},
        business_name="סטודיו נועה",
    )
    assert (found is not None and found.person == "נועה") is asked_again


def test_the_name_asked_for_is_the_newest_look_s_and_a_shared_name_is_a_name() -> None:
    old = looked_times([stored_read((TEN, DANA, "דנה"))])
    new = looked_times([stored_read((TEN, NOA, "נועה"))])

    def asked(reply: str, looked: Any, salon: str = "סלון") -> str | None:
        found = unnamed_time(
            reply,
            looked,
            today=TUESDAY - timedelta(days=1),
            services={HAIRCUT: "תספורת אישה"},
            business_name=salon,
        )
        return None if found is None else found.person

    said = "Tuesday 1.6 at 10:00 with Noa. Shall I book it?"
    assert (asked(said, old + new), asked(said, new + old)) == ("נועה", "דנה")
    # The salon and its one person share the whole name.
    right = "יום שלישי 1.6 בשעה 10:00 אצל נועה. לקבוע?"
    assert asked(right, new, salon="נועה") is None
    # Times of different people are a choice: whose name is missing is not known.
    both = looked_times([stored_read((TEN, NOA, "נועה"), (ELEVEN, DANA, "דנה"))])
    assert asked("Tuesday 1.6 from 10:00 to 11:00 with Noa. Book it?", both) is None


ASKED = "תספורת אישה ביום שלישי 1.6 בשעה 10:00 אצל נועה, על שם תמר לוי. לקבוע?"


@pytest.mark.parametrize(
    ("reply", "message", "unanswered", "agreed"),
    [
        (ASKED, "כן", [], True),
        # Her summaries of the fifth paid run: two questions, both to book.
        ("פנוי: יום שלישי 1.6 בשעה 10:00 אצל נועה. לקבוע? לאשר?", "כן", [], True),
        (ASKED, "כן, אבל ב-11:00", [], False),
        (ASKED, "כמה זה עולה?", [], False),
        (ASKED, "כן", ["לא, ביום רביעי"], False),
        ("תספורת אישה ביום שלישי 1.6 בשעה 10:00. לקבוע?", "כן", [], False),
        # "כן" may answer the salon's question, not the summary.
        (f"יש רגישות לצבע? {ASKED}", "כן", [], False),
        ("יום שלישי 1.6 בשעה 12:00 אצל נועה. לקבוע?", "כן", [], False),
        ("יום שלישי 1.6 בשעה 10:00 אצל נועה או אצל דנה. לקבוע?", "כן", [], False),
    ],
)
def test_a_yes_is_read_as_the_guard_reads_it(
    reply: str, message: str, unanswered: list[str], agreed: bool
) -> None:
    looked = looked_times([stored_read((TEN, NOA, "נועה"), (ELEVEN, DANA, "דנה"))])
    found = agreed_time(
        reply,
        message,
        unanswered,
        looked,
        today=TUESDAY - timedelta(days=1),
        services={HAIRCUT: "תספורת אישה"},
        business_name="סטודיו נועה",
    )
    assert (found is not None and found.person == "נועה") is agreed


def test_two_treatments_looked_for_at_one_time_agree_to_neither() -> None:
    colour = uuid.uuid4()
    one = stored_read((TEN, NOA, "נועה"))
    other = {**one, "service_id": str(colour)}
    found = agreed_time(
        "Tuesday 1.6 at 10:00 with נועה. Shall I book it?",
        "Yes",
        [],
        looked_times([one, other]),
        today=TUESDAY - timedelta(days=1),
        services={HAIRCUT: "תספורת אישה", colour: "צביעת שורשים"},
        business_name="סלון",
    )
    assert found is None
