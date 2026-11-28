"""`python -m aibos_workers` as a real process against the local stack (T034).

Every case runs on throwaway objects from the T019 seam (`test_job_queue.py`, imported,
not copied): a queue role and an API login (`t019q_` / `t019l_`), queue schemas
(`aibos_jobs_test_<hex>`), and here a few more throwaway logins (`t034_<hex>`, random
passwords, dropped in a `finally`). Nothing touches the real `aibos_queue`, `aibos_api`
or `procrastinate`, except the two cases that must run the real entry point
(`python -m aibos_workers`) and only read it: they never reach a fetch.

Two kinds of child process:
- the real entry, `python -m aibos_workers`, for what only the real command line
  can show (a login that can bypass RLS, a login that is not in the queue role);
- the test child, `python -c CHILD`, which calls `run_process` (the same function `main`
  calls, so the same error mapping) with a throwaway schema, queue role and shutdown
  bound. The command line has no such flags.

The password is only ever in a child's environment. Every child is killed in a `finally`
and every wait has a timeout, so a hang fails the test instead of the run.
"""

import os
import secrets
import signal
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

import procrastinate
import pytest
from aibos_api.core import db
from aibos_api.core.db import CONNECT_TIMEOUT_SECONDS
from aibos_api.core.jobs import procrastinate_adapter
from aibos_api.core.jobs.business import business_scope
from aibos_api.core.jobs.procrastinate_adapter import (
    JobQueueNotInstalled,
    JobQueueUnavailable,
    ProcrastinateJobQueue,
)
from aibos_api.core.settings import Settings, load_settings
from aibos_workers.sample import PING, PingPayload
from aibos_workers.worker import DEV_SAMPLE_BUSINESS_ID, HANDLERS
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.conftest import REPO_ROOT, AdminSql, FreezableProxy
from tests.integration.test_job_queue import (
    QueueRoles,
    QueueSchema,
    SchemaPool,
    create_queue_roles,
    drop_queue_roles,
    enqueue,
    login_settings,
)

pytestmark = pytest.mark.anyio

SHUTDOWN_SECONDS = 2.0  # the children's bound: short, so nothing waits long
STOP_WITHIN_SECONDS = 5
CHILD = """
import sys
from aibos_workers.worker import Options, run_process
schema, role, timeout, drain, sample = sys.argv[1:6]
raise SystemExit(
    run_process(
        Options(drain=drain == "1", enqueue_sample=sample == "1"),
        schema=schema,
        queue_role=role,
        shutdown_timeout=float(timeout),
    )
)
"""


# --- fixtures ------------------------------------------------------------------------


@pytest.fixture(scope="module")
def queue_roles(admin_sql: AdminSql) -> Iterator[QueueRoles]:
    roles = create_queue_roles(admin_sql)
    try:
        yield roles
    finally:
        drop_queue_roles(admin_sql, roles)


@pytest.fixture(scope="module")
def schema_pool(admin_sql: AdminSql, queue_roles: QueueRoles) -> Iterator[SchemaPool]:
    pool = SchemaPool(admin_sql, queue_roles)
    try:
        yield pool
    finally:
        pool.close()


@pytest.fixture
def settings(queue_roles: QueueRoles) -> Settings:
    """Overrides conftest's: the `engine` fixture and the children log in as the
    throwaway API login."""
    return login_settings(load_settings(), queue_roles)


@pytest.fixture
def queue_schema(schema_pool: SchemaPool) -> QueueSchema:
    return schema_pool.take()


class Logins:
    """Throwaway logins (`t034_<hex>`, random passwords) made through `admin_sql`."""

    def __init__(self, admin_sql: AdminSql) -> None:
        self.admin_sql = admin_sql
        self.made: list[str] = []
        self.passwords: dict[str, str] = {}
        self.base = load_settings()

    def role(self, options: str) -> str:
        name = f"t034_{secrets.token_hex(4)}"
        self.passwords[name] = secrets.token_hex(16)
        self.admin_sql(
            f"create role {name} {options} password '{self.passwords[name]}'"
            if "login" in options
            else f"create role {name} {options}"
        )
        self.made.append(name)
        return name

    def url_for(self, name: str) -> str:
        url = self.base.engine_url.set(username=name, password=self.passwords[name])
        return url.render_as_string(hide_password=False)


