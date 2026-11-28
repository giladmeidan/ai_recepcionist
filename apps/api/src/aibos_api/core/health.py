"""GET /health: the one unversioned endpoint. Module routers use `/v1/...`."""

import logging
from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from aibos_api.core.db import SessionFactory, session_scope
from aibos_api.core.errors import AppError, ErrorCode, ErrorEnvelope

router = APIRouter()
_log = logging.getLogger("aibos_api.health")


class HealthResponse(BaseModel):
    status: Literal["ok"]
    database: Literal["ok"]


async def check_database(request: Request) -> None:
    """Run `SELECT 1` in one transaction; raise `database_unavailable` (503) on failure.

    The client gets fixed text. Only the exception type is logged: the driver's
    message names the host and user, and none of it belongs in a response or a log.
    """
    factory: SessionFactory = request.app.state.session_factory
    try:
        async with session_scope(factory) as session:
            await session.execute(text("SELECT 1"))
    except (SQLAlchemyError, OSError) as exc:
        _log.warning(
            "database check failed", extra={"fields": {"error": type(exc).__name__}}
        )
        raise AppError(
            ErrorCode.DATABASE_UNAVAILABLE, 503, "The database is unavailable."
        ) from None


@router.get(
    "/health",
    dependencies=[Depends(check_database)],
    responses={503: {"model": ErrorEnvelope}},
)
async def health() -> HealthResponse:
    return HealthResponse(status="ok", database="ok")
