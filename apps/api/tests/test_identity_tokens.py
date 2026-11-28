"""The access-token check (T007), criteria 3 to 11. Hermetic: no network, no `.env`.

Tokens are minted here from an EC P-256 key made with `cryptography`; the key source
is a fixed key set (the fake), so nothing is fetched. The unhappy paths run through
`GET /v1/me` on an app whose database cannot be reached: every refusal must happen
before a connection is taken.
"""

import asyncio
import base64
import json
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any, Self

import httpx
import jwt
import pytest
from aibos_api.core.settings import Settings
from aibos_api.modules.identity._jwt import (
    CLAIM_ALLOWLIST,
    LEEWAY_SECONDS,
    JwksKeySource,
    KeysUnavailable,
    TokenInvalid,
    TokenVerifier,
)
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from fastapi import FastAPI
from fastapi.testclient import TestClient

KID = "test-kid"
USER_ID = uuid.UUID("11111111-1111-4111-8111-111111111111")
OTHER_ID = uuid.UUID("22222222-2222-4222-8222-222222222222")
FIXED_MESSAGE = "Authentication is required."


@pytest.fixture(scope="module")
def signing_key() -> ec.EllipticCurvePrivateKey:
    return ec.generate_private_key(ec.SECP256R1())


@pytest.fixture(scope="module")
def other_key() -> ec.EllipticCurvePrivateKey:
    return ec.generate_private_key(ec.SECP256R1())


@dataclass
class FixedKeys:
    """The fake key source: a fixed set of public keys by `kid`, and a fetch counter."""

    keys: dict[str, Any]
    calls: int = 0
    delay: float = 0.0
    unavailable: bool = False
    seen: list[str] = field(default_factory=list)

    def signing_key(self, kid: str) -> Any:
        self.calls += 1
        self.seen.append(kid)
        if self.delay:
            time.sleep(self.delay)
        if self.unavailable:
            raise KeysUnavailable("test")
        try:
            return self.keys[kid]
        except KeyError:
            raise TokenInvalid("UnknownKeyId") from None


@pytest.fixture
def keys(signing_key: ec.EllipticCurvePrivateKey) -> FixedKeys:
    return FixedKeys({KID: signing_key.public_key()})


@pytest.fixture
def settings(make_settings: Callable[..., Settings]) -> Settings:
    return make_settings()


Mint = Callable[..., str]


@pytest.fixture
def mint(signing_key: ec.EllipticCurvePrivateKey, settings: Settings) -> Mint:
    """Mint a token. `claims` overrides the valid base (a `None` value drops the claim);
    `headers` overrides the header; `key` and `algorithm` change how it is signed."""

    def build(
        claims: dict[str, Any] | None = None,
        *,
        headers: dict[str, Any] | None = None,
        key: Any = None,
        algorithm: str = "ES256",
    ) -> str:
        now = int(time.time())
        payload: dict[str, Any] = {
            "iss": settings.supabase_issuer,
            "aud": "authenticated",
            "role": "authenticated",
            "sub": str(USER_ID),
            "iat": now,
            "exp": now + 3600,
            "email": "someone@example.com",
            "session_id": str(uuid.uuid4()),
            "aal": "aal1",
            "amr": [{"method": "password", "timestamp": now}],
            "is_anonymous": False,
            "app_metadata": {"provider": "email"},
            "user_metadata": {"note": "x"},
        }
        for name, value in (claims or {}).items():
            if value is None:
                payload.pop(name, None)
            else:
                payload[name] = value
        header: dict[str, Any] = {"kid": KID}
        for name, value in (headers or {}).items():
            if value is None:
                header.pop(name, None)
            else:
                header[name] = value
        return jwt.encode(
            payload,
            signing_key if key is None else key,
            algorithm=algorithm,
            headers=header,
        )

    return build


@pytest.fixture
def token_app(
    make_app: Callable[..., FastAPI], settings: Settings, keys: FixedKeys
) -> FastAPI:
    app = make_app()
    app.state.token_verifier = TokenVerifier(settings.supabase_issuer, keys)
    return app


@pytest.fixture
def client(token_app: FastAPI) -> Iterator[TestClient]:
    # The lifespan runs, so there is an engine for a database that cannot be reached:
    # a refusal that came after taking a connection would show up as 500 or 503.
    with TestClient(token_app, raise_server_exceptions=False) as running:
        yield running


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def assert_unauthenticated(response: httpx.Response) -> None:
    assert response.status_code == 401, response.text
    assert response.headers["www-authenticate"] == "Bearer"
    error = response.json()["error"]
    assert error["code"] == "unauthenticated"
    assert error["message"] == FIXED_MESSAGE


