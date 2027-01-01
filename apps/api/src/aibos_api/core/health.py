"""The unversioned endpoints, `GET /health` and `GET /health/service`. Module routers
use `/v1/...`.

`/health` says the process answers and reaches the database. `/health/service` (T381,
ADR-051) is for an outside monitor and says whether the receptionist is working: 200, or
503 with the names of the parts that are not, and nothing else. It is absent (404)
unless `HEALTH_SERVICE_KEY` is set and given in `X-Health-Key` (to GET and HEAD; every
other method is a 404), and its answer is kept
for `HEALTH_SERVICE_CACHE_SECONDS`, so asking it cannot load the database."""

import asyncio
import hashlib
import hmac
import logging
from collections.abc import Coroutine
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException

from aibos_api.core.db import SessionFactory, UnsafeDatabaseRole, session_scope
from aibos_api.core.errors import AppError, ErrorCode, ErrorDetail, ErrorEnvelope

router = APIRouter()
_log = logging.getLogger("aibos_api.health")

# The whole check (wait for a pooled connection, connect, `SELECT 1`, commit) must end
# inside this, so `/health` answers within 5 s even when the database stalls mid-query.
CHECK_TIMEOUT_SECONDS = 4

# Probes that timed out and are still cleaning up. Cancelling a stalled query makes the
# driver ask the server to cancel it and wait up to 10 s before it drops the connection,
# so that cleanup runs here, in the background, instead of delaying the response.
_cleaning_up: set["asyncio.Future[Any]"] = set()


class HealthResponse(BaseModel):
    status: Literal["ok"]
    database: Literal["ok"]


def _cleaned_up(probe: "asyncio.Future[Any]") -> None:
    _cleaning_up.discard(probe)
    if not probe.cancelled():
        probe.exception()  # read it: asyncio would log its text as "never retrieved"


async def _select_one(factory: SessionFactory) -> None:
    async with session_scope(factory) as session:
        await session.execute(text("SELECT 1"))


async def _bounded[T](work: Coroutine[Any, Any, T]) -> T:
    """`work`'s result, or its error; `TimeoutError` after `CHECK_TIMEOUT_SECONDS`, with
    the cancelled work left to clean up in the background."""
    probe: asyncio.Future[T] = asyncio.ensure_future(work)
    try:
        done, _ = await asyncio.wait({probe}, timeout=CHECK_TIMEOUT_SECONDS)
        if not done:
            raise TimeoutError
        return probe.result()
    finally:
        if not probe.done():  # a timeout, or the client went away
            probe.cancel()
            _cleaning_up.add(probe)
            probe.add_done_callback(_cleaned_up)


# TimeoutError is an OSError, so the timeout is among these.
_UNREACHABLE = (SQLAlchemyError, OSError, UnsafeDatabaseRole)


async def check_database(request: Request) -> None:
    """Run `SELECT 1` in one transaction; raise `database_unavailable` (503) on failure.

    The client gets fixed text. Only the exception type is logged: the driver's
    message names the host and user, and none of it belongs in a response or a log.
    If the check outlasts `CHECK_TIMEOUT_SECONDS` it is cancelled, which makes the
    driver drop that connection; SQLAlchemy invalidates it, so it is never reused.
    """
    factory: SessionFactory = request.app.state.session_factory
    try:
        await _bounded(_select_one(factory))
    except _UNREACHABLE as exc:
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


async def read_service_parts(
    factory: SessionFactory, lane_silent_seconds: int, look_stale_seconds: int
) -> list[str]:
    """The names of the parts that are not ok, from the one function the API's login may
    call for it (`private.service_health`)."""
    async with session_scope(factory) as session:
        result = await session.execute(
            text(
                "select private.service_health("
                "cast(:silent as integer), cast(:stale as integer))"
            ),
            {"silent": lane_silent_seconds, "stale": look_stale_seconds},
        )
        return [str(part) for part in result.scalars()]


class ServiceHealthResponse(BaseModel):
    status: Literal["ok"]


def _digest(value: str) -> bytes:
    return hashlib.sha256(value.encode()).digest()


def _require_key(request: Request, x_health_key: Annotated[str, Header()] = "") -> None:
    """404, as for a path that is not there, unless the key is set and given. Compared
    in constant time, and before anything touches the database."""
    expected = request.app.state.settings.health_service_key.get_secret_value()
    given = hmac.compare_digest(_digest(x_health_key), _digest(expected))
    # The listener the internet reaches has no engine (`core/webhook_only.py` closes the
    # path before it gets here).
    if not (expected and given) or request.app.state.session_factory is None:
        raise StarletteHTTPException(404)


async def _service_parts(request: Request) -> list[str]:
    """The parts that are not ok, read at most once in the cache's time."""
    state = request.app.state
    if not hasattr(state, "service_health_lock"):
        state.service_health_lock = asyncio.Lock()
        state.service_health_read = None
    async with state.service_health_lock:
        now = state.clock().timestamp()
        kept = state.service_health_read
        if kept is not None:
            read_at, parts = kept
            if 0 <= now - read_at < state.settings.health_service_cache_seconds:
                return list(parts)
        try:
            parts = await _bounded(
                read_service_parts(
                    state.session_factory,
                    state.settings.watch_lane_silent_seconds,
                    state.settings.watch_look_stale_seconds,
                )
            )
        except _UNREACHABLE as exc:
            _log.warning(
                "database check failed",
                extra={"fields": {"error": type(exc).__name__}},
            )
            parts = ["database"]
        state.service_health_read = (now, parts)
        return list(parts)


@router.get(
    "/health/service",
    dependencies=[Depends(_require_key)],
    responses={404: {"model": ErrorEnvelope}, 503: {"model": ErrorEnvelope}},
)
async def service_health(request: Request) -> ServiceHealthResponse:
    parts = await _service_parts(request)
    if parts:
        raise AppError(
            ErrorCode.UNAVAILABLE,
            503,
            "Not ok.",
            details=[
                ErrorDetail(loc=["parts", part], msg="not ok", type=part)
                for part in parts
            ],
        )
    return ServiceHealthResponse(status="ok")


# The address is not there without the key, whatever the method: HEAD with it answers as
# GET does (a monitor may ask that way), every other method is a 404 like any path that
# does not exist, and not a 405 that would say it does.
@router.head(
    "/health/service", include_in_schema=False, dependencies=[Depends(_require_key)]
)
async def service_health_head(request: Request) -> ServiceHealthResponse:
    return await service_health(request)


OTHER_METHODS = ["CONNECT", "DELETE", "OPTIONS", "PATCH", "POST", "PUT", "TRACE"]


@router.api_route("/health/service", methods=OTHER_METHODS, include_in_schema=False)
async def service_health_other_method() -> None:
    raise StarletteHTTPException(404)
