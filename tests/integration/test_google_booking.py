"""Booking in Google Calendar (T303), on a real database and the fake Google.

THROWAWAY ONLY: a fresh database `t303g_*` with every migration applied and the job
principal (`test_worker_google.py` books from it too). Nothing reaches Google: every
call goes through the real adapter and the fake Google's transport.

Step 2: the booking claim of ADR-030's residual, and the bounds of the connection
tables, as `postgres`, which no policy constrains, so a refusal is a constraint's.
A claim collides with another only while both are LIVE: their slots overlap, their
leases `[created_at, lease_ends_at)` overlap, and their booking keys differ. A lease is
at most `BOOKING_SECONDS`, the bound of `create_booking`'s calendar call, so a claim
older than that blocks nobody (criterion 8, "a stale claim does not block").

Step 3: the service the routes will call (`GoogleCalendars`: connect, check,
disconnect; criteria 3, 4, 10 and 12 at the service layer, where every refusal stores
nothing), the calendar a turn gets (`CalendarDirectory` and the playground's right to
write, criterion 11), and booking through it (criteria 6, 8 and 9): the free times read
from Google's free/busy, one row and one event under the key's id, a retry after a
timeout or a 409 read back by its id, two chats racing for one slot, `invalid_grant`
during a turn, and no database connection held during any Google call, the refresh
included.
"""

import asyncio
import json
import os
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from aibos_api.core.credentials import (
    CredentialBinding,
    CredentialKeyring,
    SealedCredential,
)
from aibos_api.core.db import SessionFactory, create_engine, create_session_factory
from aibos_api.core.errors import AppError
from aibos_api.modules.identity import _auth_context
from aibos_api.modules.identity import service as identity_service
from aibos_api.modules.identity.service import UserContext, user_session_scope
from aibos_api.modules.integrations.calendar_port import CalendarPort, event_id_from_key
from aibos_api.modules.integrations.calendars import CalendarDirectory, demo_directory
from aibos_api.modules.integrations.connections import (
    REFRESH_PURPOSE,
    CheckCode,
    ConnectCode,
    Connected,
    ConnectRefused,
    GoogleCalendars,
    NotConnected,
)
from aibos_api.modules.integrations.fake_google import FakeEvent, FakeGoogle
from aibos_api.modules.integrations.google_calendar import GoogleCalendar
from aibos_api.modules.integrations.google_oauth import OAuthClient, state_hash
from aibos_api.modules.llm import ToolCall, ToolResultBlock, scripted_reply
from aibos_api.modules.receptionist import Inbound, TurnView, run_turn
from aibos_api.modules.receptionist.router import _calendar_of
from aibos_api.modules.tools import ToolOutcome
from aibos_api.modules.tools.booking import BOOKING_SECONDS
from pydantic import SecretStr
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from tests.integration.test_booking_tools import SAID, World, body
from tests.integration.test_businesses import AuthUsers, Seed, Target, seed, throwaway
from tests.integration.test_receptionist_turn import Model, answer, asking
from tests.support.booking_world import HAIRCUT, MONDAY_MORNING, TUESDAY, at
from tests.support.throwaway_db import (
    MIGRATIONS,
    JobPrincipal,
    throwaway_database_with_principal,
)

__all__ = ["throwaway"]

pytestmark = pytest.mark.anyio

DB_PREFIX = "t303g_"
CHECK, EXCLUSION, FOREIGN_KEY = "23514", "23P01", "23503"
CLIENT_SECRET = "calendar-client-secret-sentinel-41b9"
REDIRECT = "http://127.0.0.1:3000/auth/google-calendar"
NAME, PHONE_WRITTEN = "דנה כהן", "050-1234567"
TEN = at(TUESDAY, 10)


