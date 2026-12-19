# ruff: noqa: F811 - the fixtures of the files imported from are imported by name
"""Connecting the business's own WhatsApp number through the routes, on a throwaway
database that holds T318's migration, against the fake Graph (T318 step 4; brief
criteria 1 to 3).

What is pinned: a connect proves the number and the token with Meta before it writes
anything and leaves one connection and one sealed row; each refusal answers its code and
writes nothing; an operator, a viewer and a stranger are refused by the service; a check
stores each code (`unavailable` changes nothing), a reconnect re-seals, and after
"ניתוק" no sealed row remains and a signed webhook for the number is answered and stores
nothing, until the number is connected again; no transaction is open while Meta is
asked; and the token is in no answer, OpenAPI response, log line, audit row or job
payload. The database's own refusals of an operator's or a viewer's direct INSERT and
UPDATE, and what they can read, are the isolation matrix's
(`test_only_an_owner_or_an_administrator_writes_a_whatsapp_connection`)."""

import asyncio
import logging
import os
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from aibos_api.app import create_app
from aibos_api.core.credentials import (
    CredentialBinding,
    CredentialKeyring,
    CredentialUnreadable,
    SealedCredential,
)
from aibos_api.core.db import create_engine, create_session_factory
from aibos_api.core.jobs.procrastinate_adapter import ProcrastinateJobQueue
from aibos_api.modules.channels import (
    CHANNEL_JOBS,
    WHATSAPP_TOKEN_PURPOSE,
    Customer,
    PayloadBuilder,
)
from aibos_api.modules.channels.door import DatabaseDoor
from aibos_api.modules.channels.fake_graph import FakeGraph
from aibos_api.modules.channels.whatsapp_connect import WhatsappConnections

from tests.integration.test_businesses import (
    AuthUser,
    AuthUsers,
    Seed,
    Target,
    bearer,
    seed,
    worker_engine,
)
from tests.integration.test_channel_tables import built, throwaway  # noqa: F401
from tests.integration.test_whatsapp_webhook import SECRET, webhook_settings
from tests.support.throwaway_db import JobPrincipal

pytestmark = pytest.mark.anyio

NUMBER = "104000000000001"  # a Meta number id: digits, so the connection is real
OTHER_NUMBER = "104000000000002"
TOKEN = "EAAB-connect-token-sentinel-4c1d9a"
NEW_TOKEN = "EAAB-connect-token-sentinel-new-77b0"
OTHER_TOKEN = "EAAB-connect-token-sentinel-other-31ef"
KEY = os.urandom(32)
KEYRING = CredentialKeyring((("t1", KEY),))
PATH = "/v1/webhooks/whatsapp"
NOW = datetime(2026, 12, 17, 12, 0, 0, tzinfo=UTC)
Json = dict[str, Any]


