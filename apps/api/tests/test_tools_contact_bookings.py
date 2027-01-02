"""A returning customer's bookings, the parts that need no database (T324, ADR-037
decisions 3 and 5): the calendar read-back (held at the calendar's times, gone, or
unconfirmed, bounded, never raising), what the block lists, which bookings her replies
named, and `create_booking`'s refusal of an unnamed one. The read itself and the turn
are `tests/integration/test_whatsapp_returning_customer.py`."""

import asyncio
import json
import time
import uuid
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from aibos_api.modules.integrations.calendar_port import (
    CalendarCapabilities,
    CalendarCode,
    CalendarError,
    CalendarEvent,
    PersonBooking,
)
from aibos_api.modules.integrations.fake_calendar import FakeCalendar
from aibos_api.modules.integrations.zones import business_zone
from aibos_api.modules.tools import (
    CALENDAR_TOOLS,
    HINTS,
    PERMISSION_BOOK,
    CreateBookingInput,
    ToolContext,
)
from aibos_api.modules.tools import contact_bookings as cb
from aibos_api.modules.tools.booking import CALENDAR_CALL_SECONDS, _plan
from aibos_api.modules.tools.contact_bookings import (
    BookingCheck,
    BookingRow,
    DiaryHas,
    EarlierBooking,
    diary_has,
    listed_bookings,
    read_back,
    unnamed,
)
from aibos_api.modules.tools.contracts import ToolRefusal

from tests.support.booking_world import HAIRCUT, MONDAY_MORNING, TUESDAY, at, document

NOW = MONDAY_MORNING
ZONE = business_zone("Asia/Jerusalem")
# Her read-back of the booking these tests make (T330: all of it).
READ_BACK = "לאשר תספורת אישה ביום שלישי 1.6 ב-11:00, על שם דנה, 050-123-4567?"


def context(**more: Any) -> ToolContext:
    return ToolContext(
        business_id=uuid.UUID(int=2),
        conversation_id=uuid.UUID(int=1),
        turn=3,
        customer_texts=("הטלפון 050-1234567", "כן, תקבעי"),
        permissions=frozenset({PERMISSION_BOOK}),
        document=document(),
        calendar=FakeCalendar(),
        now=NOW,
        **more,
    )


def book(start: datetime) -> CreateBookingInput:
    return CreateBookingInput.model_validate(
        {
            "service_id": str(HAIRCUT),
            "start": start.isoformat(),
            "name": "דנה",
            "phone": "050-1234567",
        }
    )


def row(number: int, start: datetime, *, provider: str = "demo") -> BookingRow:
    return BookingRow(
        booking_id=uuid.UUID(int=number),
        event_id=f"event{number:04d}",
        provider=provider,
        service_name="תספורת אישה",
        customer_name=f"לקוחה {number}",
        starts_at=start,
        ends_at=start + timedelta(hours=1),
    )


def holding(*rows: BookingRow) -> FakeCalendar:
    calendar = FakeCalendar()
    for r in rows:
        calendar.events[r.event_id] = CalendarEvent(
            r.event_id, r.starts_at, r.ends_at, "x"
        )
    return calendar


def states(checks: tuple[BookingCheck, ...]) -> list[str]:
    return [c.state for c in checks]


# --- the read-back ----------------------------------------------------------------


def test_the_whole_read_back_is_bounded_by_no_more_than_one_calendar_call() -> None:
    assert 0 < cb.READ_BACK_SECONDS <= CALENDAR_CALL_SECONDS


