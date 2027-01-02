"""`python -m aibos_workers` as a real process against the local stack (T034).

Every case runs on throwaway objects from the T019 seam (`test_job_queue.py`, imported,
not copied): a queue role and an API login (`t019q_` / `t019l_`), queue schemas
(`aibos_jobs_test_<run tag><24 hex>`), and here a few more throwaway logins
(`t034_<hex>`, random passwords, dropped in a `finally`). Nothing touches the real
`aibos_queue`, `aibos_api` or `procrastinate`, except the two cases that must run the
real entry point (`python -m aibos_workers`) and only read it: they never reach a
fetch.

Two kinds of child process:
- the real entry, `python -m aibos_workers`, for what only the real command line
  can show (a login that can bypass RLS, a login that is not in the queue role);
- the test child, `python -c CHILD`, which calls `run_process` (the same function `main`
  calls, so the same error mapping) with a throwaway schema, queue role and shutdown
  bound. The command line has no such flags;
- the probe child (T053), `python -c PROBE_CHILD`: the same, with the probe job as its
  handler table (`run_process(handlers=...)`). The probe sleeps, writes then hangs,
  waits for a file or raises, and writes marks through its own session into a table in
  the test's schema, so a test sees which work was committed.

T053 adds real signals against running jobs (one, two, SIGKILL), a startup interrupt,
two workers on one queue, and failures while running (a refused login, a lost
connection). `alter role` and `pg_terminate_backend` run only on this file's per-test
`t034_` logins, filtered by name.

The password is only ever in a child's environment. Every child is killed in a `finally`
and every wait has a timeout, so a hang fails the test instead of the run.
"""

import asyncio
import logging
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
from pathlib import Path
from typing import Any, Literal

import procrastinate
import pytest
from aibos_api.core import db
from aibos_api.core.db import CONNECT_TIMEOUT_SECONDS
from aibos_api.core.jobs import procrastinate_adapter
from aibos_api.core.jobs.business import business_scope
from aibos_api.core.jobs.port import (
    Binding,
    JobContext,
    JobDefinition,
    JobId,
    JobQueueUnavailable,
    Lane,
)
from aibos_api.core.jobs.procrastinate_adapter import (
    JobQueueNotInstalled,
    ProcrastinateJobQueue,
)
from aibos_api.core.settings import Settings, load_settings
from aibos_workers.sample import PING, PingPayload
from aibos_workers.worker import DEV_SAMPLE_BUSINESS_ID, HANDLERS
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.conftest import REPO_ROOT, AdminSql, FreezableProxy
from tests.integration.test_job_queue import (
    QueueRoles,
    QueueSchema,
    SchemaPool,
    create_job_role,
    create_queue_roles,
    drop_job_role,
    drop_queue_roles,
    enqueue,
    login_settings,
)

pytestmark = pytest.mark.anyio

SHUTDOWN_SECONDS = 2.0  # the children's bound: short, so nothing waits long
STOP_WITHIN_SECONDS = 5
CHILD = """
import os
import sys
from aibos_workers.worker import Options, run_process
schema, role, timeout, drain, sample = sys.argv[1:6]
raise SystemExit(
    run_process(
        Options(drain=drain == "1", enqueue_sample=sample == "1"),
        schema=schema,
        queue_role=role,
        job_role=os.environ["T047_JOB_ROLE"],
        shutdown_timeout=float(timeout),
    )
)
"""
# The probe child (T053): the same `run_process`, with the probe job as its handler
# table (the `handlers` keyword; the command line has no such flag). With `swallow`, its
# preflight turns the startup cancel into another error (AC 5a).
PROBE_CHILD = """
import os
import sys
from aibos_workers.worker import Options, run_process
from tests.integration import test_worker_process as probe
schema, role, timeout, drain, swallow = sys.argv[1:6]
if swallow == "1":
    probe.swallow_the_startup_cancel()
raise SystemExit(
    run_process(
        Options(drain=drain == "1"),
        schema=schema,
        queue_role=role,
        job_role=os.environ["T047_JOB_ROLE"],
        shutdown_timeout=float(timeout),
        handlers=probe.probe_handlers(schema),
        sweep_interval=float(os.environ.get("T066_SWEEP_SECONDS", "60")),
    )
)
"""


# --- the probe job (T053, D1) --------------------------------------------------------

PROBE_LOGGER = logging.getLogger("t053.probe")
MARKS = "t053_marks"


class ProbePayload(BaseModel):
    """What the probe does: `sleep` (then mark), `write_then_hang` (mark, then wait
    forever), `gate` (wait for the file, then mark) or `raise`. The tag goes into the
    mark; the error text of `raise` comes from the child's environment (`T053_ERROR`),
    so it is in no job argument."""

    mode: Literal["sleep", "write_then_hang", "gate", "raise"]
    seconds: float = 0
    gate: str = ""
    tag: str = "t053"


PROBE = JobDefinition(name="t053.probe", payload_model=ProbePayload, max_attempts=1)
PROBE_RETRY = JobDefinition(
    name="t053.probe_retry", payload_model=ProbePayload, max_attempts=2
)


def probe_handlers(schema: str) -> tuple[Binding[Any], ...]:
    """The probe's bindings for a child that serves `schema`. Each mark is written
    through the handler's own session, so it commits or rolls back with the job."""
    assert schema.startswith("aibos_jobs_test_")
    insert = text(
        f'insert into "{schema}".{MARKS} (job_id, attempt, tag) '
        "values (:job_id, :attempt, :tag)"
    )

    async def mark(context: JobContext, payload: ProbePayload) -> None:
        values = {"job_id": context.job_id, "attempt": context.attempt}
        await context.session.execute(insert, {**values, "tag": payload.tag})
        PROBE_LOGGER.info("probe marked", extra={"fields": {"job_id": context.job_id}})

    async def handle(context: JobContext, payload: ProbePayload) -> None:
        PROBE_LOGGER.info("probe started", extra={"fields": {"job_id": context.job_id}})
        if payload.mode == "sleep":
            await asyncio.sleep(payload.seconds)
            await mark(context, payload)
        elif payload.mode == "write_then_hang":
            await mark(context, payload)
            await asyncio.Event().wait()
        elif payload.mode == "gate":
            while not Path(payload.gate).exists():
                await asyncio.sleep(0.02)
            await mark(context, payload)
        else:
            raise RuntimeError(os.environ.get("T053_ERROR", "t053 probe failed"))
        PROBE_LOGGER.info("probe done", extra={"fields": {"job_id": context.job_id}})

    return (Binding(PROBE, handle), Binding(PROBE_RETRY, handle))