@pytest.fixture
def logins(admin_sql: AdminSql) -> Iterator[Logins]:
    made = Logins(admin_sql)
    try:
        yield made
    finally:
        failed: list[str] = []
        for name in reversed(made.made):  # logins first, then the roles they could use
            try:
                admin_sql(f"drop role if exists {name}")
            except Exception:  # noqa: BLE001 - keep dropping: a leftover role is worse
                failed.append(name)
        assert not failed, f"could not drop {failed}"


# --- processes -----------------------------------------------------------------------


@dataclass
class Child:
    """A running process with its output collected by reader threads."""

    process: subprocess.Popen[str]
    secrets_: list[str]
    stdout: list[str] = field(default_factory=list)
    stderr: list[str] = field(default_factory=list)
    started_at: float = field(default_factory=time.monotonic)
    readers: list[threading.Thread] = field(default_factory=list)
    changed: threading.Condition = field(default_factory=threading.Condition)

    def __post_init__(self) -> None:
        assert self.process.stdout is not None and self.process.stderr is not None
        for stream, sink in (
            (self.process.stdout, self.stdout),
            (self.process.stderr, self.stderr),
        ):
            reader = threading.Thread(
                target=self._pump, args=(stream, sink), daemon=True
            )
            reader.start()
            self.readers.append(reader)

    def _pump(self, stream: Any, sink: list[str]) -> None:
        for line in stream:
            with self.changed:
                sink.append(line.rstrip("\n"))
                self.changed.notify_all()
        with self.changed:  # EOF: wake a waiter whose process has exited
            self.changed.notify_all()

    def wait_for_line(self, text_: str, timeout: float = 20) -> None:
        """Block until a stdout line holds `text_`; woken by the reader, not polling,
        so a signal can follow the line within microseconds."""

        def seen() -> bool:
            return any(text_ in line for line in self.stdout) or (
                self.process.poll() is not None
            )

        with self.changed:
            self.changed.wait_for(seen, timeout=timeout)
        assert any(text_ in line for line in self.stdout), (
            f"no {text_!r} line in {timeout} s: {self.stdout}"
        )

    def finish(self, timeout: float) -> int:
        """Wait for the exit (failing the test on overrun) and let the readers drain."""
        try:
            code = self.process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            raise AssertionError(
                f"still running after {timeout} s: {self.stdout}"
            ) from None
        for reader in self.readers:  # they end at EOF: every line has been read
            reader.join(timeout=10)
        return code

    def assert_clean_output(self) -> None:
        """No secret anywhere, every stdout line is JSON, no traceback."""
        import json

        everything = "\n".join(self.stdout + self.stderr)
        assert all(secret not in everything for secret in self.secrets_)
        assert "postgresql://" not in everything and "Traceback" not in everything
        for line in self.stdout:
            assert isinstance(json.loads(line), dict), line

    def json_lines(self) -> list[dict[str, Any]]:
        import json

        return [json.loads(line) for line in self.stdout]

    def one_error_line(self) -> dict[str, Any]:
        self.assert_clean_output()
        assert self.stderr == [], self.stderr
        (entry,) = self.json_lines()
        assert entry["level"] == "ERROR"
        return entry


