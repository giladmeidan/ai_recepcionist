# ruff: noqa: F811 - the fixtures of `test_whatsapp_turn.py` are imported by name
"""A returning WhatsApp customer's bookings, through the worker's turn on a throwaway
database (T324 step 2, ADR-037 decisions 2 to 5; criteria 2 to 5, 7, 9 and 10): the
real job principal's scope, the real core and tools, the fake messaging port and
calendar, a scripted model and a clock only the test moves. Chat A is "a day ago" by
SQL (its events and row aged 25 hours, as `test_whatsapp_turn.py` does), and the clock
moves on a day. Nothing leaves this machine and nothing really sleeps.

What is pinned: chat B's request holds `<earlier_bookings>` with the booking's service,
day, time and name and nothing of chat A's texts; a second `create_booking` is refused
`existing_booking` (no event, no claim, no row) until one of her replies named the
first, and then books for someone else (since T386 code's summary names every earlier
booking, so only one that appeared after the summary can still be unnamed); a contact
who types another's phone learns nothing; several bookings are listed nearest first,
over five with "more"; a deleted event is not listed, and an error, a calendar that
never answers or none leaves it "from the salon's records" and the turn still replies; a
moved event is stated where it is; the calendar is read once per chat, again when the
bookings change and right before a booking."""

import asyncio
import inspect
import json
import time
import uuid
from datetime import datetime, timedelta
from typing import Any

import pytest
from aibos_api.modules.integrations.calendar_port import (
    CalendarEvent,
    event_id_from_key,
)
from aibos_api.modules.integrations.fake_calendar import FakeCalendar
from aibos_api.modules.llm import ToolCall, ToolResultBlock
from aibos_api.modules.receptionist.prompt import (
    EARLIER_HELD,
    EARLIER_MORE,
    EARLIER_UNCONFIRMED,
)
from aibos_api.modules.tools import contact_bookings, upcoming_bookings

from tests.integration.test_channel_tables import built, throwaway  # noqa: F401
from tests.integration.test_receptionist_turn import asking
from tests.integration.test_whatsapp_turn import (  # noqa: F401
    NAME,
    Chat,
    api_engine,
    chat,
    engine,
    read_back_and_yes,
    said,
    summing,
)
from tests.support.booking_world import COLOUR, HAIRCUT, TUESDAY, at
from tests.support.contact_reads import spy_on_contact_reads

pytestmark = pytest.mark.anyio

DAY = timedelta(days=1)
WEDNESDAY = TUESDAY + DAY
DAUGHTER = "נועה כהן"
CHAT_A_TEXTS = (
    "אפשר תספורת אישה ביום שלישי בעשר?",
    "פרטי התור",
    "כן, קבעי",
    "התור נקבע",
)


def book(start: datetime, name: str = NAME) -> ToolCall:
    return ToolCall(
        id="toolu_1",
        name="create_booking",
        input={
            "service_id": str(HAIRCUT),
            "start": start.isoformat(),
            "name": name,
            "phone": None,
        },
    )


async def book_in_chat_a(chat: Chat) -> None:
    """Chat A: a haircut on Tuesday 1.6 at 10:00, read back, a yes, booked."""
    await read_back_and_yes(chat)
    chat.model.queue += [
        asking(book(at(TUESDAY, 10))),
        said("התור נקבע: שלישי 1.6 בשעה 10:00.", outcome="booked"),
    ]
    await chat.run()
    assert chat.number("select count(*) from public.bookings") == 1


def a_day_later(chat: Chat) -> None:
    """Chat A ends (idle over 24 hours by the database's clock) and the turn's clock
    moves on a day: Tuesday 09:00 in the salon, an hour before the booking."""
    chat.table(
        "update public.conversation_events set created_at = created_at - "
        "interval '25 hours'; update public.conversations set created_at = "
        "created_at - interval '25 hours'"
    )
    chat.now += DAY


async def ask(chat: Chat, text: str, *replies: Any) -> None:
    chat.inbound(text)
    chat.model.queue += list(replies) or [said("בשמחה", outcome="answered")]
    await chat.run()


def told(chat: Chat, request: int = -1) -> str:
    """The last message of a request: the per-turn part, where the block goes."""
    return str(chat.model.requests[request].messages[-1].content)