def swallow_the_startup_cancel() -> None:
    """AC 5a, in the probe child only: a preflight that logs a marker, waits, and turns
    its `CancelledError` into another error, the failure T034 saw (Q4)."""

    async def preflight(self: ProcrastinateJobQueue) -> None:
        PROBE_LOGGER.info("t053 preflight waiting")
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            raise JobQueueUnavailable("t053 swallowed") from None

    ProcrastinateJobQueue.preflight = preflight  # type: ignore[method-assign]


# --- fixtures ------------------------------------------------------------------------


@pytest.fixture(scope="module")
def queue_roles(admin_sql: AdminSql) -> Iterator[QueueRoles]:
    roles = create_queue_roles(admin_sql)
    try:
        yield roles
    finally:
        drop_queue_roles(admin_sql, roles)


@pytest.fixture(scope="module")
def schema_pool(
    admin_sql: AdminSql, queue_roles: QueueRoles, queue_run_tag: str, job_role: str
) -> Iterator[SchemaPool]:
    # `job_role` is requested so that it is dropped after the schemas that grant to it.
    # Each schema grants it the principal migration's pair (`job_grants_sql`).
    pool = SchemaPool(admin_sql, queue_roles, queue_run_tag, job_role=job_role)
    try:
        yield pool
    finally:
        pool.close()


@pytest.fixture(scope="module")
def job_role(admin_sql: AdminSql, queue_roles: QueueRoles) -> Iterator[str]:
    """T047: a throwaway job role (`t047j_`), granted to the module's throwaway login
    with SET only, as the migration grants `aibos_job` to `aibos_api`. The children run
    every handler as it. Dropped after the schemas."""
    name = create_job_role(admin_sql, queue_roles.login)
    try:
        yield name
    finally:
        drop_job_role(admin_sql, name)


@pytest.fixture
def settings(queue_roles: QueueRoles) -> Settings:
    """Overrides conftest's: the `engine` fixture and the children log in as the
    throwaway API login."""
    base = login_settings(load_settings(), queue_roles)
    # The throwaway login is worker-shaped (T043): it is the worker's login here too.
    return base.model_copy(update={"worker_database_url": base.database_url})


@pytest.fixture
async def engine(scope_engine: AsyncEngine) -> AsyncEngine:
    """Overrides conftest's: the throwaway login is worker-shaped (T043, it holds the
    queue and job roles), so the engine every test here uses carries the worker guard;
    the API's guard refuses a login that is a member of those roles."""
    return scope_engine


@pytest.fixture
def queue_schema(schema_pool: SchemaPool) -> QueueSchema:
    """One seam schema, with the principal migration's pair for the job role: USAGE on
    it and EXECUTE on its enqueue function (the migration cannot make them in a seam
    schema; `SchemaPool` adds them)."""
    return schema_pool.take()


class Logins:
    """Throwaway logins (`t034_<hex>`, random passwords) made through `admin_sql`."""

    def __init__(self, admin_sql: AdminSql, job_role: str) -> None:
        self.admin_sql = admin_sql
        self.job_role = job_role  # T047: a per-test worker login may SET ROLE to it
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
def logins(admin_sql: AdminSql, job_role: str) -> Iterator[Logins]:
    made = Logins(admin_sql, job_role)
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
    secrets_: list[str] = field(repr=False)  # never in a failure message (T053)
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
def spawn(settings: Settings, job_role: str) -> Iterator[Callable[..., Child]]:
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
            # T043: the worker connects with WORKER_DATABASE_URL and never with
            # DATABASE_URL, which here points where nothing listens: a child that used
            # it would fail to connect, in every test of this file.
            "DATABASE_URL": f"postgresql://aibos_api:{secrets.token_hex(8)}@127.0.0.1:1/x",
            "WORKER_DATABASE_URL": url,
            "SUPABASE_URL": settings.supabase_url,
            "APP_ENV": "local",
            "LOG_LEVEL": "INFO",  # pinned: the root .env may set another
            "T047_JOB_ROLE": job_role,  # the test children's job role (CHILD)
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
    assert started["jobs"] == [
        "billing.close_period",
        "billing.collect",
        "billing.save_card",
        "calendar.reconcile",
        "channels.whatsapp_turn",
        "retention.clean",
        "sample.ping",
        "simulation.scenario",
        "sources.extract",
        "sources.read_website",
    ]  # T206 extract, T207 website, T315 WhatsApp, T306 simulation, billing,
    # T331 calendar.reconcile, T384 retention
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