# --- criterion 3: the happy path ---------------------------------------------------


def test_token_a_valid_token_gives_the_user_id_and_only_allowlisted_claims(
    mint: Mint, keys: FixedKeys, settings: Settings
) -> None:
    verified = TokenVerifier(settings.supabase_issuer, keys).verify(
        mint({"user_metadata": {"blob": "x" * 9_000}})
    )
    assert verified.user_id == USER_ID
    assert "user_metadata" not in verified.claims
    assert set(verified.claims) <= set(CLAIM_ALLOWLIST)
    assert verified.claims["email"] == "someone@example.com"
    assert verified.claims["app_metadata"] == {"provider": "email"}


def test_token_claims_the_allowlist_has_no_user_editable_claim() -> None:
    assert "user_metadata" not in CLAIM_ALLOWLIST
    assert set(CLAIM_ALLOWLIST) == {
        "aud", "exp", "iat", "iss", "role", "email", "phone", "session_id", "aal",
        "amr", "is_anonymous", "app_metadata",
    }  # fmt: skip


def test_token_the_database_context_never_carries_user_metadata(
    token_app: FastAPI, mint: Mint
) -> None:
    session = _RecordingSession()
    token_app.state.session_factory = lambda: session
    with TestClient(token_app) as client:
        token_app.state.session_factory = lambda: session
        response = client.get(
            "/v1/me", headers=bearer(mint({"user_metadata": {"x": "y" * 9_000}}))
        )
    assert response.status_code == 200, response.text
    sent = json.loads(session.context_params["claims"])
    assert "user_metadata" not in sent
    assert sent["sub"] == str(USER_ID)
    assert sent["role"] == "authenticated"
    assert session.context_params["sub"] == str(USER_ID)


class _RecordingSession:
    """A stand-in `AsyncSession`: records the context statement, answers the read."""

    def __init__(self) -> None:
        self.context_params: dict[str, Any] = {}
        self.statements: list[str] = []

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None

    def begin(self) -> Self:
        return self

    async def execute(
        self, statement: Any, params: dict[str, Any] | None = None
    ) -> Any:
        sql = str(statement)
        self.statements.append(sql)
        if "set_config" in sql:
            self.context_params = dict(params or {})
            return SimpleNamespace()
        return SimpleNamespace(one=lambda: (USER_ID, "someone@example.com"))


# --- criteria 4 to 6: every refusal is a 401 with one fixed message -----------------


def _split(token: str) -> list[str]:
    return token.split(".")


def _b64(data: dict[str, Any]) -> str:
    raw = json.dumps(data, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _payload_of(token: str) -> dict[str, Any]:
    segment = _split(token)[1]
    decoded = base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))
    payload: dict[str, Any] = json.loads(decoded)
    return payload


def _edited(token: str, **changes: Any) -> str:
    """The payload changed after signing; the old signature is kept."""
    head, _, sig = _split(token)
    return ".".join([head, _b64({**_payload_of(token), **changes}), sig])


def _header_cases() -> list[tuple[str, dict[str, str]]]:
    return [
        ("no-header", {}),
        ("basic", {"Authorization": "Basic dXNlcjpwYXNz"}),
        ("token-scheme", {"Authorization": "Token abc.def.ghi"}),
        ("bearer-without-token", {"Authorization": "Bearer"}),
        ("bearer-empty-token", {"Authorization": "Bearer "}),
        ("bearer-two-tokens", {"Authorization": "Bearer abc.def.ghi jkl.mno.pqr"}),
        ("two-segments", {"Authorization": "Bearer abc.def"}),
        ("four-segments", {"Authorization": "Bearer a.b.c.d"}),
        ("not-base64url", {"Authorization": "Bearer ab c.d!f.ghi"}),
        ("empty-signature", {"Authorization": "Bearer abc.def."}),
        ("plain-string", {"Authorization": "Bearer not-a-token"}),
        ("too-long", {"Authorization": "Bearer " + "a" * 16_500 + ".b.c"}),
    ]


@pytest.mark.parametrize(
    "headers",
    [case[1] for case in _header_cases()],
    ids=[c[0] for c in _header_cases()],
)
def test_token_a_bad_header_shape_is_refused_with_the_fixed_401(
    client: TestClient, headers: dict[str, str]
) -> None:
    assert_unauthenticated(client.get("/v1/me", headers=headers))