@pytest.mark.anyio
async def test_an_event_that_is_there_is_held_at_the_calendars_own_times() -> None:
    first, moved = row(1, at(TUESDAY, 10)), row(2, at(TUESDAY, 11))
    calendar = holding(first)
    # The owner moved the second one to 15:00 (Q1: the calendar is the truth).
    calendar.events[moved.event_id] = CalendarEvent(
        moved.event_id, at(TUESDAY, 15), at(TUESDAY, 16), "x"
    )
    checks = await read_back(calendar, [first, moved], NOW)
    assert states(checks) == ["held", "held"]
    assert checks[1].start == at(TUESDAY, 15) and checks[1].end == at(TUESDAY, 16)
    assert calendar.calls == ["get_event", "get_event"]
    shown = listed_bookings([first, moved], {c.booking_id: c for c in checks})
    assert [b.start for b in shown] == [at(TUESDAY, 10), at(TUESDAY, 15)]
    assert [b.booked_start for b in shown] == [at(TUESDAY, 10), at(TUESDAY, 11)]


@pytest.mark.anyio
async def test_an_event_the_calendar_no_longer_has_or_moved_into_the_past_is_gone() -> (
    None
):
    deleted, past = row(1, at(TUESDAY, 10)), row(2, at(TUESDAY, 11))
    calendar = FakeCalendar()  # the first was deleted (Google: 404, 410, cancelled)
    calendar.events[past.event_id] = CalendarEvent(
        past.event_id, NOW - timedelta(hours=2), NOW - timedelta(hours=1), "x"
    )
    checks = await read_back(calendar, [deleted, past], NOW)
    assert states(checks) == ["gone", "gone"]
    assert listed_bookings([deleted, past], {c.booking_id: c for c in checks}) == ()


@pytest.mark.anyio
async def test_an_error_leaves_that_booking_unconfirmed_and_the_others_checked() -> (
    None
):
    first, second = row(1, at(TUESDAY, 10)), row(2, at(TUESDAY, 11))
    calendar = holding(first, second)
    calendar.fail("get_event", CalendarCode.UNAVAILABLE)
    checks = await read_back(calendar, [first, second], NOW)
    assert sorted(states(checks)) == ["held", "unconfirmed"]
    shown = listed_bookings([first, second], {c.booking_id: c for c in checks})
    assert len(shown) == 2 and sorted(b.held for b in shown) == [False, True]


@pytest.mark.anyio
async def test_a_calendar_that_never_answers_is_given_up_at_the_bound(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cb, "READ_BACK_SECONDS", 0.05)
    never = asyncio.Event()

    async def hang(operation: str) -> None:
        await never.wait()

    first = row(1, at(TUESDAY, 10))
    calendar = holding(first)
    calendar.before_call = hang
    started = time.monotonic()
    checks = await read_back(calendar, [first], NOW)
    assert time.monotonic() - started < 1.0
    assert states(checks) == ["unconfirmed"]


@pytest.mark.anyio
async def test_no_calendar_or_one_that_cannot_read_back_leaves_all_unconfirmed() -> (
    None
):
    first = row(1, at(TUESDAY, 10))
    assert states(await read_back(None, [first], NOW)) == ["unconfirmed"]
    blind = FakeCalendar(
        capabilities=CalendarCapabilities(provider="demo", reads_events_back=False)
    )
    assert states(await read_back(blind, [first], NOW)) == ["unconfirmed"]
    assert blind.calls == []


@pytest.mark.anyio
async def test_a_booking_made_on_another_calendar_is_not_looked_for_on_this_one() -> (
    None
):
    # Booked on the demo calendar, before the owner connected Google: this calendar
    # cannot say it is gone, so it is the salon's record, unconfirmed.
    google = FakeCalendar(capabilities=CalendarCapabilities(provider="google"))
    checks = await read_back(google, [row(1, at(TUESDAY, 10))], NOW)
    assert states(checks) == ["unconfirmed"] and google.calls == []