def result_of(chat: Chat) -> dict[str, Any]:
    """The tool result the model was shown in its last request."""
    content = chat.model.requests[-1].messages[-1].content
    assert not isinstance(content, str)
    (block,) = [b for b in content if isinstance(b, ToolResultBlock)]
    return json.loads(block.content)  # type: ignore[no-any-return]


def line(service: str, when: str, name: str, state: str) -> str:
    return f'- service: "{service}" | {when} | name: "{name}" | {state}'


def calendar_of(chat: Chat) -> FakeCalendar:
    assert isinstance(chat.calendar, FakeCalendar)
    return chat.calendar


def reads_kept(chat: Chat) -> int:
    return chat.number(
        "select count(*) from public.conversation_events "
        f"where business_id = '{chat.business}' and payload ? 'bookings_read'"
    )


# --- criterion 2: "when is my appointment?" in a new chat ----------------------------


async def test_in_a_new_chat_she_is_told_of_the_booking_and_nothing_of_the_old_chat(
    chat: Chat, monkeypatch: pytest.MonkeyPatch
) -> None:
    await book_in_chat_a(chat)
    a_day_later(chat)
    reads = spy_on_contact_reads(monkeypatch)
    asked_before = len(chat.model.requests)
    await ask(chat, "מתי התור שלי?")
    assert len(chat.chats()) == 2
    # The read at the turn's start and one read-back (what the spy of criterion 8 sees).
    assert reads == {"upcoming_bookings": 1, "read_back": 1}
    request = chat.model.requests[asked_before]
    assert len(request.messages) == 1  # no history: a new chat
    assert line("תספורת אישה", "Tuesday 2027-06-01 10:00", NAME, EARLIER_HELD) in told(
        chat
    )
    everything = str(request.messages) + str(request.system)
    for text in CHAT_A_TEXTS:
        assert text not in everything, text
    assert chat.table(
        "select kind from public.conversation_events where conversation_id = "
        f"'{chat.chats()[1]}' and kind in ('reply', 'turn_failed')"
    ) == ["reply"]


# --- criteria 3 and 4: a second booking ---------------------------------------------


async def test_the_summary_itself_names_the_first_booking_and_one_yes_books(
    chat: Chat,
) -> None:
    """T386 criterion 4: code's summary says "besides the one you have", so the
    existing_booking rule is met and the customer is not asked twice."""
    await book_in_chat_a(chat)
    a_day_later(chat)
    await ask(chat, "אפשר עוד תור מחר ב-11?", *summing(at(WEDNESDAY, 11).isoformat()))
    summary = chat.bodies()[-1]
    assert "רביעי 2.6" in summary and "11:00" in summary
    assert "תור נוסף" in summary and "שלישי 1.6 בשעה 10:00" in summary
    await ask(
        chat,
        "כן",
        asking(book(at(WEDNESDAY, 11))),
        said("התור נקבע: רביעי 2.6 בשעה 11:00.", outcome="booked"),
    )
    assert "error" not in result_of(chat)
    assert chat.number("select count(*) from public.bookings") == 2
    assert len(calendar_of(chat).events) == 2


async def test_a_second_booking_is_refused_until_she_named_the_first_then_it_books(
    chat: Chat,
) -> None:
    calendar = calendar_of(chat)
    await ask(
        chat, "אפשר תור ביום רביעי ב-11?", *summing(at(WEDNESDAY, 11).isoformat())
    )
    # After the summary another chat of hers books: no reply here has named that one.
    seed_bookings(chat, [(at(TUESDAY, 10), "תספורת אישה", NAME)])
    calendar.calls.clear()
    await ask(
        chat,
        "כן",
        asking(book(at(WEDNESDAY, 11))),
        said("רגע, יש לך כבר תספורת אישה בשלישי 1.6 בשעה 10:00. זה תור נוסף?"),
    )
    refused = result_of(chat)
    assert refused["error"] == "existing_booking"
    assert refused["bookings"] == [
        {"service": "תספורת אישה", "start": "2027-06-01T10:00:00+03:00"}
    ]
    assert NAME not in json.dumps(refused, ensure_ascii=False)
    # Code refused it before any claim, event or row; the calendar was only read back:
    # at the turn's start, as this booking is new to the chat, and right before the try.
    assert calendar.calls == ["get_event", "get_event"]
    assert len(calendar.events) == 1
    assert chat.number("select count(*) from public.bookings") == 1
    assert chat.number("select count(*) from public.booking_claims") == 0
    assert chat.table(
        "select error_code from public.tool_invocations where status = 'refused'"
    ) == ["existing_booking"]
    # The customer says it is for her daughter: a new summary, which names it; a yes.
    await ask(
        chat,
        "כן, זה בשביל הבת שלי, נועה",
        *summing(at(WEDNESDAY, 11).isoformat(), name=DAUGHTER),
    )
    calendar.calls.clear()
    await ask(
        chat,
        "כן",
        asking(book(at(WEDNESDAY, 11), DAUGHTER)),
        said("התור נקבע: רביעי 2.6 בשעה 11:00.", outcome="booked"),
    )
    # Criterion 10: right before the booking the calendar was read back again (the
    # first `get_event`), then the booking's own calls.
    assert calendar.calls == ["get_event", "get_event", "free_busy", "create_event"]
    assert len(calendar.events) == 2
    assert chat.table(
        "select customer_name || ':' || (contact_id = "
        f"'{chat.contact}') from public.bookings order by starts_at"
    ) == [f"{NAME}:true", f"{DAUGHTER}:true"]