def test_token_a_too_long_token_is_refused_before_any_key_lookup(
    client: TestClient, keys: FixedKeys, mint: Mint
) -> None:
    # A real, correctly signed token padded past 16 KiB: only its size is wrong.
    big = mint({"email": "a" * 20_000})
    assert len(big) > 16 * 1024
    assert_unauthenticated(client.get("/v1/me", headers=bearer(big)))
    assert keys.calls == 0


def _algorithm_cases(
    mint: Mint, other_key: ec.EllipticCurvePrivateKey
) -> dict[str, str]:
    p384 = ec.generate_private_key(ec.SECP384R1())
    rsa_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    hs_secret = "local-shared-secret-of-at-least-32-bytes!"
    return {
        "alg-none": mint(algorithm="none", key=""),
        "hs256-shared-secret": mint(algorithm="HS256", key=hs_secret),
        "es384": mint(algorithm="ES384", key=p384),
        "rs256": mint(algorithm="RS256", key=rsa_key),
        "other-key-with-the-known-kid": mint(key=other_key),
        "unknown-kid": mint(headers={"kid": "no-such-kid"}),
        "no-kid": mint(headers={"kid": None}),
        "empty-kid": mint(headers={"kid": ""}),
        # PyJWT will not encode a non-string `kid`, so this header is built by hand.
        "numeric-kid": ".".join(
            [_b64({"alg": "ES256", "kid": 7}), _b64({"sub": str(USER_ID)}), "c2ln"]
        ),
    }


def test_token_algorithm_and_key_cases_are_refused(
    client: TestClient, mint: Mint, other_key: ec.EllipticCurvePrivateKey
) -> None:
    cases = _algorithm_cases(mint, other_key)
    assert len(cases) == 9
    for name, token in cases.items():
        response = client.get("/v1/me", headers=bearer(token))
        assert response.status_code == 401, name
        assert response.json()["error"]["code"] == "unauthenticated", name
        assert response.json()["error"]["message"] == FIXED_MESSAGE, name
        assert response.headers["www-authenticate"] == "Bearer", name


def _claim_cases(mint: Mint) -> dict[str, str]:
    now = int(time.time())
    signed = mint()
    return {
        "expired": mint({"exp": now - LEEWAY_SECONDS - 5}),
        "nbf-in-the-future": mint({"nbf": now + LEEWAY_SECONDS + 5}),
        "iat-in-the-future": mint({"iat": now + LEEWAY_SECONDS + 5}),
        "no-exp": mint({"exp": None}),
        "no-sub": mint({"sub": None}),
        "no-aud": mint({"aud": None}),
        "no-iss": mint({"iss": None}),
        "no-iat": mint({"iat": None}),
        "aud-anon": mint({"aud": "anon"}),
        "aud-list-without-authenticated": mint({"aud": ["anon", "other"]}),
        "iss-other-host": mint({"iss": "http://127.0.0.2:54321/auth/v1"}),
        "iss-other-scheme": mint({"iss": "https://127.0.0.1:54321/auth/v1"}),
        "iss-trailing-slash": mint({"iss": "http://127.0.0.1:54321/auth/v1/"}),
        "role-anon": mint({"role": "anon"}),
        "role-privileged": mint({"role": "service" + "_role"}),
        "no-role": mint({"role": None}),
        "anonymous-user": mint({"is_anonymous": True}),
        "anonymous-flag-not-a-bool": mint({"is_anonymous": "true"}),
        "sub-not-a-uuid": mint({"sub": "not-a-uuid"}),
        "sub-with-braces": mint({"sub": "{" + str(USER_ID) + "}"}),
        "sub-is-a-number": mint({"sub": 12345}),
        "payload-edited-after-signing": _edited(signed, sub=str(OTHER_ID)),
    }


def test_token_claim_cases_are_refused(client: TestClient, mint: Mint) -> None:
    cases = _claim_cases(mint)
    assert len(cases) == 22
    for name, token in cases.items():
        response = client.get("/v1/me", headers=bearer(token))
        assert response.status_code == 401, name
        assert response.json()["error"]["code"] == "unauthenticated", name
        assert response.json()["error"]["message"] == FIXED_MESSAGE, name
        assert response.headers["www-authenticate"] == "Bearer", name


def test_token_one_second_inside_the_leeway_is_accepted_and_beyond_it_is_not(
    mint: Mint, keys: FixedKeys, settings: Settings
) -> None:
    verifier = TokenVerifier(settings.supabase_issuer, keys)
    now = int(time.time())
    assert verifier.verify(mint({"exp": now - (LEEWAY_SECONDS - 1)})).user_id == USER_ID
    # A fresh token whose `iat` looks a little in the future (the Docker VM's clock runs
    # ahead of the host's) is accepted.
    assert verifier.verify(mint({"iat": now + (LEEWAY_SECONDS - 1)})).user_id == USER_ID
    with pytest.raises(TokenInvalid, match="ExpiredSignatureError"):
        verifier.verify(mint({"exp": now - (LEEWAY_SECONDS + 2)}))
    with pytest.raises(TokenInvalid, match="ImmatureSignatureError"):
        verifier.verify(mint({"iat": now + (LEEWAY_SECONDS + 5)}))


