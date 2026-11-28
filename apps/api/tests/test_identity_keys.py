"""Where the public keys come from (T007: criteria 8 to 10; review C1, S1, Q5, Q6).

`JwksKeySource` is tested two ways. With a fake `fetch` and a fake `clock` for the
counting rules (cooldown, back-off, cache lifetime). With a small raw TCP server that
answers (or refuses to answer) like a broken Auth, for the real fetch code: bad bodies,
a connection reset, a server that never replies, a server that trickles.
"""

import base64
import json
import logging
import socket
import struct
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from types import SimpleNamespace
from typing import Any, Self

import jwt
import pytest
from aibos_api.core.settings import Settings
from aibos_api.modules.identity import _jwt
from aibos_api.modules.identity._jwt import (
    FAILED_FETCH_BACKOFF_SECONDS,
    KEY_LIFETIME_SECONDS,
    KEY_MAX_STALE_SECONDS,
    MAX_JWKS_BYTES,
    REFETCH_COOLDOWN_SECONDS,
    JwksKeySource,
    KeysUnavailable,
    TokenInvalid,
)
from cryptography.hazmat.primitives.asymmetric import ec, rsa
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
        self.during: Callable[[], None] | None = None  # runs while the fetch is "out"

    def __call__(self) -> bytes:
        self.calls += 1
        if self.during is not None:
            self.during()
        if self.failing:
            raise ConnectionResetError("secret-url-sentinel")
        return self.body