class Rig:
    """The app on the throwaway database with the fake Graph and a real webhook door:
    user A owns business `business`, user B owns `other`."""

    def __init__(
        self,
        app: Any,
        http: httpx.AsyncClient,
        target: Target,
        users: AuthUsers,
        principal: JobPrincipal,
    ) -> None:
        self.app, self.http, self.target = app, http, target
        self.a, self.b = users
        self.principal = principal
        self.business, self.other = seed(
            target, Seed(self.a.id, "A"), Seed(self.b.id, "B")
        )
        self.graph = FakeGraph()
        self.graph.add_number(
            NUMBER, TOKEN, display_phone_number="15550001111", verified_name="Dana"
        )
        self.graph.add_number(OTHER_NUMBER, OTHER_TOKEN)
        self.use(KEYRING)

    def use(self, keyring: CredentialKeyring) -> None:
        self.app.state.whatsapp = WhatsappConnections(
            self.graph.client(),
            keyring=keyring,
            version="v25.0",
            deadline_seconds=2.0,
            connect_seconds=1.0,
        )

    def member(
        self, user: AuthUser, role: str, business: uuid.UUID | None = None
    ) -> None:
        self.target.sql(
            "insert into public.business_members (business_id, user_id, role) values "
            f"('{business or self.business}', '{user.id}', '{role}') "
            "on conflict (business_id, user_id) do update set role = excluded.role"
        )

    async def call(
        self,
        method: str,
        path: str = "",
        body: Json | None = None,
        *,
        user: AuthUser | None = None,
        business: uuid.UUID | None = None,
    ) -> httpx.Response:
        return await self.http.request(
            method,
            f"/v1/businesses/{business or self.business}/channels/whatsapp{path}",
            json=body,
            headers=bearer(user or self.a),
        )

    async def connect(
        self,
        number: str = NUMBER,
        token: str = TOKEN,
        *,
        user: AuthUser | None = None,
        business: uuid.UUID | None = None,
    ) -> httpx.Response:
        return await self.call(
            "POST",
            "/connect",
            {"phone_number_id": number, "access_token": token},
            user=user,
            business=business,
        )

    def rows(self, sql: str) -> list[str]:
        return self.target.sql(sql)

    def number(self, sql: str) -> int:
        return int(self.rows(sql)[0])

    def connections(self, business: uuid.UUID | None = None) -> int:
        return self.number(
            "select count(*) from public.channel_connections where business_id = "
            f"'{business or self.business}'"
        )

    def sealed(self, business: uuid.UUID | None = None) -> list[str]:
        return self.rows(
            "select connection_id, key_id, encode(nonce, 'hex'), "
            "encode(ciphertext, 'hex') from public.channel_credentials where "
            f"business_id = '{business or self.business}'"
        )

    def audits(self) -> list[str]:
        return self.rows(
            "select action || ' ' || payload::text from public.audit_events "
            "where action like 'channel.%' order by created_at, id"
        )

    def everything(self) -> tuple[int, int, int]:
        """What a refused call must leave as it was: connections, sealed rows, audit
        events."""
        return (
            self.number("select count(*) from public.channel_connections"),
            self.number("select count(*) from public.channel_credentials"),
            self.number("select count(*) from public.audit_events"),
        )

    def row(self) -> list[str]:
        return self.rows(
            "select status, provider_account_id, display_phone_number, verified_name, "
            "last_check_code, last_checked_at is not null from "
            f"public.channel_connections where business_id = '{self.business}' "
            "and not simulated"
        )


@pytest.fixture
async def rig(
    throwaway: Target, auth_users: AuthUsers, built: tuple[str, JobPrincipal]
) -> AsyncIterator[Rig]:
    throwaway.sql("delete from procrastinate.procrastinate_jobs")
    engine = create_engine(throwaway.settings)  # the API login: the user routes
    door_engine = worker_engine(throwaway.settings, built[0], built[1])  # T043
    queue = ProcrastinateJobQueue(throwaway.settings, CHANNEL_JOBS)
    door = DatabaseDoor(door_engine, job_role=built[1].role)
    app = create_app(
        webhook_settings(throwaway.settings), jobs=queue, webhook_door=door
    )
    app.state.session_factory = create_session_factory(engine)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as http:
            yield Rig(app, http, throwaway, auth_users, built[1])
    finally:
        await door_engine.dispose()
        await engine.dispose()


def holds_no_token(*texts: str) -> None:
    for token in (TOKEN, NEW_TOKEN, OTHER_TOKEN):
        for value in texts:
            assert token not in value


def nowhere_in_the_database(rig: Rig) -> None:
    """No row of any table that can hold text has the token in it."""
    for table in (
        "public.channel_connections",
        "public.audit_events",
        "procrastinate.procrastinate_jobs",
        "public.channel_messages",
    ):
        for token in (TOKEN, NEW_TOKEN, OTHER_TOKEN):
            assert (
                rig.number(
                    f"select count(*) from {table} t where t::text like '%{token}%'"
                )
                == 0
            ), table


# --- criterion 1: connect -------------------------------------------------------