async def test_the_adapter_passes_the_handlers_the_bound_the_lane_and_the_jobs(
    settings: Settings,
    queue_schema: QueueSchema,
    scope_engine: AsyncEngine,
    job_role: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A drained run takes one job at a time whatever the queue was built for (T379):
    with more the library ends it while a job still waits for its place."""
    queue = ProcrastinateJobQueue(
        settings,
        [PING],
        schema=queue_schema,
        queue_role=queue_schema.queue_role,
        lane=Lane.BACKGROUND,
        jobs=4,
    )
    seen: list[dict[str, Any]] = []
    real = procrastinate.App.run_worker_async

    async def spy(self: procrastinate.App, **kwargs: Any) -> None:
        seen.append(dict(kwargs))
        # The real call, but never with real handlers in the test process, nor waiting.
        await real(self, **{**kwargs, "install_signal_handlers": False, "wait": False})

    monkeypatch.setattr(procrastinate.App, "run_worker_async", spy)
    for wait in (False, True):
        await queue.run_worker(
            HANDLERS,
            business_scope(scope_engine, job_role=job_role),
            wait=wait,
            install_signal_handlers=True,
            shutdown_timeout=7.5,
        )
    for call in seen:
        assert call["install_signal_handlers"] is True
        assert call["shutdown_graceful_timeout"] == 7.5  # None would wait forever
        assert call["queues"] == ["background"]
    assert [call["concurrency"] for call in seen] == [1, 4]
    # Without it a serving worker finds a new job only at the library's 5 s poll.
    assert [call["listen_notify"] for call in seen] == [False, True]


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


# --- T043 AC 8: a login that may become `authenticated` never starts a worker --------


def test_the_real_entry_refuses_a_login_that_may_become_authenticated(
    spawn: Callable[..., Child], logins: Logins
) -> None:
    """The API's login holds `authenticated` (SET); the worker must not, so putting
    `DATABASE_URL` where `WORKER_DATABASE_URL` belongs ends in one fixed line."""
    login = logins.role("login nobypassrls")
    logins.admin_sql(f"grant authenticated to {login} with set true, inherit false")
    child = spawn(REAL_ENTRY, database_url=logins.url_for(login))
    assert child.finish(15) == 1
    entry = child.one_error_line()
    assert entry["message"] == db.worker_switch_refusal(login, True)
    assert "worker started" not in [line["message"] for line in child.json_lines()]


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


# --- T053: the probe child, its queue and its marks ----------------------------------


def probe_argv(
    schema: str,
    queue_role: str,
    *,
    drain: bool,
    bound: float = SHUTDOWN_SECONDS,
    swallow: bool = False,
) -> list[str]:
    return [
        sys.executable,
        "-c",
        PROBE_CHILD,
        schema,
        queue_role,
        str(bound),
        "1" if drain else "0",
        "1" if swallow else "0",
    ]


@pytest.fixture
def probe_queue(settings: Settings, queue_schema: QueueSchema) -> ProcrastinateJobQueue:
    """Enqueues the probe jobs in the test's schema (never opened: enqueue only)."""
    return ProcrastinateJobQueue(
        settings,
        [PROBE, PROBE_RETRY],
        schema=queue_schema,
        queue_role=queue_schema.queue_role,
    )


@pytest.fixture
def marks(
    admin_sql: AdminSql,
    queue_schema: QueueSchema,
    queue_roles: QueueRoles,
    job_role: str,
) -> str:
    """The marks table in the test's own schema (D7), dropped with the schema. Only the
    module's throwaway job role may write it, NOT the throwaway login (T047): a child
    whose handlers did not run as the job role could not write a mark at all. Each mark
    records `current_user`, so a test can see who wrote it."""
    assert queue_schema.startswith("aibos_jobs_test_")
    assert queue_roles.login.startswith("t019l_")
    admin_sql(
        f'create table "{queue_schema}".{MARKS} '
        "(job_id bigint, attempt int, tag text, who text default current_user);\n"
        f'grant select, insert on "{queue_schema}".{MARKS} to {job_role};'
    )
    return MARKS


def marks_in(admin_sql: AdminSql, schema: str) -> list[str]:
    """`job_id|attempt|tag` of every mark a handler committed, in job order."""
    assert schema.startswith("aibos_jobs_test_")
    return admin_sql(
        "select job_id || '|' || attempt || '|' || tag "
        f'from "{schema}".{MARKS} order by job_id, attempt'
    )


def job_state(admin_sql: AdminSql, schema: str, job_id: int) -> str:
    """`status|attempts|worker` of one job; worker is `null` or `set`. A worker that
    unregisters sets its jobs' `worker_id` to NULL (`ON DELETE SET NULL`)."""
    assert schema.startswith("aibos_jobs_test_")
    (row,) = admin_sql(
        "select status || '|' || attempts || '|' || "
        "case when worker_id is null then 'null' else 'set' end "
        f'from "{schema}".procrastinate_jobs where id = {int(job_id)}'
    )
    return row


async def queue_probe(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    payload: ProbePayload,
    *,
    definition: JobDefinition[ProbePayload] = PROBE,
    business_id: uuid.UUID | None = None,
) -> JobId:
    return await enqueue(
        engine, queue, definition, payload, business_id=business_id or uuid.uuid4()
    )


def messages_of(child: Child) -> list[str]:
    return [line["message"] for line in child.json_lines()]


def probe_job_ids(child: Child, message: str = "probe started") -> list[int]:
    return [line["job_id"] for line in child.json_lines() if line["message"] == message]


# --- T047 Q3: the worker process runs its handlers as the job role --------------------


async def test_the_worker_process_runs_its_handlers_as_the_job_role(
    spawn: Callable[..., Child],
    queue_schema: QueueSchema,
    probe_queue: ProcrastinateJobQueue,
    marks: str,
    job_role: str,
    queue_roles: QueueRoles,
    engine: AsyncEngine,
    admin_sql: AdminSql,
) -> None:
    """The marks table is writable by the job role only, and each mark records
    `current_user`: the real child process, started as the throwaway login, writes its
    mark as the job role. A scope built without a role would fail at the insert."""
    job = await queue_probe(engine, probe_queue, ProbePayload(mode="sleep"))
    child = spawn(probe_argv(queue_schema, queue_schema.queue_role, drain=True))
    assert child.finish(30) == 0
    child.assert_clean_output()
    assert job_state(admin_sql, queue_schema, job) == "succeeded|1|null"
    assert admin_sql(
        f'select who from "{queue_schema}".{MARKS} where job_id = {int(job)}'
    ) == [job_role]
    assert job_role != queue_roles.login


# --- T053 AC 1 (W4): a running job finishes on one signal ----------------------------


@pytest.mark.parametrize(
    "sig", [signal.SIGTERM, signal.SIGINT], ids=["SIGTERM", "SIGINT"]
)
async def test_a_running_job_finishes_on_one_signal_and_nothing_new_is_fetched(
    sig: signal.Signals,
    spawn: Callable[..., Child],
    queue_schema: QueueSchema,
    probe_queue: ProcrastinateJobQueue,
    marks: str,
    engine: AsyncEngine,
    admin_sql: AdminSql,
) -> None:
    """The second job is the same business's, so it waits for the first one's place
    (T379: the process runs more than one job at once) and could start the moment the
    first ends, which is after the signal."""
    one_second = ProbePayload(mode="sleep", seconds=1)
    business = uuid.uuid4()
    first = await queue_probe(engine, probe_queue, one_second, business_id=business)
    second = await queue_probe(
        engine, probe_queue, ProbePayload(mode="sleep"), business_id=business
    )
    bound = 4.0  # the 1 s job ends well inside it, even on a loaded stack (QA 8)
    child = spawn(
        probe_argv(queue_schema, queue_schema.queue_role, drain=False, bound=bound)
    )
    child.wait_for_line("probe started")
    child.process.send_signal(sig)  # no settling time: the job is running now
    assert child.finish(bound + 5) == 0
    child.assert_clean_output()
    assert child.stderr == []
    messages = messages_of(child)
    assert probe_job_ids(child) == [first]  # job 2 was never fetched
    assert any(m.startswith("Waiting for job to finish") for m in messages), messages
    assert messages[-1] == "worker stopped"
    assert job_state(admin_sql, queue_schema, first) == "succeeded|1|null"
    assert job_state(admin_sql, queue_schema, second) == "todo|0|null"
    assert marks_in(admin_sql, queue_schema) == [f"{first}|1|t053"]
    assert workers_in(admin_sql, queue_schema) == 0


# --- T053 AC 2 (W5): a hung handler is cancelled at the bound, its work rolled back ---


@pytest.mark.parametrize(
    ("definition", "expected"),
    [(PROBE, "aborted|1"), (PROBE_RETRY, "todo|1")],
    ids=["max_attempts_1", "max_attempts_2"],
)
async def test_a_hung_handler_is_cancelled_at_the_bound_and_its_work_rolled_back(
    definition: JobDefinition[ProbePayload],
    expected: str,
    spawn: Callable[..., Child],
    queue_schema: QueueSchema,
    probe_queue: ProcrastinateJobQueue,
    marks: str,
    engine: AsyncEngine,
    admin_sql: AdminSql,
) -> None:
    bound = 1.0
    job = await queue_probe(
        engine, probe_queue, ProbePayload(mode="write_then_hang"), definition=definition
    )
    child = spawn(
        probe_argv(queue_schema, queue_schema.queue_role, drain=False, bound=bound)
    )
    # On the mark, so the insert happened before the bound whatever the load (QA 8).
    child.wait_for_line("probe marked")
    child.process.send_signal(signal.SIGTERM)
    sent_at = time.monotonic()
    code = child.finish(6)
    elapsed = time.monotonic() - sent_at
    assert code == 0
    assert bound <= elapsed < 6, elapsed
    assert child.stderr == []
    messages = messages_of(child)
    # The mark was written before the cancel, so its absence below is the rollback.
    assert probe_job_ids(child, "probe marked") == [job]
    assert any("jobs still running after graceful timeout" in m for m in messages)
    assert "probe done" not in messages
    assert job_state(admin_sql, queue_schema, job) == f"{expected}|null"
    assert marks_in(admin_sql, queue_schema) == []
    assert workers_in(admin_sql, queue_schema) == 0
    # Last: the library logs the aborted job with the cancel's traceback (D5 strips it).
    child.assert_clean_output()


# --- T053 AC 3: a second signal during the graceful wait -----------------------------


@pytest.mark.parametrize(
    "sig", [signal.SIGINT, signal.SIGTERM], ids=["SIGINT", "SIGTERM"]
)
async def test_a_second_signal_during_the_graceful_wait(
    sig: signal.Signals,
    spawn: Callable[..., Child],
    queue_schema: QueueSchema,
    probe_queue: ProcrastinateJobQueue,
    marks: str,
    engine: AsyncEngine,
    admin_sql: AdminSql,
) -> None:
    bound = 3.0
    job = await queue_probe(engine, probe_queue, ProbePayload(mode="write_then_hang"))
    child = spawn(
        probe_argv(queue_schema, queue_schema.queue_role, drain=False, bound=bound)
    )
    child.wait_for_line("probe started")
    child.process.send_signal(sig)
    first_at = time.monotonic()
    child.wait_for_line("Stop requested")
    await asyncio.sleep(0.5)  # the criterion's delay: inside the graceful wait
    child.process.send_signal(sig)
    second_at = time.monotonic()
    if sig == signal.SIGINT:
        # asyncio's own handler is back: it cancels the main task, the library keeps
        # waiting for the job up to the bound, then the cancel ends the run (130).
        assert child.finish(bound + 5) == 130
        assert time.monotonic() - first_at >= bound
        assert child.stderr == []
        messages = messages_of(child)
        assert messages[-1] == "interrupted (SIGINT)"
        assert "worker stopped" not in messages
        assert any("jobs still running after graceful timeout" in m for m in messages)
        assert job_state(admin_sql, queue_schema, job) == "aborted|1|null"
        assert workers_in(admin_sql, queue_schema) == 0
    else:
        # The default disposition is back: the process is killed at once.
        assert child.finish(5) == -signal.SIGTERM
        assert time.monotonic() - second_at < 1.0
        assert "worker stopped" not in messages_of(child)
        assert job_state(admin_sql, queue_schema, job) == "doing|0|set"
        assert workers_in(admin_sql, queue_schema) == 1
    child.assert_clean_output()
    assert marks_in(admin_sql, queue_schema) == []


# --- T053 AC 4 (W8) and T066: SIGKILL, and what the next start does -------------------


async def test_a_sigkilled_job_runs_again_once_its_workers_heartbeat_is_stale(
    spawn: Callable[..., Child],
    queue_schema: QueueSchema,
    probe_queue: ProcrastinateJobQueue,
    marks: str,
    engine: AsyncEngine,
    admin_sql: AdminSql,
    tmp_path: Path,
) -> None:
    """T066, criterion 9. T053 saw the job stay `doing` for good; the sweep at the
    worker's start now puts it back, counted as an attempt, once the worker that held it
    has been silent for 30 s (until then it may be alive)."""
    gate = tmp_path / "gate"
    payload = ProbePayload(mode="gate", gate=str(gate))
    job = await queue_probe(engine, probe_queue, payload, definition=PROBE_RETRY)
    role = queue_schema.queue_role
    first = spawn(probe_argv(queue_schema, role, drain=False))
    first.wait_for_line("probe started")
    first.process.kill()
    assert first.finish(5) == -signal.SIGKILL
    assert job_state(admin_sql, queue_schema, job) == "doing|0|set"
    assert workers_in(admin_sql, queue_schema) == 1

    second = spawn(probe_argv(queue_schema, role, drain=True))
    assert second.finish(15) == 0
    second.assert_clean_output()
    assert "probe started" not in messages_of(second)
    assert job_state(admin_sql, queue_schema, job) == "doing|0|set"  # may be alive
    assert workers_in(admin_sql, queue_schema) == 1  # its heartbeat is under 30 s old

    admin_sql(
        f'update "{queue_schema}".procrastinate_workers '
        "set last_heartbeat = now() - interval '1 minute'"
    )
    gate.touch()
    third = spawn(probe_argv(queue_schema, role, drain=True))
    assert third.finish(20) == 0
    third.assert_clean_output()
    assert probe_job_ids(third) == [job]
    assert "stalled jobs recovered" in messages_of(third)
    assert job_state(admin_sql, queue_schema, job) == "succeeded|2|null"
    assert marks_in(admin_sql, queue_schema) == [f"{job}|2|t053"]  # the second attempt


async def test_a_sigkilled_job_at_its_last_attempt_is_not_run_again(
    spawn: Callable[..., Child],
    queue_schema: QueueSchema,
    probe_queue: ProcrastinateJobQueue,
    marks: str,
    engine: AsyncEngine,
    admin_sql: AdminSql,
    tmp_path: Path,
) -> None:
    """T066: `PROBE` allows one run and the lost run was it, so a job that keeps killing
    its worker cannot loop: it is left `failed`, and its owner (a source's) sees it
    stalled and queues it again."""
    gate = tmp_path / "gate"
    job = await queue_probe(
        engine, probe_queue, ProbePayload(mode="gate", gate=str(gate))
    )
    role = queue_schema.queue_role
    first = spawn(probe_argv(queue_schema, role, drain=False))
    first.wait_for_line("probe started")
    first.process.kill()
    assert first.finish(5) == -signal.SIGKILL
    admin_sql(
        f'update "{queue_schema}".procrastinate_workers '
        "set last_heartbeat = now() - interval '1 minute'"
    )
    gate.touch()
    second = spawn(probe_argv(queue_schema, role, drain=True))
    assert second.finish(15) == 0
    second.assert_clean_output()
    assert "probe started" not in messages_of(second)
    assert job_state(admin_sql, queue_schema, job) == "failed|1|null"
    assert marks_in(admin_sql, queue_schema) == []
    (recovered,) = [
        line
        for line in second.json_lines()
        if line["message"] == "stalled jobs recovered"
    ]
    assert (recovered["retried"], recovered["failed"]) == ([], [job])


async def test_a_serving_worker_sweeps_again_every_interval(
    spawn: Callable[..., Child],
    queue_schema: QueueSchema,
    probe_queue: ProcrastinateJobQueue,
    marks: str,
    engine: AsyncEngine,
    admin_sql: AdminSql,
) -> None:
    """T066: a job that stalls while a worker is serving is put back by that worker's
    next sweep (the interval is the child's `T066_SWEEP_SECONDS`, 1 s here, 60 s in
    the process), with no restart."""
    role = queue_schema.queue_role
    job = await queue_probe(
        engine, probe_queue, ProbePayload(mode="sleep"), definition=PROBE_RETRY
    )
    # A job some other worker holds, whose heartbeat is fresh when this one starts.
    (other,) = admin_sql(
        f'insert into "{queue_schema}".procrastinate_workers default values '
        "returning id"
    )
    admin_sql(
        f"update \"{queue_schema}\".procrastinate_jobs set status = 'doing', "
        f"worker_id = {other} where id = {job}"
    )
    server = spawn(
        probe_argv(queue_schema, role, drain=False), env={"T066_SWEEP_SECONDS": "1"}
    )
    server.wait_for_line("worker started")
    assert job_state(admin_sql, queue_schema, job) == "doing|0|set"  # not stalled yet
    # That worker goes silent: the next sweep of the serving one puts the job back.
    admin_sql(
        f'update "{queue_schema}".procrastinate_workers '
        f"set last_heartbeat = now() - interval '1 minute' where id = {other}"
    )
    server.wait_for_line("probe done", timeout=15)
    server.process.send_signal(signal.SIGTERM)
    assert server.finish(STOP_WITHIN_SECONDS) == 0
    assert job_state(admin_sql, queue_schema, job) == "succeeded|2|null"


async def test_two_sweeps_at_once_run_a_stalled_job_once(
    queue_schema: QueueSchema,
    probe_queue: ProcrastinateJobQueue,
    settings: Settings,
    engine: AsyncEngine,
    admin_sql: AdminSql,
) -> None:
    """T066: the sweep holds one advisory lock per queue, so a second sweep that comes
    while the first runs does nothing, and one that comes after finds nothing
    stalled."""
    job = await queue_probe(
        engine, probe_queue, ProbePayload(mode="sleep"), definition=PROBE_RETRY
    )
    admin_sql(
        f"update \"{queue_schema}\".procrastinate_jobs set status = 'doing', "
        f"worker_id = null where id = {job}"
    )

    def another() -> ProcrastinateJobQueue:
        return ProcrastinateJobQueue(
            settings,
            [PROBE, PROBE_RETRY],
            schema=queue_schema,
            queue_role=queue_schema.queue_role,
        )

    first, second = another(), another()
    await first.open()
    await second.open()
    try:
        results = await asyncio.gather(
            first.recover_stalled_jobs(), second.recover_stalled_jobs()
        )
    finally:
        await first.close()
        await second.close()
    assert sorted(len(r.retried) for r in results) == [0, 1]
    assert job_state(admin_sql, queue_schema, job) == "todo|1|null"


async def test_a_sweep_that_cannot_take_the_lock_changes_nothing(
    queue_schema: QueueSchema,
    probe_queue: ProcrastinateJobQueue,
    settings: Settings,
    engine: AsyncEngine,
    admin_sql: AdminSql,
) -> None:
    import psycopg

    job = await queue_probe(
        engine, probe_queue, ProbePayload(mode="sleep"), definition=PROBE_RETRY
    )
    admin_sql(
        f"update \"{queue_schema}\".procrastinate_jobs set status = 'doing', "
        f"worker_id = null where id = {job}"
    )
    other = ProcrastinateJobQueue(
        settings, [PROBE_RETRY], schema=queue_schema, queue_role=queue_schema.queue_role
    )
    await other.open()
    try:
        kwargs = procrastinate_adapter.build_connect_kwargs(settings.engine_url)
        async with await psycopg.AsyncConnection.connect(
            **kwargs, autocommit=True
        ) as held:
            await held.execute(
                "select pg_advisory_lock(hashtext('procrastinate.sweep'), "
                "hashtext(%s))",
                (queue_schema,),
            )
            skipped = await other.recover_stalled_jobs()
            assert skipped.skipped is True and skipped.retried == ()
            assert job_state(admin_sql, queue_schema, job) == "doing|0|null"
        done = await other.recover_stalled_jobs()
        assert done.retried == (job,) and done.skipped is False
    finally:
        await other.close()
    assert job_state(admin_sql, queue_schema, job) == "todo|1|null"


async def test_a_job_name_this_process_does_not_know_is_left_alone(
    queue_schema: QueueSchema,
    probe_queue: ProcrastinateJobQueue,
    settings: Settings,
    engine: AsyncEngine,
    admin_sql: AdminSql,
) -> None:
    job = await queue_probe(
        engine, probe_queue, ProbePayload(mode="sleep"), definition=PROBE_RETRY
    )
    admin_sql(
        f"update \"{queue_schema}\".procrastinate_jobs set status = 'doing', "
        f"worker_id = null where id = {job}"
    )
    other = ProcrastinateJobQueue(
        settings, [PROBE], schema=queue_schema, queue_role=queue_schema.queue_role
    )
    await other.open()
    try:
        result = await other.recover_stalled_jobs()
    finally:
        await other.close()
    assert (result.retried, result.failed) == ((), ())
    assert job_state(admin_sql, queue_schema, job) == "doing|0|null"


# --- T053 AC 5: SIGINT during startup is always 130 ----------------------------------


def test_sigint_while_startup_turns_the_cancel_into_another_error_is_still_130(
    spawn: Callable[..., Child], queue_schema: QueueSchema
) -> None:
    child = spawn(
        probe_argv(queue_schema, queue_schema.queue_role, drain=True, swallow=True)
    )
    child.wait_for_line("t053 preflight waiting")
    child.process.send_signal(signal.SIGINT)
    assert child.finish(10) == 130
    child.assert_clean_output()
    assert child.stderr == []
    messages = messages_of(child)
    assert messages[-1] == "interrupted (SIGINT)"
    assert "t053 swallowed" not in messages


def test_sigterm_during_startup_keeps_the_default_disposition(
    spawn: Callable[..., Child], queue_schema: QueueSchema
) -> None:
    """D3 (QA 3): no handler of ours for SIGTERM before `worker started`; nothing is
    held and no job has been fetched, and the process is terminated (-15)."""
    child = spawn(
        probe_argv(queue_schema, queue_schema.queue_role, drain=True, swallow=True)
    )
    child.wait_for_line("t053 preflight waiting")
    child.process.send_signal(signal.SIGTERM)
    assert child.finish(10) == -signal.SIGTERM
    child.assert_clean_output()
    assert child.stderr == []
    assert messages_of(child)[-1] == "t053 preflight waiting"


STARTUP_SIGINT_AFTER_SECONDS = 1.0


@pytest.mark.parametrize("run", range(5), ids=[f"run_{n}" for n in range(5)])
def test_sigint_during_a_stalled_startup_connect_is_130(
    run: int,
    spawn: Callable[..., Child],
    proxy: FreezableProxy,
    settings_via: Callable[[int], Settings],
) -> None:
    port = proxy.start()
    proxy.freeze()  # accepts the connection and says nothing, before the start
    url = settings_via(port).database_url.get_secret_value()
    child = spawn(REAL_ENTRY, database_url=url)
    # The child is past its imports once it connects (a SIGINT during the imports is
    # Python's own traceback, not our code: seen once in a cold run, T053 build log).
    deadline = child.started_at + 15
    while proxy.accepted == 0 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert proxy.accepted >= 1, "the child never connected"
    since_spawn = time.monotonic() - child.started_at
    time.sleep(max(0.0, STARTUP_SIGINT_AFTER_SECONDS - since_spawn))
    child.process.send_signal(signal.SIGINT)
    assert child.finish(10) == 130
    child.assert_clean_output()
    assert child.stderr == []
    (entry,) = child.json_lines()
    assert (entry["level"], entry["message"]) == ("WARNING", "interrupted (SIGINT)")


# --- T053 AC 8 and 9 (W6): two workers, each job run once ----------------------------


async def test_two_workers_on_one_job_run_it_once(
    spawn: Callable[..., Child],
    queue_schema: QueueSchema,
    probe_queue: ProcrastinateJobQueue,
    marks: str,
    engine: AsyncEngine,
    admin_sql: AdminSql,
    tmp_path: Path,
) -> None:
    gate = tmp_path / "gate"
    payload = ProbePayload(mode="gate", gate=str(gate))
    job = await queue_probe(engine, probe_queue, payload)
    role = queue_schema.queue_role
    holder = spawn(probe_argv(queue_schema, role, drain=False))
    holder.wait_for_line("probe started")
    other = spawn(probe_argv(queue_schema, role, drain=True))
    assert other.finish(15) == 0
    assert "worker started" in messages_of(other)  # a working worker on this queue
    assert "probe started" not in messages_of(other)
    gate.touch()
    holder.wait_for_line("probe done")
    holder.process.send_signal(signal.SIGTERM)
    assert holder.finish(STOP_WITHIN_SECONDS) == 0
    assert marks_in(admin_sql, queue_schema) == [f"{job}|1|t053"]
    assert job_state(admin_sql, queue_schema, job) == "succeeded|1|null"
    for child in (holder, other):
        child.assert_clean_output()
        assert child.stderr == []


async def test_two_workers_drain_twelve_jobs_and_each_runs_once(
    spawn: Callable[..., Child],
    queue_schema: QueueSchema,
    probe_queue: ProcrastinateJobQueue,
    marks: str,
    engine: AsyncEngine,
    admin_sql: AdminSql,
    tmp_path: Path,
) -> None:
    gate = tmp_path / "gate"
    payload = ProbePayload(mode="gate", gate=str(gate))
    jobs = [await queue_probe(engine, probe_queue, payload) for _ in range(12)]
    role = queue_schema.queue_role
    children = [spawn(probe_argv(queue_schema, role, drain=True)) for _ in range(2)]
    for child in children:  # both take part before any job can end
        child.wait_for_line("probe started")
    gate.touch()
    for child in children:
        assert child.finish(30) == 0
        child.assert_clean_output()
        assert child.stderr == []
    ran = [set(probe_job_ids(child, "probe done")) for child in children]
    assert all(ran), ran  # each child ran at least one job
    assert ran[0].isdisjoint(ran[1])
    assert ran[0] | ran[1] == set(jobs)
    assert marks_in(admin_sql, queue_schema) == [f"{job}|1|t053" for job in jobs]
    assert jobs_in(admin_sql, queue_schema) == ["succeeded|1"] * 12


# --- T053 AC 10 to 12 (W9): a failure while running ends the worker with exit 1 ------


def queue_login(logins: Logins, queue_schema: QueueSchema) -> str:
    """A per-test login with the module's throwaway queue role and job role, as the
    real worker login has `aibos_queue` and `aibos_job` (SET only)."""
    login = logins.role("login nobypassrls")
    logins.admin_sql(
        f"grant {queue_schema.queue_role} to {login} with set true, inherit false;\n"
        f"grant {logins.job_role} to {login} with set true, inherit false;"
    )
    return login


def backends_of(admin_sql: AdminSql, login: str, *, listen_only: bool) -> list[str]:
    """The pids of one per-test login's backends (optionally its LISTEN backend)."""
    assert login.startswith("t034_")
    listen = " and query ilike 'listen%'" if listen_only else ""
    return admin_sql(
        f"select pid from pg_stat_activity where usename = '{login}'{listen}"
    )


def terminate(admin_sql: AdminSql, login: str, pids: list[str]) -> None:
    """End these backends, and only if they still belong to the per-test login."""
    assert login.startswith("t034_") and pids
    listed = ", ".join(str(int(pid)) for pid in pids)
    admin_sql(
        "select pg_terminate_backend(pid) from pg_stat_activity "
        f"where usename = '{login}' and pid in ({listed})"
    )


def the_listen_backend(admin_sql: AdminSql, login: str) -> list[str]:
    """Waits (bounded) for the worker's LISTEN backend; exactly one must exist."""
    deadline = time.monotonic() + 10
    pids = backends_of(admin_sql, login, listen_only=True)
    while not pids and time.monotonic() < deadline:
        time.sleep(0.1)
        pids = backends_of(admin_sql, login, listen_only=True)
    assert len(pids) == 1, f"expected one LISTEN backend, found {pids}"
    return pids


def refusal_for(login: str) -> str:
    refusal = db.bypass_refusal(
        db.RoleFacts(
            login, is_superuser=False, bypasses_rls=True, can_set_bypass_role=True
        )
    )
    assert refusal is not None
    return refusal


def test_a_failed_side_task_ends_the_worker_with_exit_one(
    spawn: Callable[..., Child],
    logins: Logins,
    queue_schema: QueueSchema,
    admin_sql: AdminSql,
) -> None:
    login = queue_login(logins, queue_schema)
    child = spawn(
        probe_argv(queue_schema, queue_schema.queue_role, drain=False),
        database_url=logins.url_for(login),
    )
    child.wait_for_line("worker started")
    listen = the_listen_backend(admin_sql, login)
    admin_sql(f"alter role {login} bypassrls")
    terminate(admin_sql, login, listen)  # the listener reconnects: the guard refuses
    assert child.finish(15) == 1
    child.assert_clean_output()
    assert child.stderr == []
    lines = child.json_lines()
    last = lines[-1]
    assert (last["level"], last["logger"]) == ("ERROR", "aibos_workers.worker")
    assert lines[-1]["message"] == refusal_for(login)
    messages = [line["message"] for line in lines]
    assert "worker stopped" not in messages
    assert (
        "Side task listener failed with exception: UnsafeDatabaseRole, stopping worker"
        in messages
    )
    # The pool's open connections still worked, so the worker unregistered.
    assert workers_in(admin_sql, queue_schema) == 0


async def test_a_login_refused_after_start_fetches_nothing_and_exits_one(
    spawn: Callable[..., Child],
    logins: Logins,
    queue_schema: QueueSchema,
    probe_queue: ProcrastinateJobQueue,
    marks: str,
    engine: AsyncEngine,
    admin_sql: AdminSql,
) -> None:
    login = queue_login(logins, queue_schema)
    child = spawn(
        probe_argv(queue_schema, queue_schema.queue_role, drain=False),
        database_url=logins.url_for(login),
    )
    child.wait_for_line("worker started")
    the_listen_backend(admin_sql, login)
    admin_sql(f"alter role {login} bypassrls")
    terminate(admin_sql, login, backends_of(admin_sql, login, listen_only=False))
    job = await queue_probe(engine, probe_queue, ProbePayload(mode="sleep"))
    assert child.finish(20) == 1
    child.assert_clean_output()
    assert child.stderr == []
    lines = child.json_lines()
    assert lines[-1]["level"] == "ERROR"
    assert lines[-1]["message"] == refusal_for(login)
    assert "probe started" not in [line["message"] for line in lines]
    assert job_state(admin_sql, queue_schema, job) == "todo|0|null"
    assert marks_in(admin_sql, queue_schema) == []
    # The unregister failed on the dead pool: the row stays until a start prunes it.
    assert workers_in(admin_sql, queue_schema) == 1


async def test_terminated_queue_connections_are_replaced_and_the_worker_keeps_running(
    spawn: Callable[..., Child],
    logins: Logins,
    queue_schema: QueueSchema,
    probe_queue: ProcrastinateJobQueue,
    marks: str,
    engine: AsyncEngine,
    admin_sql: AdminSql,
) -> None:
    """What the run showed instead of the brief's expectation (T053 build log): the
    library's pool checks a connection before handing it out
    (`AsyncConnectionPool.check_connection`) and the listener reconnects by itself,
    so a worker whose every backend was terminated keeps running and runs the next
    job on new connections, each checked by the guard."""
    login = queue_login(logins, queue_schema)
    table, schema_ = f'"{queue_schema}".{MARKS}', f'"{queue_schema}"'
    try:  # the grants inside, so the revoke runs whatever fails (QA 4)
        admin_sql(
            f"grant usage on schema {schema_} to {login};\n"
            f"grant select, insert on {table} to {login};"
        )
        child = spawn(
            probe_argv(queue_schema, queue_schema.queue_role, drain=False),
            database_url=logins.url_for(login),
        )
        child.wait_for_line("worker started")
        old = the_listen_backend(admin_sql, login)
        terminate(admin_sql, login, backends_of(admin_sql, login, listen_only=False))
        deadline = time.monotonic() + 10  # the listener's new connection
        new = backends_of(admin_sql, login, listen_only=True)
        while time.monotonic() < deadline and new in ([], old):
            await asyncio.sleep(0.1)
            new = backends_of(admin_sql, login, listen_only=True)
        assert len(new) == 1 and new != old, (old, new)  # the listener reconnected
        job = await queue_probe(engine, probe_queue, ProbePayload(mode="sleep"))
        child.wait_for_line("probe done")
        child.process.send_signal(signal.SIGTERM)
        assert child.finish(STOP_WITHIN_SECONDS) == 0
    finally:  # the login cannot be dropped while it holds a right in the schema
        admin_sql(
            f"revoke all on {table} from {login};\n"
            f"revoke usage on schema {schema_} from {login};"
        )
    child.assert_clean_output()
    assert child.stderr == []
    assert child.json_lines()[-1]["message"] == "worker stopped"
    assert job_state(admin_sql, queue_schema, job) == "succeeded|1|null"
    assert marks_in(admin_sql, queue_schema) == [f"{job}|1|t053"]
    assert workers_in(admin_sql, queue_schema) == 0


def test_a_lost_queue_connection_ends_the_worker_with_exit_one(
    spawn: Callable[..., Child],
    queue_schema: QueueSchema,
    proxy: FreezableProxy,
    settings_via: Callable[[int], Settings],
    admin_sql: AdminSql,
) -> None:
    """The database goes away while the worker runs: every connection through the
    proxy is closed and no new one is accepted (terminated backends alone are
    survived, above)."""
    port = proxy.start()
    url = settings_via(port).database_url.get_secret_value()
    child = spawn(
        probe_argv(queue_schema, queue_schema.queue_role, drain=False),
        database_url=url,
    )
    child.wait_for_line("worker started")
    proxy.stop()
    assert child.finish(20) == 1
    child.assert_clean_output()
    assert child.stderr == []
    lines = child.json_lines()
    last = lines[-1]
    assert (last["level"], last["logger"]) == ("ERROR", "aibos_workers.worker")
    assert last["message"] == (
        f"the worker stopped while running: its listener side task failed at "
        f"127.0.0.1:{port} (ConnectorException from OperationalError). "
        "Run make up, then start the worker again."
    )
    assert "worker stopped" not in [line["message"] for line in lines]
    # The unregister failed with the database gone: the row stays until a start prunes
    # it, 30 s after its last heartbeat.
    assert workers_in(admin_sql, queue_schema) == 1


# --- T053 AC 14: a failing job logs no exception text and no arguments ---------------


async def test_a_failing_job_logs_no_exception_text_and_no_arguments(
    spawn: Callable[..., Child],
    queue_schema: QueueSchema,
    probe_queue: ProcrastinateJobQueue,
    marks: str,
    engine: AsyncEngine,
    admin_sql: AdminSql,
) -> None:
    error_text, payload_tag = "t053-error-sentinel", "t053-payload-sentinel"
    job = await queue_probe(
        engine, probe_queue, ProbePayload(mode="raise", tag=payload_tag)
    )
    child = spawn(
        probe_argv(queue_schema, queue_schema.queue_role, drain=True),
        env={"T053_ERROR": error_text},
    )
    assert child.finish(30) == 0
    assert job_state(admin_sql, queue_schema, job) == "failed|1|null"
    everything = "\n".join(child.stdout + child.stderr)
    assert error_text not in everything and payload_tag not in everything
    child.assert_clean_output()
    assert child.stderr == []
    lines = child.json_lines()
    (started,) = [line for line in lines if line["message"].startswith("Starting job")]
    assert started["message"] == f"Starting job t053.probe[{job}]"
    (ended,) = [line for line in lines if "ended with status: Error" in line["message"]]
    assert ended["message"].startswith(f"Job t053.probe[{job}] ended with status")
    assert ended["error"] == "RuntimeError"
