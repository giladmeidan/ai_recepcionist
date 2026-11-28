"""The database session: one async engine, one transaction per unit of work.

`session_scope` opens one transaction, commits on a normal exit and rolls back on an
exception. A request, a job or a test uses it and nothing else, so each unit of work
begins and ends in a single transaction and holds no connection afterwards. That is
the shape T006's per-transaction `SET LOCAL` auth context needs (ADR-003). The code
here sets no session-level state and has no autocommit and no second ("admin") engine.

In a route, take the session with `SessionDep`, not `Depends(get_session)`: with
FastAPI 0.165 the code after `yield` in a plain dependency runs after the response has
been sent, so a commit there could fail after the client already got a 200.

`DATABASE_URL` is the `aibos_api` role (ADR-017): it has no privilege on a tenant
table, so user data goes through `identity.user_session_scope`, not `session_scope`.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, Request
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


def create_engine(settings: Settings) -> AsyncEngine:
    """The one engine. `hide_parameters` keeps bound values out of error messages."""
    return create_async_engine(
        settings.engine_url,
        hide_parameters=True,
        pool_pre_ping=True,  # a connection the server dropped is replaced, not served
        pool_timeout=POOL_TIMEOUT_SECONDS,
        connect_args={"connect_timeout": CONNECT_TIMEOUT_SECONDS, **_KEEPALIVE_ARGS},
    )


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