@pytest.fixture
def spawn(settings: Settings) -> Iterator[Callable[..., Child]]:
    """Start a process with an explicit environment; every one is killed afterwards."""
    started: list[subprocess.Popen[str]] = []

    def start(
        argv: list[str],
        *,
        database_url: str | None = None,
        env: dict[str, str] | None = None,
    ) -> Child:
        url = database_url or settings.database_url.get_secret_value()
        environment = {
            "PATH": os.environ["PATH"],
            "DATABASE_URL": url,
            "SUPABASE_URL": settings.supabase_url,
            "APP_ENV": "local",
            "LOG_LEVEL": "INFO",  # pinned: the root .env may set another
            **(env or {}),
        }
        process = subprocess.Popen(
            argv,
            cwd=REPO_ROOT,
            env=environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        started.append(process)
        password = db_password(url)
        return Child(process, [password])

    yield start
    for process in started:
        if process.poll() is None:
            process.kill()
        process.wait(timeout=10)


def db_password(url: str) -> str:
    from sqlalchemy.engine import make_url

    password = make_url(url).password
    assert password
    return password


def child_argv(
    schema: str, queue_role: str, *, drain: bool, sample: bool = False
) -> list[str]:
    return [
        sys.executable,
        "-c",
        CHILD,
        schema,
        queue_role,
        str(SHUTDOWN_SECONDS),
        "1" if drain else "0",
        "1" if sample else "0",
    ]


REAL_ENTRY = [sys.executable, "-m", "aibos_workers", "--drain"]


# --- helpers over the queue ----------------------------------------------------------


def jobs_in(admin_sql: AdminSql, schema: str) -> list[str]:
    """`status|attempts` of every job in the throwaway schema, oldest first."""
    assert schema.startswith("aibos_jobs_test_")
    return admin_sql(
        "select status || '|' || attempts "
        f'from "{schema}".procrastinate_jobs order by id'
    )


def workers_in(admin_sql: AdminSql, schema: str) -> int:
    assert schema.startswith("aibos_jobs_test_")
    return int(admin_sql(f'select count(*) from "{schema}".procrastinate_workers')[0])


@pytest.fixture
def queue(settings: Settings, queue_schema: QueueSchema) -> ProcrastinateJobQueue:
    return ProcrastinateJobQueue(
        settings, [PING], schema=queue_schema, queue_role=queue_schema.queue_role
    )


async def queue_pings(
    engine: AsyncEngine, queue: ProcrastinateJobQueue, count: int
) -> None:
    for number in range(count):
        await enqueue(
            engine,
            queue,
            PING,
            PingPayload(note=f"t034-{number}"),
            business_id=uuid.uuid4(),
        )


# --- AC 5: --drain runs what is queued and exits 0 -----------------------------------


def test_drain_on_an_empty_queue_exits_zero(
    spawn: Callable[..., Child], queue_schema: QueueSchema, admin_sql: AdminSql
) -> None:
    child = spawn(child_argv(queue_schema, queue_schema.queue_role, drain=True))
    assert child.finish(30) == 0
    child.assert_clean_output()
    assert child.stderr == []
    assert "worker started" in [line["message"] for line in child.json_lines()]
    assert jobs_in(admin_sql, queue_schema) == []


async def test_drain_runs_three_queued_jobs_and_exits_zero(
    spawn: Callable[..., Child],
    queue_schema: QueueSchema,
    queue: ProcrastinateJobQueue,
    engine: AsyncEngine,
    admin_sql: AdminSql,
) -> None:
    await queue_pings(engine, queue, 3)
    child = spawn(child_argv(queue_schema, queue_schema.queue_role, drain=True))
    assert child.finish(30) == 0
    assert child.stderr == []
    child.assert_clean_output()
    lines = child.json_lines()
    # The library logs its own start-up lines first; ours comes with the handlers in.
    (started,) = [line for line in lines if line["message"] == "worker started"]
    assert started["schema"] == str(queue_schema)
    assert started["jobs"] == ["sample.ping"]
    assert started["concurrency"] == 1
    assert started["shutdown_timeout_seconds"] == SHUTDOWN_SECONDS
    assert "://" not in str(started)
    assert [line["message"] for line in lines].count("sample job ran") == 3
    assert lines[-1]["message"] == "worker stopped"
    assert jobs_in(admin_sql, queue_schema) == ["succeeded|1"] * 3
    assert workers_in(admin_sql, queue_schema) == 0


# --- AC 6: one signal stops an idle worker, with exit 0 ------------------------------


@pytest.mark.parametrize(
    "sig", [signal.SIGTERM, signal.SIGINT], ids=["SIGTERM", "SIGINT"]
)
def test_one_signal_stops_an_idle_worker_with_exit_zero(
    sig: signal.Signals,
    spawn: Callable[..., Child],
    queue_schema: QueueSchema,
    admin_sql: AdminSql,
) -> None:
    child = spawn(child_argv(queue_schema, queue_schema.queue_role, drain=False))
    child.wait_for_line("worker started")
    # No settling time: the line is logged only once the handlers are installed.
    child.process.send_signal(sig)
    sent_at = time.monotonic()
    assert child.finish(STOP_WITHIN_SECONDS) == 0
    assert time.monotonic() - sent_at < STOP_WITHIN_SECONDS
    child.assert_clean_output()
    assert child.stderr == []
    messages = [line["message"] for line in child.json_lines()]
    assert messages.index("worker started") < messages.index("worker stopped")
    assert messages[-1] == "worker stopped"
    assert workers_in(admin_sql, queue_schema) == 0


async def test_the_adapter_passes_the_signal_handlers_the_bound_and_concurrency_one(
    queue: ProcrastinateJobQueue,
    engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[dict[str, Any]] = []
    real = procrastinate.App.run_worker_async

    async def spy(self: procrastinate.App, **kwargs: Any) -> None:
        seen.append(dict(kwargs))
        # The real call, but never with real handlers in the test process.
        await real(self, **{**kwargs, "install_signal_handlers": False})

    monkeypatch.setattr(procrastinate.App, "run_worker_async", spy)
    await queue.run_worker(
        HANDLERS,
        business_scope(engine),
        wait=False,
        install_signal_handlers=True,
        shutdown_timeout=7.5,
    )
    (call,) = seen
    assert call["install_signal_handlers"] is True
    assert call["shutdown_graceful_timeout"] == 7.5  # never None: that waits forever
    assert call["concurrency"] == 1


# --- AC 8: a database that never answers ---------------------------------------------


def test_a_database_that_never_answers_is_one_line_within_the_bound(
    spawn: Callable[..., Child],
    queue_schema: QueueSchema,
    settings: Settings,
    proxy: FreezableProxy,
    settings_via: Callable[[int], Settings],
) -> None:
    port = proxy.start()
    proxy.freeze()  # accepts the connection and says nothing, before the start
    url = settings_via(port).database_url.get_secret_value()
    child = spawn(
        child_argv(queue_schema, queue_schema.queue_role, drain=True), database_url=url
    )
    assert child.finish(2 * CONNECT_TIMEOUT_SECONDS + 5) == 1
    message = child.one_error_line()["message"]
    assert f"127.0.0.1:{port}" in message and "make up" in message


# --- AC 9: a login that can bypass RLS never starts a worker -------------------------


def bypass_logins(logins: Logins) -> dict[str, str]:
    """The two shapes: a login that has BYPASSRLS, and one that may SET ROLE to a
    NOLOGIN role that has it."""
    plain = logins.role("login bypassrls")
    hidden_role = logins.role("nologin bypassrls")
    via = logins.role("login nobypassrls")
    logins.admin_sql(f"grant {hidden_role} to {via} with set true, inherit false")
    return {"bypassrls": plain, "set_role_to_bypassrls": via}


@pytest.mark.parametrize("kind", ["bypassrls", "set_role_to_bypassrls"])
def test_the_real_entry_refuses_a_login_that_can_bypass_rls(
    kind: str, spawn: Callable[..., Child], logins: Logins
) -> None:
    login = bypass_logins(logins)[kind]
    child = spawn(REAL_ENTRY, database_url=logins.url_for(login))
    assert child.finish(15) == 1
    entry = child.one_error_line()
    expected = db.bypass_refusal(
        db.RoleFacts(
            login, is_superuser=False, bypasses_rls=True, can_set_bypass_role=True
        )
    )
    assert entry["message"] == expected
    assert "worker started" not in [line["message"] for line in child.json_lines()]


# --- AC 10 (W3): the refusal comes before any fetch ----------------------------------


@pytest.mark.parametrize("kind", ["bypassrls", "set_role_to_bypassrls"])
async def test_a_bypass_login_with_a_job_waiting_fetches_nothing(
    kind: str,
    spawn: Callable[..., Child],
    logins: Logins,
    queue_schema: QueueSchema,
    queue: ProcrastinateJobQueue,
    engine: AsyncEngine,
    admin_sql: AdminSql,
) -> None:
    login = bypass_logins(logins)[kind]
    # Give it every right the real worker login has, so only the refusal stops it.
    admin_sql(
        f"grant {queue_schema.queue_role} to {login} with set true, inherit false"
    )
    await queue_pings(engine, queue, 1)
    assert jobs_in(admin_sql, queue_schema) == ["todo|0"]

    child = spawn(
        child_argv(queue_schema, queue_schema.queue_role, drain=True),
        database_url=logins.url_for(login),
    )
    assert child.finish(15) == 1
    # Not "one line": with the startup check removed, the pool's own refusal also logs.
    child.assert_clean_output()
    assert any(line["level"] == "ERROR" for line in child.json_lines())
    assert "worker started" not in [line["message"] for line in child.json_lines()]
    assert jobs_in(admin_sql, queue_schema) == ["todo|0"]  # not fetched, not attempted
    assert workers_in(admin_sql, queue_schema) == 0  # never registered


# --- AC 11: the queue is not installed -----------------------------------------------


def test_a_login_outside_the_queue_role_gets_one_line_naming_it_and_the_runbook(
    spawn: Callable[..., Child], logins: Logins
) -> None:
    login = logins.role("login nobypassrls")  # no `aibos_queue` membership
    started = time.monotonic()
    child = spawn(REAL_ENTRY, database_url=logins.url_for(login))
    assert child.finish(10) == 1
    assert time.monotonic() - started < 10
    message = child.one_error_line()["message"]
    assert "aibos_queue" in message and "docs/runbooks/job-queue.md" in message


def test_a_schema_that_does_not_exist_gets_one_line_naming_it(
    spawn: Callable[..., Child], queue_schema: QueueSchema
) -> None:
    absent = f"t034_absent_{secrets.token_hex(4)}"
    started = time.monotonic()
    child = spawn(child_argv(absent, queue_schema.queue_role, drain=True))
    assert child.finish(10) == 1
    assert time.monotonic() - started < 10
    message = child.one_error_line()["message"]
    assert absent in message and "docs/runbooks/job-queue.md" in message


# --- AC 15: --enqueue-sample ---------------------------------------------------------


def test_enqueue_sample_with_drain_enqueues_one_ping_for_the_dev_business_and_runs_it(
    spawn: Callable[..., Child], queue_schema: QueueSchema, admin_sql: AdminSql
) -> None:
    child = spawn(
        child_argv(queue_schema, queue_schema.queue_role, drain=True, sample=True)
    )
    assert child.finish(30) == 0
    child.assert_clean_output()
    assert child.stderr == []
    assert admin_sql(
        f"select count(*) || '|' || coalesce(min(task_name), '') || '|' || "
        "coalesce(min(args->>'business_id'), '') "
        f'from "{queue_schema}".procrastinate_jobs'
    ) == [f"1|sample.ping|{DEV_SAMPLE_BUSINESS_ID}"]
    assert jobs_in(admin_sql, queue_schema) == ["succeeded|1"]
    (ran,) = [r for r in child.json_lines() if r["message"] == "sample job ran"]
    assert ran["business_id"] == str(DEV_SAMPLE_BUSINESS_ID)


# --- the command the owner runs: serve, run the sample, then stop on a signal --------


def test_serve_with_the_sample_runs_it_then_stops_on_one_sigint(
    spawn: Callable[..., Child], queue_schema: QueueSchema, admin_sql: AdminSql
) -> None:
    child = spawn(
        child_argv(queue_schema, queue_schema.queue_role, drain=False, sample=True)
    )
    child.wait_for_line("sample job ran")
    child.process.send_signal(signal.SIGINT)
    assert child.finish(STOP_WITHIN_SECONDS) == 0
    child.assert_clean_output()
    assert child.json_lines()[-1]["message"] == "worker stopped"
    assert jobs_in(admin_sql, queue_schema) == ["succeeded|1"]
    assert workers_in(admin_sql, queue_schema) == 0


# --- preflight branches the process cannot reach cheaply -----------------------------


async def test_preflight_names_a_missing_queue_role(
    settings: Settings, queue_schema: QueueSchema
) -> None:
    queue = ProcrastinateJobQueue(
        settings, [PING], schema=queue_schema, queue_role="t034_absent_role"
    )
    with pytest.raises(JobQueueNotInstalled, match="'t034_absent_role' does not exist"):
        await queue.preflight()


@pytest.mark.parametrize(
    "query", ["select 1 / 0", "select false, false, false where false"]
)
async def test_preflight_says_the_queue_could_not_be_checked_not_that_it_is_down(
    query: str,
    queue: ProcrastinateJobQueue,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(procrastinate_adapter, "_INSTALL_QUERY", query)
    with pytest.raises(JobQueueUnavailable, match="could not be checked") as raised:
        await queue.preflight()
    assert "cannot reach" not in str(raised.value)