async def test_a_connect_meta_accepts_keeps_one_connection_and_one_sealed_token(
    rig: Rig, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)

    answer = await rig.connect()

    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["outcome"] == "connected"
    shown = body["whatsapp"]
    assert shown["status"] == "connected"
    assert shown["phone_number_id"] == NUMBER
    assert shown["display_phone_number"] == "15550001111"
    assert shown["verified_name"] == "Dana"
    assert shown["last_check_code"] == "ok" and shown["last_checked_at"]
    assert set(shown) == {
        "id",
        "status",
        "phone_number_id",
        "display_phone_number",
        "verified_name",
        "last_checked_at",
        "last_check_code",
    }
    assert rig.row() == ["active|" + NUMBER + "|15550001111|Dana|ok|t"]
    (sealed,) = rig.sealed()
    connection, key_id, nonce, ciphertext = sealed.split("|")
    assert connection == shown["id"]
    assert rig.audits() == [
        (
            "channel.connected "
            '{"channel": "whatsapp", "reconnect": false, "simulated": false}'
        )
    ]
    # Meta was asked once, with this token, about this number.
    assert rig.graph.calls == ["read"]
    # The sealed row opens only for its own business, connection and purpose.
    sealed_value = SealedCredential(
        key_id, bytes.fromhex(nonce), bytes.fromhex(ciphertext)
    )
    own = CredentialBinding(rig.business, uuid.UUID(connection), WHATSAPP_TOKEN_PURPOSE)
    assert KEYRING.open(own, sealed_value).get_secret_value() == TOKEN
    for moved in (
        CredentialBinding(rig.other, uuid.UUID(connection), WHATSAPP_TOKEN_PURPOSE),
        CredentialBinding(rig.business, uuid.uuid4(), WHATSAPP_TOKEN_PURPOSE),
        CredentialBinding(
            rig.business, uuid.UUID(connection), "google_calendar.refresh_token"
        ),
    ):
        with pytest.raises(CredentialUnreadable):
            KEYRING.open(moved, sealed_value)
    # The token is in no answer, log line, audit row or job payload.
    holds_no_token(answer.text, caplog.text, *rig.audits())
    nowhere_in_the_database(rig)
    card = await rig.call("GET")
    holds_no_token(card.text)


async def test_no_openapi_response_has_a_token_field(rig: Rig) -> None:
    schema = rig.app.openapi()
    responses = {
        name
        for name in schema["components"]["schemas"]
        if name
        in {
            "WhatsappConnectResult",
            "WhatsappCheckResult",
            "WhatsappView",
            "WhatsappNumberCard",
        }
    }
    assert responses == {
        "WhatsappConnectResult",
        "WhatsappCheckResult",
        "WhatsappView",
        "WhatsappNumberCard",
    }
    for name in responses:
        fields = schema["components"]["schemas"][name]["properties"]
        assert not [f for f in fields if "token" in f or "secret" in f], name
    request = schema["components"]["schemas"]["WhatsappConnectRequest"]["properties"]
    assert request["access_token"]["writeOnly"] is True


async def test_no_database_transaction_is_open_while_meta_is_asked(rig: Rig) -> None:
    seen: list[int] = []

    async def while_asked(operation: str) -> None:
        seen.append(
            await asyncio.to_thread(
                lambda: rig.number(
                    "select count(*) from pg_stat_activity where datname = "
                    f"'{rig.target.database}' and state like 'idle in transaction%'"
                )
            )
        )

    rig.graph.before = while_asked
    assert (await rig.connect()).json()["outcome"] == "connected"
    assert (await rig.call("POST", "/check")).json()["code"] == "ok"
    assert seen == [0, 0]


# --- criterion 2: every refusal --------------------------------------------------


@pytest.mark.parametrize(
    ("number", "token", "script", "outcome"),
    [
        (NUMBER, OTHER_TOKEN, None, "number_not_found"),  # a token for another number
        (NUMBER, "EAAB-not-a-token", None, "token_refused"),  # code 190
        (NUMBER, TOKEN, "permission", "token_refused"),  # code 10
        ("999", TOKEN, None, "number_not_found"),  # a number nobody has
        (NUMBER, TOKEN, "timeout", "unavailable"),
        (NUMBER, TOKEN, "server_error", "unavailable"),
        (NUMBER, TOKEN, "bad_gateway", "unavailable"),
        (NUMBER, TOKEN, "unreadable_200", "unavailable"),
        (NUMBER, TOKEN, "connect_error", "unavailable"),
    ],
)
async def test_a_refused_connect_answers_its_code_and_writes_nothing(
    rig: Rig, number: str, token: str, script: str | None, outcome: str
) -> None:
    before = rig.everything()
    if script:
        rig.graph.fail("read", script)

    answer = await rig.connect(number, token)

    assert answer.status_code == 200, answer.text
    assert answer.json() == {"outcome": outcome, "whatsapp": None}
    assert rig.everything() == before
    holds_no_token(answer.text, *rig.audits())


async def test_with_no_credentials_key_a_connect_is_not_set_up_and_asks_nobody(
    rig: Rig,
) -> None:
    rig.use(CredentialKeyring(()))
    before = rig.everything()

    answer = await rig.connect()

    assert answer.json() == {"outcome": "not_set_up", "whatsapp": None}
    assert rig.everything() == before
    assert rig.graph.calls == []
    card = (await rig.call("GET")).json()
    assert card["configured"] is False and card["whatsapp"] is None


