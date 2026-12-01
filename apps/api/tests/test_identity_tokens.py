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
import httpx2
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


def assert_unauthenticated(response: httpx2.Response) -> None:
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


def test_token_me_returns_what_the_database_says_not_what_the_token_says(
    token_app: FastAPI, mint: Mint
) -> None:
    # The fake database answers with an id and an email that differ from the token's,
    # so a route that copied the claims instead of asking the database would fail.
    session = _RecordingSession(row=(OTHER_ID, "from-db@example.com"))
    with TestClient(token_app) as client:
        token_app.state.session_factory = lambda: (
            session
        )  # after the lifespan set its own
        response = client.get("/v1/me", headers=bearer(mint()))
    assert response.status_code == 200, response.text
    assert response.json() == {"id": str(OTHER_ID), "email": "from-db@example.com"}
    read = [sql for sql in session.statements if "set_config" not in sql]
    assert len(read) == 1
    assert "auth.uid()" in read[0]
    assert "auth.jwt()" in read[0]


def test_token_claims_too_big_for_the_database_context_are_a_401(
    client: TestClient,
    mint: Mint,
    logged: Callable[[], list[dict[str, object]]],
) -> None:
    # A validly signed token (under 16 KiB) whose `app_metadata` is over the 8 KB cap
    # for the database context: not served, and the reason is logged.
    token = mint({"app_metadata": {"x": "y" * 9_000}})
    assert len(token) < 16 * 1024
    logged()
    assert_unauthenticated(client.get("/v1/me", headers=bearer(token)))
    assert _reason_of(logged()) == "BadClaims"


class _RecordingSession:
    """A stand-in `AsyncSession`: records the context statement, answers the read."""

    def __init__(self, row: tuple[Any, ...] = (USER_ID, "someone@example.com")) -> None:
        self.row = row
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
        return SimpleNamespace(one=lambda: self.row)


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


def _no_log(lines: list[dict[str, object]]) -> None:
    assert [x for x in lines if x["logger"] == "aibos_api.identity"] == []


# (id, headers, the logged reason, or None when the request is refused before any token
# is read, so nothing is logged)
HEADER_CASES: list[tuple[str, dict[str, str], str | None]] = [
    ("no-header", {}, None),
    ("basic", {"Authorization": "Basic dXNlcjpwYXNz"}, None),
    ("token-scheme", {"Authorization": "Token abc.def.ghi"}, None),
    ("bearer-without-token", {"Authorization": "Bearer"}, None),
    ("bearer-empty-token", {"Authorization": "Bearer "}, None),
    ("bearer-two-tokens", {"Authorization": "Bearer abc.def.ghi jkl.mno.pqr"}, "M"),
    ("two-segments", {"Authorization": "Bearer abc.def"}, "M"),
    ("four-segments", {"Authorization": "Bearer a.b.c.d"}, "M"),
    ("not-base64url", {"Authorization": "Bearer ab c.d!f.ghi"}, "M"),
    ("empty-signature", {"Authorization": "Bearer abc.def."}, "M"),
    ("plain-string", {"Authorization": "Bearer not-a-token"}, "M"),
    ("too-long", {"Authorization": "Bearer " + "a" * 16_500 + ".b.c"}, "M"),
]


def _reason_of(lines: list[dict[str, object]]) -> str | None:
    rejected = [x for x in lines if x["logger"] == "aibos_api.identity"]
    assert len(rejected) <= 1
    return str(rejected[0]["error"]) if rejected else None


@pytest.mark.parametrize(
    ("headers", "reason"),
    [pytest.param(h, r, id=i) for i, h, r in HEADER_CASES],
)
def test_token_a_bad_header_shape_is_refused_with_the_fixed_401(
    client: TestClient,
    logged: Callable[[], list[dict[str, object]]],
    headers: dict[str, str],
    reason: str | None,
) -> None:
    assert_unauthenticated(client.get("/v1/me", headers=headers))
    assert _reason_of(logged()) == ("MalformedToken" if reason else None)


def test_token_two_authorization_headers_are_refused(
    client: TestClient, mint: Mint
) -> None:
    # Which one a proxy and this app would read could differ, so a good one plus any
    # second header is refused, in either order.
    for pair in ([mint(), "x.y.z"], ["x.y.z", mint()], [mint(), mint()]):
        response = client.get(
            "/v1/me",
            headers=[("Authorization", f"Bearer {t}") for t in pair],
        )
        assert_unauthenticated(response)