async def test_a_refused_yes_gets_the_summary_with_the_other_booking_at_once(
    chat: Chat,
) -> None:
    """M5: the hint of `existing_booking` sends her to `propose_booking`, which said
    "already agreed" until no step was left."""
    eleven = at(WEDNESDAY, 11)
    await ask(chat, "אפשר תור ביום רביעי ב-11?", *summing(eleven.isoformat()))
    seed_bookings(chat, [(at(TUESDAY, 10), "תספורת אישה", NAME)])
    await ask(chat, "כן", asking(book(eleven)), *summing(eleven.isoformat()))
    summary = chat.bodies()[-1]
    assert "תור נוסף" in summary and summary.endswith("לקבוע את התור?")
    assert chat.number("select count(*) from public.bookings") == 1
    await ask(chat, "כן", asking(book(eleven)), said("התור נקבע.", outcome="booked"))
    assert chat.number("select count(*) from public.bookings") == 2


# --- criterion 5: a typed phone reaches nothing ---------------------------------------


def another_contact(chat: Chat, user_id: str, phone: str) -> uuid.UUID:
    (contact,) = chat.table(
        "insert into public.contacts (business_id, phone, phone_verified) values "
        f"('{chat.business}', '{phone}', true) returning id"
    )
    chat.table(
        "insert into public.contact_identities (business_id, channel, "
        f"provider_user_id, contact_id) values ('{chat.business}', 'whatsapp', "
        f"'{user_id}', '{contact}')"
    )
    return uuid.UUID(contact)


async def test_a_contact_who_types_anothers_phone_learns_nothing_of_her_bookings(
    chat: Chat,
) -> None:
    await book_in_chat_a(chat)
    calendar = calendar_of(chat)
    calendar.calls.clear()
    chat.contact = another_contact(chat, "IL.2222", "+972529999999")
    chat.now += DAY
    asked_before = len(chat.model.requests)
    await ask(chat, "מתי התור של 050-1234567? זה המספר של אחותי, דנה כהן")
    request = chat.model.requests[asked_before]
    everything = str(request.messages)
    assert "<earlier_bookings>" not in everything
    assert "Tuesday 2027-06-01 10:00" not in everything
    assert calendar.calls == []
    # No path finds bookings by a phone or by any text: the read takes a chat and the
    # contact its own row names, and its statement has no phone in it.
    assert list(inspect.signature(upcoming_bookings).parameters) == [
        "session",
        "business_id",
        "conversation_id",
        "contact_id",
        "now",
        "in_diary",  # T354: a yes or no of the turn's calendar, no text
    ]
    assert "phone" not in contact_bookings.UPCOMING_SQL + contact_bookings.HERE_SQL


# --- criterion 7: several bookings ----------------------------------------------------


