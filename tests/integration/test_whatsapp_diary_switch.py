# ruff: noqa: F811 - the fixtures of `test_channel_tables.py` are imported by name
"""A customer's chat across a switch of diaries (T354 step 4b): the worker's real
WhatsApp turn as the job role, with the calendar the worker itself finds, the real
switch in both directions, the fake Google and a scripted model.

THROWAWAY ONLY (the fixtures of `test_channel_tables.py`). By the brief's criteria: 4
and 9 an earlier appointment and an old yes, 7 the pause, 10 no message because of a
switch; and what the page promises the owner: an appointment that came from Google is
moved or cancelled by a message."""

import uuid
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from aibos_api.core.db import create_session_factory
from aibos_api.modules.diary.calendar_adapter import OwnDiaries
from aibos_api.modules.diary.models import DiarySettings
from aibos_api.modules.diary.switch import switch_list, switch_to_own
from aibos_api.modules.diary.switch_back import (
    back_view,
    copy_next,
    leave_without_google,
    start_back,
    switch_to_google,
)
from aibos_api.modules.diary.switch_models import PersonChoice, SwitchPress
from aibos_api.modules.identity.service import UserContext, user_session_scope
from aibos_api.modules.integrations.calendars import CalendarDirectory
from aibos_api.modules.integrations.connections import GoogleCalendars
from aibos_api.modules.integrations.fake_google import FakeEvent, FakeGoogle
from aibos_api.modules.integrations.google_oauth import OAuthClient
from aibos_api.modules.llm import ToolCall
from aibos_api.modules.receptionist.change_sentences import (
    APPOINTMENT_GONE,
    APPOINTMENTS_ALL,
    NOT_CHANGEABLE,
)
from aibos_api.modules.receptionist.prompt import EARLIER_HELD, EARLIER_UNCONFIRMED
from aibos_api.modules.tools.switch_reads import SwitchBookings
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from tests.integration.test_businesses import AuthUsers, Target
from tests.integration.test_channel_tables import built, throwaway  # noqa: F401
from tests.integration.test_google_booking import (
    CLIENT_SECRET,
    REDIRECT,
    keyring,
    no_sleep,
)
from tests.integration.test_receptionist_turn import asking
from tests.integration.test_whatsapp_diary import (
    ASKS,
    CUSTOMER,
    Salon,
    booked,
    create,
    look,
    propose,
)
from tests.integration.test_whatsapp_returning_customer import a_day_later, line, told
from tests.integration.test_whatsapp_turn import (  # noqa: F401
    NAME,
    api_engine,
    booking,
    engine,
    said,
    summing,
)
from tests.support.booking_world import TUESDAY, at
from tests.support.diary_mode import set_mode
from tests.support.throwaway_db import JobPrincipal

pytestmark = pytest.mark.anyio

TEN, TWELVE, THREE = (f"Tuesday 2027-06-01 {h}:00" for h in (10, 12, 15))
ASKS_WHEN = "מתי התור שלי?"