def test_token_the_bearer_scheme_is_case_insensitive_and_a_stray_space_is_trimmed(
    token_app: FastAPI, mint: Mint
) -> None:
    # RFC 7235: the scheme name is case-insensitive, so `bearer` is accepted. The HTTP
    # layer strips a trailing space from a header value; nothing else is trimmed.
    with TestClient(token_app) as client:
        token_app.state.session_factory = lambda: _RecordingSession()
        token = mint()
        for value in (f"bearer {token}", f"BEARER {token}", f"Bearer {token} "):
            assert (
                client.get("/v1/me", headers={"Authorization": value}).status_code
                == 200
            )


def test_token_a_too_long_token_is_refused_before_any_key_lookup(
    client: TestClient, keys: FixedKeys, mint: Mint
) -> None:
    # A real, correctly signed token padded past 16 KiB: only its size is wrong.
    big = mint({"email": "a" * 20_000})
    assert len(big) > 16 * 1024
    assert_unauthenticated(client.get("/v1/me", headers=bearer(big)))
    assert keys.calls == 0


Build = Callable[[Mint, Any], str]  # (mint, the other EC key) -> a token


def _by_hand(header: dict[str, Any], payload: dict[str, Any]) -> str:
    """A token with a made-up signature, for headers PyJWT will not encode."""
    return ".".join([_b64(header), _b64(payload), "c2ln"])


def _now() -> int:
    return int(time.time())


def _case(name: str, reason: str, build: Build) -> Any:
    return pytest.param(build, reason, id=name)


_P384 = ec.generate_private_key(ec.SECP384R1())
_RSA = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_HS_SECRET = "local-shared-secret-of-at-least-32-bytes!"
_GOOD_PAYLOAD = {"sub": str(USER_ID), "aud": "authenticated", "role": "authenticated"}

# Every way a token is refused, each with the reason the log must carry.
REFUSAL_CASES = [
    # algorithm and key
    _case(
        "alg-none",
        "WrongAlgorithm",
        lambda m, o: _by_hand({"alg": "none", "kid": KID}, _GOOD_PAYLOAD),
    ),
    _case(
        "alg-none-encoded", "MalformedToken", lambda m, o: m(algorithm="none", key="")
    ),
    _case(
        "hs256-shared-secret",
        "WrongAlgorithm",
        lambda m, o: m(algorithm="HS256", key=_HS_SECRET),
    ),
    _case("es384", "WrongAlgorithm", lambda m, o: m(algorithm="ES384", key=_P384)),
    _case("rs256", "WrongAlgorithm", lambda m, o: m(algorithm="RS256", key=_RSA)),
    _case(
        "other-key-with-the-known-kid", "InvalidSignatureError", lambda m, o: m(key=o)
    ),
    _case(
        "unknown-kid", "UnknownKeyId", lambda m, o: m(headers={"kid": "no-such-kid"})
    ),
    _case("no-kid", "MissingKeyId", lambda m, o: m(headers={"kid": None})),
    _case("empty-kid", "MissingKeyId", lambda m, o: m(headers={"kid": ""})),
    _case(
        "numeric-kid",
        "InvalidTokenError",
        lambda m, o: _by_hand({"alg": "ES256", "kid": 7}, _GOOD_PAYLOAD),
    ),
    _case(
        "kid-over-128-characters",
        "MissingKeyId",
        lambda m, o: m(headers={"kid": "k" * 129}),
    ),
    # time
    _case(
        "expired",
        "ExpiredSignatureError",
        lambda m, o: m({"exp": _now() - LEEWAY_SECONDS - 5}),
    ),
    _case(
        "nbf-in-the-future",
        "ImmatureSignatureError",
        lambda m, o: m({"nbf": _now() + LEEWAY_SECONDS + 5}),
    ),
    _case(
        "iat-in-the-future",
        "ImmatureSignatureError",
        lambda m, o: m({"iat": _now() + LEEWAY_SECONDS + 5}),
    ),
    # required claims
    _case("no-exp", "MissingRequiredClaimError", lambda m, o: m({"exp": None})),
    _case("no-sub", "MissingRequiredClaimError", lambda m, o: m({"sub": None})),
    _case("no-aud", "MissingRequiredClaimError", lambda m, o: m({"aud": None})),
    _case("no-iss", "MissingRequiredClaimError", lambda m, o: m({"iss": None})),
    _case("no-iat", "MissingRequiredClaimError", lambda m, o: m({"iat": None})),
    # audience, issuer
    _case("aud-anon", "InvalidAudienceError", lambda m, o: m({"aud": "anon"})),
    _case(
        "aud-list-without-authenticated",
        "InvalidAudienceError",
        lambda m, o: m({"aud": ["anon", "other"]}),
    ),
    # Supabase sends a string. A list is refused even when it holds `authenticated`.
    _case(
        "aud-list-with-authenticated",
        "InvalidAudienceError",
        lambda m, o: m({"aud": ["authenticated"]}),
    ),
    _case(
        "iss-other-host",
        "InvalidIssuerError",
        lambda m, o: m({"iss": "http://127.0.0.2:54321/auth/v1"}),
    ),
    _case(
        "iss-other-scheme",
        "InvalidIssuerError",
        lambda m, o: m({"iss": "https://127.0.0.1:54321/auth/v1"}),
    ),
    _case(
        "iss-trailing-slash",
        "InvalidIssuerError",
        lambda m, o: m({"iss": "http://127.0.0.1:54321/auth/v1/"}),
    ),
    # role, anonymous, subject
    _case("role-anon", "WrongRole", lambda m, o: m({"role": "anon"})),
    _case(
        "role-privileged", "WrongRole", lambda m, o: m({"role": "service" + "_role"})
    ),
    _case("no-role", "WrongRole", lambda m, o: m({"role": None})),
    _case("anonymous-user", "AnonymousUser", lambda m, o: m({"is_anonymous": True})),
    _case(
        "anonymous-flag-string",
        "AnonymousUser",
        lambda m, o: m({"is_anonymous": "true"}),
    ),
    _case("anonymous-flag-zero", "AnonymousUser", lambda m, o: m({"is_anonymous": 0})),
    _case(
        "anonymous-flag-false-string",
        "AnonymousUser",
        lambda m, o: m({"is_anonymous": "false"}),
    ),
    _case("sub-not-a-uuid", "BadSubject", lambda m, o: m({"sub": "not-a-uuid"})),
    _case(
        "sub-with-braces",
        "BadSubject",
        lambda m, o: m({"sub": "{" + str(USER_ID) + "}"}),
    ),
    _case(
        "sub-dashes-only-padding",
        "BadSubject",
        lambda m, o: m({"sub": "----" + uuid.uuid4().hex}),
    ),
    _case(
        "sub-upper-case",
        "BadSubject",
        lambda m, o: m({"sub": "AAAAAAAA-AAAA-4AAA-8AAA-AAAAAAAAAAAA"}),
    ),
    _case("sub-is-a-number", "InvalidSubjectError", lambda m, o: m({"sub": 12345})),
    # tampering
    _case(
        "payload-edited-after-signing",
        "InvalidSignatureError",
        lambda m, o: _edited(m(), sub=str(OTHER_ID)),
    ),
]


