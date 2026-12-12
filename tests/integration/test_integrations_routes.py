"""The "חיבורים" routes (T303 step 4) over HTTP, on a throwaway database and the fake
Google: the card, connect, the callback, check and disconnect, as each role reaches
them (criteria 2, 3, 4, 5, 10 and 12 through the API).

The service's own rules (every refusal, the sealed token, the reconnect, the calendar a
turn gets) are `test_google_booking.py`; here each route is shown to map them: the
outcome codes the web turns into notices, the statuses, and that no answer ever holds
a token, a code, a state, a ciphertext or the client secret.
"""

import json
import os
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from aibos_api.app import create_app
from aibos_api.core.credentials import CredentialKeyring
from aibos_api.core.db import create_engine, create_session_factory
from aibos_api.modules.integrations.connections import GoogleCalendars
from aibos_api.modules.integrations.fake_google import FakeGoogle
from aibos_api.modules.integrations.google_oauth import OAuthClient
from fastapi import FastAPI
from pydantic import SecretStr

from tests.integration.test_businesses import (
    AuthUser,
    AuthUsers,
    Seed,
    Target,
    bearer,
    seed,
    throwaway,
)
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["throwaway"]

pytestmark = pytest.mark.anyio

DB_PREFIX = "t303r_"
CLIENT_SECRET = "calendar-route-client-secret-sentinel-7c2d"
REDIRECT = "http://127.0.0.1:3000/auth/google-calendar"
EMAIL = "salon.test@example.com"
CALLBACK = "/v1/integrations/google-calendar/callback"
Json = dict[str, Any]
OPENAPI = Path(__file__).resolve().parents[2] / "packages/api-contracts/openapi.json"


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


class Api:
    """The app on the throwaway database with the fake Google, a business of user A
    (its owner) and one of user B, and what `postgres` sees."""

    def __init__(
        self, app: FastAPI, http: httpx.AsyncClient, target: Target, users: AuthUsers
    ) -> None:
        self.app, self.http, self.target = app, http, target
        self.a, self.b = users
        self.business, self.other = seed(
            target, Seed(self.a.id, "A"), Seed(self.b.id, "B")
        )
        self.fake = FakeGoogle(email=EMAIL)
        self.set_google(client=True)

    def set_google(self, *, client: bool, keys: bool = True) -> None:
        self.app.state.google = GoogleCalendars(
            http=self.fake.client(),
            oauth_client=OAuthClient("client-id", SecretStr(CLIENT_SECRET), REDIRECT)
            if client
            else None,
            keyring=CredentialKeyring((("t1", os.urandom(32)),) if keys else ()),
            clock=lambda: datetime.now(UTC),
        )

    def member(self, user: AuthUser, role: str) -> None:
        self.target.sql(
            "insert into public.business_members (business_id, user_id, role) values "
            f"('{self.business}', '{user.id}', '{role}') on conflict (business_id, "
            "user_id) do update set role = excluded.role"
        )

    async def call(
        self,
        method: str,
        path: str,
        body: Json | None = None,
        *,
        user: AuthUser | None = None,
        business: uuid.UUID | None = None,
        ok: int | None = None,
    ) -> httpx.Response:
        route = (
            path
            if path.startswith("/v1/integrations")
            else f"/v1/businesses/{business or self.business}/integrations{path}"
        )
        response = await self.http.request(
            method, route, json=body, headers=bearer(user or self.a)
        )
        assert ok is None or response.status_code == ok, response.text
        return response

    async def start(self, user: AuthUser | None = None, locale: str = "he") -> str:
        answer = await self.call(
            "POST", "/google-calendar/connect", {"locale": locale}, user=user, ok=200
        )
        url: str = answer.json()["authorization_url"]
        return url

    async def back(
        self, url: str, *, grant: str = "full", user: AuthUser | None = None
    ) -> httpx.Response:
        """Google's page (the fake's), then the web's post of what came back."""
        query = parse_qs(urlsplit(self.fake.authorize(url, grant=grant)).query)
        body = {name: values[0] for name, values in query.items()}
        return await self.call("POST", CALLBACK, body, user=user, ok=200)

    async def card(self, user: AuthUser | None = None) -> Json:
        body: Json = (await self.call("GET", "", user=user, ok=200)).json()
        return body

    def count(self, table: str) -> int:
        (value,) = self.target.sql(f"select count(*) from public.{table}")
        return int(value)

    def audits(self) -> list[str]:
        return self.target.sql(
            "select action from public.audit_events where action like 'integration.%' "
            "order by created_at, id"
        )


@pytest.fixture
async def api(throwaway: Target, auth_users: AuthUsers) -> AsyncIterator[Api]:
    app = create_app(throwaway.settings)
    engine = create_engine(throwaway.settings)
    app.state.session_factory = create_session_factory(engine)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as http:
            yield Api(app, http, throwaway, auth_users)
    finally:
        await engine.dispose()