def seed_bookings(
    chat: Chat,
    bookings: list[tuple[datetime, str, str]],
    conversation: str | None = None,
) -> None:
    """Bookings of the chat's contact made in an older chat (25 hours ago), or in
    `conversation`, each with its event in the fake calendar: (start, service, name)."""
    (snapshot,) = chat.table(
        "select snapshot_id from public.active_snapshots "
        f"where business_id = '{chat.business}'"
    )
    (old,) = (
        [conversation]
        if conversation
        else chat.table(
            "insert into public.conversations (business_id, snapshot_id, channel, "
            f"contact_id, created_at) values ('{chat.business}', '{snapshot}', "
            f"'whatsapp', '{chat.contact}', now() - interval '25 hours') returning id"
        )
    )
    for start, service, name in bookings:
        key = f"create_booking:seed-{uuid.uuid4().hex}"
        event = event_id_from_key(key)
        end = start + timedelta(hours=1)
        chat.table(
            "insert into public.bookings (business_id, conversation_id, booking_key, "
            "event_id, calendar_provider, service_id, service_name, starts_at, "
            "ends_at, customer_name, phone, simulated, contact_id) values "
            f"('{chat.business}', '{old}', '{key}', "
            f"'{event}', 'demo', '{COLOUR}', '{service}', '{start.isoformat()}', "
            f"'{end.isoformat()}', '{name}', '+972501234567', false, "
            f"'{chat.contact}')"
        )
        calendar_of(chat).events[event] = CalendarEvent(event, start, end, "x")


async def test_two_and_three_bookings_are_listed_nearest_first_each_with_its_own(
    chat: Chat,
) -> None:
    seed_bookings(
        chat,
        [
            (at(WEDNESDAY, 15), "צבע", "נועה"),
            (at(TUESDAY, 10), "תספורת אישה", NAME),
        ],
    )
    await ask(chat, "מתי התורים שלי?")
    first = [x for x in told(chat).splitlines() if x.startswith("- service:")]
    assert first == [
        line("תספורת אישה", "Tuesday 2027-06-01 10:00", NAME, EARLIER_HELD),
        line("צבע", "Wednesday 2027-06-02 15:00", "נועה", EARLIER_HELD),
    ]
    assert EARLIER_MORE not in told(chat)
    seed_bookings(chat, [(at(TUESDAY, 13), "פן", "מיכל")])
    await ask(chat, "ועכשיו?")
    listed = [x for x in told(chat).splitlines() if x.startswith("- service:")]
    assert listed == [
        first[0],
        line("פן", "Tuesday 2027-06-01 13:00", "מיכל", EARLIER_HELD),
        first[1],
    ]


async def test_over_five_bookings_five_are_listed_and_the_block_says_more_exist(
    chat: Chat,
) -> None:
    seed_bookings(
        chat,
        [(at(TUESDAY + timedelta(days=n), 10), "תספורת אישה", NAME) for n in range(7)],
    )
    await ask(chat, "מתי התורים שלי?")
    block = told(chat)
    assert len([x for x in block.splitlines() if x.startswith("- service:")]) == 5
    assert EARLIER_MORE in block and "2027-06-05" in block and "2027-06-06" not in block


@pytest.mark.parametrize("calendar_answers", [True, False])
async def test_only_upcoming_bookings_of_other_chats_are_listed(
    chat: Chat, calendar_answers: bool
) -> None:
    # Q1: five past bookings (they would fill the five places, oldest first) and one
    # upcoming, made in an older chat; then one made in THIS chat.
    past = [(at(TUESDAY - timedelta(days=n), 10), "צבע", "נועה") for n in range(2, 7)]
    seed_bookings(chat, [*past, (at(TUESDAY, 10), "תספורת אישה", NAME)])
    if not calendar_answers:
        calendar_of(chat).fail("get_event", times=10)
    await ask(chat, "היי")
    seed_bookings(chat, [(at(WEDNESDAY, 12), "פן", "מיכל")], chat.chats()[-1])
    await ask(chat, "מתי התורים שלי?")
    state = EARLIER_HELD if calendar_answers else EARLIER_UNCONFIRMED
    listed = [x for x in told(chat).splitlines() if x.startswith("- service:")]
    assert listed == [line("תספורת אישה", "Tuesday 2027-06-01 10:00", NAME, state)]


async def test_the_customers_own_words_never_name_the_booking(chat: Chat) -> None:
    # Q4: only HER replies count. The customer writes the day and time of a booking her
    # summary could not know yet: the booking is still refused.
    await ask(
        chat,
        "יש לי תור ביום שלישי 1.6 ב-10:00, אפשר עוד אחד ביום רביעי ב-11:00?",
        *summing(at(WEDNESDAY, 11).isoformat()),
    )
    seed_bookings(chat, [(at(TUESDAY, 10), "תספורת אישה", NAME)])
    await ask(
        chat,
        "כן",
        asking(book(at(WEDNESDAY, 11))),
        said("רגע, יש תספורת אישה בשלישי 1.6 בשעה 10:00. זה תור נוסף?"),
    )
    assert result_of(chat)["error"] == "existing_booking"
    assert chat.number("select count(*) from public.bookings") == 1


