"""Integration stage: real local Postgres, reached exactly as the API reaches it.

Settings come from `load_settings()` (the root `.env` plus the environment) and the
engine from `aibos_api.core.db`. If the stack is not there, the whole run stops with a
failure: an integration stage that skips is a stage that passed by doing nothing.
Only the host and port are ever printed, never the password or the full URL.
"""

import contextlib
import os
import re
import select
import socket
import subprocess
import threading
import time
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import httpx
import jwt
import psycopg
import pytest
from aibos_api.core.db import create_engine
from aibos_api.core.settings import Settings, load_settings
from aibos_api.modules.identity._jwt import LEEWAY_SECONDS
from dotenv import dotenv_values
from pydantic import SecretStr, ValidationError
from sqlalchemy.ext.asyncio import AsyncEngine

CONNECT_SECONDS = 3
REPO_ROOT = Path(__file__).resolve().parents[2]

AdminSql = Callable[[str], list[str]]


def run_admin_sql(sql: str) -> list[str]:
    """THE ADMIN PATH: one `psql -U postgres` inside the local db container.

    `DATABASE_URL` is the unprivileged `aibos_api` role (T006), so test setup that needs
    the owner (creating a function, a throwaway schema) comes here. It is not a second
    database URL and no credential is involved: it works only where the local stack's
    container runs. API code never uses it. Output is `psql -At` lines.
    """
    config = (REPO_ROOT / "supabase/config.jsonc").read_text(encoding="utf-8")
    project = re.search(r'"project_id"\s*:\s*"([^"]+)"', config)
    assert project is not None
    result = subprocess.run(
        ["docker", "exec", "-i", f"supabase_db_{project.group(1)}"]
        + ["psql", "-U", "postgres", "-d", "postgres", "-X", "-q", "-At"]
        + ["-v", "ON_ERROR_STOP=1"],
        input=sql,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.splitlines()


@pytest.fixture(scope="session")
def admin_sql() -> AdminSql:
    """The admin path (`run_admin_sql`) for tests that need owner-level setup."""
    return run_admin_sql


@pytest.fixture(scope="session", autouse=True)
def stack_is_up() -> None:
    """Stop the whole run, as a failure, when the stack is not there.

    A session-scoped fixture (not `pytest_sessionstart`, which does not run for
    `pytest tests`), so the "run make up" message appears however the tests are started.
    """
    try:
        settings = load_settings()
    except ValidationError:
        pytest.exit(
            "integration: DATABASE_URL is not set (or is not a postgresql:// URL). "
            "Run make up, which writes it to the root .env.",
            returncode=1,
        )
    url = settings.engine_url
    try:
        with psycopg.connect(
            host=url.host,
            port=url.port,
            user=url.username,
            password=url.password,
            dbname=url.database,
            connect_timeout=CONNECT_SECONDS,
        ) as connection:
            connection.execute("select 1")
    except psycopg.Error as exc:
        # The class name only: the driver's text can name the user and the database.
        pytest.exit(
            f"integration: cannot reach Postgres at {url.host}:{url.port} "
            f"({type(exc).__name__}). Run make up (the stack must be running).",
            returncode=1,
        )


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def settings() -> Settings:
    return load_settings()


@pytest.fixture
async def engine(settings: Settings) -> AsyncIterator[AsyncEngine]:
    """A fresh engine per test: an engine belongs to the event loop it first used."""
    created = create_engine(settings)
    try:
        yield created
    finally:
        await created.dispose()


class FreezableProxy:
    """A TCP proxy in front of the real Postgres that can stall or close connections.

    `freeze()` makes it stop forwarding, so an established connection goes silent (a
    half-open or paused server); `kill_connections()` closes every connection (a
    restarted server). Nothing is written to the database through it.
    """

    def __init__(self, upstream: tuple[str, int]) -> None:
        self.upstream = upstream
        self.accepted = 0
        self._frozen = threading.Event()
        self._stop = threading.Event()
        self._server: socket.socket | None = None
        self._open: list[socket.socket] = []

    @staticmethod
    def free_port() -> int:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            return int(probe.getsockname()[1])

    def start(self, port: int | None = None) -> int:
        server = socket.socket()
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(("127.0.0.1", port or 0))
        server.listen(16)
        server.settimeout(0.1)
        self._server = server
        threading.Thread(target=self._accept, args=(server,), daemon=True).start()
        return int(server.getsockname()[1])

    def freeze(self) -> None:
        self._frozen.set()

    def thaw(self) -> None:
        self._frozen.clear()

    def kill_connections(self) -> None:
        for sock in self._open:
            with contextlib.suppress(OSError):
                sock.close()

    def stop(self) -> None:
        self._stop.set()
        self._frozen.clear()
        self.kill_connections()
        if self._server is not None:
            self._server.close()

    def _accept(self, server: socket.socket) -> None:
        while not self._stop.is_set():
            try:
                client, _ = server.accept()
                upstream = socket.create_connection(self.upstream)
            except TimeoutError:
                continue
            except OSError:
                return
            self.accepted += 1
            self._open.extend([client, upstream])
            for source, sink in ((client, upstream), (upstream, client)):
                threading.Thread(
                    target=self._pump, args=(source, sink), daemon=True
                ).start()

    def _pump(self, source: socket.socket, sink: socket.socket) -> None:
        try:
            while not self._stop.is_set():
                if self._frozen.is_set():
                    time.sleep(0.05)  # hold the bytes, answer nothing
                    continue
                readable, _, _ = select.select([source], [], [], 0.1)
                if readable:
                    data = source.recv(65536)
                    if not data:
                        return
                    sink.sendall(data)
        except OSError:
            return
        finally:
            for sock in (source, sink):
                with contextlib.suppress(OSError):
                    sock.close()


@pytest.fixture
def proxy(settings: Settings) -> Iterator[FreezableProxy]:
    url = settings.engine_url
    assert url.host is not None and url.port is not None
    made = FreezableProxy((url.host, url.port))
    yield made
    made.stop()


@pytest.fixture
def settings_via(settings: Settings) -> Callable[[int], Settings]:
    """The real settings, pointed at a proxy port instead of Postgres itself."""

    def build(port: int) -> Settings:
        url = settings.engine_url.set(host="127.0.0.1", port=port)
        value = SecretStr(url.render_as_string(hide_password=False))
        return settings.model_copy(update={"database_url": value})

    return build


# --- T007: real users from local Auth ----------------------------------------------

THROWAWAY_PREFIX = "t007-"


@dataclass(frozen=True)
class AuthUser:
    """A throwaway user made through local Auth: their id, address and access token."""

    id: uuid.UUID
    email: str
    token: str


def stack_value(name: str) -> str:
    """A value `make up` wrote to the root `.env` (the environment wins)."""
    value = os.environ.get(name) or dotenv_values(REPO_ROOT / ".env").get(name)
    assert value, f"{name} is not set. Run make up."
    return value


@pytest.fixture(scope="session")
def publishable_key() -> str:
    """The local stack's publishable key, as a browser would hold it."""
    return stack_value("SUPABASE_PUBLISHABLE_KEY")


def token_skew_seconds(token: str, now: float) -> float:
    """How far the token's `iat` is ahead of `now` (negative: behind). The claim is read
    without checking the signature: this is about clocks, not trust."""
    issued = jwt.decode(token, options={"verify_signature": False})["iat"]
    return float(issued) - now


def token_clock_skew(token: str, now: float) -> str | None:
    """The message to fail with when the token's `iat` differs from `now` by more than
    the API's leeway, or None. The API allows a few seconds of difference."""
    skew = token_skew_seconds(token, now)
    if abs(skew) <= LEEWAY_SECONDS:
        return None
    return (
        f"clock skew: the token was issued {skew:+.0f} s from this machine's clock, "
        f"more than the API's {LEEWAY_SECONDS} s leeway. The Docker VM clock is off: "
        "restart Docker Desktop (make down, make up)."
    )


@pytest.fixture(scope="session")
def clock_skew() -> Callable[[str, float], str | None]:
    """`token_clock_skew` for test files, which cannot import this module."""
    return token_clock_skew


def sign_up(settings: Settings, email: str) -> AuthUser:
    """One sign-up through local Auth (confirmations are off locally). Local Auth allows
    30 sign-ups and sign-ins per 5 minutes per IP, so callers make as few as they
    can."""
    response = httpx.post(
        f"{settings.supabase_url}/auth/v1/signup",
        headers={"apikey": stack_value("SUPABASE_PUBLISHABLE_KEY")},
        json={"email": email, "password": f"Pw-{uuid.uuid4().hex}"},
        timeout=10,
    )
    assert response.status_code == 200, f"sign-up gave HTTP {response.status_code}"
    body = response.json()
    token = str(body["access_token"])
    # A Docker Desktop VM clock that drifted (after the laptop slept) would make every
    # real token fail with a bare 401.
    now = time.time()
    print(f"token clock skew: {token_skew_seconds(token, now):+.1f} s")
    message = token_clock_skew(token, now)
    assert message is None, message
    return AuthUser(id=uuid.UUID(body["user"]["id"]), email=email, token=token)


@pytest.fixture(scope="session")
def auth_users(admin_sql: AdminSql) -> Iterator[tuple[AuthUser, AuthUser]]:
    """Two real users, A and B: two sign-ups per run, made on first use and deleted when
    the run ends. Only this run's users are touched (their addresses carry a random run
    tag), so two runs on the shared stack do not delete each other's users. Users older
    than an hour, left by a run that was killed, are swept at the start."""
    settings = load_settings()
    run = uuid.uuid4().hex[:10]
    mine = f"email like '{THROWAWAY_PREFIX}%-{run}@example.com'"
    admin_sql(
        f"delete from auth.users where email like '{THROWAWAY_PREFIX}%' "
        "and created_at < now() - interval '1 hour'"
    )
    try:
        yield (
            sign_up(settings, f"{THROWAWAY_PREFIX}a-{run}@example.com"),
            sign_up(settings, f"{THROWAWAY_PREFIX}b-{run}@example.com"),
        )
    finally:
        admin_sql(f"delete from auth.users where {mine}")
        assert admin_sql(f"select count(*) from auth.users where {mine}") == ["0"]