def holds_no_secret(text: str, *secrets: str) -> None:
    for secret in (CLIENT_SECRET, "fakerefresh.", "fakeaccess.", "fakecode.", *secrets):
        assert secret not in text


# --- the card and connect (criterion 3) -----------------------------------------------


async def test_before_a_connect_the_card_says_configured_and_not_connected(
    api: Api,
) -> None:
    assert await api.card() == {"configured": True, "google_calendar": None}


async def test_a_connect_through_the_routes_lands_on_the_card_connected(
    api: Api,
) -> None:
    url = await api.start(locale="en")
    assert url.startswith("https://accounts.google.com/")
    query = parse_qs(urlsplit(url).query)
    state = query["state"][0]
    landed = await api.back(url)
    assert landed.json() == {
        "outcome": "connected",
        "business_id": str(api.business),
        "locale": "en",
    }
    holds_no_secret(landed.text, state, query["code_challenge"][0])
    card = await api.card()
    assert card["configured"] is True
    shown = card["google_calendar"]
    assert shown["status"] == "connected"
    assert shown["account_email"] == EMAIL
    assert shown["capabilities"] == ["check_availability", "create_booking"]
    assert shown["last_checked_at"] is None and shown["last_check_code"] is None
    assert set(shown) == {
        "status",
        "account_email",
        "capabilities",
        "connected_at",
        "last_checked_at",
        "last_check_code",
    }
    assert api.count("integration_credentials") == 1
    assert api.audits() == ["integration.connected"]
    # A second connect is a reconnect, and says so.
    again = await api.back(await api.start())
    assert again.json()["outcome"] == "reconnected"
    assert api.count("integration_credentials") == 1


# --- refusals (criterion 4) -----------------------------------------------------------


async def test_every_refused_callback_answers_its_code_and_stores_nothing(
    api: Api,
) -> None:
    api.member(api.b, "administrator")

    async def outcome(response: httpx.Response) -> Json:
        holds_no_secret(response.text)
        body: Json = response.json()
        return body

    assert await outcome(await api.back(await api.start(), grant="denied")) == {
        "outcome": "cancelled",
        "business_id": str(api.business),
        "locale": "he",
    }
    found = {
        "missing_scope": await api.back(await api.start(), grant="partial"),
        "no_refresh_token": await api.back(await api.start(), grant="norefresh"),
        # A forged link: another administrator opens the owner's state.
        "other_user": await api.back(await api.start(), user=api.b),
    }
    for code, response in found.items():
        assert (await outcome(response))["outcome"] == code
    url = await api.start()
    api.fake.fail("token", "server_error")
    assert (await outcome(await api.back(url)))["outcome"] == "token_failed"
    # The same callback again: the state was used.
    url = await api.start()
    query = parse_qs(urlsplit(api.fake.authorize(url, grant="denied")).query)
    body = {name: values[0] for name, values in query.items()}
    await api.call("POST", CALLBACK, body, ok=200)
    used = await api.call("POST", CALLBACK, body, ok=200)
    assert (await outcome(used))["outcome"] == "used"
    url = await api.start()
    api.target.sql(
        "update public.integration_connect_attempts set created_at = now() - "
        "interval '11 minutes', expires_at = now() - interval '1 minute'"
    )
    assert (await outcome(await api.back(url)))["outcome"] == "expired"
    unknown = await api.call("POST", CALLBACK, {"state": "x" * 43, "code": "c"}, ok=200)
    assert await outcome(unknown) == {
        "outcome": "unknown_state",
        "business_id": None,
        "locale": None,
    }
    assert api.count("integrations") == 0
    assert api.count("integration_credentials") == 0
    assert api.audits() == []


async def test_the_callback_needs_a_signed_in_user_and_a_bounded_body(
    api: Api,
) -> None:
    signed_out = await api.http.post(CALLBACK, json={"state": "s", "code": "c"})
    assert signed_out.status_code == 401
    for body in ({}, {"state": ""}, {"state": "s" * 257}, {"state": "s", "x": 1}):
        refused = await api.call("POST", CALLBACK, body)
        assert refused.status_code == 422
        holds_no_secret(refused.text, "s" * 257)


async def test_a_machine_that_is_not_set_up_says_so_and_stores_nothing(
    api: Api,
) -> None:
    for client, keys in ((False, True), (True, False)):
        api.set_google(client=client, keys=keys)
        assert await api.card() == {"configured": False, "google_calendar": None}
        refused = await api.call(
            "POST", "/google-calendar/connect", {"locale": "he"}, ok=503
        )
        assert refused.json()["error"]["code"] == "unavailable"
    assert api.count("integration_connect_attempts") == 0


# --- who may (criterion 5) ------------------------------------------------------------