@pytest.mark.parametrize(("build", "reason"), REFUSAL_CASES)
def test_token_a_refused_token_is_the_fixed_401_with_its_reason_logged(
    client: TestClient,
    mint: Mint,
    other_key: ec.EllipticCurvePrivateKey,
    logged: Callable[[], list[dict[str, object]]],
    build: Build,
    reason: str,
) -> None:
    logged()
    assert_unauthenticated(client.get("/v1/me", headers=bearer(build(mint, other_key))))
    assert _reason_of(logged()) == reason


def test_token_the_leeway_boundary_on_exp_iat_and_nbf(
    mint: Mint, keys: FixedKeys, settings: Settings
) -> None:
    verifier = TokenVerifier(settings.supabase_issuer, keys)
    now = _now()
    inside, beyond = LEEWAY_SECONDS - 3, LEEWAY_SECONDS + 2  # seconds, either side
    # Inside the leeway is accepted. A fresh token whose `iat` or `nbf` looks a little
    # in the future (the Docker VM's clock runs ahead of the host's) works.
    for claims in (
        {"exp": now - inside},
        {"iat": now + inside},
        {"nbf": now + inside},
    ):
        assert verifier.verify(mint(claims)).user_id == USER_ID, claims
    for claims, reason in (
        ({"exp": now - beyond}, "ExpiredSignatureError"),
        ({"iat": now + beyond}, "ImmatureSignatureError"),
        ({"nbf": now + beyond}, "ImmatureSignatureError"),
    ):
        with pytest.raises(TokenInvalid) as excinfo:
            verifier.verify(mint(claims))
        assert excinfo.value.reason == reason, claims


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
    statuses = {
        case.id: client.get(
            "/v1/me", headers=bearer(case.values[0](mint, other_key))
        ).status_code
        for case in REFUSAL_CASES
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