def source_with(
    body: bytes, wall_clock: Callable[[], float] | None = None
) -> tuple[JwksKeySource, Fetches, FakeClock]:
    fetches, clock = Fetches(body), FakeClock()
    return (
        JwksKeySource(
            "http://unused.invalid/k",
            fetch=fetches,
            clock=clock,
            **({"wall_clock": wall_clock} if wall_clock else {}),
        ),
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


# --- T030: stale-if-error while Auth is down ---------------------------------------


def test_keys_the_stale_cap_is_one_token_lifetime() -> None:
    # Tokens minted before an outage all expire within `jwt_expiry` (3600 s locally), so
    # a longer cap buys nothing and only widens the window for a revoked key.
    assert KEY_LIFETIME_SECONDS < KEY_MAX_STALE_SECONDS <= 3600


def test_keys_after_their_lifetime_with_auth_down_a_known_key_is_served_until_the_cap(
    key_set_body: bytes,
) -> None:
    source, fetches, clock = source_with(key_set_body)
    source.signing_key(KID)
    fetches.failing = True
    clock.now += KEY_LIFETIME_SECONDS + 1
    assert source.signing_key(KID) is not None  # this caller tried to refresh, failed
    assert fetches.calls == 2
    for _ in range(20):  # inside the back-off: served at once, no new fetch
        assert source.signing_key(KID) is not None
    assert fetches.calls == 2
    clock.now += KEY_MAX_STALE_SECONDS - KEY_LIFETIME_SECONDS  # now past the cap
    with pytest.raises(KeysUnavailable):
        source.signing_key(KID)
    assert fetches.calls == 3  # past the cap the copy is never served, so it asks again


def test_keys_a_stale_copy_is_refreshed_when_auth_is_back(key_set_body: bytes) -> None:
    source, fetches, clock = source_with(key_set_body)
    source.signing_key(KID)
    clock.now += KEY_LIFETIME_SECONDS + 1
    assert source.signing_key(KID) is not None
    assert fetches.calls == 2  # one refresh by the first caller to find it stale
    clock.now += KEY_LIFETIME_SECONDS - 1  # the new copy is fresh again
    for _ in range(5):
        assert source.signing_key(KID) is not None
    assert fetches.calls == 2


def test_keys_an_unknown_kid_is_never_served_from_a_stale_copy(
    key_set_body: bytes,
) -> None:
    source, fetches, clock = source_with(key_set_body)
    source.signing_key(KID)
    fetches.failing = True
    clock.now += KEY_LIFETIME_SECONDS + 1
    for _ in range(10):
        with pytest.raises(KeysUnavailable):
            source.signing_key("unknown")
    assert fetches.calls == 2  # one attempt, then the back-off holds the rest off


def test_keys_a_successful_fetch_replaces_the_copy_whole(key_set_body: bytes) -> None:
    both = json.dumps(
        {
            "keys": [
                jwk_of(ec.generate_private_key(ec.SECP256R1()), "key-one"),
                jwk_of(ec.generate_private_key(ec.SECP256R1()), "key-two"),
            ]
        }
    ).encode()
    source, fetches, clock = source_with(both)
    assert source.signing_key("key-one") is not None
    assert source.signing_key("key-two") is not None
    clock.now += KEY_LIFETIME_SECONDS + 1  # the copy is stale
    only_two = ec.generate_private_key(ec.SECP256R1())
    fetches.body = json.dumps({"keys": [jwk_of(only_two, "key-two")]}).encode()
    with pytest.raises(TokenInvalid, match="UnknownKeyId"):
        source.signing_key("key-one")  # revoked at Auth: gone on the very next lookup
    assert source.signing_key("key-two") is not None
    with pytest.raises(TokenInvalid):
        source.signing_key("key-one")  # and it does not come back


def test_keys_each_stale_serve_logs_one_warning_with_fixed_fields(
    key_set_body: bytes, caplog: pytest.LogCaptureFixture
) -> None:
    source, fetches, clock = source_with(key_set_body)
    source.signing_key(KID)
    fetches.failing = True
    clock.now += KEY_LIFETIME_SECONDS + 7
    caplog.set_level(logging.WARNING, logger="aibos_api.identity")
    for _ in range(4):
        source.signing_key(KID)
    stale = [r for r in caplog.records if r.getMessage() == "token keys served stale"]
    assert len(stale) == 4  # one per serve
    for record in stale:
        assert record.name == "aibos_api.identity"
        assert record.levelname == "WARNING"
        assert record.fields == {"age_seconds": int(KEY_LIFETIME_SECONDS) + 7}  # type: ignore[attr-defined]
        assert record.exc_info is None
    everything = " ".join(
        record.getMessage() + json.dumps(getattr(record, "fields", {}))
        for record in caplog.records
    )
    for secret in (KID, "unused.invalid", "secret-url-sentinel"):
        assert secret not in everything


def test_keys_the_edges_of_the_stale_window_are_exactly_l_and_m(
    key_set_body: bytes,
) -> None:
    source, fetches, clock = source_with(key_set_body)
    source.signing_key(KID)
    fetches.failing = True
    clock.now += KEY_LIFETIME_SECONDS - 0.001  # still fresh: no fetch at all
    assert source.signing_key(KID) is not None
    assert fetches.calls == 1
    clock.now += 0.001  # a = L: the stale path, so this caller tries to refresh
    assert source.signing_key(KID) is not None
    assert fetches.calls == 2
    clock.now += KEY_MAX_STALE_SECONDS - KEY_LIFETIME_SECONDS - 0.001  # a = M - e
    assert source.signing_key(KID) is not None  # served: below the cap
    clock.now += 0.001  # a = M
    with pytest.raises(KeysUnavailable):
        source.signing_key(KID)


def test_keys_a_fetch_that_runs_past_the_cap_does_not_serve_the_copy(
    key_set_body: bytes,
) -> None:
    source, fetches, clock = source_with(key_set_body)
    source.signing_key(KID)
    fetches.failing = True
    clock.now += KEY_MAX_STALE_SECONDS - 1  # under the cap when the lookup starts
    fetches.during = lambda: setattr(clock, "now", clock.now + 2)  # the cap passes
    with pytest.raises(KeysUnavailable):
        source.signing_key(KID)


def test_keys_the_cap_counts_wall_time_too_so_a_sleeping_host_cannot_stretch_it(
    key_set_body: bytes,
) -> None:
    wall = FakeClock()
    source, fetches, clock = source_with(key_set_body, wall_clock=wall)
    source.signing_key(KID)
    fetches.failing = True
    # The monotonic clock stopped while the host slept: it says 301 s. The wall clock
    # says the copy is a day old.
    clock.now += KEY_LIFETIME_SECONDS + 1
    wall.now += 86_400
    with pytest.raises(KeysUnavailable):
        source.signing_key(KID)
    # Control: the same monotonic age with an honest wall clock is served.
    source, fetches, clock = source_with(key_set_body, wall_clock=(wall := FakeClock()))
    source.signing_key(KID)
    fetches.failing = True
    clock.now += KEY_LIFETIME_SECONDS + 1
    wall.now += KEY_LIFETIME_SECONDS + 1
    assert source.signing_key(KID) is not None


def test_keys_a_wall_clock_that_runs_backwards_does_not_shorten_the_cap(
    key_set_body: bytes,
) -> None:
    wall = FakeClock()
    source, fetches, clock = source_with(key_set_body, wall_clock=wall)
    source.signing_key(KID)
    fetches.failing = True
    clock.now += KEY_MAX_STALE_SECONDS + 1
    wall.now -= 86_400
    with pytest.raises(KeysUnavailable):
        source.signing_key(KID)


def _rsa_only_set() -> bytes:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    raw = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    return json.dumps(
        {"keys": [{**raw, "kid": KID, "use": "sig", "alg": "RS256"}]}
    ).encode()


@pytest.mark.parametrize(
    "answer",
    [pytest.param(b'{"keys": []}', id="empty-keys"), pytest.param(None, id="rsa-only")],
)
def test_keys_an_answer_with_no_usable_key_is_not_an_outage_so_the_copy_is_dropped(
    key_set_body: bytes, answer: bytes | None
) -> None:
    # Auth is up and says "none of these": the stale copy must not be served, but the
    # answer is still 503 (never a 401), with the back-off holding further fetches off.
    source, fetches, clock = source_with(key_set_body)
    source.signing_key(KID)
    clock.now += KEY_LIFETIME_SECONDS + 1
    fetches.body = _rsa_only_set() if answer is None else answer
    with pytest.raises(KeysUnavailable):
        source.signing_key(KID)
    calls = fetches.calls
    for _ in range(10):  # inside the back-off: the old key is not served either
        with pytest.raises(KeysUnavailable):
            source.signing_key(KID)
    assert fetches.calls == calls
    clock.now += FAILED_FETCH_BACKOFF_SECONDS + 1
    fetches.body = key_set_body  # Auth publishes a key again
    assert source.signing_key(KID) is not None


@pytest.mark.parametrize(
    "body",
    [b"<html>Bad gateway</html>", b"null", b"[1,2]", b'{"keys": "x"}', b"{}"],
    ids=["html", "json-null", "json-array", "keys-not-a-list", "no-keys-member"],
)
def test_keys_a_garbled_answer_is_still_auth_down_and_the_stale_copy_serves(
    key_set_body: bytes, body: bytes
) -> None:
    source, fetches, clock = source_with(key_set_body)
    source.signing_key(KID)
    clock.now += KEY_LIFETIME_SECONDS + 1
    fetches.body = body
    assert source.signing_key(KID) is not None
    assert source.signing_key(KID) is not None  # and inside the back-off


def test_keys_a_lookup_that_lost_the_race_to_a_replacing_fetch_gets_the_new_copy(
    key_set_body: bytes,
) -> None:
    both = json.dumps(
        {
            "keys": [
                jwk_of(ec.generate_private_key(ec.SECP256R1()), "key-one"),
                jwk_of(ec.generate_private_key(ec.SECP256R1()), "key-two"),
            ]
        }
    ).encode()
    only_two = json.dumps(
        {"keys": [jwk_of(ec.generate_private_key(ec.SECP256R1()), "key-two")]}
    ).encode()
    fetches, clock = Fetches(both), FakeClock()

    class LosesTheRace(JwksKeySource):
        """The non-blocking refresh finds the lock taken (another caller is fetching),
        and that fetch finishes, without `key-one`, before this caller looks again."""

        def _refresh(self, kid: str, *, wait: bool) -> Any:
            if not wait:
                fetches.body = only_two
                super()._refresh("key-two", wait=True)  # the other caller's fetch lands
                raise KeysUnavailable
            return super()._refresh(kid, wait=wait)

    source = LosesTheRace("http://unused.invalid/k", fetch=fetches, clock=clock)
    assert source.signing_key("key-one") is not None
    clock.now += KEY_LIFETIME_SECONDS + 1
    with pytest.raises(TokenInvalid, match="UnknownKeyId"):
        source.signing_key("key-one")  # not served from the copy it saw on entry
    assert source.signing_key("key-two") is not None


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


# --- T030: nobody waits behind a refresh of a stale copy ----------------------------


def test_keys_a_stale_copy_is_served_at_once_while_another_caller_refreshes(
    serve: Callable[..., RawServer],
    key_set_body: bytes,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(_jwt, "JWKS_FETCH_DEADLINE_SECONDS", 1.0)
    behaviour = {"now": reply(key_set_body)}
    server = serve(lambda conn, srv: behaviour["now"](conn, srv))
    clock = FakeClock()
    source = JwksKeySource(server.url, clock=clock)
    assert source.signing_key(KID) is not None
    behaviour["now"] = trickle  # Auth turns slow
    clock.now += KEY_LIFETIME_SECONDS + 1  # the copy is stale, but under the cap

    outcome: dict[str, object] = {}

    def refresher() -> None:
        started = time.monotonic()
        outcome["key"] = source.signing_key(KID)  # fetches, fails, serves the copy
        outcome["took"] = time.monotonic() - started

    thread = threading.Thread(target=refresher)
    thread.start()
    time.sleep(0.2)  # the refresh is now running its slow fetch

    started = time.monotonic()
    assert source.signing_key(KID) is not None  # served from the copy, no queueing
    assert time.monotonic() - started < 0.1
    thread.join(timeout=5)
    assert outcome["key"] is not None
    assert server.requests == 2  # the first fetch, and the one slow refresh: only one


# --- T030: the route, with the stale rules ------------------------------------------


class _Session:
    """A stand-in `AsyncSession` that answers the user context and the read."""

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None

    def begin(self) -> Self:
        return self

    async def execute(self, statement: Any, params: Any = None) -> Any:
        user = "11111111-1111-4111-8111-111111111111"
        return SimpleNamespace(one=lambda: (user, "someone@example.com"), scalar=None)


def test_keys_at_the_route_a_stale_copy_serves_until_the_cap_then_503(
    make_app: Callable[..., FastAPI], settings: Settings
) -> None:
    from aibos_api.modules.identity._jwt import TokenVerifier

    private = ec.generate_private_key(ec.SECP256R1())
    fetches = Fetches(json.dumps({"keys": [jwk_of(private, KID)]}).encode())
    clock = FakeClock()
    source = JwksKeySource("http://unused.invalid/k", fetch=fetches, clock=clock)
    now = int(time.time())
    token = jwt.encode(
        {
            "iss": settings.supabase_issuer,
            "aud": "authenticated",
            "role": "authenticated",
            "sub": "11111111-1111-4111-8111-111111111111",
            "iat": now,
            "exp": now + 3600,
        },
        private,
        algorithm="ES256",
        headers={"kid": KID},
    )
    app = make_app()
    app.state.token_verifier = TokenVerifier(settings.supabase_issuer, source)
    headers = {"Authorization": f"Bearer {token}"}
    with TestClient(app, raise_server_exceptions=False) as client:
        app.state.session_factory = lambda: _Session()
        assert client.get("/v1/me", headers=headers).status_code == 200  # fetches
        fetches.failing = True  # Auth goes down
        clock.now += KEY_LIFETIME_SECONDS + 1
        stale = client.get("/v1/me", headers=headers)
        assert stale.status_code == 200, stale.text
        clock.now += KEY_MAX_STALE_SECONDS - KEY_LIFETIME_SECONDS  # a = M + 1
        gone = client.get("/v1/me", headers=headers)
    assert gone.status_code == 503
    assert gone.json()["error"]["code"] == "auth_unavailable"
