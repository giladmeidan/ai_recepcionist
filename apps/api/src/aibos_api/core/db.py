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
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from typing import Annotated, Any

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

SessionFactory = async_sessionmaker[AsyncSession]

_log = logging.getLogger("aibos_api.db")


class UnsafeDatabaseRole(RuntimeError):
    """The database login must not be used: it can bypass Row-Level Security, or it
    runs as another role than it logged in as (`session_user` differs from
    `current_user`). The message names the role and says what to do; it never holds the
    URL or the password."""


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


def _connection_refusal(cursor: Any) -> str | None:
    """Run the login check, then the role check; the first reason to refuse, or None."""
    cursor.execute(_LOGIN_QUERY)
    login = cursor.fetchone()
    if login is None:
        return _UNCHECKABLE
    reason = role_switch_refusal(*login)
    if reason is not None:
        return reason
    cursor.execute(_ROLE_QUERY)
    row = cursor.fetchone()
    # No row for the current role means the check cannot tell: do not guess "fine".
    return _UNCHECKABLE if row is None else bypass_refusal(RoleFacts(*row))


def refuse_bypass_role(dbapi_connection: Any, connection_record: Any) -> None:
    """SQLAlchemy `connect` event: runs once per new physical connection, never per
    transaction. Raises `UnsafeDatabaseRole` (and closes the connection) for a login
    that runs as another role than it logged in as (`session_user` differs from
    `current_user`), or that can bypass RLS. Runs inside SQLAlchemy's greenlet, so the
    sync-looking cursor is fine on the async driver."""
    cursor = dbapi_connection.cursor()
    try:
        reason = _connection_refusal(cursor)
    finally:
        cursor.close()
    if reason is None:
        dbapi_connection.rollback()  # leave no transaction open for the first user
        return
    with suppress(Exception):
        dbapi_connection.close()
    raise UnsafeDatabaseRole(reason)


def guard_against_bypass_role(engine: AsyncEngine) -> None:
    """Refuse each new connection of `engine` whose login can bypass RLS or runs as
    another role than it logged in as."""
    event.listen(engine.sync_engine, "connect", refuse_bypass_role)


async def check_role_at_startup(engine: AsyncEngine) -> None:
    """Open one connection so the connect-time check runs now. A login that can bypass
    RLS, or that runs as another role than it logged in as, raises `UnsafeDatabaseRole`
    (the app must not start). A database that cannot be reached is not an error here:
    `/health` reports it, and the connect-time check refuses every later connection."""
    try:
        async with engine.connect():
            pass
    except (SQLAlchemyError, OSError) as exc:
        _log.warning(
            "database not reachable at startup",
            extra={"fields": {"error": type(exc).__name__}},
        )


def create_engine(settings: Settings) -> AsyncEngine:
    """The one engine. `hide_parameters` keeps bound values out of error messages."""
    engine = create_async_engine(
        settings.engine_url,
        hide_parameters=True,
        pool_pre_ping=True,  # a connection the server dropped is replaced, not served
        pool_timeout=POOL_TIMEOUT_SECONDS,
        connect_args={"connect_timeout": CONNECT_TIMEOUT_SECONDS, **_KEEPALIVE_ARGS},
    )
    guard_against_bypass_role(engine)
    return engine


def create_session_factory(engine: AsyncEngine) -> SessionFactory:
    return async_sessionmaker(engine, expire_on_commit=False)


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
    - a failed connect, a lost connection and a full pool are unavailable;
    - an `OperationalError` is unavailable only with no SQLSTATE (a client-side failure)
      or a SQLSTATE of class 08, 53 or 57. psycopg also files `serialization_failure`,
      `deadlock_detected` and `lock_not_available` under `OperationalError`: those are
      not an outage;
    - `ProgrammingError` (including `insufficient_privilege`, ADR-017's fail-closed
      signal), `IntegrityError`, `DataError`, an `InterfaceError` that SQLAlchemy did
      not invalidate, and anything that is not from the database (a bare `OSError`, a
      `ConnectionError` from some provider) are not.
    """
    if isinstance(exc, UnsafeDatabaseRole | PoolTimeoutError):
        return True
    if not isinstance(exc, DBAPIError):
        return False
    if exc.connection_invalidated:
        return True
    if not isinstance(exc, OperationalError):
        return False
    sqlstate = getattr(exc.orig, "sqlstate", None)
    return sqlstate is None or sqlstate.startswith(_UNAVAILABLE_SQLSTATE_CLASSES)
