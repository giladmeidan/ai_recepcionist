"""Integration stage: real local Postgres, reached exactly as the API reaches it.

Settings come from `load_settings()` (the root `.env` plus the environment) and the
engine from `aibos_api.core.db`. If the stack is not there, the whole run stops with a
failure: an integration stage that skips is a stage that passed by doing nothing.
Only the host and port are ever printed, never the password or the full URL.
"""

import contextlib
import os
import re
import secrets
import select
import socket
import subprocess
import threading
import time
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import jwt
import psycopg
import pytest
from aibos_api.core import db
from aibos_api.core.db import create_engine
from aibos_api.core.settings import Settings, load_settings
from aibos_api.modules.identity._jwt import LEEWAY_SECONDS
from dotenv import dotenv_values
from pydantic import SecretStr, ValidationError
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.pool import Pool

from tests.support.stack import chosen, db_container, db_port
from tests.support.throwaway_db import OPEN_DATABASES, psql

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
    result = subprocess.run(
        ["docker", "exec", "-i", db_container()]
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
    if url.port != db_port():
        # The admin SQL goes to the container .env names, so the two must agree (T391).
        pytest.exit(
            f"integration: DATABASE_URL has port {url.port}, but this checkout uses "
            f"the {chosen()} stack (port {db_port()}). Unset DATABASE_URL, or "
            "run make up.",
            returncode=1,
        )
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


@pytest.fixture(scope="session", autouse=True)
def api_login_holds_nothing_but_authenticated(stack_is_up: None) -> Iterator[None]:
    """T043 (R1): once the worker login exists on the cluster, the real `aibos_api` may
    be a member of `authenticated` only. No fixture may leave a grant to a real role
    (a replay of an older role file that fails inside its transaction leaves nothing,
    but a replay that commits would give the API the job or queue role back). Checked
    when the run starts and again when it ends."""
    from tests.support.throwaway_db import api_login_grants_beyond_authenticated

    before = api_login_grants_beyond_authenticated()
    if before:
        pytest.exit(
            f"integration: aibos_api holds {before} on this cluster; after T043 it may "
            "be a member of authenticated only (role|grantor). Nothing was run.",
            returncode=1,
        )
    yield
    after = api_login_grants_beyond_authenticated()
    assert not after, (
        f"this run left aibos_api holding {after}: a fixture committed a grant to a "
        "real role (role|grantor)"
    )


# T383: a database before the migration (`real` until its merge window) is left alone.
_NO_COUNTS = (
    "do $$ begin if to_regclass('private.limit_uses') is not null then "
    "delete from private.limit_uses{where}; end if; end $$"
)
# The users this process signed up. On the shared database only their counts and their
# businesses' are removed: another run's, and a running app's, stay.
_SIGNED_UP: set[uuid.UUID] = set()


def _own_counts() -> str:
    users = f"any('{{{','.join(sorted(map(str, _SIGNED_UP)))}}}'::uuid[])"
    return _NO_COUNTS.format(
        where=f" where subject_id = {users} or subject_id in "
        f"(select id from public.businesses where created_by = {users})"
    )


# The databases an engine of this process has used since the counts were last emptied.
_USED: set[str] = set()


@event.listens_for(Pool, "checkout")
def _note_the_database(_connection: Any, record: Any, _proxy: Any) -> None:
    _USED.add(record.driver_connection.info.dbname)


@pytest.fixture(autouse=True)
def no_limit_is_used_yet(stack_is_up: None) -> None:
    """T383: the per-user limits are counted in the database, so a count outlives the
    app that made it, and the run's two users are shared by every test. Each test starts
    with nothing of theirs counted on the shared database, and nothing at all on a
    throwaway one. Only the databases used since the last time are emptied: most
    files keep theirs open until the run ends, and a connection to each would fill
    Postgres."""
    if _SIGNED_UP:
        psql("postgres", _own_counts())
    for database in _USED & OPEN_DATABASES:
        psql(database, _NO_COUNTS.format(where=""))
    _USED.clear()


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


def engine_without_connect_check(settings: Settings) -> AsyncEngine:
    """An engine on `settings`' worker URL with NO connect check, for the one test shape
    whose throwaway login is both worker-shaped and (lent the right for that test) a
    user's: it plays the old API login that held both, which no guard allows on a real
    login. The caller disposes it. Use nowhere else."""
    created = create_engine(settings, login="worker")
    event.remove(created.sync_engine, "connect", db.refuse_bypass_or_user_role)
    return created


@pytest.fixture
async def scope_engine(settings: Settings) -> AsyncIterator[AsyncEngine]:
    """An engine on `settings`' worker login with the worker guard (T043): what a job
    scope runs on. `engine` carries the API's guard, for the enqueue side. A module
    whose throwaway login plays both (the queue tests) sets `worker_database_url` in
    its own `settings`."""
    created = create_engine(settings, login="worker")
    try:
        yield created
    finally:
        await created.dispose()


class FreezableProxy:
    """A TCP proxy in front of the real Postgres that can stall or close connections.

    `freeze()` makes it stop forwarding, so an established connection goes silent (a
    half-open or paused server); `kill_connections()` closes every connection (a
    restarted server). Nothing is written to the database through it.

    `freeze()` returns only when nothing more will be forwarded (T049): each pump thread
    marks itself parked when it sees the flag at the top of a pass, and `freeze()` waits
    for every live pump, so the chunk a pump was still waiting for is forwarded before
    `freeze()` returns and nothing after. A pump stuck in `sendall` cannot park: the
    wait is bounded and then fails with "did not go quiet" instead of hanging. A closed
    or killed connection's pumps unregister and never count. `thaw()` only clears the
    flag.
    """

    QUIESCE_SECONDS = 2.0
    POLL_SECONDS = 0.05  # the longest a pump waits before it looks at the flag again

    def __init__(self, upstream: tuple[str, int]) -> None:
        self.upstream = upstream
        self.accepted = 0
        self._frozen = threading.Event()
        self._stop = threading.Event()
        self._server: socket.socket | None = None
        self._open: list[socket.socket] = []
        self._pumps: set[threading.Thread] = set()  # live pumps, guarded by _changed
        self._parked: set[threading.Thread] = set()  # those that saw the flag set
        self._changed = threading.Condition()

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

    def freeze(self, quiesce_seconds: float | None = None) -> None:
        """Stop forwarding, and return only when every live pump has seen the flag."""
        limit = self.QUIESCE_SECONDS if quiesce_seconds is None else quiesce_seconds
        deadline = time.monotonic() + limit
        with self._changed:  # the flag changes only under the lock (see `_look`)
            self._frozen.set()
            while self._pumps - self._parked:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    still = len(self._pumps - self._parked)
                    raise TimeoutError(
                        f"the proxy did not go quiet within {limit} s: "
                        f"{still} pump(s) are still forwarding"
                    )
                self._changed.wait(remaining)

    def thaw(self) -> None:
        with self._changed:
            self._frozen.clear()
            self._parked.clear()  # a second freeze waits for every pump to look again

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
                pump = threading.Thread(
                    target=self._pump, args=(source, sink), daemon=True
                )
                with self._changed:  # known before it runs, so freeze() waits for it
                    self._pumps.add(pump)
                pump.start()

    def _look(self, me: threading.Thread) -> bool:
        """Top of a pass: record whether this pump has seen the flag. True: frozen."""
        with self._changed:  # read under the lock: a stale reading cannot park a pump
            frozen = self._frozen.is_set()
            if frozen:
                self._parked.add(me)
            else:
                self._parked.discard(me)
            self._changed.notify_all()
        return frozen

    def _pump(self, source: socket.socket, sink: socket.socket) -> None:
        me = threading.current_thread()
        try:
            while not self._stop.is_set():
                if self._look(me):
                    time.sleep(self.POLL_SECONDS)  # hold the bytes, answer nothing
                    continue
                readable, _, _ = select.select([source], [], [], self.POLL_SECONDS)
                if readable:
                    data = source.recv(65536)
                    if not data:
                        return
                    sink.sendall(data)
        except (OSError, ValueError):  # closed under us (kill_connections, stop)
            return
        finally:
            with self._changed:
                self._pumps.discard(me)
                self._parked.discard(me)
                self._changed.notify_all()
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
def make_proxy() -> Iterator[Callable[[tuple[str, int]], FreezableProxy]]:
    """`FreezableProxy` for test files, which cannot import this module: a proxy in
    front of any upstream (a local test server, say), all stopped at the end of the
    test."""
    made: list[FreezableProxy] = []

    def build(upstream: tuple[str, int]) -> FreezableProxy:
        made.append(FreezableProxy(upstream))
        return made[-1]

    yield build
    for each in made:
        each.stop()


@pytest.fixture
def settings_via(settings: Settings) -> Callable[[int], Settings]:
    """The real settings, pointed at a proxy port instead of Postgres itself."""

    def build(port: int) -> Settings:
        url = settings.engine_url.set(host="127.0.0.1", port=port)
        value = SecretStr(url.render_as_string(hide_password=False))
        update = {"database_url": value}
        if settings.worker_database_url.get_secret_value():  # T043: both logins
            worker = settings.worker_engine_url.set(host="127.0.0.1", port=port)
            update["worker_database_url"] = SecretStr(
                worker.render_as_string(hide_password=False)
            )
        return settings.model_copy(update=update)

    return build


# --- T049: the run tag of the queue test schemas -------------------------------------

QUEUE_SCHEMA_PREFIX = (
    "aibos_jobs_test_"  # the queue tests' own prefix (test_job_queue.py)
)


def drop_tagged_queue_schemas(admin_sql: AdminSql, tag: str) -> list[str]:
    """Drop the queue test schemas of the run `tag` and nothing else; return the names.

    A name is this run's only when it is the prefix, exactly this tag, then 24 more hex
    digits (the shape `queue_schema_name` makes). Another session's schemas (another
    tag, which may be in flight) and the bare names an older checkout made never match.
    The match is checked again before every drop."""
    assert re.fullmatch(r"[0-9a-f]{8}", tag), "a run tag is 8 hex digits"
    shape = re.compile(rf"{QUEUE_SCHEMA_PREFIX}{tag}[0-9a-f]{{24}}")
    found = admin_sql(
        "select nspname from pg_namespace "
        f"where nspname ~ '^{QUEUE_SCHEMA_PREFIX}{tag}[0-9a-f]{{24}}$' order by 1"
    )
    assert all(shape.fullmatch(name) for name in found)
    if found:
        admin_sql(
            "\n".join(f'drop schema if exists "{name}" cascade;' for name in found)
        )
    return found


@pytest.fixture(scope="session")
def drop_run_queue_schemas(admin_sql: AdminSql) -> Callable[[str], list[str]]:
    """`drop_tagged_queue_schemas` for test files, which cannot import this module."""
    return lambda tag: drop_tagged_queue_schemas(admin_sql, tag)


def assert_no_queue_leftovers(admin_sql: AdminSql, tag: str) -> None:
    """Drop the schemas of the run `tag` that are still there, and fail naming how many:
    a creator that missed its `finally` left them."""
    left = drop_tagged_queue_schemas(admin_sql, tag)
    assert not left, (
        f"{len(left)} queue test schema(s) of run {tag} were left behind (a creator "
        f"missed its finally); dropped now: {', '.join(left)}"
    )


def sweep_queue_run(admin_sql: AdminSql, tag: str, seconds: float = 10.0) -> list[str]:
    """Drop the run `tag`'s schemas, waiting for an install that was cut off to finish.

    When a Ctrl-C stops the host-side `docker exec`, the `psql` inside the container
    keeps running and commits its schemas afterwards, so one listing and one drop can
    miss them (T049, found on re-verification). This drops, then asks again until no
    other `psql` backend is busy and a listing finds nothing, twice in a row, or
    `seconds` have passed. A backend of another session that is busy delays the end,
    never the drop. Returns every name it dropped."""
    busy = (
        "select count(*) from pg_stat_activity where application_name = 'psql' "
        "and state <> 'idle' and pid <> pg_backend_pid()"
    )
    dropped: list[str] = []
    quiet = 0
    deadline = time.monotonic() + seconds
    while True:
        others = admin_sql(busy) != ["0"]
        left = drop_tagged_queue_schemas(admin_sql, tag)
        dropped += left
        quiet = 0 if others or left else quiet + 1
        if quiet >= 2 or time.monotonic() >= deadline:
            return dropped
        time.sleep(0.1)


@pytest.fixture(scope="session")
def sweep_run_queue_schemas(admin_sql: AdminSql) -> Callable[[str], list[str]]:
    """`sweep_queue_run` for test files, which cannot import this module."""
    return lambda tag: sweep_queue_run(admin_sql, tag)


@pytest.fixture(scope="session")
def check_queue_leftovers(admin_sql: AdminSql) -> Callable[[str], None]:
    """`assert_no_queue_leftovers` for test files, which cannot import this module."""
    return lambda tag: assert_no_queue_leftovers(admin_sql, tag)


_RUN_TAGS: list[
    str
] = []  # tags made in this process whose end-of-run check has not run


@pytest.fixture(scope="session")
def queue_run_tag(admin_sql: AdminSql) -> Iterator[str]:
    """One tag per run (8 hex digits), part of every queue test schema's name.

    At the end of the session it looks for schemas with this run's tag only: a creator
    that missed its `finally` left one. It drops them and fails, naming how many. It
    never lists or drops any other name, so another session's in-flight schemas are
    safe. A run that is killed leaves its schemas behind: the query in
    docs/process/testing.md finds them."""
    tag = secrets.token_hex(4)
    print(f"queue test run tag: {tag}")
    _RUN_TAGS.append(tag)
    yield tag
    try:
        assert_no_queue_leftovers(admin_sql, tag)
    finally:
        _RUN_TAGS.remove(tag)


@pytest.hookimpl(wrapper=True)
def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> Iterator[None]:
    """The sweep for a Ctrl-C that lands inside an async test (T049).

    A `KeyboardInterrupt` raised inside an async test body kills anyio's runner task,
    and the next async fixture teardown re-raises it. pytest does not catch that in
    `teardown_exact`, so every remaining finalizer is skipped, the `queue_run_tag`
    check above among them, and `_ensure_unconfigure` is skipped too (so there is no
    `pytest_unconfigure` to rely on). This wrapper's `finally` runs whatever the
    teardown did: it drops this run's schemas that are still there, by tag, as the
    fixture's check does. It adds no signal handler. What it cannot do: the throwaway
    roles (`t019q_*`, `t019l_*`, dropped by module fixtures that were skipped) stay,
    and a second Ctrl-C during the sweep stops it."""
    try:
        return (yield)
    finally:
        for tag in list(_RUN_TAGS):
            try:
                left = sweep_queue_run(run_admin_sql, tag)
            except (AssertionError, OSError, subprocess.SubprocessError) as error:
                print(
                    f"queue test run {tag}: the sweep failed ({type(error).__name__})"
                )
            else:
                print(f"queue test run {tag}: swept {len(left)} schema(s) left behind")
            _RUN_TAGS.remove(tag)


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
        "ask the owner to restart Docker Desktop (make down, make up)."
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
    user = AuthUser(id=uuid.UUID(body["user"]["id"]), email=email, token=token)
    _SIGNED_UP.add(user.id)
    return user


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
