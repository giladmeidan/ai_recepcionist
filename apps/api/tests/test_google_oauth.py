"""Google's OAuth for the calendar connection (T303, ADR-034), against the fake Google:
the authorization address, the code exchange with PKCE, the refresh, the revoke, the
refusals by code, and that no secret reaches an error or a log line (criterion 2)."""

import logging
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from aibos_api.modules.integrations.fake_google import (
    FAKE_CODE_PREFIX,
    FakeGoogle,
    callback_for,
)
from aibos_api.modules.integrations.google_oauth import (
    AUTHORIZATION_ENDPOINT,
    SCOPE_EVENTS_OWNED,
    SCOPE_FREEBUSY,
    GoogleOAuth,
    GoogleOAuthError,
    OAuthClient,
    OAuthCode,
    code_challenge,
    new_state,
    new_verifier,
    state_hash,
)
from pydantic import SecretStr

pytestmark = pytest.mark.anyio

NOW = datetime(2027, 6, 1, 7, 0, tzinfo=UTC)
CLIENT_SECRET = "client-secret-sentinel-7c1e"
REDIRECT = "http://127.0.0.1:3000/auth/google-calendar"


def oauth_for(fake: FakeGoogle, secret: str = CLIENT_SECRET) -> GoogleOAuth:
    return GoogleOAuth(
        fake.client(),
        OAuthClient("client-id-1", SecretStr(secret), REDIRECT),
        clock=lambda: NOW,
    )


def query(url: str) -> dict[str, list[str]]:
    return parse_qs(urlsplit(url).query)


def connect(
    fake: FakeGoogle, oauth: GoogleOAuth, grant: str = "full"
) -> tuple[str, str]:
    """The browser's round trip: (code, verifier)."""
    state, verifier = new_state(), new_verifier()
    url = oauth.authorization_url(state=state, challenge=code_challenge(verifier))
    back = query(fake.authorize(url, grant=grant))
    assert back["state"] == [state]
    return back["code"][0], verifier


def test_the_authorization_address_asks_for_exactly_what_adr_034_says() -> None:
    fake = FakeGoogle()
    oauth = oauth_for(fake)
    state, verifier = new_state(), new_verifier()
    url = oauth.authorization_url(state=state, challenge=code_challenge(verifier))
    assert url.startswith(AUTHORIZATION_ENDPOINT + "?")
    assert query(url) == {
        "client_id": ["client-id-1"],
        "redirect_uri": [REDIRECT],
        "response_type": ["code"],
        "scope": [f"{SCOPE_FREEBUSY} {SCOPE_EVENTS_OWNED} openid email"],
        "access_type": ["offline"],
        "prompt": ["consent"],
        "state": [state],
        "code_challenge": [code_challenge(verifier)],
        "code_challenge_method": ["S256"],
    }
    assert 43 <= len(verifier) <= 128 and len(state_hash(state)) == 32
    assert CLIENT_SECRET not in url and verifier not in url
    # The fake's page accepts it (it checks the same list).
    fake.authorize(url)
    assert fake.problems == []


async def test_the_fake_authorization_endpoint_redirects_to_the_callback() -> None:
    fake = FakeGoogle()
    oauth = oauth_for(fake)
    state, verifier = new_state(), new_verifier()
    url = oauth.authorization_url(state=state, challenge=code_challenge(verifier))
    async with fake.client() as client:
        answer = await client.get(url)
    assert answer.status_code == 302
    location = answer.headers["location"]
    assert location.startswith(REDIRECT + "?")
    assert query(location) == {
        "code": [FAKE_CODE_PREFIX + code_challenge(verifier)],
        "state": [state],
    }
    assert location == callback_for(url)


async def test_the_code_exchange_gives_a_refresh_token_both_scopes_and_an_email() -> (
    None
):
    fake = FakeGoogle(email="owner.test@example.com")
    oauth = oauth_for(fake)
    code, verifier = connect(fake, oauth)
    grant = await oauth.exchange(code, verifier)
    assert grant.refresh_token is not None
    assert {SCOPE_FREEBUSY, SCOPE_EVENTS_OWNED} <= grant.scopes
    assert grant.email == "owner.test@example.com"
    assert grant.access.expires_at == NOW + timedelta(seconds=3600 - 60)


async def test_granular_consent_and_a_missing_refresh_token_are_what_google_said() -> (
    None
):
    fake = FakeGoogle()
    oauth = oauth_for(fake)
    partial = await oauth.exchange(*connect(fake, oauth, "partial"))
    assert SCOPE_FREEBUSY in partial.scopes
    assert SCOPE_EVENTS_OWNED not in partial.scopes
    none = await oauth.exchange(*connect(fake, oauth, "norefresh"))
    assert none.refresh_token is None


async def test_a_code_is_single_use_and_bound_to_its_verifier() -> None:
    fake = FakeGoogle()
    oauth = oauth_for(fake)
    code, verifier = connect(fake, oauth)
    with pytest.raises(GoogleOAuthError) as wrong:
        await oauth.exchange(code, new_verifier())
    assert wrong.value.code is OAuthCode.INVALID_GRANT
    await oauth.exchange(code, verifier)
    with pytest.raises(GoogleOAuthError) as again:
        await oauth.exchange(code, verifier)
    assert again.value.code is OAuthCode.INVALID_GRANT


