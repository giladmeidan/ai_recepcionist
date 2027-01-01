"""v2's two booking tools, the decisions that need no database (T344 step 2): which
tools each agent is shown, the four conditions under which `confirm_booking` may book
the stored proposal, each proven alone, and what code can read of the customer's yes.
The rows, the calendar and the events are
`tests/integration/test_receptionist_simple_booking.py`."""

import uuid
from dataclasses import replace
from datetime import datetime
from typing import Any

import pytest
from aibos_api.modules.integrations.fake_calendar import FakeCalendar
from aibos_api.modules.tools import (
    HINTS,
    SIMPLE_CALENDAR_TOOLS,
    ConfirmBookingInput,
    Proposal,
    Proposed,
    ToolContext,
    chat_tools,
    simple_chat_tools,
)
from aibos_api.modules.tools.booking_proposal import (
    numbers_off_card,
    require_card_yes,
)
from aibos_api.modules.tools.contracts import ToolRefusal
from pydantic import ValidationError

from tests.support.booking_world import HAIRCUT, TUESDAY, at, document

PHONE = "+972501234567"


def proposal(start: datetime | None = None, **more: Any) -> Proposal:
    begins = start or at(TUESDAY, 10)
    return Proposal(
        **{
            "service_id": HAIRCUT,
            "service": "תספורת אישה",
            "start": begins,
            "end": begins.replace(hour=begins.hour + 1),
            "name": "דנה כהן",
            "phone": PHONE,
            **more,
        }
    )


# --- which tools each agent is shown ---------------------------------------------


def names(tools: Any) -> list[str]:
    return [t.name for t in tools]


def test_each_agent_is_shown_its_own_booking_tools_and_not_the_others() -> None:
    calendar = FakeCalendar()
    # T386: v1 has a `propose_booking` of its own, and its `create_booking` once a
    # summary was shown.
    shown = chat_tools(document(), calendar, summary_shown=True)
    assert names(shown) == [
        "capture_lead",
        "check_availability",
        "create_booking",
        "handoff_to_human",
        "propose_booking",
        "take_message",
    ]
    (mine,) = (t for t in shown if t.name == "propose_booking")
    assert mine not in simple_chat_tools(document(), calendar)
    assert names(simple_chat_tools(document(), calendar)) == [
        "capture_lead",
        "check_availability",
        "handoff_to_human",
        "propose_booking",
        "take_message",
    ]


@pytest.mark.parametrize(
    ("doc", "calendar"), [(document(book=False), FakeCalendar()), (document(), None)]
)
def test_v2_has_no_booking_tool_where_v1_has_none(doc: Any, calendar: Any) -> None:
    assert names(simple_chat_tools(doc, calendar)) == [
        "capture_lead",
        "handoff_to_human",
        "take_message",
    ]


def test_confirm_booking_is_codes_own_step_and_takes_no_input() -> None:
    """No model is shown it (T344 fix pass); code runs it on the card's yes, or when
    the answer's `summary` is "approved"."""
    assert "confirm_booking" not in names(simple_chat_tools(document(), FakeCalendar()))
    confirm = SIMPLE_CALENDAR_TOOLS["confirm_booking"].described()
    assert confirm.input_schema["properties"] == {}
    assert confirm.input_schema["additionalProperties"] is False
    with pytest.raises(ValidationError):
        ConfirmBookingInput.model_validate({"start": "2027-06-01T11:00:00+03:00"})


# --- the four conditions, each on its own ------------------------------------------


def context(**more: Any) -> ToolContext:
    """The turn after the card: turn 1 proposed and replied, turn 2 says yes."""
    return ToolContext(
        **{
            "business_id": uuid.UUID(int=2),
            "conversation_id": uuid.UUID(int=1),
            "turn": 2,
            "customer_texts": ("050-1234567", "כן"),
            "permissions": frozenset(),
            "proposed": Proposed(1, proposal(), seq=2),
            # Her last reply carries the card of the proposal at seq 2, and the
            # channel says the customer had it when they wrote (T344 review M2).
            "shown_card": 2,
            "reply_seen": True,
            **more,
        }
    )


def refusal(given: ToolContext) -> str:
    with pytest.raises(ToolRefusal) as caught:
        require_card_yes(given)
    assert caught.value.code in HINTS
    return caught.value.code


def test_a_yes_to_the_card_she_just_showed_is_agreed() -> None:
    require_card_yes(context())