async def test_a_second_number_is_refused_before_meta_is_asked(rig: Rig) -> None:
    assert (await rig.connect()).json()["outcome"] == "connected"
    before, asked = rig.everything(), len(rig.graph.calls)

    answer = await rig.connect(OTHER_NUMBER, OTHER_TOKEN)

    assert answer.json() == {"outcome": "second_number", "whatsapp": None}
    assert rig.everything() == before
    assert len(rig.graph.calls) == asked


async def test_a_number_another_business_holds_is_taken(rig: Rig) -> None:
    rig.member(rig.b, "owner", rig.other)
    assert (await rig.connect(user=rig.b, business=rig.other)).json()[
        "outcome"
    ] == "connected"
    before = rig.everything()

    answer = await rig.connect()

    assert answer.json() == {"outcome": "number_taken", "whatsapp": None}
    assert rig.everything() == before
    assert rig.connections() == 0


async def test_a_number_another_business_disconnected_can_be_connected_by_this_one(
    rig: Rig,
) -> None:
    """R3: a `disabled` row holds the number from nobody. The connect still needs
    Meta's proof for that number, and the webhook's lookup still finds one business."""
    assert (await rig.connect(user=rig.b, business=rig.other)).json()[
        "outcome"
    ] == "connected"
    assert (await rig.call("DELETE", user=rig.b, business=rig.other)).status_code == 204

    answer = await rig.connect()

    assert answer.json()["outcome"] == "connected"
    assert rig.connections() == 1
    assert rig.rows(
        "select business_id from private.channel_connection_for_webhook("
        f"'whatsapp_cloud', '{NUMBER}')"
    ) == [str(rig.business)]
    # The first business's old row is still its own, disabled; taking it back while the
    # other holds the number is refused, and nothing changes.
    before = rig.everything()
    back = await rig.connect(user=rig.b, business=rig.other)
    assert back.json() == {"outcome": "number_taken", "whatsapp": None}
    assert rig.everything() == before
    assert rig.rows(
        "select status from public.channel_connections where business_id = "
        f"'{rig.other}'"
    ) == ["disabled"]


async def test_a_number_still_active_in_another_business_is_taken_not_free(
    rig: Rig,
) -> None:
    assert (await rig.connect(user=rig.b, business=rig.other)).json()[
        "outcome"
    ] == "connected"
    before = rig.everything()

    answer = await rig.connect()

    assert answer.json() == {"outcome": "number_taken", "whatsapp": None}
    assert rig.everything() == before


async def test_two_connects_at_once_leave_one_number(rig: Rig) -> None:
    first, second = await asyncio.gather(
        rig.connect(NUMBER, TOKEN), rig.connect(OTHER_NUMBER, OTHER_TOKEN)
    )

    assert sorted([first.json()["outcome"], second.json()["outcome"]]) == [
        "connected",
        "second_number",
    ]
    assert (
        rig.number(
            "select count(*) from public.channel_connections where status = 'active' "
            f"and business_id = '{rig.business}'"
        )
        == 1
    )
    assert len(rig.sealed()) == 1


async def test_a_bad_request_is_a_422_that_does_not_echo_the_token(rig: Rig) -> None:
    for body in (
        {"phone_number_id": "12ab", "access_token": TOKEN},
        {"phone_number_id": NUMBER, "access_token": "has a space"},
        {"phone_number_id": NUMBER, "access_token": ""},
        {"phone_number_id": NUMBER, "access_token": TOKEN, "extra": 1},
        {"phone_number_id": NUMBER},
    ):
        answer = await rig.call("POST", "/connect", body)
        assert answer.status_code == 422, body
        assert TOKEN not in answer.text and "has a space" not in answer.text
    assert rig.connections() == 0


@pytest.mark.parametrize("role", ["operator", "viewer"])
async def test_an_operator_and_a_viewer_read_the_card_and_change_nothing(
    rig: Rig, role: str
) -> None:
    assert (await rig.connect()).json()["outcome"] == "connected"
    rig.member(rig.b, role)
    before, state = rig.everything(), rig.row()

    for method, path in (("POST", "/check"), ("DELETE", "")):
        assert (await rig.call(method, path, user=rig.b)).status_code == 403
    refused = await rig.connect(NUMBER, NEW_TOKEN, user=rig.b)
    assert refused.status_code == 403

    assert rig.everything() == before and rig.row() == state
    card = await rig.call("GET", user=rig.b)
    assert card.status_code == 200
    assert card.json()["whatsapp"]["phone_number_id"] == NUMBER
    holds_no_token(card.text)