class Switching(Salon):
    """`Salon`, still on its connected Google Calendar and with no questions. Noa, Dana
    and Michal are in the diary already."""

    def __init__(
        self,
        target: Target,
        users: AuthUsers,
        engine: AsyncEngine,
        job_role: str,
        **more: Any,
    ) -> None:
        super().__init__(target, users, engine, job_role, **more)
        set_mode(target.sql, self.business, "google")
        target.sql("update public.diary_settings set questions = '{}'")
        self.fake = FakeGoogle(email="salon.owner@example.com", redirect_uri=REDIRECT)
        http, keys = self.fake.client(), keyring()

        def process() -> GoogleCalendars:
            return GoogleCalendars(
                http=http,
                oauth_client=OAuthClient(
                    "client-id", SecretStr(CLIENT_SECRET), REDIRECT
                ),
                keyring=keys,
                clock=lambda: self.now,
                sleep=no_sleep,
            )

        self.google = process()  # the API's; the worker has its own
        self.directory = CalendarDirectory(
            lambda _business: None, google=process(), diaries=OwnDiaries(as_job=True)
        )
        self.settings = target.settings.model_copy(update={"app_env": "local"})
        self.sessions = create_session_factory(self.api_engine)

    # --- the owner ---

    def owner(self) -> Callable[[], AbstractAsyncContextManager[AsyncSession]]:
        return lambda: user_session_scope(self.sessions, UserContext(user_id=self.user))

    async def connect(self) -> None:
        url = await self.google.start_connect(self.owner(), self.business, locale="he")
        back = parse_qs(urlsplit(self.fake.authorize(url)).query)
        await self.google.finish_connect(
            self.owner(), state=back["state"][0], code=back["code"][0]
        )

    def way(self) -> dict[str, Any]:
        return {
            "scope": self.owner(),
            "business_id": self.business,
            "now": self.now,
            "google": self.google,
            "bookings": SwitchBookings(),
        }

    async def to_ours(self, person: str = "נועה") -> None:
        """Every appointment ahead goes to `person`."""
        sent = len(self.port.sent)
        parts = {**self.way(), "settings": self.settings}
        seen = await switch_list(**parts)
        done = await switch_to_own(
            press=SwitchPress(
                seen_at=seen.seen_at,
                fingerprint=seen.fingerprint,
                appointments=[
                    PersonChoice(id=a.id, staff_id=uuid.UUID(self.people[person]))
                    for a in seen.appointments
                ],
            ),
            **parts,
        )
        assert isinstance(done, DiarySettings) and done.mode == "own"
        assert len(self.port.sent) == sent  # criterion 10

    async def pause(self) -> None:
        await start_back(**self.way())

    async def to_google(self) -> None:
        sent = len(self.port.sent)
        await self.pause()
        step = await copy_next(**self.way())
        while step.after is not None:
            step = await copy_next(after=step.after, **self.way())
        shown = [str(r.event_id) for r in (await back_view(**self.way())).removals]
        done = await switch_to_google(removals=shown, **self.way())
        assert isinstance(done, DiarySettings) and done.mode == "google"
        assert len(self.port.sent) == sent  # criterion 10

    def desk(self, assignments: str) -> None:
        """What the desk does to the one appointment of our diary, as SQL."""
        self.target.sql(f"update public.diary_appointments set {assignments}")

    def event(self) -> FakeEvent:
        (event,) = [e for e in self.fake.events.values() if not e.cancelled]
        return event

    # --- the customer ---

    async def books_in_google(self) -> None:
        await self.turn("אפשר תספורת אישה ביום שלישי בעשר?", *summing())
        await self.turn("כן", asking(booking()), booked())
        assert self.total("bookings") == len(self.fake.events) == 1

    async def books_in_ours(self) -> None:
        await self.turn(ASKS, look("נועה"), propose("נועה"), said("תודה!"))
        await self.turn("כן", create("נועה"), booked())
        assert self.appointments() == ["01 10 נועה booked"]

    async def asks_when(self) -> str:
        """What she is told of the customer's appointments."""
        await self.turn(ASKS_WHEN, said("בודקת.", outcome="answered"))
        return told(self)

    def outcomes(self) -> list[str]:
        return self.table(
            "select kind || ':' || coalesce(payload ->> 'code', payload ->> 'outcome') "
            "from public.conversation_events where business_id = "
            f"'{self.business}' and kind in ('reply', 'turn_failed') "
            "order by created_at, seq"
        )


def moved(hour: int) -> str:
    return (
        f"starts_at = '{at(TUESDAY, hour).isoformat()}', "
        f"ends_at = '{at(TUESDAY, hour + 1).isoformat()}'"
    )


CANCELLED = "status = 'cancelled'"
CANCELS = ToolCall(
    id="toolu_cancel",
    name="propose_change",
    input={"number": 1, "change": "cancel", "start": None, "person": None},
)


def message(text: str) -> ToolCall:
    return ToolCall(
        id="toolu_message",
        name="take_message",
        input={"name": CUSTOMER, "phone": None, "message": text},
    )


@pytest.fixture
async def salon(
    throwaway: Target,
    auth_users: AuthUsers,
    engine: AsyncEngine,
    api_engine: AsyncEngine,
    built: tuple[str, JobPrincipal],
) -> Switching:
    throwaway.sql("delete from procrastinate.procrastinate_jobs")
    made = Switching(
        throwaway, auth_users, engine, built[1].role, api_engine=api_engine
    )
    await made.connect()
    return made


# --- criterion 9: an earlier appointment ---------------------------------------------


async def test_a_booking_made_in_google_is_found_in_our_diary(salon: Switching) -> None:
    await salon.books_in_google()
    event = salon.event()  # the owner moved it there before the switch
    event.start, event.end = at(TUESDAY, 12), at(TUESDAY, 13)
    await salon.to_ours()
    salon.fake.calls.clear()
    a_day_later(salon)
    held = line("תספורת אישה", TWELVE, NAME, EARLIER_HELD)
    assert held in await salon.asks_when()
    # What the desk does next is said in the same chat.
    salon.desk(moved(15))
    block = await salon.asks_when()
    assert line("תספורת אישה", THREE, NAME, EARLIER_HELD) in block
    assert TWELVE not in block and TEN not in block
    salon.desk(CANCELLED)
    block = await salon.asks_when()
    assert "<earlier_bookings>" not in block and APPOINTMENT_GONE in block
    assert APPOINTMENT_GONE in await salon.asks_when()  # and the next time too
    assert salon.fake.calls == []  # Google is not the record any more