@pytest.mark.parametrize(
    ("changed", "code"),
    [
        ({"proposed": None}, "nothing_proposed"),
        # (a) her last reply does not carry the card of the newest proposal, or the
        # customer had not been sent it when they wrote.
        ({"shown_card": None}, "card_not_shown"),
        ({"shown_card": 1}, "card_not_shown"),
        ({"proposed": Proposed(2, proposal(), seq=5)}, "card_not_shown"),
        ({"reply_seen": False}, "card_not_shown"),
        # (b) she was written to again and did not answer.
        ({"unanswered_texts": ("לא, ביום רביעי",)}, "card_not_answered"),
        # (c) a tap in the message answered an older reply.
        ({"stale_tap": True}, "card_stale_tap"),
        # The card's own "no", alone or beside a "yes" (a burst of taps), in either
        # language (review M1).
        ({"customer_texts": ("לא",)}, "card_declined"),
        ({"customer_texts": ("כן\nלא",)}, "card_declined"),
        ({"customer_texts": (" No \nYes",)}, "card_declined"),
        ({"customer_texts": ("no",)}, "card_declined"),
        # Something beside the words was not read (review m4).
        ({"unread": True}, "message_unread"),
        # (d) a number that is not on the card.
        ({"customer_texts": ("כן אבל עדיף ב-10:30",)}, "card_numbers"),
        ({"customer_texts": ()}, "card_numbers"),
    ],
)
def test_each_condition_alone_refuses(changed: dict[str, Any], code: str) -> None:
    assert refusal(replace(context(), **changed)) == code


def test_only_the_current_message_is_read_for_numbers() -> None:
    require_card_yes(context(customer_texts=("אפשר ב-17:30?", "כן")))


# --- what code reads of the yes (d) -------------------------------------------------


@pytest.mark.parametrize(
    "message",
    [
        "כן",
        "כן, תודה! 👍",
        "כן 10:00",
        "כן, ב-10",
        "10.00 מתאים לי",
        "כן ל-1.6 ב-10:00",
        "כן 01/06",
        "1.6.2027 כן",
        "2027-06-01",
        "כן, 050-1234567",
        "כן 050 123 4567",
        "כן +972501234567",
        "כן. 050-123-4567, 10:00.",
    ],
)
def test_the_cards_own_numbers_may_be_repeated(message: str) -> None:
    assert not numbers_off_card(message, proposal())


@pytest.mark.parametrize(
    "message",
    [
        "כן אבל עדיף ב-10:30",
        "כן אבל ב-11",
        "כן ב-10:00-11:00",
        "כן, 10 30",
        "כן אבל ל-8.12",
        "כן אבל ל-8/12",
        "כן ב-1",  # the day of the month alone: it could be one o'clock
        "כן 052-7654321",
        "כן 050-1234567 ו-052-7654321",
        "כן ב-١١",  # Arabic-Indic digits
        "כן ב-１１：００",  # full-width digits
        "כן ב-1\u200b1",  # a zero-width space inside a number
        "כן ב-¹¹",
        "כן ❶❶",
        "כן ⓫",
        "כן, 100%",
    ],
)
def test_any_other_number_is_not_a_yes_to_the_card(message: str) -> None:
    assert numbers_off_card(message, proposal())


def test_the_bare_hour_is_the_cards_only_on_the_hour() -> None:
    half = proposal(at(TUESDAY, 10, 30))
    assert not numbers_off_card("כן ב-10:30", half)
    assert numbers_off_card("כן ב-10", half)
    assert numbers_off_card("כן ב-10:00", half)


def test_an_afternoon_time_is_the_one_written_on_the_card() -> None:
    four = proposal(at(TUESDAY, 16))
    assert not numbers_off_card("כן ב-16", four)
    assert numbers_off_card("כן ב-4", four)  # not on the card: she is asked again


def test_only_the_time_date_and_phone_are_the_cards_numbers() -> None:
    made = proposal(
        service="לק ג'ל 2",
        name="דנה 12",
        earlier=(
            {
                "booking_id": uuid.UUID(int=9),
                "service": "צבע",
                "start": "2027-06-02T14:00:00+03:00",
            },
        ),
    )
    # Review m1: a digit of the service's name makes "אבל ב-2" no yes, at the cost of
    # one more card for "כן ללק ג'ל 2".
    assert numbers_off_card("אבל ב-2", made)
    assert numbers_off_card("כן ב-12", made)
    assert numbers_off_card("כן אבל ב-14:00", made)
