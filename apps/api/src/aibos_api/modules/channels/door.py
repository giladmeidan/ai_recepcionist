"""The webhook's two doors to the database (T315 step 3, ADR-032 decisions 1 and 2).

A webhook has no signed-in user and no business in the request, so it cannot use
`UserSessionDep` (the user routes' door) and the service-role key is forbidden for any
request (invariant 1). It gets exactly two things, both through an engine of its own on
the WORKER's login (`aibos_worker`, T043, ADR-044 decision 2: `app.py` builds it only
where the webhook is on), which refuses a login that can bypass Row-Level Security or
become `authenticated`. Nothing else in the API uses that engine:

- `connection_for`: ONE read on that login (the plain session, no role switch) of
  `private.channel_connection_for_webhook`, which returns the business and connection
  ids of an active connection and nothing else;
- `business_session`: everything after it, in one transaction as the job principal
  (`aibos_job`) of that one business, `core.jobs.business.business_scope`: the marker,
  the role switch and the end-of-attempt check ADR-020 gives a job. Its writes commit
  together with the job it enqueues.

The webhook route reaches this through `app.state.webhook_door`, a `WebhookDoor`, so
`router.py` never names the engine; this file is one of the few that may
(`tests/test_user_routes.py`, `SESSION_OWNERS`). Each transaction ends within its
deadline (`core.db.transaction_deadline`), so a database that goes silent answers Meta
with a 5xx instead of hanging the request."""

import uuid
from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from aibos_api.core.db import (
    create_session_factory,
    session_scope,
    transaction_deadline,
)
from aibos_api.core.jobs.business import JOB_ROLE, business_scope
from aibos_api.modules.channels.connections import (
    ConnectionRef,
    connection_for_webhook,
)

__all__ = [
    "BUSINESS_DEADLINE_SECONDS",
    "LOOKUP_DEADLINE_SECONDS",
    "DatabaseDoor",
    "WebhookDoor",
]

# One lookup is a single indexed read; one business transaction can hold up to 1,000
# updates (Meta's batch bound), so it gets longer. Both stay well inside a retry.
LOOKUP_DEADLINE_SECONDS = 3.0
BUSINESS_DEADLINE_SECONDS = 15.0


class WebhookDoor(Protocol):
    async def connection_for(
        self, provider: str, account_id: str
    ) -> ConnectionRef | None: ...

    def business_session(
        self, business_id: uuid.UUID
    ) -> AbstractAsyncContextManager[AsyncSession]: ...


class DatabaseDoor:
    """The real door. `engine` is the door's own, on the worker's login
    (`create_engine(settings, login="worker")`), never the API's: `aibos_api` can
    neither execute the lookup nor become the job role. `job_role` is `aibos_job`; a
    test passes its throwaway role's name."""

    def __init__(self, engine: AsyncEngine, *, job_role: str = JOB_ROLE) -> None:
        self._factory = create_session_factory(engine)
        self._scope = business_scope(engine, job_role=job_role)

    async def connection_for(
        self, provider: str, account_id: str
    ) -> ConnectionRef | None:
        async with (
            transaction_deadline(LOOKUP_DEADLINE_SECONDS),
            session_scope(self._factory) as session,
        ):
            return await connection_for_webhook(session, provider, account_id)

    @asynccontextmanager
    async def business_session(
        self, business_id: uuid.UUID
    ) -> AsyncIterator[AsyncSession]:
        async with (
            transaction_deadline(BUSINESS_DEADLINE_SECONDS),
            self._scope(business_id) as session,
        ):
            yield session