async def test_an_administrator_may_connect_check_replace_and_disconnect(
    rig: Rig,
) -> None:
    """Q1: the brief says owner AND administrator act; the service's `WRITERS` is the
    only place that says so for the routes."""
    rig.member(rig.b, "administrator")
    first = await rig.connect(user=rig.b)
    assert first.json()["outcome"] == "connected", first.text
    assert (await rig.call("POST", "/check", user=rig.b)).json()["code"] == "ok"
    rig.graph.numbers[NUMBER].token = NEW_TOKEN
    again = await rig.connect(NUMBER, NEW_TOKEN, user=rig.b)
    assert again.json()["outcome"] == "reconnected"
    assert (await rig.call("DELETE", user=rig.b)).status_code == 204
    assert rig.row()[0].startswith("disabled")
    assert rig.sealed() == []


@pytest.mark.parametrize(
    "body",
    [
        {"phone_number_id": "1" * 33, "access_token": TOKEN},
        {"phone_number_id": NUMBER, "access_token": "A" * 4097},
    ],
)
async def test_an_oversized_number_id_or_token_is_a_422_that_asks_nobody(
    rig: Rig, body: Json
) -> None:
    asked = len(rig.graph.calls)
    before = rig.everything()

    answer = await rig.call("POST", "/connect", body)

    assert answer.status_code == 422
    assert "A" * 100 not in answer.text and TOKEN not in answer.text
    assert len(rig.graph.calls) == asked and rig.everything() == before


async def test_the_longest_allowed_token_and_number_id_are_taken_to_meta(
    rig: Rig,
) -> None:
    """The bounds are the edge: 4096 characters and 32 digits reach Meta (which, here,
    does not know them) instead of stopping at the door."""
    answer = await rig.call(
        "POST",
        "/connect",
        {"phone_number_id": "1" * 32, "access_token": "A" * 4096},
    )
    assert answer.status_code == 200
    assert answer.json()["outcome"] in {"number_not_found", "token_refused"}
    assert rig.connections() == 0


async def test_a_check_whose_sealed_row_is_gone_is_unreadable_and_asks_nobody(
    rig: Rig,
) -> None:
    await rig.connect()
    rig.rows("delete from public.channel_credentials")
    asked = len(rig.graph.calls)

    answer = await rig.call("POST", "/check")

    assert answer.json()["code"] == "unreadable"
    assert answer.json()["whatsapp"]["status"] == "needs_reconnect"
    assert len(rig.graph.calls) == asked


async def test_a_check_that_finds_the_number_disconnected_meanwhile_stores_nothing(
    rig: Rig,
) -> None:
    await rig.connect()

    async def disconnect_meanwhile(operation: str) -> None:
        await asyncio.to_thread(
            lambda: rig.rows(
                "update public.channel_connections set status = 'disabled'; "
                "delete from public.channel_credentials"
            )
        )

    rig.graph.before = disconnect_meanwhile
    before = rig.everything()

    answer = await rig.call("POST", "/check")

    assert answer.status_code == 404 and answer.json()["error"]["code"] == "not_found"
    assert rig.everything()[2] == before[2]  # no audit event
    assert rig.rows("select last_check_code from public.channel_connections") == ["ok"]


async def test_a_stranger_gets_404_on_every_route_and_changes_nothing(rig: Rig) -> None:
    assert (await rig.connect()).json()["outcome"] == "connected"
    before = rig.everything()

    for method, path in (("GET", ""), ("POST", "/check"), ("DELETE", "")):
        assert (await rig.call(method, path, user=rig.b)).status_code == 404
    assert (await rig.connect(NUMBER, NEW_TOKEN, user=rig.b)).status_code == 404

    assert rig.everything() == before
    assert rig.graph.calls == ["read"]  # nobody asked Meta for the stranger


async def test_a_call_without_a_sign_in_is_401(rig: Rig) -> None:
    answer = await rig.http.post(
        f"/v1/businesses/{rig.business}/channels/whatsapp/connect",
        json={"phone_number_id": NUMBER, "access_token": TOKEN},
    )
    assert answer.status_code == 401
    assert rig.connections() == 0