@pytest.mark.anyio
async def test_while_google_does_not_answer_our_diary_says_only_when() -> None:
    """After a switch back Google may know better than what our diary cancelled."""
    first, second = row(1, at(TUESDAY, 10)), row(2, at(TUESDAY, 11))
    google = FakeCalendar(capabilities=CalendarCapabilities(provider="google"))
    google.fail("get_event", CalendarCode.UNAVAILABLE, times=2)
    rows = [replace(r, provider="google") for r in (first, second)]
    has = DiaryHas(
        False,
        {
            r.event_id: PersonBooking(
                r.event_id, at(TUESDAY, 15), at(TUESDAY, 16), uuid.UUID(int=9), booked
            )
            for r, booked in zip(rows, (True, False), strict=True)
        },
    )
    checks = await read_back(google, rows, NOW, has)
    assert [(c.state, c.start) for c in checks] == [
        ("unconfirmed", at(TUESDAY, 15))
    ] * 2
    # With no calendar at all our diary's word is the last one there is.
    assert states(await read_back(None, rows, NOW, has)) == ["unconfirmed", "gone"]


@pytest.mark.anyio
async def test_a_diary_that_does_not_answer_is_asked_again() -> None:
    class Silent:
        async def has(self, event_ids: Sequence[str]) -> DiaryHas:
            raise CalendarError(CalendarCode.UNAVAILABLE)

    rows = [row(1, at(TUESDAY, 10), provider="google")]
    has = await diary_has(None, Silent(), rows)
    (check,) = await read_back(None, rows, NOW, has)
    assert has is None and (check.state, check.by_diary) == ("unconfirmed", True)


def test_a_kept_check_reads_back_as_it_was_written() -> None:
    held = BookingCheck(uuid.UUID(int=1), "held", at(TUESDAY, 15), at(TUESDAY, 16))
    gone = BookingCheck(uuid.UUID(int=2), "gone")
    for check in (held, gone):
        stored = json.loads(json.dumps(check.as_json()))
        assert BookingCheck.from_json(stored) == check
    assert "name" not in json.dumps(held.as_json())


# --- named by her replies, and the refusal -----------------------------------------


def earlier(start: datetime, *, booked: datetime | None = None) -> EarlierBooking:
    return EarlierBooking(
        booking_id=uuid.UUID(int=7),
        service_name="צבע",
        customer_name="נועה לוי",
        start=start,
        booked_start=booked or start,
        held=True,
    )


@pytest.mark.parametrize(
    "replies",
    [
        ("יש לך תור לצבע ביום שלישי 1.6 בשעה 10:00. זה תור נוסף?",),
        ("שלום!", "You have a colour on Tuesday at 10 AM. Another one?"),
        ("התור על שם נועה לוי: 1/6 ב-10:00",),
        ("התור ב-1 ביוני, 10:00",),
        ("2027-06-01 10:00",),
        ("יש תור ביום ג' ב-10:00",),
        # The row's own time names it too (the owner moved it to 15:00 since).
        ("התור שלך ביום שלישי ב-15:00",),
    ],
)
def test_a_booking_is_named_by_its_day_and_time_in_one_sentence_of_a_reply(
    replies: tuple[str, ...],
) -> None:
    booking = earlier(at(TUESDAY, 10), booked=at(TUESDAY, 15))
    assert unnamed([booking], replies, ZONE) == []


@pytest.mark.parametrize(
    "replies",
    [
        (),
        ("שלום, איך אפשר לעזור?",),
        ("לאשר תספורת ביום רביעי בשעה 11:00?",),
        # R1: a list of free times on another day that holds its hour
        (
            "ביום רביעי יש מקום ב-10:00, 12:00 או 15:00",
            "לאשר צבע ביום רביעי 2.6 ב-12:00?",
        ),
        # R1: the same hour a week later, by its date (its weekday is the same)
        ("לאשר צבע ביום שלישי 8.6 ב-10:00?",),
        # the time with no day, or the day and the time in different sentences
        ("יש לך תור ב-10:00",),
        ("יש לך צבע ביום שלישי. השעה 10:00",),
        ("יש לך צבע ביום שלישי", "לאשר ב-10:00?"),
    ],
)
def test_a_booking_no_sentence_names_by_day_and_time_is_unnamed(
    replies: tuple[str, ...],
) -> None:
    booking = earlier(at(TUESDAY, 10))
    assert unnamed([booking], replies, ZONE) == [booking]


