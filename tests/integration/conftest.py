"""Integration stage: real local Postgres, reached exactly as the API reaches it.

Settings come from `load_settings()` (the root `.env` plus the environment) and the
engine from `aibos_api.core.db`. If the stack is not there, the whole run stops with a
failure: an integration stage that skips is a stage that passed by doing nothing.
Only the host and port are ever printed, never the password or the full URL.
"""

import contextlib
import re
import select
import socket
import subprocess
import threading
import time
from collections.abc import AsyncIterator, Callable, Iterator
from pathlib import Path

import psycopg
import pytest
from aibos_api.core.db import create_engine
from aibos_api.core.settings import Settings, load_settings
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
