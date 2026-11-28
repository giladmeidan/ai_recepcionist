"""Where the public keys come from (T007: criteria 8 to 10; review C1, S1, Q5, Q6).

`JwksKeySource` is tested two ways. With a fake `fetch` and a fake `clock` for the
counting rules (cooldown, back-off, cache lifetime). With a small raw TCP server that
answers (or refuses to answer) like a broken Auth, for the real fetch code: bad bodies,
a connection reset, a server that never replies, a server that trickles.
"""

import base64
import json
import socket
import struct
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from typing import Any

import jwt
import pytest
from aibos_api.core.settings import Settings
from aibos_api.modules.identity import _jwt
from aibos_api.modules.identity._jwt import (
    FAILED_FETCH_BACKOFF_SECONDS,
    KEY_LIFETIME_SECONDS,
    MAX_JWKS_BYTES,
    REFETCH_COOLDOWN_SECONDS,
    JwksKeySource,
    KeysUnavailable,
    TokenInvalid,
)
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import FastAPI
from fastapi.testclient import TestClient

KID = "key-one"


def jwk_of(key: ec.EllipticCurvePrivateKey, kid: str) -> dict[str, Any]:
    raw = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(key.public_key()))
    return {**raw, "kid": kid, "use": "sig", "alg": "ES256"}


@pytest.fixture(scope="module")
def key_set_body() -> bytes:
    key = ec.generate_private_key(ec.SECP256R1())
    return json.dumps({"keys": [jwk_of(key, KID)]}).encode()


def probe_token() -> str:
    """A token shaped like a real one (ES256, a `kid`), for requests that only need to
    reach the key lookup. Its signature is made up."""
    head = base64.urlsafe_b64encode(b'{"alg":"ES256","kid":"k"}').rstrip(b"=")
    return f"{head.decode()}.e30.c2ln"


class FakeClock:
    def __init__(self) -> None:
        self.now = 1_000.0

    def __call__(self) -> float:
        return self.now


class Fetches:
    """A fake `fetch`: counts calls, serves `body`, or raises while `failing`."""

    def __init__(self, body: bytes) -> None:
        self.body = body
        self.calls = 0
        self.failing = False

    def __call__(self) -> bytes:
        self.calls += 1
        if self.failing:
            raise ConnectionResetError("secret-url-sentinel")
        return self.body


def source_with(body: bytes) -> tuple[JwksKeySource, Fetches, FakeClock]:
    fetches, clock = Fetches(body), FakeClock()
    return (
        JwksKeySource("http://unused.invalid/k", fetch=fetches, clock=clock),
        fetches,
        clock,
    )


# --- criterion 9: bounded fetches --------------------------------------------------


def test_keys_unknown_kids_make_no_refetch_inside_the_cooldown(
    key_set_body: bytes,
) -> None:
    source, fetches, _ = source_with(key_set_body)
    assert source.signing_key(KID) is not None  # the first call fetches the set
    assert fetches.calls == 1
    for _ in range(50):
        with pytest.raises(TokenInvalid, match="UnknownKeyId"):
            source.signing_key(uuid.uuid4().hex)
    assert fetches.calls <= 2  # one extra at most, however many random kids arrive
    assert source.signing_key(KID) is not None  # the real key is still served


def test_keys_the_cooldown_is_at_least_30_seconds() -> None:
    assert REFETCH_COOLDOWN_SECONDS >= 30


def test_keys_a_rotated_key_is_found_after_the_cooldown_with_one_more_fetch(
    key_set_body: bytes,
) -> None:
    source, fetches, clock = source_with(key_set_body)
    source.signing_key(KID)
    rotated = ec.generate_private_key(ec.SECP256R1())
    fetches.body = json.dumps({"keys": [jwk_of(rotated, "key-two")]}).encode()
    with pytest.raises(TokenInvalid):
        source.signing_key("key-two")  # too soon: still inside the cooldown
    assert fetches.calls == 1
    clock.now += REFETCH_COOLDOWN_SECONDS + 1
    assert source.signing_key("key-two") is not None  # found after the cooldown
    assert fetches.calls == 2
    with pytest.raises(TokenInvalid):
        source.signing_key(KID)  # the retired key is gone, and a new cooldown runs
    assert fetches.calls == 2


def test_keys_known_keys_are_served_from_the_copy_for_their_lifetime(
    key_set_body: bytes,
) -> None:
    source, fetches, clock = source_with(key_set_body)
    source.signing_key(KID)
    fetches.failing = True  # Auth goes down after the successful fetch
    clock.now += KEY_LIFETIME_SECONDS - 1
    for _ in range(20):
        assert source.signing_key(KID) is not None
    assert fetches.calls == 1


def test_keys_after_their_lifetime_with_auth_down_nothing_can_be_said(
    key_set_body: bytes,
) -> None:
    source, fetches, clock = source_with(key_set_body)
    source.signing_key(KID)
    fetches.failing = True
    clock.now += KEY_LIFETIME_SECONDS + 1
    with pytest.raises(KeysUnavailable):
        source.signing_key(KID)
    assert fetches.calls == 2