@pytest.mark.parametrize(
    ("sentence", "weekdays"),
    [
        ("ביום שלישי 1.6", [1]),
        ("מחר, שלישי 1.6", [1]),
        ("ברביעי או לחמישי", [2, 3]),
        ("יום ראשון, ושבת", [6, 5]),
        ("on Tuesday", [1]),
        # an ordinal or a number, not a weekday (the WhatsApp eval run of the fix pass:
        # "מצאתי שני תורים" was read as Monday)
        ("מצאתי שני תורים", []),
        ("תור שלישי באותו שבוע", []),
        ("הפעם הראשון", []),
    ],
)
def test_a_weekday_word_is_a_day_only_where_it_names_one(
    sentence: str, weekdays: list[int]
) -> None:
    assert [d.weekday for d in cb.days_named(sentence) if not d.is_date] == weekdays


def test_the_time_is_named_in_the_salons_zone_not_utc() -> None:
    booking = earlier(at(TUESDAY, 10))  # 07:00 UTC in June
    assert unnamed([booking], ("ביום שלישי 1.6 ב-07:00",), ZONE) == [booking]


def test_a_booking_after_the_autumn_clock_change_is_named_at_its_local_time() -> None:
    # Israel leaves summer time on Sunday 31.10.2027: Monday 1.11 10:00 is 08:00 UTC.
    booking = earlier(datetime(2027, 11, 1, 8, 0, tzinfo=UTC))
    assert unnamed([booking], ("ביום שני 1.11 ב-10:00",), ZONE) == []
    assert unnamed([booking], ("ביום שני 1.11 ב-11:00",), ZONE) == [booking]


def plan_with(**more: Any) -> Any:
    ctx: ToolContext = context(previous_reply=READ_BACK, **more)
    return _plan(ctx, CALENDAR_TOOLS["create_booking"], book(start=at(TUESDAY, 11)))


def test_create_booking_is_refused_while_an_earlier_booking_is_unnamed() -> None:
    other = earlier(at(TUESDAY, 10))
    with pytest.raises(ToolRefusal) as caught:
        plan_with(earlier_bookings=(other,), replies=("לאשר ב-11:00?",))
    refusal = caught.value
    assert refusal.code == "existing_booking" and "existing_booking" in HINTS
    assert refusal.extra == {
        "bookings": [{"service": "צבע", "start": "2027-06-01T10:00:00+03:00"}],
        "weekdays": {"2027-06-01": "Tuesday"},
    }
    said = json.dumps(refusal.extra, ensure_ascii=False)
    assert "נועה" not in said and "050" not in said  # no name, no phone


def test_create_booking_goes_on_once_a_reply_named_it_and_with_none() -> None:
    other = earlier(at(TUESDAY, 10))
    named = ("יש לך כבר צבע ביום שלישי ב-10:00. זה תור נוסף?", "לאשר ב-11:00?")
    assert plan_with(earlier_bookings=(other,), replies=named).start == at(TUESDAY, 11)
    assert plan_with().start == at(TUESDAY, 11)  # no earlier booking: as before


def test_a_not_confirmed_time_is_still_refused_first() -> None:
    other = earlier(at(TUESDAY, 10))
    ctx = context(previous_reply="שלום", earlier_bookings=(other,))
    # The guard's refusal is held (not raised) and the unnamed booking is not looked at.
    plan = _plan(ctx, CALENDAR_TOOLS["create_booking"], book(start=at(TUESDAY, 11)))
    assert plan.held is not None and plan.held.code == "not_confirmed"


def test_an_unconfirmed_booking_is_listed_at_the_time_its_row_holds() -> None:
    start = datetime(2027, 6, 1, 7, 0, tzinfo=UTC)
    assert listed_bookings(
        [row(1, start)],
        {uuid.UUID(int=1): BookingCheck(uuid.UUID(int=1), "unconfirmed")},
    )[0] == EarlierBooking(
        booking_id=uuid.UUID(int=1),
        service_name="תספורת אישה",
        customer_name="לקוחה 1",
        start=start,
        booked_start=start,
        held=False,
    )
