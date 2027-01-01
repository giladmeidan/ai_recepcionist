"""The database session: one async engine, one transaction per unit of work.

`session_scope` opens one transaction, commits on a normal exit and rolls back on an
exception. A request, a job or a test uses it and nothing else, so each unit of work
begins and ends in a single transaction and holds no connection afterwards. That is
the shape the per-transaction auth context needs (ADR-017). The code here sets no
session-level state and has no autocommit and no second ("admin") engine.

In a route, take the session with `SessionDep`, not `Depends(get_session)`: with
FastAPI 0.165 the code after `yield` in a plain dependency runs after the response has
been sent, so a commit there could fail after the client already got a 200.

`DATABASE_URL` is the `aibos_api` role (ADR-017): it has no privilege on a tenant
table, so user data goes through `identity.user_session_scope`, not `session_scope`.
Every new connection is refused when it runs as another role than it logged in as
(T044) or when its login can bypass Row-Level Security.

Two logins, two guards (T043, ADR-044 decision 4). The API's login may be a member of
`authenticated` and no other role: every new connection of an API engine is refused when
its login is a member of any other role (the job role, the queue role: the worker's
login), and `check_role_at_startup` runs the same check once at start. The worker's
login
(`WORKER_DATABASE_URL`, `create_engine(settings, login="worker")`, the queue pool) is a
member of the job and queue roles and must not be a member of `authenticated`: every new
connection is refused when it is. Both are decided from the catalog (`pg_has_role(
current_user, role, 'MEMBER')`: any membership, whatever its SET or INHERIT options
say),
not from the login's name, so a test's stand-in logins are held to the same rule.

`transaction_deadline` bounds a whole transaction in wall-clock time, so a database that
goes silent (no reset, no close: packets just stop) answers in bounded time. The
user-transaction scope in `identity` runs inside it (T036).
"""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from typing import Annotated, Any, Literal

from fastapi import Depends, Request
from sqlalchemy import event
from sqlalchemy.exc import (
    DBAPIError,
    OperationalError,
    SQLAlchemyError,
)
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from aibos_api.core.settings import Settings

# libpq rounds anything under 2 s up to 2 s. A `localhost` that resolves to both ::1 and
# 127.0.0.1 is tried twice, so this can cost twice over; `/health` bounds the whole
# check.
CONNECT_TIMEOUT_SECONDS = 3
# How long a caller waits for a free pooled connection before giving up (default 30 s).
POOL_TIMEOUT_SECONDS = 3
# A dead peer (a stopped server, a dropped network) is noticed by the OS instead of
# leaving a pooled connection waiting forever.
_KEEPALIVE_ARGS = {
    "keepalives": 1,
    "keepalives_idle": 30,
    "keepalives_interval": 10,
    "keepalives_count": 3,
    "tcp_user_timeout": 30_000,  # milliseconds; Linux only, ignored elsewhere
}

# The gap between the interruptions that follow a deadline. psycopg answers the first
# interruption of a wait by opening a new connection to ask the server to cancel the
# query, then waits for the query to end: on a silent network that is about 5 s plus
# 5 s. A second interruption makes it close the connection at once. The worst case is
# an expiry outside a statement (the rollback is then the first database wait to meet a
# silent network), which needs a third: deadline + 2 gaps, which must stay under the 5 s
# a caller is promised (4 s + 2 * 0.25 s in identity).
DEADLINE_CLEANUP_SECONDS = 0.25

SessionFactory = async_sessionmaker[AsyncSession]

_log = logging.getLogger("aibos_api.db")


class CancelFailureFilter(logging.Filter):
    """Keeps the host and port out of psycopg's own warning. When its cancel request
    cannot connect (it opens a new connection to the server), psycopg logs `query
    cancellation failed: <libpq text>`, and the libpq text names the host and port. The
    deadline makes that path common, so the text after the colon is dropped. The other
    messages of the cancel path hold no host."""

    _PREFIX = "query cancellation failed"

    def filter(self, record: logging.LogRecord) -> bool:
        if record.getMessage().startswith(self._PREFIX):
            record.msg, record.args = self._PREFIX, ()
        return True


def _filter_psycopg_cancel_warning() -> None:
    logger = logging.getLogger("psycopg")
    if not any(isinstance(f, CancelFailureFilter) for f in logger.filters):
        logger.addFilter(CancelFailureFilter())


