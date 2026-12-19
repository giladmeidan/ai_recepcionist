"""The worker books in Google Calendar (T303 criterion 7): T315's WhatsApp turn, under
the job principal (`aibos_job`), with the worker's own calendar lookup
(`aibos_workers.whatsapp.business_calendar`) and its own `GoogleCalendars` (its own
access tokens, as a second process has). Nothing reaches Google: the fake Google
serves both "processes".

THROWAWAY ONLY: `t303g_*` with the job principal (the fixtures of
`test_google_booking.py`). The owner connects in the API's process; the worker then
reads and opens the sealed token as the job role, refreshes on its own, checks
free/busy and inserts. `invalid_grant` there marks the connection `needs_reconnect`
under the job role, and the API's next turn sees it; a disconnect in the API is seen
by the worker's next turn (criterion 10)."""

import base64
import os
import uuid
from collections.abc import AsyncIterator
from urllib.parse import parse_qs, urlsplit

import pytest
from aibos_api.core.db import create_engine, create_session_factory
from aibos_api.modules.identity.service import UserContext, user_session_scope
from aibos_api.modules.integrations.calendar_port import CalendarEvent, CalendarPort
from aibos_api.modules.integrations.calendars import CalendarDirectory
from aibos_api.modules.integrations.connections import GoogleCalendars, Scope
from aibos_api.modules.integrations.fake_google import FakeGoogle
from aibos_api.modules.integrations.google_calendar import GoogleCalendar
from aibos_api.modules.integrations.google_oauth import OAuthClient
from aibos_workers import whatsapp
from aibos_workers.whatsapp import business_calendar
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.test_businesses import (
    AuthUsers,
    Target,
    throwaway,
    worker_engine,
)
from tests.integration.test_google_booking import (
    CLIENT_SECRET,
    REDIRECT,
    google_built,
    keyring,
    no_sleep,
    throwaway_db,
)
from tests.integration.test_receptionist_turn import asking
from tests.integration.test_whatsapp_turn import Chat, booking, said
from tests.support.booking_world import MONDAY_MORNING
from tests.support.throwaway_db import JobPrincipal

__all__ = ["google_built", "throwaway", "throwaway_db"]

pytestmark = pytest.mark.anyio


@pytest.fixture
async def engine(
    throwaway: Target, google_built: tuple[str, JobPrincipal]
) -> AsyncIterator[AsyncEngine]:
    """The worker's engine, on the worker login (T043): it opens the job scope."""
    made = worker_engine(throwaway.settings, google_built[0], google_built[1])
    try:
        yield made
    finally:
        await made.dispose()


@pytest.fixture
async def api_engine(throwaway: Target) -> AsyncIterator[AsyncEngine]:
    """The owner's engine, on the API login (the connect flow is a signed-in user)."""
    made = create_engine(throwaway.settings)
    try:
        yield made
    finally:
        await made.dispose()


class Processes:
    """The API's and the worker's `GoogleCalendars` on one fake Google and one key."""

    def __init__(self, chat: Chat) -> None:
        self.chat = chat
        self.fake = FakeGoogle()
        self.keys = keyring()
        http = self.fake.client()

        def process() -> GoogleCalendars:
            return GoogleCalendars(
                http=http,
                oauth_client=OAuthClient(
                    "client-id", SecretStr(CLIENT_SECRET), REDIRECT
                ),
                keyring=self.keys,
                clock=lambda: MONDAY_MORNING,
                sleep=no_sleep,
            )

        self.api, self.worker = process(), process()
        self.worker_directory = CalendarDirectory(lambda _b: None, google=self.worker)
        self.api_directory = CalendarDirectory(lambda _b: None, google=self.api)
        sessions = create_session_factory(chat.api_engine)
        self.owner: Scope = lambda: user_session_scope(
            sessions, UserContext(user_id=chat.user)
        )

    async def connect(self) -> None:
        url = await self.api.start_connect(self.owner, self.chat.business, locale="he")
        back = parse_qs(urlsplit(self.fake.authorize(url)).query)
        await self.api.finish_connect(
            self.owner, state=back["state"][0], code=back["code"][0]
        )

    async def worker_calendar(self) -> CalendarPort | None:
        """What `handle_whatsapp_turn`'s `calendar()` gives the turn."""
        return await business_calendar(
            self.worker_directory,
            lambda: self.chat.scope.side(self.chat.business),
            self.chat.business,
        )

    async def api_calendar(self) -> CalendarPort | None:
        async def load() -> list[CalendarEvent]:
            return []

        return await self.api_directory.prepare(
            self.chat.business, load, scope=self.owner
        )

    def one(self, sql: str) -> str:
        (value,) = self.chat.table(sql)
        return value