# --- criterion 3: check ---------------------------------------------------------


async def test_a_check_stores_ok_with_the_time_and_refreshes_what_meta_shows(
    rig: Rig,
) -> None:
    await rig.connect()
    rig.graph.numbers[NUMBER].display_phone_number = "15559998888"
    rig.rows(
        "update public.channel_connections set last_checked_at = '2026-01-01', "
        "last_check_code = 'ok'"
    )

    answer = await rig.call("POST", "/check")

    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["code"] == "ok"
    assert body["whatsapp"]["display_phone_number"] == "15559998888"
    assert body["whatsapp"]["last_checked_at"] > "2026-12"
    assert rig.rows("select last_check_code from public.channel_connections") == ["ok"]


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ("token", "token_refused"),
        ("number", "number_not_found"),
    ],
)
async def test_a_check_that_meta_refuses_stores_the_code_and_marks_reconnect_once(
    rig: Rig, change: str, code: str
) -> None:
    await rig.connect()
    if change == "token":
        rig.graph.numbers[NUMBER].token = "EAAB-rotated-by-the-owner-at-meta"
    else:
        del rig.graph.numbers[NUMBER]
        rig.graph.add_number("1", TOKEN)

    first = await rig.call("POST", "/check")
    second = await rig.call("POST", "/check")

    assert first.json()["code"] == code and second.json()["code"] == code
    assert first.json()["whatsapp"]["status"] == "needs_reconnect"
    assert rig.rows(
        "select status, last_check_code from public.channel_connections"
    ) == [f"active|{code}"]
    reconnect = [a for a in rig.audits() if a.startswith("channel.needs_reconnect")]
    assert reconnect == [
        f'channel.needs_reconnect {{"code": "{code}", "channel": "whatsapp"}}'
    ]
    # The next healthy check puts it right.
    rig.graph.numbers.pop("1", None)
    rig.graph.add_number(NUMBER, "EAAB-rotated-by-the-owner-at-meta")
    again = await rig.connect(NUMBER, "EAAB-rotated-by-the-owner-at-meta")
    assert again.json()["outcome"] == "reconnected"
    assert again.json()["whatsapp"]["status"] == "connected"


async def test_a_sealed_token_that_does_not_open_is_unreadable_and_asks_nobody(
    rig: Rig,
) -> None:
    await rig.connect()
    rig.use(CredentialKeyring((("t2", os.urandom(32)),)))  # another machine's key
    asked = len(rig.graph.calls)

    answer = await rig.call("POST", "/check")

    assert answer.json()["code"] == "unreadable"
    assert answer.json()["whatsapp"]["status"] == "needs_reconnect"
    assert len(rig.graph.calls) == asked
    assert rig.rows("select last_check_code from public.channel_connections") == [
        "unreadable"
    ]


@pytest.mark.parametrize("script", ["timeout", "server_error", "unreadable_200"])
async def test_a_check_meta_does_not_answer_changes_nothing(
    rig: Rig, script: str
) -> None:
    await rig.connect()
    rig.rows(
        "update public.channel_connections set last_checked_at = '2026-01-01', "
        "last_check_code = 'token_refused'"
    )
    before = (
        rig.row(),
        rig.everything(),
        rig.rows("select last_checked_at from public.channel_connections"),
    )
    rig.graph.fail("read", script)

    answer = await rig.call("POST", "/check")

    assert answer.status_code == 200
    assert answer.json()["code"] == "unavailable"
    assert answer.json()["whatsapp"]["last_check_code"] == "token_refused"
    assert (
        rig.row(),
        rig.everything(),
        rig.rows("select last_checked_at from public.channel_connections"),
    ) == before


async def test_a_check_with_no_connection_is_404_and_with_no_key_is_not_set_up(
    rig: Rig,
) -> None:
    assert (await rig.call("POST", "/check")).status_code == 404
    assert (await rig.call("DELETE")).status_code == 404
    rig.use(CredentialKeyring(()))
    answer = await rig.call("POST", "/check")
    assert answer.status_code == 503
    assert answer.json()["error"]["code"] == "unavailable"


# --- criterion 3: reconnect and disconnect --------------------------------------