class UnsafeDatabaseRole(RuntimeError):
    """The database login must not be used: it can bypass Row-Level Security, or it
    runs as another role than it logged in as (`session_user` differs from
    `current_user`). The message names the role and says what to do; it never holds the
    URL or the password."""


class TransactionDeadlineExceeded(RuntimeError):
    """A transaction outlasted its deadline (`transaction_deadline`). Not a
    `TimeoutError` or an `OSError`, so a generic `except` for those cannot take it by
    accident, and `is_database_unavailable` can name it without calling every timeout
    an outage. The message never holds SQL, parameters or a host. `interruptions` is how
    many times the block was interrupted before it ended: 1 means the first one was
    enough, more means a wait did not let go (a silent network, or a body that swallows
    cancellations), which is what tells a stalled database from slow work."""

    def __init__(self, message: str, interruptions: int = 0) -> None:
        super().__init__(message)
        self.interruptions = interruptions


@dataclass(frozen=True)
class RoleFacts:
    name: str
    is_superuser: bool
    bypasses_rls: bool
    # True when the login may switch to a role that is a superuser or has BYPASSRLS
    # (Supabase's `authenticator` can become the privileged API role this way).
    can_set_bypass_role: bool


# One row about `current_user`. `pg_has_role(..., 'SET')` is the privilege to switch
# role (PostgreSQL 16 and later); it follows memberships through other roles.
_ROLE_QUERY = (
    "select current_user, r.rolsuper, r.rolbypassrls, exists ("
    "select 1 from pg_roles b where (b.rolsuper or b.rolbypassrls) "
    "and pg_has_role(current_user, b.oid, 'SET')) "
    "from pg_roles r where r.rolname = current_user"
)


def bypass_refusal(facts: RoleFacts) -> str | None:
    """The reason to refuse this login, or None when it cannot bypass RLS."""
    if not (facts.is_superuser or facts.bypasses_rls or facts.can_set_bypass_role):
        return None
    return (
        f"The database login '{facts.name}' can bypass Row-Level Security (it is a "
        "superuser, has BYPASSRLS, or can switch to a role that does). The API "
        "refuses to use it. Run make up: it points DATABASE_URL at the aibos_api role."
    )


# The login the connection was opened as, and the role it runs as now. A role option
# in the URL, `PGOPTIONS` or a role setting on the login makes them differ.
# `session_user` and `current_user` are keywords, so only the cast needs a schema.
_LOGIN_QUERY = "select session_user::pg_catalog.text, current_user::pg_catalog.text"


def role_switch_refusal(session_user: str, current_user: str) -> str | None:
    """The reason to refuse a connection that runs as another role than it logged in
    as, or None when the two are the same. `_ROLE_QUERY` tests `current_user`, so a
    superuser or BYPASSRLS login could pass it by running as a harmless role and
    switch back to the login later (a role reset)."""
    if session_user == current_user:
        return None
    return (
        f"The database login '{session_user}' is running as the role "
        f"'{current_user}' (a role option in DATABASE_URL, PGOPTIONS or a role setting "
        "on the login). The API refuses it: the Row-Level Security check would test "
        "that role, not the login. Run make up: it points DATABASE_URL at the "
        "aibos_api role."
    )


_UNCHECKABLE = (
    "The database login could not be checked for Row-Level Security bypass. "
    "Run make up."
)

# T043 (ADR-044 decision 4): which roles a login is a member of at all (the catalog's
# `pg_has_role(..., 'MEMBER')`: any membership, whatever its SET or INHERIT options
# say). A grant with `inherit true, set false` gives the login the other role's table
# rights and its Row-Level Security policies without any role switch, so asking only
# "may it switch to the role" would let it pass (S6). The role named `authenticated` is
# Supabase's own and exists everywhere; nothing else here is named, so a test's
# stand-in logins and roles are judged by what they are members of.
USER_ROLE = "authenticated"