def test_keys_a_failed_refetch_for_an_unknown_kid_is_a_503_and_known_keys_still_work(
    key_set_body: bytes,
) -> None:
    source, fetches, clock = source_with(key_set_body)
    source.signing_key(KID)
    fetches.failing = True
    clock.now += REFETCH_COOLDOWN_SECONDS + 1
    for _ in range(10):
        with pytest.raises(KeysUnavailable):
            source.signing_key("unknown")
        assert source.signing_key(KID) is not None
    assert fetches.calls == 2  # one attempt in the back-off window, not ten


def test_keys_a_failed_fetch_is_not_repeated_until_the_backoff_ends(
    key_set_body: bytes,
) -> None:
    source, fetches, clock = source_with(key_set_body)
    fetches.failing = True
    for _ in range(20):
        with pytest.raises(KeysUnavailable):
            source.signing_key(KID)
    assert fetches.calls == 1
    clock.now += FAILED_FETCH_BACKOFF_SECONDS + 1
    fetches.failing = False  # Auth is back
    assert source.signing_key(KID) is not None
    assert fetches.calls == 2


def test_keys_failure_text_is_not_kept_in_the_error() -> None:
    fetches = Fetches(b"")
    fetches.failing = True
    source = JwksKeySource("http://unused.invalid/k", fetch=fetches, clock=FakeClock())
    with pytest.raises(KeysUnavailable) as excinfo:
        source.signing_key(KID)
    assert "secret-url-sentinel" not in repr(excinfo.value)
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__suppress_context__ is True


# --- a small raw server that behaves like a broken Auth -----------------------------


class RawServer:
    """Accepts connections on a free local port and runs `behaviour(conn, server)`.

    `requests` counts connections that sent a request. `client_closed` is set when a
    connection's peer closes it (the fetching thread ended)."""

    def __init__(self, behaviour: Callable[[socket.socket, "RawServer"], None]) -> None:
        self.behaviour = behaviour
        self.requests = 0
        self.client_closed = threading.Event()
        self._stop = threading.Event()
        self._sock = socket.socket()
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(16)
        self._sock.settimeout(0.1)
        self.url = f"http://127.0.0.1:{self._sock.getsockname()[1]}/jwks.json"
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn: socket.socket) -> None:
        try:
            data = b""
            conn.settimeout(5)
            while b"\r\n\r\n" not in data:
                chunk = conn.recv(4096)
                if not chunk:
                    return
                data += chunk
            self.requests += 1
            self.behaviour(conn, self)
        except OSError:
            pass
        finally:
            conn.close()

    def stop(self) -> None:
        self._stop.set()
        self._sock.close()


def reply(
    body: bytes, status: str = "200 OK"
) -> Callable[[socket.socket, RawServer], None]:
    def behave(conn: socket.socket, server: RawServer) -> None:
        head = f"HTTP/1.1 {status}\r\nContent-Type: application/json\r\n"
        head += f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n"
        conn.sendall(head.encode() + body)

    return behave


def reset_mid_body(conn: socket.socket, server: RawServer) -> None:
    conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 1000\r\n\r\n" + b"{" * 10)
    # SO_LINGER with a zero timeout makes close() send a TCP reset.
    conn.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))


def never_answer(conn: socket.socket, server: RawServer) -> None:
    conn.settimeout(10)
    try:
        while conn.recv(1024):
            pass
    except OSError:
        pass
    server.client_closed.set()  # the client gave up and closed the connection


@pytest.fixture
def serve() -> Iterator[
    Callable[[Callable[[socket.socket, RawServer], None]], RawServer]
]:
    made: list[RawServer] = []

    def start(behaviour: Callable[[socket.socket, RawServer], None]) -> RawServer:
        made.append(RawServer(behaviour))
        return made[-1]

    yield start
    for server in made:
        server.stop()


BAD_RESPONSES: list[tuple[str, Callable[[socket.socket, RawServer], None]]] = [
    ("html", reply(b"<html>Bad gateway</html>")),
    ("empty-body", reply(b"")),
    ("json-null", reply(b"null")),
    ("json-array", reply(b"[1,2]")),
    ("empty-keys", reply(b'{"keys": []}')),
    ("no-keys-member", reply(b"{}")),
    ("keys-not-a-list", reply(b'{"keys": "x"}')),
    ("no-es256-key", reply(b'{"keys":[{"kty":"oct","kid":"a","k":"AAAA"}]}')),
    (
        "key-without-kid",
        reply(b'{"keys":[{"kty":"EC","crv":"P-256","x":"a","y":"b"}]}'),
    ),
    ("server-error", reply(b'{"keys": []}', "500 Internal Server Error")),
    ("redirect", reply(b"", "302 Found")),
    (
        "too-large",
        reply(b'{"keys": [], "pad": "' + b"a" * (MAX_JWKS_BYTES + 10) + b'"}'),
    ),
    ("connection-reset", reset_mid_body),
]


