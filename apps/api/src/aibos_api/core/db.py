"""The database session: one async engine, one transaction per unit of work.

`session_scope` opens one transaction, commits on a normal exit and rolls back on an
exception. A request, a job or a test uses it and nothing else, so each unit of work
begins and ends in a single transaction and holds no connection afterwards. That is
the shape T006's per-transaction `SET LOCAL` auth context needs (ADR-003). The code
here sets no session-level state and has no autocommit and no second ("admin") engine.

`DATABASE_URL` is still the local `postgres` superuser until T006 adds the application
role, so nothing here enforces Row-Level Security.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Request
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from aibos_api.core.settings import Settings

# libpq rounds anything under 2 s up to 2 s. 3 s keeps `GET /health` well under 5 s.
CONNECT_TIMEOUT_SECONDS = 3

SessionFactory = async_sessionmaker[AsyncSession]


def create_engine(settings: Settings) -> AsyncEngine:
    """The one engine. `hide_parameters` keeps bound values out of error messages."""
    return create_async_engine(
        settings.engine_url,
        hide_parameters=True,
        connect_args={"connect_timeout": CONNECT_TIMEOUT_SECONDS},
    )


def create_session_factory(engine: AsyncEngine) -> SessionFactory:
    return async_sessionmaker(engine, expire_on_commit=False)


@asynccontextmanager
async def session_scope(factory: SessionFactory) -> AsyncIterator[AsyncSession]:
    """One transaction: commit on a normal exit, roll back on an exception."""
    async with factory() as session, session.begin():
        yield session


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    """FastAPI dependency: the same transaction scope, on the app's engine."""
    factory: SessionFactory = request.app.state.session_factory
    async with session_scope(factory) as session:
        yield session