# The API login's rule: a member of no role but `authenticated` (and itself). One row:
# the first role it is a member of that it must not be (the job role, the queue role,
# the worker's roles), or no row. Ordered, so the same login gives the same text.
_API_SWITCH_QUERY = (
    "select r.rolname::pg_catalog.text from pg_catalog.pg_roles r "
    "where r.rolname <> current_user and r.rolname <> 'authenticated' "
    "and pg_catalog.pg_has_role(current_user, r.oid, 'MEMBER') "
    "order by r.rolname limit 1"
)
# The worker login's rule: it must not be a member of `authenticated`. One row, one
# boolean (False for a login that is not a member, and for a database without the role).
_WORKER_SWITCH_QUERY = (
    "select exists (select 1 from pg_catalog.pg_roles r "
    "where r.rolname = 'authenticated' "
    "and pg_catalog.pg_has_role(current_user, r.oid, 'MEMBER'))"
)


def api_switch_refusal(session_user: str, reachable: str | None) -> str | None:
    """The reason to refuse an API login that is a member of `reachable` (a role other
    than `authenticated`), or None when `reachable` is None. Fixed text plus two role
    names:
    never a URL or a password."""
    if reachable is None:
        return None
    return (
        f"The database login '{session_user}' is a member of the role '{reachable}', "
        "which only the worker's login may be (ADR-044). The API refuses it: it "
        "would let code serving a signed-in owner become that role. Run make up: it "
        "points DATABASE_URL at the aibos_api role."
    )


def worker_switch_refusal(session_user: str, can_become_user: bool) -> str | None:
    """The reason to refuse a worker login that is a member of `authenticated` (the
    API's login is), or None. Fixed text, no URL."""
    if not can_become_user:
        return None
    return (
        f"The database login '{session_user}' is a member of the role "
        f"'{USER_ROLE}', which is the API's login (ADR-044). The worker refuses it: "
        "the worker's own login holds no such right. Run make up: it points "
        "WORKER_DATABASE_URL at the aibos_worker role."
    )


Login = Literal["api", "worker"]


def _connection_refusal(cursor: Any, login: Login = "api") -> str | None:
    """Run the login check, then the role check, then the membership check of the
    login (the worker's: not a member of `authenticated`; the API's: a member of no role
    but `authenticated`); the first reason to refuse, or None."""
    cursor.execute(_LOGIN_QUERY)
    who = cursor.fetchone()
    if who is None:
        return _UNCHECKABLE
    reason = role_switch_refusal(*who)
    if reason is not None:
        return reason
    cursor.execute(_ROLE_QUERY)
    row = cursor.fetchone()
    # No row for the current role means the check cannot tell: do not guess "fine".
    if row is None:
        return _UNCHECKABLE
    reason = bypass_refusal(RoleFacts(*row))
    if reason is not None:
        return reason
    if login == "worker":
        cursor.execute(_WORKER_SWITCH_QUERY)
        switch = cursor.fetchone()
        return (
            _UNCHECKABLE if switch is None else worker_switch_refusal(who[0], switch[0])
        )
    cursor.execute(_API_SWITCH_QUERY)
    reachable = cursor.fetchone()  # no row: a member of nothing it must not be
    return api_switch_refusal(who[0], None if reachable is None else reachable[0])


def _refuse_connection(dbapi_connection: Any, login: Login) -> None:
    cursor = dbapi_connection.cursor()
    try:
        reason = _connection_refusal(cursor, login)
    finally:
        cursor.close()
    if reason is None:
        dbapi_connection.rollback()  # leave no transaction open for the first user
        return
    with suppress(Exception):
        dbapi_connection.close()
    raise UnsafeDatabaseRole(reason)


def refuse_bypass_role(dbapi_connection: Any, connection_record: Any) -> None:
    """SQLAlchemy `connect` event: runs once per new physical connection, never per
    transaction. Raises `UnsafeDatabaseRole` (and closes the connection) for a login
    that runs as another role than it logged in as (`session_user` differs from
    `current_user`), that can bypass RLS, or (T043, ADR-044 decision 4) that is a member
    of a role other than `authenticated`: the job role or the queue role, which only
    the worker's login may be. Runs inside SQLAlchemy's greenlet, so the sync-looking
    cursor is fine on the async driver."""
    _refuse_connection(dbapi_connection, "api")


def refuse_bypass_or_user_role(dbapi_connection: Any, connection_record: Any) -> None:
    """The same event for an engine on the worker's login (T043): the login, role and
    bypass checks of `refuse_bypass_role`, then a refusal of a login that is a member of
    `authenticated` (the API's login is, so `DATABASE_URL` in the worker's place is
    refused). The worker's login is a member of the job and queue roles, so it does not
    get the API's membership check."""
    _refuse_connection(dbapi_connection, "worker")