async def test_operator_and_viewer_read_the_card_and_may_not_change_it(
    api: Api,
) -> None:
    await api.back(await api.start())
    for role in ("operator", "viewer"):
        api.member(api.b, role)
        card = await api.card(api.b)
        assert card["google_calendar"]["status"] == "connected"
        for method, path, body in (
            ("POST", "/google-calendar/connect", {"locale": "he"}),
            ("POST", "/google-calendar/check", None),
            ("DELETE", "/google-calendar", None),
        ):
            refused = await api.call(method, path, body, user=api.b, ok=403)
            assert refused.json()["error"]["code"] == "forbidden"
    assert api.count("integration_connect_attempts") == 0
    assert api.count("integrations") == 1


async def test_a_stranger_and_another_business_id_are_not_found(api: Api) -> None:
    for user, business in ((api.b, api.business), (api.a, api.other)):
        for method, path, body in (
            ("GET", "", None),
            ("POST", "/google-calendar/connect", {"locale": "he"}),
            ("POST", "/google-calendar/check", None),
            ("DELETE", "/google-calendar", None),
        ):
            await api.call(method, path, body, user=user, business=business, ok=404)
    assert api.count("integration_connect_attempts") == 0


# --- check (criterion 12) and disconnect (criterion 10) -------------------------------


async def test_the_check_updates_the_card_marks_reconnect_and_survives_google_down(
    api: Api,
) -> None:
    await api.call("POST", "/google-calendar/check", ok=404)  # nothing to check
    await api.back(await api.start())
    healthy = await api.call("POST", "/google-calendar/check", ok=200)
    assert healthy.json() == {"status": "connected", "code": "ok"}
    card = (await api.card())["google_calendar"]
    assert card["last_check_code"] == "ok" and card["last_checked_at"] is not None
    api.fake.fail("free_busy", "server_error", times=10)
    down = await api.call("POST", "/google-calendar/check", ok=200)
    assert down.json() == {"status": "connected", "code": "unavailable"}
    api.fake.fail("refresh", "invalid_grant")
    revoked = await api.call("POST", "/google-calendar/check", ok=200)
    assert revoked.json() == {"status": "needs_reconnect", "code": "invalid_grant"}
    assert (await api.card())["google_calendar"]["status"] == "needs_reconnect"
    assert api.audits() == ["integration.connected", "integration.needs_reconnect"]


async def test_disconnect_deletes_the_secret_even_when_the_revoke_fails(
    api: Api,
) -> None:
    await api.back(await api.start())
    gone = await api.call("DELETE", "/google-calendar", ok=200)
    assert gone.json() == {"revoked": True}
    assert (await api.card())["google_calendar"] is None
    assert api.count("integration_credentials") == 0
    await api.call("DELETE", "/google-calendar", ok=404)
    await api.back(await api.start())
    api.fake.fail("revoke", "server_error")
    failed = await api.call("DELETE", "/google-calendar", ok=200)
    assert failed.json() == {"revoked": False}
    assert api.count("integrations") == 0
    assert api.count("integration_credentials") == 0
    assert api.audits() == [
        "integration.connected",
        "integration.disconnected",
        "integration.connected",
        "integration.disconnected",
    ]


# --- the contract (criterion 2) -------------------------------------------------------

# A field of an answer may not be named for, or hold, any of these.
SECRET_FIELDS = {"state", "verifier", "code_verifier", "ciphertext", "nonce", "key_id"}
SECRET_WORDS = ("token", "secret", "key")


def test_no_answer_of_the_routes_has_a_field_for_a_secret() -> None:
    spec = _spec()
    answers: set[str] = set()
    for path, item in spec["paths"].items():
        if "integrations" not in path:
            continue
        for operation in item.values():
            for response in operation["responses"].values():
                for media in response.get("content", {}).values():
                    answers |= _fields(spec, media["schema"])
    assert {"authorization_url", "outcome", "account_email"} <= answers
    assert answers & SECRET_FIELDS == set()
    for field in answers:
        assert not any(word in field for word in SECRET_WORDS), field


def _spec() -> Json:
    with open(OPENAPI, encoding="utf-8") as file:
        spec: Json = json.load(file)
    return spec


def _fields(spec: Json, schema: Json, seen: set[str] | None = None) -> set[str]:
    seen = set() if seen is None else seen
    if "$ref" in schema:
        name = schema["$ref"].rsplit("/", 1)[-1]
        if name in seen:
            return set()
        seen.add(name)
        return _fields(spec, spec["components"]["schemas"][name], seen)
    found: set[str] = set(schema.get("properties", {}))
    for child in (
        *schema.get("properties", {}).values(),
        *schema.get("anyOf", []),
        *schema.get("allOf", []),
        *([schema["items"]] if "items" in schema else []),
    ):
        found |= _fields(spec, child, seen)
    return found