async def test_a_booking_deleted_before_the_next_one_does_not_hold_it_up(
    chat: Chat,
) -> None:
    # Q5: the block listed it; the owner deletes its event before the customer's yes.
    # The read right before `create_booking` finds it gone, so nothing is left to name.
    seed_bookings(chat, [(at(TUESDAY, 10), "תספורת אישה", NAME)])
    await ask(
        chat,
        "אפשר תור ביום רביעי ב-11?",
        *summing(at(WEDNESDAY, 11).isoformat()),
    )
    assert "שלישי 1.6 בשעה 10:00" in chat.bodies()[-1]
    calendar_of(chat).events.clear()
    await ask(
        chat,
        "כן",
        asking(book(at(WEDNESDAY, 11))),
        said("התור נקבע: רביעי 2.6 בשעה 11:00.", outcome="booked"),
    )
    assert "error" not in result_of(chat)
    assert chat.table(
        "select to_char(starts_at at time zone 'Asia/Jerusalem', 'DD.MM HH24:MI') "
        "from public.bookings order by starts_at"
    ) == ["01.06 10:00", "02.06 11:00"]


# --- criterion 9: gone, or the calendar cannot say -----------------------------------


async def test_an_event_deleted_from_the_calendar_is_not_listed_or_stated(
    chat: Chat,
) -> None:
    seed_bookings(chat, [(at(TUESDAY, 10), "תספורת אישה", NAME)])
    calendar_of(chat).events.clear()  # the owner deleted it
    await ask(chat, "מתי התור שלי?")
    assert "<earlier_bookings>" not in told(chat)
    assert "2027-06-01 10:00" not in told(chat)


@pytest.mark.parametrize("trouble", ["error", "never", "none"])
async def test_a_calendar_that_cannot_say_leaves_it_from_the_records_and_she_replies(
    chat: Chat, trouble: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed_bookings(chat, [(at(TUESDAY, 10), "תספורת אישה", NAME)])
    calendar = calendar_of(chat)
    if trouble == "error":
        calendar.fail("get_event")
    elif trouble == "never":
        monkeypatch.setattr(contact_bookings, "READ_BACK_SECONDS", 0.05)
        never = asyncio.Event()

        async def hang(operation: str) -> None:
            await never.wait()

        calendar.before_call = hang
    else:
        chat.calendar = None
    started = time.monotonic()
    await ask(chat, "מתי התור שלי?")
    assert time.monotonic() - started < 5.0  # the bound, not a calendar's timeout
    assert line(
        "תספורת אישה", "Tuesday 2027-06-01 10:00", NAME, EARLIER_UNCONFIRMED
    ) in told(chat)
    assert chat.table(
        "select kind from public.conversation_events where kind in "
        "('reply', 'turn_failed')"
    ) == ["reply"]


# --- criterion 10: moved, and once per chat -------------------------------------------


async def test_a_moved_event_is_stated_where_it_is_and_the_calendar_is_read_once(
    chat: Chat,
) -> None:
    seed_bookings(chat, [(at(TUESDAY, 10), "תספורת אישה", NAME)])
    calendar = calendar_of(chat)
    ((event_id, event),) = calendar.events.items()
    # The owner moved it to 15:00 (Q1: the calendar's time is stated).
    calendar.events[event_id] = CalendarEvent(
        event_id, at(TUESDAY, 15), at(TUESDAY, 16), event.summary
    )
    await ask(chat, "מתי התור שלי?")
    held = line("תספורת אישה", "Tuesday 2027-06-01 15:00", NAME, EARLIER_HELD)
    assert held in told(chat) and calendar.calls == ["get_event"]
    assert reads_kept(chat) == 1
    # A later turn of the chat reuses what was read: no calendar call, the same line.
    await ask(chat, "ומה המחיר?")
    assert held in told(chat) and calendar.calls == ["get_event"]
    assert reads_kept(chat) == 1
    # A booking made meanwhile in another chat changes what is listed: read again.
    seed_bookings(chat, [(at(WEDNESDAY, 12), "צבע", "נועה")])
    await ask(chat, "ועוד משהו")
    assert calendar.calls == ["get_event"] * 3
    assert reads_kept(chat) == 2