@pytest.mark.parametrize(
    ("kind", "code"),
    [
        ("server_error", OAuthCode.UNAVAILABLE),
        ("timeout", OAuthCode.UNAVAILABLE),
        ("invalid_grant", OAuthCode.INVALID_GRANT),
        ("unauthorized", OAuthCode.REFUSED),
    ],
)
async def test_the_token_endpoint_failing_is_a_code(kind: str, code: OAuthCode) -> None:
    fake = FakeGoogle()
    oauth = oauth_for(fake)
    pair = connect(fake, oauth)
    fake.fail("token", kind)
    with pytest.raises(GoogleOAuthError) as error:
        await oauth.exchange(*pair)
    assert error.value.code is code


async def test_a_refresh_works_until_the_token_is_revoked() -> None:
    fake = FakeGoogle()
    oauth = oauth_for(fake)
    grant = await oauth.exchange(*connect(fake, oauth))
    assert grant.refresh_token is not None
    fresh = await oauth.refresh(grant.refresh_token)
    assert fresh.token.get_secret_value() != grant.access.token.get_secret_value()
    assert await oauth.revoke(grant.refresh_token) is True
    with pytest.raises(GoogleOAuthError) as error:
        await oauth.refresh(grant.refresh_token)
    assert error.value.code is OAuthCode.INVALID_GRANT
    fake.fail("revoke", "server_error")
    assert await oauth.revoke(grant.refresh_token) is False
    fake.fail("revoke", "timeout")
    assert await oauth.revoke(grant.refresh_token) is False


async def test_no_secret_reaches_an_error_a_repr_or_a_log_line(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Criterion 2: the client secret, the code, the verifier and every token travel in
    bodies only; errors carry their code; the values print as `**********`."""
    caplog.set_level(logging.DEBUG)
    fake = FakeGoogle()
    oauth = oauth_for(fake)
    code, verifier = connect(fake, oauth)
    grant = await oauth.exchange(code, verifier)
    assert grant.refresh_token is not None
    access = await oauth.refresh(grant.refresh_token)
    fake.fail("refresh", "invalid_grant")
    with pytest.raises(GoogleOAuthError) as error:
        await oauth.refresh(grant.refresh_token)
    await oauth.revoke(grant.refresh_token)
    secrets = [
        CLIENT_SECRET,
        code,
        verifier,
        grant.refresh_token.get_secret_value(),
        grant.access.token.get_secret_value(),
        access.token.get_secret_value(),
    ]
    shown = " ".join(
        [caplog.text, str(error.value), repr(error.value), repr(grant), repr(access)]
    )
    assert [s for s in secrets if s in shown] == []
    assert str(error.value) == "invalid_grant"


def test_an_unreadable_id_token_is_no_address() -> None:
    from aibos_api.modules.integrations.google_oauth import _email

    assert _email("not-a-jwt") is None
    assert _email(None) is None


async def test_an_answer_that_is_not_json_is_unavailable() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>")

    oauth = GoogleOAuth(
        httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        OAuthClient("id", SecretStr("secret"), REDIRECT),
        clock=lambda: NOW,
    )
    with pytest.raises(GoogleOAuthError) as error:
        await oauth.refresh(SecretStr("fakerefresh.x"))
    assert error.value.code is OAuthCode.UNAVAILABLE


async def test_a_revoke_ends_the_access_tokens_and_a_revoked_token_is_refused() -> None:
    """Review m5: as Google, revoking a refresh token ends the access tokens issued with
    it, and revoking a token Google does not know (or no longer) answers 400."""
    fake = FakeGoogle()
    oauth = oauth_for(fake)
    grant = await oauth.exchange(*connect(fake, oauth))
    assert grant.refresh_token is not None
    fresh = await oauth.refresh(grant.refresh_token)

    async def free_busy(token: SecretStr) -> int:
        answer = await fake.client().post(
            "https://www.googleapis.com/calendar/v3/freeBusy",
            headers={"authorization": f"Bearer {token.get_secret_value()}"},
            json={
                "timeMin": "2027-06-01T10:00:00+03:00",
                "timeMax": "2027-06-01T11:00:00+03:00",
                "timeZone": "Asia/Jerusalem",
                "items": [{"id": "primary"}],
            },
        )
        return answer.status_code

    assert await free_busy(grant.access.token) == 200
    assert await oauth.revoke(grant.refresh_token) is True
    assert await free_busy(grant.access.token) == 401
    assert await free_busy(fresh.token) == 401
    assert await oauth.revoke(grant.refresh_token) is False  # already revoked
    assert await oauth.revoke(SecretStr("not-a-token-google-gave")) is False


async def test_each_calendar_scope_can_be_the_one_left_out() -> None:
    """Review m6: granular consent may leave out either calendar scope."""
    fake = FakeGoogle()
    oauth = oauth_for(fake)
    no_freebusy = await oauth.exchange(*connect(fake, oauth, "partial_freebusy"))
    assert SCOPE_FREEBUSY not in no_freebusy.scopes
    assert SCOPE_EVENTS_OWNED in no_freebusy.scopes


async def test_the_fake_refuses_a_redirect_uri_that_is_not_the_configured_one() -> None:
    """Review m6: as Google, the exchange names the registered `redirect_uri`."""
    fake = FakeGoogle(redirect_uri="http://127.0.0.1:3000/elsewhere")
    oauth = oauth_for(fake)
    with pytest.raises(GoogleOAuthError) as refused:
        await oauth.exchange(*connect(fake, oauth))
    assert refused.value.code is OAuthCode.REFUSED
    right = FakeGoogle(redirect_uri=REDIRECT)
    oauth = oauth_for(right)
    assert (await oauth.exchange(*connect(right, oauth))).refresh_token is not None