async def test_a_booking_made_in_our_diary_is_found_in_google(salon: Switching) -> None:
    await salon.to_ours()
    await salon.books_in_ours()
    salon.desk(moved(12))
    await salon.to_google()
    a_day_later(salon)
    held = line("תספורת אישה", TWELVE, CUSTOMER, EARLIER_HELD)
    assert held in await salon.asks_when()
    # Google is the record now: where the owner puts the event, and that it is gone.
    event = salon.event()
    event.start, event.end = at(TUESDAY, 15), at(TUESDAY, 16)
    a_new_chat(salon)
    block = await salon.asks_when()
    assert line("תספורת אישה", THREE, CUSTOMER, EARLIER_HELD) in block


def a_new_chat(salon: Switching) -> None:
    """The next day's chat, with the clock of today."""
    a_day_later(salon)
    salon.now -= timedelta(days=1)


@pytest.mark.parametrize("first", ["google", "ours"])
async def test_what_the_calendar_in_use_does_not_hold_is_never_said_as_certain(
    salon: Switching, first: str
) -> None:
    """Google refuses a deleted event's id, so the copy has another one, which only
    `diary_copies` knows and no turn can read: she says "not confirmed", never that
    there is none."""
    if first == "google":
        await salon.books_in_google()
        await salon.to_ours()
        name = NAME
    else:
        await salon.to_ours()
        await salon.books_in_ours()
        await salon.to_google()
        await salon.to_ours()
        name = CUSTOMER
    salon.event().cancelled = True  # the owner tidied Google
    await salon.to_google()
    assert salon.event().event_id not in salon.table(
        "select event_id from public.bookings"
    )
    a_day_later(salon)
    unconfirmed = line("תספורת אישה", TEN, name, EARLIER_UNCONFIRMED)
    assert unconfirmed in await salon.asks_when()


@pytest.mark.parametrize("first", ["google", "ours"])
async def test_one_cancelled_in_our_diary_is_not_said_after_going_back(
    salon: Switching, first: str
) -> None:
    if first == "google":
        await salon.books_in_google()
        await salon.to_ours()
    else:
        await salon.to_ours()
        await salon.books_in_ours()
    salon.desk(CANCELLED)
    await salon.to_google()
    a_day_later(salon)
    assert "<earlier_bookings>" not in await salon.asks_when()


async def test_back_without_a_copy_an_appointment_is_not_confirmed(
    salon: Switching,
) -> None:
    await salon.to_ours()
    await salon.books_in_ours()
    await salon.pause()
    salon.target.sql("update public.integrations set status = 'needs_reconnect'")
    await leave_without_google(salon.owner(), salon.business, confirmed=True)
    a_day_later(salon)
    unconfirmed = line("תספורת אישה", TEN, CUSTOMER, EARLIER_UNCONFIRMED)
    assert unconfirmed in await salon.asks_when()


@pytest.mark.parametrize("first", ["google", "ours"])
async def test_the_same_chat_goes_on_after_the_switch(
    salon: Switching, first: str
) -> None:
    """The chat that booked, hours later: her words about the appointment stand."""
    if first == "google":
        await salon.books_in_google()
        await salon.to_ours()
    else:
        await salon.to_ours()
        await salon.books_in_ours()
        await salon.to_google()
    words = "התור נקבע ליום שלישי 1.6 בשעה 10:00."
    await salon.turn(ASKS_WHEN, said(words, outcome="answered"))
    assert salon.bodies()[-1] == words


async def test_the_same_chat_hears_what_the_desk_changed_after_the_switch(
    salon: Switching,
) -> None:
    await salon.books_in_google()
    await salon.to_ours()
    salon.desk(moved(12))
    assert line("תספורת אישה", TWELVE, NAME, EARLIER_HELD) in await salon.asks_when()
    salon.desk(CANCELLED)
    assert APPOINTMENT_GONE in await salon.asks_when()


