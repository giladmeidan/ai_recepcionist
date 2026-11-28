"""GET /health: the one unversioned endpoint. Module routers use `/v1/...`."""

import asyncio
import logging
from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from aibos_api.core.db import SessionFactory, UnsafeDatabaseRole, session_scope
from aibos_api.core.errors import AppError, ErrorCode, ErrorEnvelope

router = APIRouter()
_log = logging.getLogger("aibos_api.health")

# The whole check (wait for a pooled connection, connect, `SELECT 1`, commit) must end
# inside this, so `/health` answers within 5 s even when the database stalls mid-query.
CHECK_TIMEOUT_SECONDS = 4

# Probes that timed out and are still cleaning up. Cancelling a stalled query makes the
# driver ask the server to cancel it and wait up to 10 s before it drops the connection,
# so that cleanup runs here, in the background, instead of delaying the response.
_cleaning_up: set["asyncio.Future[None]"] = set()


class HealthResponse(BaseModel):
    status: Literal["ok"]
    database: Literal["ok"]


def _cleaned_up(probe: "asyncio.Future[None]") -> None:
    _cleaning_up.discard(probe)
    if not probe.cancelled():
        probe.exception()  # read it: asyncio would log its text as "never retrieved"


async def _select_one(factory: SessionFactory) -> None:
    async with session_scope(factory) as session:
        await session.execute(text("SELECT 1"))


async def check_database(request: Request) -> None:
    """Run `SELECT 1` in one transaction; raise `database_unavailable` (503) on failure.

    The client gets fixed text. Only the exception type is logged: the driver's
    message names the host and user, and none of it belongs in a response or a log.
    If the check outlasts `CHECK_TIMEOUT_SECONDS` it is cancelled, which makes the
    driver drop that connection; SQLAlchemy invalidates it, so it is never reused.
    """
    factory: SessionFactory = request.app.state.session_factory
    probe: asyncio.Future[None] = asyncio.ensure_future(_select_one(factory))
    try:
        done, _ = await asyncio.wait({probe}, timeout=CHECK_TIMEOUT_SECONDS)
        if not done:
            raise TimeoutError
        probe.result()
    # TimeoutError is an OSError, so the timeout is mapped here too.
    except (SQLAlchemyError, OSError, UnsafeDatabaseRole) as exc:
        _log.warning(
            "database check failed", extra={"fields": {"error": type(exc).__name__}}
        )
        raise AppError(
            ErrorCode.DATABASE_UNAVAILABLE, 503, "The database is unavailable."
        ) from None
    finally:
        if not probe.done():  # a timeout, or the client went away
            probe.cancel()
            _cleaning_up.add(probe)
            probe.add_done_callback(_cleaned_up)


@router.get(
    "/health",
    dependencies=[Depends(check_database)],
    responses={503: {"model": ErrorEnvelope}},
)
async def health() -> HealthResponse:
    return HealthResponse(status="ok", database="ok")