def guard_against_bypass_role(engine: AsyncEngine, login: Login = "api") -> None:
    """Refuse each new connection of `engine` whose login can bypass RLS or runs as
    another role than it logged in as; with `login="api"` also one that is a member of a
    role other than `authenticated`, with `login="worker"` one that is a member of
    `authenticated`."""
    event.listen(
        engine.sync_engine,
        "connect",
        refuse_bypass_or_user_role if login == "worker" else refuse_bypass_role,
    )


async def check_role_at_startup(engine: AsyncEngine, login: Login = "api") -> None:
    """Open one connection so the connect-time check runs now. A login that can bypass
    RLS, that runs as another role than it logged in as, or (T043) that is a member of
    the wrong roles (the API's login: any but `authenticated`, the worker's login in the
    API's place being the case this exists for; the worker's: `authenticated`) raises
    `UnsafeDatabaseRole` (the app must not start). The same checks run on every later
    new connection, by the engine's connect event (S7). A database that cannot be
    reached is not an error here: `/health` reports it, and the connect-time check
    refuses every later connection."""
    try:
        async with engine.connect():
            pass
    except (SQLAlchemyError, OSError) as exc:
        _log.warning(
            "database not reachable at startup",
            extra={"fields": {"error": type(exc).__name__}},
        )


def create_engine(
    settings: Settings, *, login: Login = "api", connections: int | None = None
) -> AsyncEngine:
    """An engine. `hide_parameters` keeps bound values out of error messages. `login`
    names whose URL it uses: `api` (default) is `DATABASE_URL`; `worker` is
    `WORKER_DATABASE_URL` (T043: raises `WorkerDatabaseUrlMissing` when it is not set),
    with the stricter connect check of `refuse_bypass_or_user_role`. `connections` is
    the most it may open (a worker sizes it from its jobs, T379); without it the
    library's default holds, 5 kept and 10 more when they are all in use."""
    size: dict[str, int] = (
        {} if connections is None else {"pool_size": connections, "max_overflow": 0}
    )
    engine = create_async_engine(
        settings.worker_engine_url if login == "worker" else settings.engine_url,
        hide_parameters=True,
        pool_pre_ping=True,  # a connection the server dropped is replaced, not served
        pool_timeout=POOL_TIMEOUT_SECONDS,
        connect_args={"connect_timeout": CONNECT_TIMEOUT_SECONDS, **_KEEPALIVE_ARGS},
        **size,
    )
    guard_against_bypass_role(engine, login)
    _filter_psycopg_cancel_warning()
    return engine


def create_session_factory(engine: AsyncEngine) -> SessionFactory:
    return async_sessionmaker(engine, expire_on_commit=False)


