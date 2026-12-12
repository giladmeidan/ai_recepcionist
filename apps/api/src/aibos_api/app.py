"""Application factory. Run with `uvicorn --factory aibos_api.app:create_app`."""

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from fastapi import FastAPI

from aibos_api.core import health
from aibos_api.core.correlation import RequestContextMiddleware
from aibos_api.core.db import (
    check_role_at_startup,
    create_engine,
    create_session_factory,
)
from aibos_api.core.errors import install_error_handlers
from aibos_api.core.jobs.port import JobQueuePort
from aibos_api.core.jobs.procrastinate_adapter import ProcrastinateJobQueue
from aibos_api.core.logs import configure_logging
from aibos_api.core.openapi import (
    ERROR_RESPONSES,
    install_event_streams,
    operation_id,
)
from aibos_api.core.settings import Settings, load_settings
from aibos_api.core.storage import StoragePort, SupabaseStorage
from aibos_api.core.turns import TurnRunner
from aibos_api.modules.brain.router import router as brain_router
from aibos_api.modules.channels.door import DatabaseDoor, WebhookDoor
from aibos_api.modules.channels.jobs import CHANNEL_JOBS
from aibos_api.modules.channels.router import router as channels_router
from aibos_api.modules.identity.router import router as identity_router
from aibos_api.modules.identity.service import create_token_verifier
from aibos_api.modules.integrations.calendar_port import CalendarPort
from aibos_api.modules.integrations.calendars import (
    CalendarDirectory,
    demo_directory,
    same_calendar_for_all,
)
from aibos_api.modules.llm import SinkBinder
from aibos_api.modules.onboarding.router import router as onboarding_router
from aibos_api.modules.proposals.router import brain_router as brain_writes_router
from aibos_api.modules.proposals.router import router as proposals_router
from aibos_api.modules.receptionist.deps import process_llm
from aibos_api.modules.receptionist.router import router as receptionist_router
from aibos_api.modules.snapshots.router import router as snapshots_router
from aibos_api.modules.sources.gate import UploadGate
from aibos_api.modules.sources.jobs import SOURCE_JOBS
from aibos_api.modules.sources.router import router as sources_router


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    # Creating the engine opens no connection, so the app starts with the database down
    # and `/health` reports it. The one engine is disposed of at shutdown.
    engine = create_engine(app.state.settings)
    app.state.engine = engine
    app.state.session_factory = create_session_factory(engine)
    if app.state.webhook_door is None:
        # The webhook's two doors on the one engine (T315, ADR-032): nothing connects
        # until a webhook arrives.
        app.state.webhook_door = DatabaseDoor(engine)
    try:
        # A reachable database whose login can bypass RLS stops the app here. An
        # unreachable one does not: every later connection is checked as it is made.
        await check_role_at_startup(engine)
        yield
    finally:
        # Turns that are running get a moment to finish, then end `interrupted`; the
        # engine is still there for them to write it.
        await app.state.turn_runner.shutdown()
        await engine.dispose()


def create_app(
    settings: Settings | None = None,
    *,
    llm: SinkBinder | None = None,
    storage: StoragePort | None = None,
    jobs: JobQueuePort | None = None,
    clock: Callable[[], datetime] | None = None,
    calendar: CalendarPort | None = None,
    calendars: CalendarDirectory | None = None,
    webhook_door: WebhookDoor | None = None,
) -> FastAPI:
    # Only the real process, `create_app()` with nothing given, builds the Claude port
    # (one client, one budget); an app given settings gets the `llm` it is handed, or
    # none (T105 decision 11). A missing key is none too: routes answer 503. The same
    # holds for Storage and the job queue (T206): an app given settings gets what it is
    # handed, or none, and the upload answers 503 `unavailable`.
    real_process = settings is None
    settings = settings or load_settings()
    configure_logging(settings.log_level)
    # No Swagger/ReDoc/openapi routes: /health is the only route for now. The OpenAPI
    # schema is exported offline from `app.openapi()` (T012).
    app = FastAPI(
        title="AI Business OS API",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=_lifespan,
        responses=ERROR_RESPONSES,
        generate_unique_id_function=operation_id,
    )
    app.state.settings = settings
    app.state.turn_runner = TurnRunner()
    app.state.llm = (
        llm if llm is not None else (process_llm() if real_process else None)
    )
    # The adapters open nothing until used: Storage per request, the queue only to
    # enqueue (on the caller's own transaction), so the app starts with either down.
    app.state.storage = (
        storage
        if storage is not None
        else (SupabaseStorage(settings.supabase_url) if real_process else None)
    )
    app.state.job_queue = (
        jobs
        if jobs is not None
        else (
            ProcrastinateJobQueue(settings, (*SOURCE_JOBS, *CHANNEL_JOBS))
            if real_process
            else None
        )
    )
    # The webhook's database door (T315): None here means the lifespan builds the real
    # one on the engine; a test hands over a fake or one on a throwaway database.
    app.state.webhook_door = webhook_door
    # One upload in flight per business, and the day the daily cap counts (T206 review
    # S1):
    # the clock is injected so a test can say what day it is.
    app.state.upload_gate = UploadGate()
    app.state.clock = clock or (lambda: datetime.now(UTC))
    # The calendar behind booking (T301), one for each business (review S1): what the
    # caller handed over for every business (a test), else the local demo calendar, a
    # separate one per business, when `CALENDAR_DEMO` is on (`Settings` already refused
    # it outside an explicit `APP_ENV=local`), else none: booking is off at run time
    # and she takes a message. Real business calendars arrive with T303, one for each
    # business from its own connection.
    app.state.calendars = (
        calendars
        if calendars is not None
        else (
            same_calendar_for_all(calendar)
            if calendar is not None
            else demo_directory(settings, app.state.clock)
        )
    )
    # Fetches nothing until the first token, so the app starts while Auth is down.
    app.state.token_verifier = create_token_verifier(settings)
    app.add_middleware(RequestContextMiddleware)
    install_error_handlers(app)
    app.include_router(health.router)
    app.include_router(identity_router)
    app.include_router(brain_router)
    app.include_router(brain_writes_router)
    app.include_router(proposals_router)
    app.include_router(snapshots_router)
    app.include_router(receptionist_router)
    app.include_router(onboarding_router)
    app.include_router(sources_router)
    app.include_router(channels_router)
    install_event_streams(app)
    return app