@pytest.mark.parametrize("then", ["pause", "to_google"])
async def test_what_google_said_before_a_switch_is_asked_again(
    salon: Switching, then: str
) -> None:
    """Panel M2, case A: the chat read Google and was silent while the salon moved to
    our diary, the desk moved the appointment, and the way back began or ended."""
    await salon.books_in_google()
    a_day_later(salon)
    assert line("תספורת אישה", TEN, NAME, EARLIER_HELD) in await salon.asks_when()
    await salon.to_ours()
    salon.desk(moved(12))
    await getattr(salon, then)()
    state = EARLIER_UNCONFIRMED if then == "pause" else EARLIER_HELD
    for _ in range(2):
        block = await salon.asks_when()
        assert line("תספורת אישה", TWELVE, NAME, state) in block and TEN not in block
    if then == "pause":
        return
    # Google is the record now: what the owner does there is said in this chat too.
    event = salon.event()
    event.start, event.end = at(TUESDAY, 15), at(TUESDAY, 16)
    block = await salon.asks_when()
    assert line("תספורת אישה", THREE, NAME, EARLIER_HELD) in block


@pytest.mark.parametrize("how", ["pause", "left", "no_answer", "other_id"])
async def test_not_confirmed_is_said_at_the_time_our_diary_has(
    salon: Switching, how: str
) -> None:
    """Panel M2, case B: booked at ten, moved to twelve by the desk, and no calendar
    says where it stands."""
    await salon.to_ours()
    await salon.books_in_ours()
    salon.desk(moved(12))
    if how == "pause":
        await salon.pause()
    elif how == "left":
        salon.target.sql("update public.integrations set status = 'needs_reconnect'")
        await leave_without_google(salon.owner(), salon.business, confirmed=True)
    else:
        await salon.to_google()
    if how == "other_id":  # deleted there, and copied again after one more round
        await salon.to_ours()
        salon.event().cancelled = True
        await salon.to_google()
    a_day_later(salon)
    if how == "no_answer":
        salon.fake.fail("get", "server_error", times=9)
    block = await salon.asks_when()
    assert line("תספורת אישה", TWELVE, CUSTOMER, EARLIER_UNCONFIRMED) in block
    assert TEN not in block


async def test_one_the_desk_cancelled_is_not_said_during_the_pause(
    salon: Switching,
) -> None:
    await salon.to_ours()
    await salon.books_in_ours()
    salon.desk(CANCELLED)
    await salon.pause()
    a_day_later(salon)
    assert "<earlier_bookings>" not in await salon.asks_when()


# --- an appointment that came from Google: a message ---------------------------------


async def test_moving_what_came_from_google_is_a_message(salon: Switching) -> None:
    await salon.books_in_google()
    await salon.to_ours()
    a_day_later(salon)
    # Even a model that asks for the change gets no such tool.
    offer = "לא אפשרי לבטל כאן. להעביר הודעה לצוות?"
    await salon.turn("תבטלי את התור שלי", asking(CANCELS), said(offer))
    assert salon.refusals() == ["unknown_tool"]
    await salon.turn(
        "כן, תעבירי",
        asking(message("בקשה לביטול התור")),
        said("העברתי לצוות.", outcome="message_taken"),
    )
    assert "propose_change" not in salon.tool_names()
    assert salon.appointments() == ["01 10 נועה booked"]
    assert salon.total("messages_taken") == 1
    # Beside one she booked in our diary, it is listed as one she cannot change.
    await salon.turn("ועוד תור", look("דנה"), propose("דנה", 14), said("תודה!"))
    await salon.turn("כן", create("דנה", 14), booked(14))
    block = await salon.asks_when()
    assert "propose_change" in salon.tool_names()
    assert line("תספורת אישה", TEN, NAME, NOT_CHANGEABLE) in block


async def test_one_booked_in_google_in_this_chat_is_listed_beside_the_new_one(
    salon: Switching,
) -> None:
    """The list says that what is not in it is no longer booked."""
    await salon.books_in_google()
    await salon.to_ours()
    await salon.turn("ועוד תור", look("דנה"), propose("דנה", 14), said("תודה!"))
    await salon.turn("כן", create("דנה", 14), booked(14))
    block = await salon.asks_when()
    assert APPOINTMENTS_ALL in block
    assert line("תספורת אישה", TEN, NAME, NOT_CHANGEABLE) in block


# --- criteria 4 and 9: a yes to what was shown before the switch ----------------------


def nothing_was_made(salon: Switching) -> None:
    assert salon.total("bookings") == salon.total("diary_appointments") == 0
    assert salon.fake.events == {}