@asynccontextmanager
async def transaction_deadline(
    seconds: float, cleanup_seconds: float | None = None
) -> AsyncIterator[None]:
    """End the block within about `seconds` of wall-clock time, or raise
    `TransactionDeadlineExceeded`. Meant to wrap a whole transaction: waiting for a
    pooled connection, the pre-ping, connecting, every statement, the commit and the
    rollback. `cleanup_seconds` (default `DEADLINE_CLEANUP_SECONDS`) is the gap between
    interruptions.

    At `seconds` the task is cancelled, and then cancelled again every
    `cleanup_seconds` until the block exits (level-triggered, as `anyio.fail_after`
    does; standard library only). Why more than once: psycopg answers the first
    cancellation of a wait by asking the server to cancel the query on a new connection
    and waiting for it, about 10 s on a silent network, and answers a second one by
    closing the connection at once. When the first cancellation lands in a statement,
    two are enough. When it lands in a wait that is not the database (a provider call),
    the rollback that follows is the first database wait to meet the silence, so it
    needs the second and a third. Keeping on is what holds the bound for every path.

    A connection interrupted inside a statement, the pre-ping or the commit is
    discarded: SQLAlchemy treats a cancellation there as a disconnect and invalidates
    it, so it is never checked back in with the transaction's role and claims still
    set. Do not "rescue" it with a shielded rollback. A deadline that lands outside the
    database, on a healthy network, rolls the transaction back and the connection goes
    back to the pool clean: the context is transaction-local, so the rollback clears it.

    Only a cancellation that this block sent becomes `TransactionDeadlineExceeded`. A
    `TimeoutError` the body raises itself (even after it swallowed a cancel), a
    cancellation from outside and an enclosing `asyncio.timeout` that fired first pass
    through unchanged, because the block counts its own cancellations and gives them
    back (`Task.uncancel`) before it decides.

    Limits. The block crosses a `yield` when used from an async generator, which is
    correct only when it is entered and exited in one task (FastAPI does this for a
    dependency and its route). A body that does long work that is not the database is
    cut at the deadline too: long work belongs on the job queue. A deadline that falls
    during the commit leaves the outcome unknown: the server may still commit.
    """
    gap = DEADLINE_CLEANUP_SECONDS if cleanup_seconds is None else cleanup_seconds
    task = asyncio.current_task()
    if task is None:
        raise RuntimeError("transaction_deadline needs to run inside a task")
    loop = asyncio.get_running_loop()
    baseline = task.cancelling()
    interruptions = 0
    timer: asyncio.TimerHandle

    def interrupt() -> None:
        nonlocal interruptions, timer
        interruptions += 1
        task.cancel()
        timer = loop.call_later(gap, interrupt)

    def stop() -> bool:
        """Stop interrupting and give the cancellations back. True when none of the
        cancellation requests still pending came from outside."""
        timer.cancel()
        for _ in range(interruptions):
            task.uncancel()
        return interruptions > 0 and task.cancelling() <= baseline

    timer = loop.call_later(seconds, interrupt)
    try:
        yield
    except asyncio.CancelledError:
        if stop():
            raise TransactionDeadlineExceeded(
                f"transaction deadline of {seconds:g} s exceeded", interruptions
            ) from None
        raise
    except BaseException:
        stop()
        raise
    else:
        stop()


@asynccontextmanager
async def session_scope(factory: SessionFactory) -> AsyncIterator[AsyncSession]:
    """One transaction: commit on a normal exit, roll back on an exception."""
    async with factory() as session, session.begin():
        yield session


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    """The dependency behind `SessionDep`: `session_scope` on the app's engine."""
    factory: SessionFactory = request.app.state.session_factory
    async with session_scope(factory) as session:
        yield session


# `scope="function"` ends the dependency (and so commits) when the route function
# returns, before the response is sent. A failed commit is then an error, never a 200.
SessionDep = Annotated[AsyncSession, Depends(get_session, scope="function")]


# SQLSTATE classes that mean the server cannot serve us now: 08 connection exception,
# 53 insufficient resources (`too_many_connections`), 57 operator intervention
# (`query_canceled` from a `statement_timeout`, `admin_shutdown`, `cannot_connect_now`).
_UNAVAILABLE_SQLSTATE_CLASSES = ("08", "53", "57")


def is_database_unavailable(exc: BaseException) -> bool:
    """True when `exc` says the database cannot be used right now: it cannot be reached,
    the connection broke, the pool is full, or the server is refusing or cancelling
    work.

    Deliberately narrow, so a bug does not read as "try again later":
    - a failed connect, a lost connection, a full pool and a transaction that outlasted
      its deadline (`TransactionDeadlineExceeded`) are unavailable; a bare
      `TimeoutError` is not (a provider's timeout is not a database outage);
    - an `OperationalError` is unavailable only with no SQLSTATE (a client-side failure)
      or a SQLSTATE of class 08, 53 or 57. psycopg also files `serialization_failure`,
      `deadlock_detected` and `lock_not_available` under `OperationalError`: those are
      not an outage;
    - `ProgrammingError` (including `insufficient_privilege`, ADR-017's fail-closed
      signal), `IntegrityError`, `DataError`, an `InterfaceError` that SQLAlchemy did
      not invalidate, and anything that is not from the database (a bare `OSError`, a
      `ConnectionError` from some provider) are not.
    """
    if isinstance(
        exc, UnsafeDatabaseRole | PoolTimeoutError | TransactionDeadlineExceeded
    ):
        return True
    if not isinstance(exc, DBAPIError):
        return False
    if exc.connection_invalidated:
        return True
    if not isinstance(exc, OperationalError):
        return False
    sqlstate = getattr(exc.orig, "sqlstate", None)
    return sqlstate is None or sqlstate.startswith(_UNAVAILABLE_SQLSTATE_CLASSES)