def test_token_the_leeway_is_small() -> None:
    assert 0 < LEEWAY_SECONDS <= 30


def test_token_a_hs256_token_is_refused_even_when_signed_with_the_verifying_key_bytes(
    keys: FixedKeys, settings: Settings, mint: Mint
) -> None:
    # The algorithm-confusion attack: the attacker signs HS256 with a secret they know.
    token = mint(algorithm="HS256", key="x" * 40)
    with pytest.raises(TokenInvalid):
        TokenVerifier(settings.supabase_issuer, keys).verify(token)
    assert keys.calls == 0  # refused on the header, before any key was looked up


# --- criterion 7: refusals come before any database work ---------------------------


def test_token_every_refusal_is_a_401_while_the_database_is_unreachable(
    client: TestClient, mint: Mint, other_key: ec.EllipticCurvePrivateKey
) -> None:
    tokens = {**_algorithm_cases(mint, other_key), **_claim_cases(mint)}
    statuses = {
        name: client.get("/v1/me", headers=bearer(token)).status_code
        for name, token in tokens.items()
    }
    assert set(statuses.values()) == {401}, statuses
    # And a good token does reach the database, which cannot be reached: not a 401.
    assert client.get("/v1/me", headers=bearer(mint())).status_code in (500, 503)


# --- criterion 8: a slow key fetch never blocks the event loop ---------------------


@pytest.mark.anyio
async def test_token_a_slow_key_fetch_does_not_hold_up_another_request(
    token_app: FastAPI, keys: FixedKeys, mint: Mint
) -> None:
    keys.delay = 0.6
    token_app.state.session_factory = lambda: _RecordingSession()
    transport = httpx.ASGITransport(app=token_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as client:
        started = time.monotonic()
        finished: dict[str, float] = {}

        async def slow() -> None:
            await client.get("/v1/me", headers=bearer(mint()))
            finished["slow"] = time.monotonic() - started

        async def quick() -> None:
            await asyncio.sleep(0.05)  # let `slow` reach its key fetch first
            await client.get("/health")
            finished["quick"] = time.monotonic() - started

        await asyncio.gather(slow(), quick())
    assert finished["quick"] < 0.4, finished
    assert finished["slow"] >= 0.6, finished


# --- criterion 9: JWKS fetches are bounded -----------------------------------------


class _CountingFetch:
    """Stands in for `PyJWKClient.fetch_data`: counts fetches, serves one key set."""

    def __init__(self, jwk: dict[str, Any]) -> None:
        self.jwk = jwk
        self.calls = 0

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        counter = self

        def fetch_data(self: Any) -> Any:  # a plain function, so it binds as a method
            counter.calls += 1
            data = {"keys": [counter.jwk]}
            self.jwk_set_cache.put(data)
            self._last_successful_fetch = time.monotonic()
            return data

        monkeypatch.setattr(jwt.PyJWKClient, "fetch_data", fetch_data)


def _jwk_of(key: ec.EllipticCurvePrivateKey, kid: str) -> dict[str, Any]:
    raw = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(key.public_key()))
    return {**raw, "kid": kid, "use": "sig", "alg": "ES256"}


def test_token_unknown_kids_trigger_at_most_one_refetch_per_cooldown(
    monkeypatch: pytest.MonkeyPatch,
    signing_key: ec.EllipticCurvePrivateKey,
    mint: Mint,
    settings: Settings,
) -> None:
    fetch = _CountingFetch(_jwk_of(signing_key, KID))
    fetch.install(monkeypatch)
    verifier = TokenVerifier(
        settings.supabase_issuer, JwksKeySource("http://127.0.0.1:1/k")
    )
    assert verifier.verify(mint()).user_id == USER_ID  # the first call fetches the set
    assert fetch.calls == 1
    for _ in range(50):
        with pytest.raises(TokenInvalid):
            verifier.verify(mint(headers={"kid": uuid.uuid4().hex}))
    assert fetch.calls <= 2  # one extra at most, however many random kids arrive
    assert verifier.verify(mint()).user_id == USER_ID  # the real key is still served


def test_token_the_refetch_cooldown_is_at_least_30_seconds() -> None:
    assert JwksKeySource("http://127.0.0.1:1/k").cooldown_seconds >= 30