@pytest.fixture
def chat(
    throwaway: Target,
    auth_users: AuthUsers,
    engine: AsyncEngine,
    api_engine: AsyncEngine,
    google_built: tuple[str, JobPrincipal],
) -> Chat:
    return Chat(
        throwaway, auth_users, engine, google_built[1].role, api_engine=api_engine
    )


async def ask_and_say_yes(chat: Chat, processes: Processes) -> None:
    chat.inbound("אפשר תספורת אישה ביום שלישי בעשר?")
    chat.model.queue.append(said("לאשר תספורת אישה, שלישי 1.6 בשעה 10:00, דנה כהן?"))
    await chat.run(calendar=processes.worker_calendar)
    chat.inbound("כן, קבעי")
    chat.model.queue += [asking(booking()), said("נקבע", outcome="booked")]
    await chat.run(calendar=processes.worker_calendar)


async def test_the_worker_opens_the_token_refreshes_and_books_in_google(
    chat: Chat,
) -> None:
    processes = Processes(chat)
    await processes.connect()
    assert processes.fake.calls == ["token"]  # the API's exchange, nothing else
    calendar = await processes.worker_calendar()
    assert isinstance(calendar, GoogleCalendar)
    await ask_and_say_yes(chat, processes)
    assert chat.table("select calendar_provider from public.bookings") == ["google"]
    assert len(processes.fake.events) == 1
    # The worker refreshed on its own (its memory had no access token), read free/busy
    # and inserted; the event is the booking's.
    assert processes.fake.calls.count("refresh") == 1
    assert {"free_busy", "insert"} <= set(processes.fake.calls)
    event_id = processes.one("select event_id from public.bookings")
    assert list(processes.fake.events) == [event_id]
    assert processes.fake.problems == []
    # The claim was taken and kept by the job role.
    assert chat.table("select outcome from public.booking_claims") == ["kept"]


async def test_invalid_grant_in_the_worker_marks_it_and_the_api_sees_it(
    chat: Chat,
) -> None:
    processes = Processes(chat)
    await processes.connect()
    assert isinstance(await processes.api_calendar(), GoogleCalendar)
    # The owner removed the app at Google: the worker's refresh is refused.
    processes.fake.fail("refresh", "invalid_grant")
    await ask_and_say_yes(chat, processes)
    assert chat.number("select count(*) from public.bookings") == 0
    assert processes.fake.events == {}
    assert processes.one("select status from public.integrations") == (
        "needs_reconnect"
    )
    assert chat.table(
        "select action || ' ' || (payload ->> 'code') from public.audit_events "
        "where action = 'integration.needs_reconnect'"
    ) == ["integration.needs_reconnect invalid_grant"]
    # Both processes' next turns have no Google calendar.
    assert await processes.api_calendar() is None
    assert await processes.worker_calendar() is None


async def test_a_disconnect_in_the_api_is_seen_by_the_workers_next_turn(
    chat: Chat,
) -> None:
    processes = Processes(chat)
    await processes.connect()
    assert isinstance(await processes.worker_calendar(), GoogleCalendar)
    await ask_and_say_yes(chat, processes)  # the worker now holds an access token
    connection = uuid.UUID(processes.one("select id from public.integrations"))
    assert processes.worker.tokens.holds(connection)
    await processes.api.disconnect(processes.owner, chat.business)
    assert await processes.worker_calendar() is None


async def test_the_worker_process_configured_from_its_settings_books_in_google(
    chat: Chat, throwaway: Target
) -> None:
    """Review M3: criterion 7 through the worker's own wiring. `configure()` builds the
    worker's Google (the fake, this machine's key) into its calendar directory; the
    owner connects in the API's process with the same key; the turn's calendar is the
    one `handle_whatsapp_turn` would get from that configuration."""
    key = SecretStr("k1:" + base64.urlsafe_b64encode(os.urandom(32)).decode())
    settings = throwaway.settings.model_copy(
        update={
            "app_env": "local",
            "google_calendar_fake": True,
            "calendar_demo": False,
            "connection_credentials_key": key,
        }
    )
    config = whatsapp.configure(settings)
    try:
        processes = Processes(chat)
        processes.api = GoogleCalendars.from_settings(
            settings, processes.fake.client(), lambda: MONDAY_MORNING
        )
        await processes.connect()

        async def configured() -> CalendarPort | None:
            return await business_calendar(
                config.calendars,
                lambda: chat.scope.side(chat.business),
                chat.business,
            )

        assert isinstance(await configured(), GoogleCalendar)
        processes.worker_calendar = configured  # type: ignore[method-assign]
        await ask_and_say_yes(chat, processes)
        assert chat.table(
            "select calendar_provider || ' ' || (event_id is not null)::text "
            "from public.bookings"
        ) == ["google true"]
        assert processes.fake.calls == ["token"]  # the worker used its own fake
    finally:
        whatsapp._config.clear()