async def test_a_reconnect_replaces_the_sealed_token_and_keeps_the_connection(
    rig: Rig,
) -> None:
    first = (await rig.connect()).json()["whatsapp"]
    rig.graph.numbers[NUMBER].token = NEW_TOKEN

    answer = await rig.connect(NUMBER, NEW_TOKEN)

    body = answer.json()
    assert body["outcome"] == "reconnected"
    assert body["whatsapp"]["id"] == first["id"]
    assert rig.connections() == 1
    ((connection, key_id, nonce, ciphertext),) = (r.split("|") for r in rig.sealed())
    own = CredentialBinding(rig.business, uuid.UUID(connection), WHATSAPP_TOKEN_PURPOSE)
    opened = KEYRING.open(
        own, SealedCredential(key_id, bytes.fromhex(nonce), bytes.fromhex(ciphertext))
    )
    assert opened.get_secret_value() == NEW_TOKEN
    assert [a.split(" ", 1)[0] for a in rig.audits()] == ["channel.connected"] * 2
    assert '"reconnect": true' in rig.audits()[1]
    holds_no_token(answer.text, *rig.audits())
    nowhere_in_the_database(rig)
    # A check now reads with the new token.
    assert (await rig.call("POST", "/check")).json()["code"] == "ok"


async def test_a_reconnect_the_proof_refuses_keeps_the_old_token(rig: Rig) -> None:
    await rig.connect()
    sealed = rig.sealed()

    answer = await rig.connect(NUMBER, NEW_TOKEN)  # Meta does not know this token

    assert answer.json()["outcome"] == "token_refused"
    assert rig.sealed() == sealed


async def test_after_a_disconnect_the_webhook_stores_nothing_till_connected_again(
    rig: Rig,
) -> None:
    connected = (await rig.connect()).json()["whatsapp"]
    sender = PayloadBuilder(
        SECRET, NUMBER, clock=lambda: NOW, customer=Customer("IL.1111", "972501234567")
    )
    kept = rig.number("select count(*) from public.channel_messages")

    gone = await rig.call("DELETE")

    assert gone.status_code == 204
    assert rig.row()[0].startswith("disabled|" + NUMBER)
    assert rig.sealed() == []
    assert rig.audits()[-1] == "channel.disconnected " + '{"channel": "whatsapp"}'
    card = (await rig.call("GET")).json()
    assert card["whatsapp"] is None
    # Meta's signed message for the number is answered and stored nowhere.
    delivery = sender.deliver(sender.text("שלום"))
    answer = await rig.http.post(PATH, content=delivery.body, headers=delivery.headers)
    assert answer.status_code == 200
    assert rig.number("select count(*) from public.channel_messages") == kept
    assert rig.number("select count(*) from procrastinate.procrastinate_jobs") == 0
    assert (await rig.call("POST", "/check")).status_code == 404
    assert (await rig.call("DELETE")).status_code == 404

    again = await rig.connect(NUMBER, TOKEN)

    assert again.json()["outcome"] == "connected"
    assert (
        again.json()["whatsapp"]["id"] == connected["id"]
    )  # the same row, active again
    assert rig.connections() == 1 and len(rig.sealed()) == 1
    assert rig.row() == ["active|" + NUMBER + "|15550001111|Dana|ok|t"]
    delivery = sender.deliver(sender.text("שלום", message_id="wamid.after"))
    answer = await rig.http.post(PATH, content=delivery.body, headers=delivery.headers)
    assert answer.status_code == 200
    assert rig.number("select count(*) from public.channel_messages") == kept + 1


async def test_a_disconnect_leaves_the_simulators_connection_and_the_card_shows_both(
    rig: Rig,
) -> None:
    rig.rows(
        "insert into public.channel_connections (business_id, channel, provider, "
        f"provider_account_id) values ('{rig.business}', 'whatsapp', 'whatsapp_cloud', "
        f"'sim.{rig.business}')"
    )
    assert (await rig.call("GET")).json()["whatsapp"] is None
    assert (await rig.call("GET")).json()["simulator"] is True

    assert (await rig.connect()).json()["outcome"] == "connected"
    card = (await rig.call("GET")).json()
    assert card["whatsapp"]["phone_number_id"] == NUMBER and card["simulator"] is True
    assert (await rig.call("DELETE")).status_code == 204

    assert (
        rig.number(
            "select count(*) from public.channel_connections where status = 'active' "
            f"and simulated and business_id = '{rig.business}'"
        )
        == 1
    )
    assert (await rig.call("GET")).json()["simulator"] is True