# --- criterion 10: Auth down is a 503, not a 401 -----------------------------------


def test_token_keys_that_cannot_be_fetched_give_503_within_5_seconds(
    make_app: Callable[..., FastAPI], settings: Settings, mint: Mint
) -> None:
    app = make_app()
    # Port 1 refuses connections: the real fetch code, with no cached key.
    app.state.token_verifier = TokenVerifier(
        settings.supabase_issuer, JwksKeySource("http://127.0.0.1:1/jwks.json")
    )
    with TestClient(app, raise_server_exceptions=False) as client:  # starts fine
        started = time.monotonic()
        response = client.get("/v1/me", headers=bearer(mint()))
        elapsed = time.monotonic() - started
        assert client.get("/health").status_code == 200  # `/health` is unaffected
    assert response.status_code == 503, response.text
    assert response.json()["error"]["code"] == "auth_unavailable"
    assert "www-authenticate" not in response.headers
    assert elapsed < 5


def test_token_a_failed_fetch_is_not_repeated_on_every_request(
    monkeypatch: pytest.MonkeyPatch, settings: Settings, mint: Mint
) -> None:
    calls = 0

    def failing(self: Any) -> Any:
        nonlocal calls
        calls += 1
        raise jwt.PyJWKClientConnectionError("down")

    monkeypatch.setattr(jwt.PyJWKClient, "fetch_data", failing)
    verifier = TokenVerifier(
        settings.supabase_issuer, JwksKeySource("http://127.0.0.1:1/k")
    )
    for _ in range(20):
        with pytest.raises(KeysUnavailable):
            verifier.verify(mint())
    assert calls == 1


def test_token_a_key_check_that_outlasts_the_deadline_is_a_503(
    token_app: FastAPI,
    keys: FixedKeys,
    mint: Mint,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from aibos_api.modules.identity import service

    monkeypatch.setattr(service, "VERIFY_DEADLINE_SECONDS", 0.2)
    keys.delay = 1.0
    with TestClient(token_app, raise_server_exceptions=False) as client:
        started = time.monotonic()
        response = client.get("/v1/me", headers=bearer(mint()))
        elapsed = time.monotonic() - started  # before the lifespan waits for the thread
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "auth_unavailable"
    assert elapsed < 0.9


def test_token_keys_unavailable_through_the_fixed_source_is_a_503(
    client: TestClient, keys: FixedKeys, mint: Mint
) -> None:
    keys.unavailable = True
    response = client.get("/v1/me", headers=bearer(mint()))
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "auth_unavailable"


# --- criterion 11: logs never hold the token, its parts or the email ----------------


def _all_text(lines: list[dict[str, object]]) -> str:
    return json.dumps(lines, ensure_ascii=False)


def test_token_logs_hold_nothing_of_the_token_or_the_email_on_success(
    token_app: FastAPI, mint: Mint, logged: Callable[[], list[dict[str, object]]]
) -> None:
    token = mint()
    session = _RecordingSession()
    with TestClient(token_app) as client:
        token_app.state.session_factory = lambda: session
        response = client.get("/v1/me", headers=bearer(token))
    assert response.status_code == 200
    text = _all_text(logged())
    assert text  # the access line is there
    _assert_no_secrets(text, token)


def _assert_no_secrets(text: str, token: str) -> None:
    for part in _split(token):
        assert part not in text
    assert token not in text
    assert "Bearer" not in text
    assert "someone@example.com" not in text


def test_token_logs_hold_nothing_of_the_token_on_each_kind_of_failure(
    client: TestClient,
    mint: Mint,
    other_key: ec.EllipticCurvePrivateKey,
    logged: Callable[[], list[dict[str, object]]],
) -> None:
    now = int(time.time())
    failures = {
        "ExpiredSignatureError": mint({"exp": now - LEEWAY_SECONDS - 60}),
        "InvalidSignatureError": mint(key=other_key),
        "UnknownKeyId": mint(headers={"kid": "no-such-kid"}),
    }
    for expected, token in failures.items():
        logged()  # drop what came before
        response = client.get("/v1/me", headers=bearer(token))
        assert response.status_code == 401
        lines = logged()
        _assert_no_secrets(_all_text(lines), token)
        rejected = [x for x in lines if x["logger"] == "aibos_api.identity"]
        assert len(rejected) == 1  # one line, the class name only
        assert rejected[0]["error"] == expected
        assert set(rejected[0]) <= {
            "ts",
            "level",
            "logger",
            "message",
            "request_id",
            "error",
        }