@pytest.mark.parametrize("behaviour", [pytest.param(b, id=i) for i, b in BAD_RESPONSES])
def test_keys_every_kind_of_bad_fetch_is_unavailable_with_one_fetch(
    serve: Callable[..., RawServer], behaviour: Callable[..., None]
) -> None:
    server = serve(behaviour)
    source = JwksKeySource(server.url)
    for _ in range(20):
        with pytest.raises(KeysUnavailable):
            source.signing_key(KID)
    assert server.requests == 1  # one fetch for 20 requests, not 20


@pytest.mark.parametrize(
    "behaviour",
    [
        pytest.param(b, id=i)
        for i, b in BAD_RESPONSES
        if i in ("html", "json-array", "connection-reset")
    ],
)
def test_keys_a_bad_fetch_gives_503_at_the_route_never_401_or_500(
    make_app: Callable[..., FastAPI],
    settings: Settings,
    serve: Callable[..., RawServer],
    behaviour: Callable[..., None],
) -> None:
    from aibos_api.modules.identity._jwt import TokenVerifier

    server = serve(behaviour)
    app = make_app()
    app.state.token_verifier = TokenVerifier(
        settings.supabase_issuer, JwksKeySource(server.url)
    )
    token = probe_token()
    with TestClient(app, raise_server_exceptions=False) as client:
        for _ in range(5):
            response = client.get(
                "/v1/me", headers={"Authorization": f"Bearer {token}"}
            )
            assert response.status_code == 503, response.text
            assert response.json()["error"]["code"] == "auth_unavailable"
    assert server.requests == 1


@pytest.fixture
def settings(make_settings: Callable[..., Settings]) -> Settings:
    return make_settings()


def test_keys_a_good_response_over_real_http_is_served(
    serve: Callable[..., RawServer], key_set_body: bytes
) -> None:
    server = serve(reply(key_set_body))
    assert JwksKeySource(server.url).signing_key(KID) is not None
    assert server.requests == 1


# --- Q5: a server that accepts and never answers ------------------------------------


def test_keys_a_server_that_never_answers_gives_503_within_the_timeout_and_is_dropped(
    make_app: Callable[..., FastAPI],
    settings: Settings,
    serve: Callable[..., RawServer],
) -> None:
    from aibos_api.modules.identity._jwt import TokenVerifier

    server = serve(never_answer)
    app = make_app()
    app.state.token_verifier = TokenVerifier(
        settings.supabase_issuer, JwksKeySource(server.url)
    )
    token = probe_token()
    with TestClient(app, raise_server_exceptions=False) as client:
        started = time.monotonic()
        response = client.get("/v1/me", headers={"Authorization": f"Bearer {token}"})
        elapsed = time.monotonic() - started
        # The socket timeout (2 s) ends the fetch, well before the service's 4 s
        # deadline would, and the connection is closed (the thread is not left hanging).
        assert server.client_closed.wait(timeout=1.5)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "auth_unavailable"
    assert elapsed < _jwt.JWKS_TIMEOUT_SECONDS + 1.0
    assert elapsed < 3.5


# --- S1: one forged kid must not hold up users whose key is known -------------------


def trickle(conn: socket.socket, server: RawServer) -> None:
    conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 100000\r\n\r\n")
    for _ in range(60):  # one byte every 0.25 s, far slower than any real response
        conn.sendall(b" ")
        time.sleep(0.25)


def test_keys_a_slow_refetch_for_a_forged_kid_does_not_delay_a_known_kid(
    serve: Callable[..., RawServer],
    key_set_body: bytes,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(_jwt, "JWKS_FETCH_DEADLINE_SECONDS", 1.0)
    behaviour = {"now": reply(key_set_body)}
    server = serve(lambda conn, srv: behaviour["now"](conn, srv))
    clock = FakeClock()
    source = JwksKeySource(server.url, clock=clock)
    assert source.signing_key(KID) is not None  # the first, normal fetch
    behaviour["now"] = trickle  # Auth turns slow
    clock.now += REFETCH_COOLDOWN_SECONDS + 1  # a forged kid may now refetch

    outcome: dict[str, object] = {}

    def forged() -> None:
        started = time.monotonic()
        try:
            source.signing_key("forged-kid")
        except KeysUnavailable:
            outcome["forged"] = "unavailable"
        outcome["forged_took"] = time.monotonic() - started

    thread = threading.Thread(target=forged)
    thread.start()
    time.sleep(0.2)  # let the forged lookup start its slow fetch

    started = time.monotonic()
    assert source.signing_key(KID) is not None  # a known kid, answered at once
    assert time.monotonic() - started < 0.1
    started = time.monotonic()
    with pytest.raises(KeysUnavailable):  # another unknown kid does not queue
        source.signing_key("another-forged-kid")
    assert time.monotonic() - started < 0.1

    thread.join(timeout=5)
    assert outcome["forged"] == "unavailable"
    # The fetch has a total deadline, however slowly the bytes arrive.
    assert float(str(outcome["forged_took"])) < 1.0 + _jwt.JWKS_TIMEOUT_SECONDS + 0.5