@pytest.fixture(scope="session")
def google_built(auth_users: AuthUsers) -> Iterator[tuple[str, JobPrincipal]]:
    with throwaway_database_with_principal(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as (name, principal):
        assert principal is not None
        yield name, principal


@pytest.fixture(scope="session")
def throwaway_db(google_built: tuple[str, JobPrincipal]) -> str:
    return google_built[0]


@pytest.fixture
def businesses(throwaway: Target, auth_users: AuthUsers) -> tuple[str, str]:
    user_a, user_b = auth_users
    a, b = seed(throwaway, Seed(user_a.id, "A"), Seed(user_b.id, "B"))
    return str(a), str(b)


def claim(
    business: str,
    key: str,
    starts: str = "08:00",
    ends: str = "08:30",
    *,
    age: str = "0 seconds",
    lease: str | None = None,
) -> str:
    """A claim on 2 March 2027 (UTC), made `age` ago, its lease running `lease` from
    then (the column default when None)."""
    created = f"now() - interval '{age}'"
    columns = "business_id, booking_key, starts_at, ends_at, created_at"
    values = (
        f"'{business}', '{key}', '2027-03-02 {starts}+00', '2027-03-02 {ends}+00', "
        f"{created}"
    )
    if lease is not None:
        columns += ", lease_ends_at"
        values += f", {created} + interval '{lease}'"
    return f"insert into public.booking_claims ({columns}) values ({values})"


def test_a_live_claim_refuses_an_overlapping_one_of_the_same_business(
    throwaway: Target, businesses: tuple[str, str]
) -> None:
    a, b = businesses
    assert throwaway.sqlstates({"first": claim(a, "create_booking:k1")}) == {
        "first": None
    }
    cases = {
        # Another customer, an overlapping slot, while the first is live: refused.
        "overlap": claim(a, "create_booking:k2", "08:15", "08:45"),
        "inside": claim(a, "create_booking:k3", "08:10", "08:20"),
        # The slot right after it: they only touch.
        "next_slot": claim(a, "create_booking:k4", "08:30", "09:00"),
        # A retry of the same booking (its key): never refused by its own claim.
        "same_key": claim(a, "create_booking:k1"),
        # Another business, the same slot.
        "other_business": claim(b, "create_booking:k5"),
    }
    assert throwaway.sqlstates(cases) == {
        "overlap": EXCLUSION,
        "inside": EXCLUSION,
        "next_slot": None,
        "same_key": None,
        "other_business": None,
    }


def test_a_stale_claim_blocks_nobody(
    throwaway: Target, businesses: tuple[str, str]
) -> None:
    a, _ = businesses
    # Made 61 seconds ago with the full lease: it ran out a second ago.
    stale = claim(a, "create_booking:old", age="61 seconds", lease="60 seconds")
    # Made 30 seconds ago: still live for another 30.
    live = claim(
        a, "create_booking:live", "10:00", "10:30", age="30 seconds", lease="60 seconds"
    )
    assert throwaway.sqlstates({"stale": stale, "live": live}) == {
        "stale": None,
        "live": None,
    }
    assert throwaway.sqlstates(
        {
            "over_the_stale": claim(a, "create_booking:new1"),
            "over_the_live": claim(a, "create_booking:new2", "10:00", "10:30"),
        }
    ) == {"over_the_stale": None, "over_the_live": EXCLUSION}


def test_a_released_claim_frees_its_slot_at_once_and_a_kept_one_holds_its_lease(
    throwaway: Target, businesses: tuple[str, str]
) -> None:
    a, _ = businesses
    assert throwaway.sqlstates(
        {
            "released": claim(a, "create_booking:r"),
            "kept": claim(a, "create_booking:k", "11:00", "11:30"),
        }
    ) == {"released": None, "kept": None}
    # Settling is an UPDATE: `released` ends the lease (an empty range), `kept` leaves
    # it to run out.
    throwaway.sql(
        "update public.booking_claims set outcome = 'released', settled_at = now(), "
        "lease_ends_at = created_at where booking_key = 'create_booking:r'; "
        "update public.booking_claims set outcome = 'kept', settled_at = now() "
        "where booking_key = 'create_booking:k'"
    )
    assert throwaway.sqlstates(
        {
            "after_released": claim(a, "create_booking:x"),
            "after_kept": claim(a, "create_booking:y", "11:00", "11:30"),
        }
    ) == {"after_released": None, "after_kept": EXCLUSION}


def test_the_lease_is_the_booking_bound_and_never_longer(
    throwaway: Target, businesses: tuple[str, str]
) -> None:
    a, _ = businesses
    (lease,) = throwaway.sql(
        claim(a, "create_booking:d")
        + " returning extract(epoch from lease_ends_at - created_at)"
    )
    assert timedelta(seconds=float(lease)) == timedelta(seconds=BOOKING_SECONDS)
    cases = {
        "too_long": claim(a, "create_booking:l", "12:00", "12:30", lease="61 seconds"),
        "before_it_starts": claim(
            a, "create_booking:n", "12:00", "12:30", lease="-1 second"
        ),
        "no_length": claim(a, "create_booking:z", "12:00", "12:00"),
        "longer_than_a_day": (
            "insert into public.booking_claims (business_id, booking_key, starts_at, "
            f"ends_at) values ('{a}', 'create_booking:w', '2027-03-02 12:00+00', "
            "'2027-03-03 12:01+00')"
        ),
        "outcome_without_time": (
            "insert into public.booking_claims (business_id, booking_key, starts_at, "
            f"ends_at, outcome) values ('{a}', 'create_booking:o', "
            "'2027-03-02 13:00+00', '2027-03-02 13:30+00', 'kept')"
        ),
    }
    assert throwaway.sqlstates(cases) == dict.fromkeys(cases, CHECK)


def test_the_connection_tables_bound_what_they_store(
    throwaway: Target, businesses: tuple[str, str], auth_users: AuthUsers
) -> None:
    a, b = businesses
    owner = auth_users[0].id
    nonce, sealed = "decode(repeat('00', 12), 'hex')", "decode(repeat('ab', 32), 'hex')"
    throwaway.sql(
        "insert into public.integrations (id, business_id, provider, scopes, "
        f"connected_by) values ('{a}', '{a}', 'google_calendar', array['openid'], "
        f"'{owner}')"
    )

    def connection(**changes: str) -> str:
        row = {
            "business_id": f"'{a}'",
            "provider": "'google_calendar'",
            "scopes": "array['openid']",
            "connected_by": f"'{owner}'",
            **changes,
        }
        return (
            f"insert into public.integrations ({', '.join(row)}) "
            f"values ({', '.join(row.values())})"
        )

    def credential(**changes: str) -> str:
        row = {
            "business_id": f"'{a}'",
            "integration_id": f"'{a}'",
            "purpose": "'google_calendar.refresh_token'",
            "key_id": "'k1'",
            "nonce": nonce,
            "ciphertext": sealed,
            **changes,
        }
        return (
            f"insert into public.integration_credentials ({', '.join(row)}) "
            f"values ({', '.join(row.values())})"
        )

    def attempt(**changes: str) -> str:
        row = {
            "business_id": f"'{a}'",
            "provider": "'google_calendar'",
            "user_id": f"'{owner}'",
            "state_hash": "decode(md5('s') || md5('t'), 'hex')",
            "verifier_key_id": "'k1'",
            "verifier_nonce": nonce,
            "verifier_ciphertext": sealed,
            "return_locale": "'he'",
            "expires_at": "now() + interval '10 minutes'",
            **changes,
        }
        return (
            f"insert into public.integration_connect_attempts ({', '.join(row)}) "
            f"values ({', '.join(row.values())})"
        )

    cases = {
        # One connection per provider per business.
        "second_google": (connection(), "23505"),
        "status_unknown": (connection(provider="'x1'", status="'broken'"), CHECK),
        "capability_unknown": (
            connection(provider="'x2'", capabilities="array['cancel_booking']"),
            CHECK,
        ),
        "check_without_code": (
            connection(provider="'x3'", last_checked_at="now()"),
            CHECK,
        ),
        "no_scope": (connection(provider="'x4'", scopes="array[]::text[]"), CHECK),
        # The secret: a 12-byte nonce, at least a tag and one byte, its own business's
        # connection (the composite key), a fixed purpose.
        "credential_ok": (credential(), None),
        "short_nonce": (
            credential(purpose="'google_calendar.x'", nonce="'\\x00'::bytea"),
            CHECK,
        ),
        "only_a_tag": (
            credential(
                purpose="'google_calendar.y'",
                ciphertext="decode(repeat('ab', 16), 'hex')",
            ),
            CHECK,
        ),
        "another_business": (
            credential(business_id=f"'{b}'", purpose="'google_calendar.z'"),
            FOREIGN_KEY,
        ),
        "free_text_purpose": (credential(purpose="'refresh token'"), CHECK),
        # The attempt: at most 10 minutes, a 32-byte hash, a known locale.
        "attempt_ok": (attempt(), None),
        "attempt_too_long": (
            attempt(provider="'p1'", expires_at="now() + interval '11 minutes'"),
            CHECK,
        ),
        "state_not_a_hash": (
            attempt(provider="'p2'", state_hash="decode('ab', 'hex')"),
            CHECK,
        ),
        "locale_unknown": (attempt(provider="'p3'", return_locale="'fr'"), CHECK),
        "second_attempt": (attempt(), "23505"),
    }
    assert throwaway.sqlstates({k: sql for k, (sql, _) in cases.items()}) == {
        k: state for k, (_, state) in cases.items()
    }
    # Removing the connection removes its secret with it.
    throwaway.sql(f"delete from public.integrations where id = '{a}'")
    assert throwaway.sql(
        f"select count(*) from public.integration_credentials where business_id = '{a}'"
    ) == ["0"]


# === Step 3: the connection, the calendar of a turn, booking in it ===================


@pytest.fixture
async def engine(throwaway: Target) -> AsyncIterator[AsyncEngine]:
    made = create_engine(throwaway.settings)
    try:
        yield made
    finally:
        await made.dispose()


@pytest.fixture
def sessions(engine: AsyncEngine) -> SessionFactory:
    return create_session_factory(engine)


async def no_sleep(_seconds: float) -> None:
    return None


def keyring(key_id: str = "t1") -> CredentialKeyring:
    return CredentialKeyring(((key_id, os.urandom(32)),))


class Google:
    """A business with a version 2 salon (`World`), its owner, a second user who is
    not a member until a test makes them one, the fake Google, and the process's
    `GoogleCalendars` with a key of its own (never this machine's)."""

    def __init__(
        self, world: World, users: AuthUsers, sessions: SessionFactory
    ) -> None:
        self.world = world
        self.target = world.target
        self.business = world.business
        self.owner = world.user
        self.second = users[1].id
        self.sessions = sessions
        self.fake = FakeGoogle(email="salon.owner@example.com", redirect_uri=REDIRECT)
        self.http = self.fake.client()
        self.keys = keyring()
        self.google = self.process()
        self.directory = CalendarDirectory(lambda _business: None, google=self.google)

    def process(
        self, keys: CredentialKeyring | None = None, *, client: bool = True
    ) -> GoogleCalendars:
        """A process's `GoogleCalendars` (the API's or the worker's: each has its own
        access tokens) on the same fake Google."""
        return GoogleCalendars(
            http=self.http,
            oauth_client=OAuthClient("client-id", SecretStr(CLIENT_SECRET), REDIRECT)
            if client
            else None,
            keyring=self.keys if keys is None else keys,
            clock=lambda: MONDAY_MORNING,
            sleep=no_sleep,
        )

    def scope(
        self, user: uuid.UUID | None = None
    ) -> Callable[[], AbstractAsyncContextManager[AsyncSession]]:
        who = self.owner if user is None else user
        return lambda: user_session_scope(self.sessions, UserContext(user_id=who))

    def member(self, user: uuid.UUID, role: str) -> None:
        self.target.sql(
            "insert into public.business_members (business_id, user_id, role) values "
            f"('{self.business}', '{user}', '{role}') on conflict (business_id, "
            f"user_id) do update set role = excluded.role"
        )

    async def start(self, user: uuid.UUID | None = None) -> str:
        return await self.google.start_connect(
            self.scope(user), self.business, locale="he"
        )

    async def connect(
        self,
        *,
        user: uuid.UUID | None = None,
        grant: str = "full",
        google: GoogleCalendars | None = None,
    ) -> Connected:
        """Start, Google's page (the fake's), the callback: the whole connect."""
        process = google or self.google
        url = await process.start_connect(self.scope(user), self.business, locale="he")
        back = parse_qs(urlsplit(self.fake.authorize(url, grant=grant)).query)
        return await process.finish_connect(
            self.scope(user),
            state=back["state"][0],
            code=back.get("code", [None])[0],
            error=back.get("error", [None])[0],
        )

    async def calendar(self, user: uuid.UUID | None = None) -> CalendarPort | None:
        """The calendar the playground gives this user's turn (the router's own)."""
        return await _calendar_of(self.scope(user), self.directory, self.business)

    def one(self, sql: str) -> str:
        (value,) = self.target.sql(sql)
        return value

    def count(self, table: str) -> int:
        return int(self.one(f"select count(*) from public.{table}"))

    def status(self) -> str:
        return self.one("select status from public.integrations")

    def audits(self) -> list[str]:
        return self.target.sql(
            "select action || ' ' || payload::text from public.audit_events "
            "where action like 'integration.%' order by created_at, id"
        )

    def refresh_token(self) -> str:
        """The stored token, opened with the test's key (the database alone cannot)."""
        row = self.target.sql(
            "select integration_id || '|' || key_id || '|' || encode(nonce, 'hex') || "
            "'|' || encode(ciphertext, 'hex') from public.integration_credentials"
        )[0]
        connection, key_id, nonce, ciphertext = row.split("|")
        return self.keys.open(
            CredentialBinding(self.business, uuid.UUID(connection), REFRESH_PURPOSE),
            SealedCredential(key_id, bytes.fromhex(nonce), bytes.fromhex(ciphertext)),
        ).get_secret_value()


@pytest.fixture
def google(
    throwaway: Target,
    sessions: SessionFactory,
    engine: AsyncEngine,
    auth_users: AuthUsers,
) -> Google:
    world = World(throwaway, sessions, engine, auth_users)
    return Google(world, auth_users, sessions)


# --- connect (criteria 3 and 4, at the service layer) ---------------------------------


async def test_a_connect_stores_the_connection_its_sealed_token_and_an_audit_event(
    google: Google,
) -> None:
    made = await google.connect()
    view = made.connection
    assert (made.business_id, made.locale, made.reconnected) == (
        google.business,
        "he",
        False,
    )
    assert view.status == "connected"
    assert view.capabilities == ("check_availability", "create_booking")
    assert view.account_email == "salon.owner@example.com"
    assert {
        "https://www.googleapis.com/auth/calendar.events.freebusy",
        "https://www.googleapis.com/auth/calendar.events.owned",
    } <= set(view.scopes)
    assert google.count("integrations") == 1
    assert google.count("integration_credentials") == 1
    assert google.count("integration_connect_attempts") == 0  # used, then removed
    # The token is ciphertext: nowhere in the database in plain, and it opens only with
    # the key and its own row's binding.
    token = google.refresh_token()
    assert token.startswith("fakerefresh.")
    everything = " ".join(
        google.target.sql(
            "select row_to_json(t)::text from public.integrations t union all "
            "select row_to_json(c)::text from public.integration_credentials c "
            "union all "
            "select row_to_json(a)::text from public.audit_events a"
        )
    )
    assert token not in everything and CLIENT_SECRET not in everything
    assert google.audits() == [
        'integration.connected {"provider": "google_calendar", "reconnect": false}'
    ]


async def test_a_new_start_replaces_the_earlier_attempt_and_keeps_only_hashes(
    google: Google,
) -> None:
    first = await google.start()
    second = await google.start()
    assert google.count("integration_connect_attempts") == 1
    state = parse_qs(urlsplit(second).query)["state"][0]
    stored = google.one(
        "select encode(state_hash, 'hex') from public.integration_connect_attempts"
    )
    assert stored == state_hash(state).hex()
    row = google.one(
        "select row_to_json(a)::text from public.integration_connect_attempts a"
    )
    assert state not in row
    # The first address's state is no longer an attempt.
    old = parse_qs(urlsplit(google.fake.authorize(first)).query)
    with pytest.raises(ConnectRefused) as refused:
        await google.google.finish_connect(
            google.scope(), state=old["state"][0], code=old["code"][0]
        )
    assert refused.value.code is ConnectCode.UNKNOWN_STATE


async def test_only_an_owner_or_an_administrator_starts_a_connect(
    google: Google,
) -> None:
    with pytest.raises(AppError) as stranger:
        await google.start(google.second)
    assert stranger.value.status_code == 404
    for role in ("operator", "viewer"):
        google.member(google.second, role)
        with pytest.raises(AppError) as forbidden:
            await google.start(google.second)
        assert forbidden.value.status_code == 403
    google.member(google.second, "administrator")
    await google.start(google.second)
    assert google.count("integration_connect_attempts") == 1


async def test_a_machine_without_a_key_or_a_client_is_not_set_up(
    google: Google,
) -> None:
    for process in (
        google.process(CredentialKeyring(())),
        google.process(client=False),
    ):
        assert process.configured is False
        with pytest.raises(ConnectRefused) as refused:
            await process.start_connect(google.scope(), google.business, locale="he")
        assert refused.value.code is ConnectCode.NOT_SET_UP
    assert google.count("integration_connect_attempts") == 0


async def refused_finish(
    google: Google, url: str, *, user: uuid.UUID | None = None, grant: str = "full"
) -> ConnectRefused:
    back = parse_qs(urlsplit(google.fake.authorize(url, grant=grant)).query)
    with pytest.raises(ConnectRefused) as refused:
        await google.google.finish_connect(
            google.scope(user),
            state=back["state"][0],
            code=back.get("code", [None])[0],
            error=back.get("error", [None])[0],
        )
    return refused.value


def nothing_stored(google: Google) -> None:
    assert google.count("integrations") == 0
    assert google.count("integration_credentials") == 0
    assert google.audits() == []


async def test_another_users_state_is_refused_and_stores_nothing(
    google: Google,
) -> None:
    """A forged link: an administrator of the same business opens the owner's state."""
    google.member(google.second, "administrator")
    url = await google.start()
    refused = await refused_finish(google, url, user=google.second)
    assert refused.code is ConnectCode.OTHER_USER
    assert refused.business_id == google.business and refused.locale == "he"
    nothing_stored(google)
    # The owner's attempt is still good.
    await refused_finish(google, url, grant="denied")


async def test_a_stranger_or_a_demoted_user_cannot_find_the_state(
    google: Google,
) -> None:
    url = await google.start()
    stranger = await refused_finish(google, url, user=google.second)
    assert stranger.code is ConnectCode.UNKNOWN_STATE
    assert stranger.business_id is None  # nothing about the business is told
    google.target.sql(
        "update public.business_members set role = 'operator' "
        f"where user_id = '{google.owner}'"
    )
    demoted = await refused_finish(google, url)
    assert demoted.code is ConnectCode.UNKNOWN_STATE
    nothing_stored(google)


async def test_an_expired_or_used_state_is_refused(google: Google) -> None:
    url = await google.start()
    google.target.sql(
        "update public.integration_connect_attempts set created_at = now() - "
        "interval '11 minutes', expires_at = now() - interval '1 minute'"
    )
    assert (await refused_finish(google, url)).code is ConnectCode.EXPIRED
    url = await google.start()
    assert (await refused_finish(google, url, grant="denied")).code is (
        ConnectCode.CANCELLED
    )
    # The state was used by the cancel: the same address again is refused.
    assert (await refused_finish(google, url)).code is ConnectCode.USED
    nothing_stored(google)


@pytest.mark.parametrize(
    ("grant", "fail", "code"),
    [
        ("denied", None, ConnectCode.CANCELLED),
        ("partial", None, ConnectCode.MISSING_SCOPE),
        ("norefresh", None, ConnectCode.NO_REFRESH_TOKEN),
        ("partial_freebusy", None, ConnectCode.MISSING_SCOPE),
        ("full", "server_error", ConnectCode.TOKEN_FAILED),
        ("full", "invalid_grant", ConnectCode.TOKEN_FAILED),
        ("full", "timeout", ConnectCode.TOKEN_FAILED),
    ],
)
async def test_what_google_answers_can_refuse_a_connect_and_store_nothing(
    google: Google, grant: str, fail: str | None, code: ConnectCode
) -> None:
    url = await google.start()
    if fail is not None:
        google.fake.fail("token", fail)
    refused = await refused_finish(google, url, grant=grant)
    assert refused.code is code
    nothing_stored(google)
    # Single use: the attempt was used before Google was asked.
    assert (
        google.one(
            "select (used_at is not null)::text "
            "from public.integration_connect_attempts"
        )
        == "true"
    )


async def test_two_callbacks_with_one_state_make_one_connection_and_one_exchange(
    google: Google, sessions: SessionFactory
) -> None:
    """Review S2: single use is one atomic update. Both callbacks read the attempt as
    unused before either marks it (the role check is held open until both have read),
    yet only one goes on to Google."""
    url = await google.start()
    back = parse_qs(urlsplit(google.fake.authorize(url)).query)
    state, code = back["state"][0], back["code"][0]
    reads = 0
    both_read = asyncio.Event()

    def held() -> Callable[[], AbstractAsyncContextManager[AsyncSession]]:
        inner = google.scope()

        @asynccontextmanager
        async def scope() -> AsyncIterator[AsyncSession]:
            async with inner() as session:
                original = session.execute

                async def execute(statement: Any, *args: Any, **kwargs: Any) -> Any:
                    nonlocal reads
                    result = await original(statement, *args, **kwargs)
                    if "integration_connect_attempts a" in str(statement):
                        reads += 1
                        if reads == 2:
                            both_read.set()
                        await asyncio.wait_for(both_read.wait(), 5)
                    return result

                session.execute = execute  # type: ignore[method-assign]
                yield session

        return scope

    outcomes = await asyncio.gather(
        google.google.finish_connect(held(), state=state, code=code),
        google.google.finish_connect(held(), state=state, code=code),
        return_exceptions=True,
    )
    made = [o for o in outcomes if isinstance(o, Connected)]
    refused = [o for o in outcomes if isinstance(o, ConnectRefused)]
    assert len(made) == 1 and len(refused) == 1, outcomes
    assert refused[0].code is ConnectCode.USED
    assert google.fake.calls.count("token") == 1
    assert google.count("integrations") == 1


async def test_a_user_demoted_during_the_exchange_stores_nothing(
    google: Google,
) -> None:
    async def demote(operation: str) -> None:
        if operation == "token":
            google.target.sql(
                "update public.business_members set role = 'viewer' "
                f"where user_id = '{google.owner}'"
            )

    google.fake.before = demote
    url = await google.start()
    assert (await refused_finish(google, url)).code is ConnectCode.NOT_ALLOWED
    nothing_stored(google)


async def test_a_reconnect_replaces_the_connection_and_never_revokes(
    google: Google,
) -> None:
    first = await google.connect()
    old_token = google.refresh_token()
    google.fake.revoked.add(old_token)  # the 7 days ran out
    again = await google.connect()
    assert again.reconnected is True
    assert again.connection.id != first.connection.id
    assert google.count("integrations") == 1
    assert google.count("integration_credentials") == 1
    assert google.refresh_token() != old_token
    assert "revoke" not in google.fake.calls
    assert not google.google.tokens.holds(first.connection.id)
    assert google.audits()[-1] == (
        'integration.connected {"provider": "google_calendar", "reconnect": true}'
    )


@pytest.mark.parametrize(
    ("grant", "fail", "code"),
    [
        ("partial", None, ConnectCode.MISSING_SCOPE),
        ("denied", None, ConnectCode.CANCELLED),
        ("full", "server_error", ConnectCode.TOKEN_FAILED),
    ],
)
async def test_a_refused_reconnect_leaves_the_connection_and_its_secret_as_they_were(
    google: Google, grant: str, fail: str | None, code: ConnectCode
) -> None:
    """Review m9a: only a reconnect that Google completed replaces the connection."""
    await google.connect()
    kept = google.target.sql(
        "select row_to_json(t)::text from public.integrations t union all "
        "select row_to_json(c)::text from public.integration_credentials c"
    )
    audits = google.audits()
    url = await google.start()
    if fail is not None:
        google.fake.fail("token", fail)
    assert (await refused_finish(google, url, grant=grant)).code is code
    assert (
        google.target.sql(
            "select row_to_json(t)::text from public.integrations t union all "
            "select row_to_json(c)::text from public.integration_credentials c"
        )
        == kept
    )
    assert google.audits() == audits
    assert isinstance(await google.calendar(), GoogleCalendar)


# --- check and disconnect (criteria 10 and 12) ----------------------------------------


async def test_a_check_updates_the_last_check_and_marks_only_a_refused_token(
    google: Google,
) -> None:
    await google.connect()
    healthy = await google.google.check(google.scope(), google.business)
    assert (healthy.status, healthy.code) == ("connected", CheckCode.OK)
    assert google.one("select last_check_code from public.integrations") == "ok"
    # Google down: unavailable, not marked.
    google.fake.fail("refresh", "server_error")
    down = await google.google.check(google.scope(), google.business)
    assert (down.status, down.code) == ("connected", CheckCode.UNAVAILABLE)
    assert google.status() == "connected"
    # Revoked at Google: needs reconnect, audited once.
    google.fake.revoked.add(google.refresh_token())
    gone = await google.google.check(google.scope(), google.business)
    assert (gone.status, gone.code) == ("needs_reconnect", CheckCode.INVALID_GRANT)
    assert google.one(
        "select status || ' ' || last_check_code from public.integrations"
    ) == ("needs_reconnect invalid_grant")
    assert google.audits()[-1] == (
        'integration.needs_reconnect {"code": "invalid_grant", '
        '"provider": "google_calendar"}'
    )
    # Only an owner or an administrator checks.
    google.member(google.second, "operator")
    with pytest.raises(AppError) as forbidden:
        await google.google.check(google.scope(google.second), google.business)
    assert forbidden.value.status_code == 403


async def test_a_check_with_a_key_that_cannot_open_the_token_needs_reconnect(
    google: Google,
) -> None:
    await google.connect()
    other = google.process(keyring("t2"))
    checked = await other.check(google.scope(), google.business)
    assert (checked.status, checked.code) == ("needs_reconnect", CheckCode.UNREADABLE)
    assert google.fake.calls.count("refresh") == 0


async def test_a_check_or_a_disconnect_without_a_connection(google: Google) -> None:
    with pytest.raises(NotConnected):
        await google.google.check(google.scope(), google.business)
    with pytest.raises(NotConnected):
        await google.google.disconnect(google.scope(), google.business)


async def test_a_disconnect_deletes_the_secret_audits_and_revokes(
    google: Google,
) -> None:
    made = await google.connect()
    token = google.refresh_token()
    assert google.google.tokens.holds(made.connection.id)
    assert await google.google.disconnect(google.scope(), google.business) is True
    assert google.count("integrations") == 0
    assert google.count("integration_credentials") == 0
    assert token in google.fake.revoked
    assert not google.google.tokens.holds(made.connection.id)
    assert google.audits()[-1] == (
        'integration.disconnected {"provider": "google_calendar"}'
    )
    assert await google.calendar() is None


async def test_a_revoke_that_fails_still_disconnects(google: Google) -> None:
    await google.connect()
    google.fake.fail("revoke", "server_error")
    assert await google.google.disconnect(google.scope(), google.business) is False
    assert google.count("integrations") == 0
    assert google.count("integration_credentials") == 0
    google.member(google.second, "viewer")
    await google.connect()
    with pytest.raises(AppError) as forbidden:
        await google.google.disconnect(google.scope(google.second), google.business)
    assert forbidden.value.status_code == 403


# --- the calendar of a turn (criterion 11, ADR-034 decision 11) -----------------------


async def test_only_an_owner_or_an_administrator_books_into_google_from_the_playground(
    google: Google,
) -> None:
    await google.connect()
    assert isinstance(await google.calendar(), GoogleCalendar)
    for role, books in (
        ("administrator", True),
        ("operator", False),
        ("viewer", False),
    ):
        google.member(google.second, role)
        got = await google.calendar(google.second)
        assert isinstance(got, GoogleCalendar) is books, role
        assert (got is None) is not books, role
    # Nothing was marked because the viewer could not read the secret.
    assert google.status() == "connected"


async def test_the_demo_calendar_keeps_its_rule_and_loses_to_google(
    google: Google, throwaway: Target
) -> None:
    demo = throwaway.settings.model_copy(
        update={"app_env": "local", "calendar_demo": True}
    )
    google.directory = demo_directory(
        demo, lambda: MONDAY_MORNING, google=google.google
    )
    google.member(google.second, "viewer")
    # No connection: the demo calendar, for every member (T301's rule).
    for user in (google.owner, google.second):
        got = await google.calendar(user)
        assert got is not None and got.capabilities.provider == "demo"
    await google.connect()
    got = await google.calendar()
    assert got is not None and got.capabilities.provider == "google"
    assert await google.calendar(google.second) is None  # never the demo instead
    async with google.scope()() as session:
        assert await google.directory.provider_of(session, google.business) == "google"
    # Needs reconnect: no calendar at all, not the demo one (criterion 9).
    google.target.sql("update public.integrations set status = 'needs_reconnect'")
    assert await google.calendar() is None
    async with google.scope(google.second)() as session:
        assert (
            await google.directory.provider_of(session, google.business)
            == "needs_reconnect"
        )
    # Disconnected: the demo calendar again (criterion 10, "demo or none").
    google.target.sql("delete from public.integrations")
    got = await google.calendar()
    assert got is not None and got.capabilities.provider == "demo"


async def test_a_machine_that_cannot_use_google_says_none_not_google(
    google: Google, throwaway: Target
) -> None:
    """Review R5: the settings line must not promise booking on a machine that has no
    key or no Google client: such a turn gets no calendar (never the demo one), so it
    says `none`."""
    await google.connect()
    demo = throwaway.settings.model_copy(
        update={"app_env": "local", "calendar_demo": True}
    )
    for process in (
        google.process(CredentialKeyring(())),
        google.process(client=False),
    ):
        directory = demo_directory(demo, lambda: MONDAY_MORNING, google=process)
        async with google.scope()() as session:
            assert await directory.provider_of(session, google.business) == "none"
    async with google.scope()() as session:
        assert await google.directory.provider_of(session, google.business) == "google"


async def test_a_machine_that_cannot_open_the_token_gets_no_calendar(
    google: Google,
) -> None:
    await google.connect()
    # No key here: not set up, nothing marked.
    google.directory = CalendarDirectory(
        lambda _b: None, google=google.process(CredentialKeyring(()))
    )
    assert await google.calendar() is None
    assert google.status() == "connected"
    # Another key: the stored secret cannot open, so it needs reconnect.
    google.directory = CalendarDirectory(
        lambda _b: None, google=google.process(keyring("t9"))
    )
    assert await google.calendar() is None
    assert google.status() == "needs_reconnect"
    assert google.audits()[-1] == (
        'integration.needs_reconnect {"code": "unreadable", '
        '"provider": "google_calendar"}'
    )


# --- booking in Google (criteria 6, 8 and 9) ------------------------------------------


async def booking(
    google: Google, *, now: datetime = MONDAY_MORNING, **more: Any
) -> ToolOutcome:
    calendar = await google.calendar()
    assert isinstance(calendar, GoogleCalendar)
    conversation = more.pop("conversation", None) or await google.world.conversation()
    return await google.world.book(
        conversation,
        context=google.world.context(conversation, calendar=calendar, now=now),
        **more,
    )


def connection_id(google: Google) -> uuid.UUID:
    return uuid.UUID(google.one("select id from public.integrations"))


def events(google: Google) -> list[str]:
    return sorted(google.fake.events)


async def test_a_booking_is_one_row_and_one_event_under_the_keys_id(
    google: Google,
) -> None:
    await google.connect()
    google.fake.add_busy(at(TUESDAY, 9), at(TUESDAY, 9, 30))
    outcome = await booking(google)
    assert outcome.outcome == "booked", outcome.content
    (row,) = google.target.sql(
        "select booking_key || '|' || event_id || '|' || calendar_provider "
        "from public.bookings"
    )
    key, event_id, provider = row.split("|")
    assert provider == "google" and event_id == event_id_from_key(key)
    assert events(google) == [event_id]
    event = google.fake.events[event_id]
    assert (event.start, event.end) == (TEN, TEN + timedelta(hours=1))
    (insert,) = google.fake.inserts
    assert insert["query"] == {"sendUpdates": "none"}
    assert insert["body"]["start"]["timeZone"] == "Asia/Jerusalem"
    assert "attendees" not in insert["body"]
    # T328: the customer's phone, as the owner dials it, and the title unchanged.
    assert insert["body"]["description"] == "טלפון: 050-123-4567"
    assert insert["body"]["summary"] == f"תספורת אישה · {NAME}"
    assert event.description == "טלפון: 050-123-4567"
    # The claim is kept: its lease runs out by itself.
    assert google.target.sql("select outcome from public.booking_claims") == ["kept"]
    assert google.fake.problems == []


@pytest.mark.parametrize(
    ("code", "given", "context"),
    [
        ("phone_missing", {"phone": None}, {}),
        ("phone_invalid", {"phone": "not a number"}, {}),
        ("phone_unverified", {"phone": "052-9999999"}, {}),
        ("not_confirmed", {}, {"previous_reply": "שלום, מה שלומך?"}),
        (
            "read_back_incomplete",
            {},
            {"previous_reply": "לאשר תספורת אישה, שלישי 1.6 בשעה 10:00?"},
        ),
        ("not_a_yes", {}, {"customer_texts": (*SAID[:2], "לא, רגע")}),
    ],
)
async def test_a_refused_booking_makes_no_insert_in_google(
    google: Google, code: str, given: dict[str, Any], context: dict[str, Any]
) -> None:
    """T328 criterion 3: a booking the code refuses sends nothing to Google, so no
    phone can reach the calendar."""
    await google.connect()
    calendar = await google.calendar()
    assert isinstance(calendar, GoogleCalendar)
    conversation = await google.world.conversation()
    refused = await google.world.book(
        conversation,
        context=google.world.context(conversation, calendar=calendar, **context),
        **given,
    )
    assert refused.error_code == code
    assert google.fake.inserts == [] and events(google) == []
    assert google.world.count("bookings") == 0


async def test_a_simulation_chat_handed_google_is_refused_and_google_sees_nothing(
    google: Google,
) -> None:
    """T306 D8, criterion 5: a simulated customer never writes to a real calendar, even
    when a code path hands it the connected one."""
    await google.connect()
    calendar = await google.calendar()
    assert isinstance(calendar, GoogleCalendar)
    before = list(google.fake.calls)
    conversation = await google.world.conversation(channel="simulation")
    refused = await google.world.book(
        conversation,
        context=google.world.context(conversation, simulation=True, calendar=calendar),
    )
    assert (refused.status, refused.error_code) == ("refused", "not_available")
    assert google.fake.calls == before and google.fake.inserts == []
    assert (google.count("bookings"), google.count("booking_claims")) == (0, 0)
    assert events(google) == []


async def test_no_connection_is_held_during_any_google_call(
    google: Google, engine: AsyncEngine
) -> None:
    """ADR-030 decision 6, with the refresh: the pool has nothing checked out while
    Google is called (the API's own connections, the turn's included)."""
    await google.connect()
    google.google.tokens.drop(connection_id(google))
    seen: list[tuple[str, int]] = []
    pool = engine.pool

    async def look(operation: str) -> None:
        seen.append((operation, pool.checkedout()))  # type: ignore[attr-defined]

    google.fake.before = look
    assert (await booking(google)).outcome == "booked"
    assert [op for op, _ in seen] == ["refresh", "get", "free_busy", "insert"]
    assert all(held == 0 for _, held in seen), seen


async def test_a_retry_after_a_timeout_or_a_409_is_read_back_one_event_one_row(
    google: Google,
) -> None:
    await google.connect()
    # A timeout after Google made the event: read back by its id.
    google.fake.fail("insert", "timeout_after")
    first = await booking(google)
    assert first.outcome == "booked", first.content
    assert len(google.fake.events) == 1 and google.world.count("bookings") == 1
    (made_once,) = google.fake.events.values()
    assert made_once.description == "טלפון: 050-123-4567"  # read back, still the same
    # A timeout before it: nothing booked; the customer's retry (the same key) books.
    conversation = await google.world.conversation()
    google.fake.fail("insert", "timeout")
    failed = await booking(google, conversation=conversation, start=at(TUESDAY, 11))
    assert body(failed)["error"] == "booking_unconfirmed"
    retried = await booking(google, conversation=conversation, start=at(TUESDAY, 11))
    assert retried.outcome == "booked", retried.content
    # A 409: the event appeared under the id between the re-read and the insert (a
    # process that died before its row): read back, it becomes the one row.

    async def appears(operation: str) -> None:
        if operation == "insert":
            key = google.one(
                "select booking_key from public.booking_claims "
                "order by created_at desc, id limit 1"
            )
            made = event_id_from_key(key)
            google.fake.events[made] = FakeEvent(
                made,
                at(TUESDAY, 14).astimezone(UTC),
                at(TUESDAY, 15).astimezone(UTC),
                "x",
                "Asia/Jerusalem",
                "הערה שהבעלים כתבו ביומן",  # an edit: the description is not compared
            )

    google.fake.before = appears
    third = await booking(google, start=at(TUESDAY, 14))
    assert third.outcome == "booked", third.content
    assert google.world.count("bookings") == 3
    assert len(google.fake.events) == 3
    assert google.fake.calls.count("get") >= 2  # the first look, then the read-back


async def test_two_chats_racing_for_one_slot_make_one_booking_and_one_event(
    google: Google,
) -> None:
    """Criterion 8: Google does not refuse an overlap; the claim does. An insert is slow
    enough that, without the claim, the other call's re-read would still find the slot
    free and both would insert (proven by switching the claim off)."""
    await google.connect()

    async def slow(operation: str) -> None:
        if operation == "insert":
            await asyncio.sleep(0.3)

    google.fake.before = slow
    one, two = await google.world.conversation(), await google.world.conversation()
    outcomes = await asyncio.gather(
        booking(google, conversation=one), booking(google, conversation=two)
    )
    results = sorted(o.outcome or body(o)["error"] for o in outcomes)
    assert results == ["booked", "slot_taken"]
    assert len(google.fake.events) == 1 and google.world.count("bookings") == 1
    refused = next(o for o in outcomes if o.outcome is None)
    assert body(refused)["slots"]  # other times are offered


# A trigger of this throwaway database only. `claim_tries` counts the tries (a sequence
# is not rolled back); `aibos.rival` marks the other customer's own insert.
CLAIM_TRIGGER = """
create sequence public.claim_tries;
grant usage on sequence public.claim_tries to public;
create function public.claim_probe() returns trigger language plpgsql
security definer set search_path = '' as $$
declare tried bigint;
begin
  if current_setting('aibos.rival', true) = 'yes' then return new; end if;
  tried := nextval('public.claim_tries');
  {body}
  return new;
end $$;
create trigger claim_probe before insert on public.booking_claims
  for each row execute function public.claim_probe();
"""
LOCK_388 = (
    "select from pg_catalog.pg_locks where locktype = 'advisory' and objid = 388 and "
    "database = (select oid from pg_catalog.pg_database "
    "where datname = pg_catalog.current_database())"
)
# The first try holds lock 388 until the rival, whose claim is in and not committed, has
# waited for it longer than `deadlock_timeout` (1 s): the rival's own check has then run
# and found nothing, so the database stops the booking's insert and never the rival's.
REAL_DEADLOCK = f"""
  if tried = 1 then
    perform pg_catalog.pg_advisory_xact_lock(388);
    for i in 1..500 loop
      exit when exists ({LOCK_388} and not granted
        and waitstart < pg_catalog.clock_timestamp() - interval '1.3 seconds');
      perform pg_catalog.pg_sleep(0.02);
    end loop;
  end if;
"""
# Each insert stays open a moment; one that starts while another is open is refused.
ONE_AT_A_TIME = """
  if not pg_catalog.pg_try_advisory_xact_lock(388) then
    raise exception 'two claims were being inserted at once';
  end if;
  perform pg_catalog.pg_sleep(0.2);
"""


@pytest.fixture
def claim_trigger(google: Google) -> Iterator[Callable[[str], None]]:
    def put(body: str) -> None:
        google.target.sql(CLAIM_TRIGGER.replace("{body}", body))

    yield put
    google.target.sql(
        "drop trigger if exists claim_probe on public.booking_claims; "
        "drop function if exists public.claim_probe(); "
        "drop sequence if exists public.claim_tries"
    )


@pytest.mark.parametrize(
    ("rival_ends", "expected", "rows"),
    [("commit", "slot_taken", 0), ("rollback", "booked", 1)],
)
async def test_a_claim_stopped_in_a_deadlock_is_tried_again_and_gets_a_real_answer(
    google: Google,
    claim_trigger: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
    rival_ends: str,
    expected: str,
    rows: int,
) -> None:
    """T388: a claim that deadlocks with one that did not take the lock (the calendar
    reconciler's). The customer hears "taken" (or is booked, when the other claim went
    away), never "could not confirm". A real deadlock of a real database, every time."""
    # The forced wait is one statement of about 2.3 s; a slow machine needs over 3 s.
    monkeypatch.setattr(_auth_context, "USER_STATEMENT_TIMEOUT", "15s")
    monkeypatch.setattr(identity_service, "USER_TRANSACTION_DEADLINE_SECONDS", 20)
    await google.connect()
    claim_trigger(REAL_DEADLOCK)
    start, end = TEN.isoformat(), (TEN + timedelta(hours=1)).isoformat()
    rival = asyncio.create_task(
        asyncio.to_thread(
            google.target.sql,
            "begin; set local aibos.rival = 'yes'; "
            "insert into public.booking_claims (business_id, booking_key, starts_at, "
            f"ends_at) values ('{google.business}', 'create_booking:rival', "
            f"'{start}', '{end}'); "
            # Wait until the booking's first try holds the lock, then ask for it.
            f"do $$ begin for i in 1..500 loop exit when exists ({LOCK_388} and "
            "granted); perform pg_sleep(0.02); end loop; end $$; "
            f"select pg_advisory_xact_lock(388); {rival_ends}",
        )
    )
    try:
        outcome = await booking(google)
    finally:
        await rival  # its own error, if it has one, is the one to see
    assert (outcome.outcome or body(outcome)["error"]) == expected
    assert google.one("select last_value from public.claim_tries") == "2"
    assert google.world.count("bookings") == rows
    assert len(google.fake.events) == rows
    if expected == "slot_taken":
        assert body(outcome)["slots"]  # other times are offered
        assert "insert" not in google.fake.calls


async def test_three_customers_at_the_same_instant_are_answered_one_after_another(
    google: Google, claim_trigger: Callable[[str], None]
) -> None:
    """T388, review 1: with three claims at once the retry alone can run out of tries.
    The claims of one business wait for each other, so none ever deadlocks."""
    await google.connect()
    claim_trigger(ONE_AT_A_TIME)
    chats = [await google.world.conversation() for _ in range(3)]
    outcomes = await asyncio.gather(*(booking(google, conversation=c) for c in chats))
    results = sorted(o.outcome or body(o)["error"] for o in outcomes)
    assert results == ["booked", "slot_taken", "slot_taken"]
    assert google.one("select last_value from public.claim_tries") == "3"
    assert len(google.fake.events) == 1 and google.world.count("bookings") == 1


@pytest.mark.parametrize(
    ("state", "tries"), [("40P01", "3"), ("55P03", "1"), ("40001", "1")]
)
async def test_only_a_deadlock_is_tried_again_and_at_most_twice(
    google: Google, claim_trigger: Callable[[str], None], state: str, tries: str
) -> None:
    await google.connect()
    claim_trigger(f"raise exception using errcode = '{state}', message = 'no';")
    with pytest.raises(OperationalError) as raised:
        await booking(google)
    assert getattr(raised.value.orig, "sqlstate", None) == state
    assert google.one("select last_value from public.claim_tries") == tries
    assert "insert" not in google.fake.calls and google.fake.events == {}
    assert (google.count("bookings"), google.count("booking_claims")) == (0, 0)


async def test_a_stale_claim_blocks_nobody_and_a_live_one_refuses_without_asking_google(
    google: Google,
) -> None:
    await google.connect()
    start, end = TEN.isoformat(), (TEN + timedelta(hours=1)).isoformat()
    google.target.sql(
        "insert into public.booking_claims (business_id, booking_key, starts_at, "
        f"ends_at, created_at, lease_ends_at) values ('{google.business}', "
        f"'create_booking:other', '{start}', '{end}', now() - interval '30 seconds', "
        "now() + interval '30 seconds')"
    )
    refused = await booking(google)
    assert body(refused)["error"] == "slot_taken"
    assert "insert" not in google.fake.calls and google.fake.events == {}
    google.target.sql(
        "update public.booking_claims set created_at = now() - interval "
        f"'{int(BOOKING_SECONDS) + 1} seconds', lease_ends_at = now() - interval "
        "'1 second'"
    )
    assert (await booking(google)).outcome == "booked"


async def test_an_event_the_owner_added_after_the_offer_is_slot_taken_at_the_yes(
    google: Google,
) -> None:
    """Review M2: the slot was free when offered; the owner then put her own event on
    it in Google. At the yes the re-read sees it: `slot_taken`, other times, no insert,
    and the claim is released at once.
    T330: the v10 prompt tells her to call create_booking on a clear yes with no second
    look, because this refusal is what answers a slot that went in between."""
    await google.connect()
    calendar = await google.calendar()
    assert calendar is not None
    offered = await calendar.free_busy(at(TUESDAY, 8), at(TUESDAY, 20))
    assert offered == []
    google.fake.add_busy(at(TUESDAY, 9, 30), at(TUESDAY, 10, 30))
    refused = await booking(google)
    assert body(refused)["error"] == "slot_taken"
    assert body(refused)["slots"]
    assert "insert" not in google.fake.calls and google.fake.events == {}
    assert google.world.count("bookings") == 0
    assert google.target.sql(
        "select outcome || ' ' || (lease_ends_at = created_at)::text "
        "from public.booking_claims"
    ) == ["released true"]


async def test_a_booking_that_failed_releases_its_claim_at_once(
    google: Google,
) -> None:
    await google.connect()
    google.fake.fail("insert", "server_error")  # and the read-back finds nothing
    failed = await booking(google)
    assert body(failed)["error"] == "booking_unconfirmed"
    assert google.target.sql(
        "select outcome || ' ' || (lease_ends_at = created_at)::text "
        "from public.booking_claims"
    ) == ["released true"]
    assert (await booking(google)).outcome == "booked"


# --- a whole playground conversation (criteria 6 and 9) -------------------------------


class Chat:
    """The playground's turn on the scripted model, with the calendar the router gives
    the owner for each turn."""

    def __init__(self, google: Google) -> None:
        self.google = google
        self.model = Model()
        self.llm = self.model.runner()

    async def say(self, conversation: uuid.UUID, text: str) -> TurnView:
        return await run_turn(
            self.google.scope(),
            self.llm,
            self.google.business,
            Inbound(
                conversation_id=conversation,
                channel="playground",
                message_key=uuid.uuid4(),
                text=text,
            ),
            clock=lambda: MONDAY_MORNING,
            calendar=await self.google.calendar(),
        )

    def last_result(self) -> dict[str, Any]:
        content = self.model.requests[-1].messages[-1].content
        assert not isinstance(content, str)
        (block,) = [b for b in content if isinstance(b, ToolResultBlock)]
        return json.loads(block.content)  # type: ignore[no-any-return]

    def tools(self, request: int = -1) -> list[str]:
        return [t.name for t in self.model.requests[request].tools]


def look_call() -> ToolCall:
    return ToolCall(
        id="toolu_1",
        name="check_availability",
        input={"service_id": str(HAIRCUT), "from_date": TUESDAY.isoformat()},
    )


def book_call() -> ToolCall:
    return ToolCall(
        id="toolu_2",
        name="create_booking",
        input={
            "service_id": str(HAIRCUT),
            "start": TEN.isoformat(),
            "name": NAME,
            "phone": PHONE_WRITTEN,
        },
    )


def said(text: str, outcome: str = "clarify") -> Any:
    return scripted_reply(answer(text, outcome=outcome, facts=()))


async def test_she_offers_googles_free_times_and_books_only_after_the_yes(
    google: Google,
) -> None:
    await google.connect()
    google.fake.add_busy(at(TUESDAY, 9), at(TUESDAY, 10))
    chat = Chat(google)
    conversation = await google.world.conversation()
    chat.model.queue += [asking(look_call()), said("יש מקום ב-10:00")]
    await chat.say(conversation, "אפשר תספורת אישה ביום שלישי?")
    slots = chat.last_result()["slots"]
    assert "2027-06-01T09:00:00+03:00" not in slots  # busy in Google
    assert "2027-06-01T10:00:00+03:00" in slots
    chat.model.queue.append(
        said(f"לאשר תספורת אישה, שלישי 1.6 בשעה 10:00, {NAME}, {PHONE_WRITTEN}?")
    )
    await chat.say(conversation, f"{NAME}, {PHONE_WRITTEN}")
    assert google.fake.events == {} and google.world.count("bookings") == 0
    chat.model.queue += [asking(book_call()), said("נקבע", outcome="booked")]
    last = await chat.say(conversation, "כן")
    assert last.reply is not None and last.reply.outcome == "booked"
    assert [(a.tool, a.result) for a in last.actions] == [("create_booking", "booked")]
    assert len(google.fake.events) == 1 and google.world.count("bookings") == 1


async def test_a_token_google_refused_mid_chat_is_never_booked_and_reconnect_restores(
    google: Google,
) -> None:
    """Criterion 9: `invalid_grant` during the turn: no booking, she is told the
    calendar is unavailable, the connection needs reconnecting; the next turn offers no
    booking tool; a reconnect gives it back."""
    await google.connect()
    chat = Chat(google)
    conversation = await google.world.conversation()
    chat.model.queue.append(
        said(f"לאשר תספורת אישה, שלישי 1.6 בשעה 10:00, {NAME}, {PHONE_WRITTEN}?")
    )
    await chat.say(conversation, f"{NAME}, {PHONE_WRITTEN}")
    # The owner removed the app at Google: the token held in memory stops working too,
    # so the booking's call gets a 401, refreshes, and Google says `invalid_grant`.
    assert google.google.tokens.holds(connection_id(google))
    assert google.fake.revoke(google.refresh_token())
    chat.model.queue += [asking(book_call()), said("אשאיר הודעה")]
    turn = await chat.say(conversation, "כן")
    assert google.fake.calls[-2:] == ["get", "refresh"]
    assert chat.last_result()["error"] == "booking_unconfirmed"
    assert turn.actions == [] and google.world.count("bookings") == 0
    assert google.fake.events == {}
    assert google.status() == "needs_reconnect"
    chat.model.queue.append(said("אשאיר הודעה"))
    await chat.say(conversation, "אז מתי כן?")
    assert "create_booking" not in chat.tools()
    await google.connect()
    chat.model.queue.append(said("בטח"))
    await chat.say(conversation, "ננסה שוב?")
    assert "create_booking" in chat.tools()


async def test_no_token_code_or_secret_reaches_a_log_line_or_an_audit_row(
    google: Google, caplog: pytest.LogCaptureFixture
) -> None:
    """Criterion 2, through connect, a booking, a refused token, a check and a
    disconnect."""
    caplog.set_level("DEBUG")
    url = await google.start()
    back = parse_qs(urlsplit(google.fake.authorize(url)).query)
    code, state = back["code"][0], back["state"][0]
    await google.google.finish_connect(google.scope(), state=state, code=code)
    token = google.refresh_token()
    google.google.tokens.drop(connection_id(google))
    assert (await booking(google)).outcome == "booked"
    assert google.fake.events  # a phone went to Google; no log or audit row has it
    google.fake.fail("refresh", "invalid_grant")
    await google.google.check(google.scope(), google.business)
    await google.google.disconnect(google.scope(), google.business)
    secrets = [
        CLIENT_SECRET,
        code,
        state,
        token,
        *google.fake._access,
        "050-123-4567",
        "+972501234567",
        PHONE_WRITTEN,
    ]
    shown = caplog.text + " ".join(
        google.target.sql("select payload::text from public.audit_events")
    )
    assert [s for s in secrets if s in shown] == []
    assert "calendar connection needs reconnect" in caplog.text  # it did log