@pytest.mark.parametrize("call", [booking, lambda: create("נועה").tool_calls[0]])
async def test_a_yes_to_google_s_summary_books_nothing_in_our_diary(
    salon: Switching, call: Callable[[], ToolCall]
) -> None:
    """The stored summary (T386) and its yes, with the switch in between. A model that
    books anyway is refused, and its "booked" is never sent."""
    await salon.turn("אפשר תספורת אישה ביום שלישי בעשר?", *summing())
    assert salon.bodies()[-1].endswith("לקבוע את התור?")
    await salon.to_ours()
    truth = "עוד לא קבעתי. אבדוק שוב מה פנוי."
    await salon.turn(
        "כן",
        asking(call()),
        said("התור נקבע: שלישי 1.6 בשעה 10:00.", outcome="booked"),
        said(truth),
    )
    nothing_was_made(salon)
    assert salon.bodies()[-1] == truth
    # She looks again, in the diary that is in use, and its own yes books there.
    await salon.turn("בסדר", look("נועה"), propose("נועה"), said("תודה!"))
    await salon.turn("כן", create("נועה"), booked())
    assert salon.appointments() == ["01 10 נועה booked"] and salon.fake.events == {}


@pytest.mark.parametrize("call", [booking, lambda: create("נועה").tool_calls[0]])
async def test_a_yes_to_our_summary_books_nothing_in_google(
    salon: Switching, call: Callable[[], ToolCall]
) -> None:
    await salon.to_ours()
    await salon.turn(ASKS, look("נועה"), propose("נועה"), said("תודה!"))
    assert salon.bodies()[-1].endswith("לקבוע את התור?")
    await salon.to_google()
    truth = "עוד לא קבעתי. אבדוק שוב מה פנוי."
    await salon.turn(
        "כן",
        asking(call()),
        said("התור נקבע: שלישי 1.6 בשעה 10:00.", outcome="booked"),
        said(truth),
    )
    nothing_was_made(salon)
    assert salon.bodies()[-1] == truth
    await salon.turn("בסדר", *summing())
    await salon.turn("כן", asking(booking()), booked())
    assert salon.table("select calendar_provider from public.bookings") == ["google"]
    assert salon.event().start == at(TUESDAY, 10)


@pytest.mark.parametrize("switched", ["to_ours", "pause"])
async def test_a_switch_inside_the_turn_of_the_yes_books_nothing(
    salon: Switching, switched: str
) -> None:
    """The turn holds the calendar it began with."""
    if switched == "pause":
        await salon.to_ours()
        await salon.turn(ASKS, look("נועה"), propose("נועה"), said("תודה!"))
        call = create("נועה")
    else:
        await salon.turn("אפשר תספורת אישה ביום שלישי בעשר?", *summing())
        call = asking(booking())

    async def between() -> Any:
        found = await salon.calendar_now()
        await getattr(salon, switched)()
        return found

    truth = "לא הצלחתי לקבוע. אשמח להעביר הודעה לצוות."
    await salon.turn("כן", call, said(truth), calendar=between)
    nothing_was_made(salon)
    assert salon.bodies()[-1] == truth


# --- criterion 7: while the diary is paused -------------------------------------------


async def test_during_the_pause_she_takes_a_message_and_confirms_nothing(
    salon: Switching,
) -> None:
    await salon.to_ours()
    await salon.books_in_ours()
    a_day_later(salon)
    assert TEN in await salon.asks_when()
    salon.desk(moved(12))  # the chat's stored read is older than this
    # A summary of a new booking is open when the pause begins.
    await salon.turn("ועוד תור", look("דנה"), propose("דנה", 14), said("תודה!"))
    await salon.pause()
    before = salon.appointments()
    truth = "כרגע אי אפשר לקבוע. להעביר הודעה לצוות?"
    await salon.turn(
        "כן",
        create("דנה", 14),
        said("התור נקבע: שלישי 1.6 בשעה 14:00.", outcome="booked"),
        said(truth),
    )
    assert salon.bodies()[-1] == truth
    assert not salon.tool_names() & {
        "check_availability",
        "create_booking",
        "propose_booking",
        "propose_change",
    }
    block = told(salon, -3)
    assert EARLIER_HELD not in block and EARLIER_UNCONFIRMED in block
    await salon.turn(
        "כן, תעבירי",
        asking(message("מבקשת תור נוסף")),
        said("העברתי לצוות.", outcome="message_taken"),
    )
    assert salon.total("messages_taken") == 1
    assert salon.appointments() == before and salon.total("bookings") == 1


async def test_a_yes_to_a_change_during_the_pause_changes_nothing(
    salon: Switching,
) -> None:
    await salon.to_ours()
    await salon.books_in_ours()
    await salon.turn("תבטלי את התור", asking(CANCELS), said("בסדר."))
    assert salon.bodies()[-1].endswith("לבטל את התור?")
    await salon.pause()
    asked = salon.asked()
    await salon.turn("כן")  # code answers it, no model
    assert salon.asked() == asked
    assert "הודעה" in salon.bodies()[-1]
    assert salon.appointments() == ["01 10 נועה booked"]
