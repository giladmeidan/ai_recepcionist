"""Application factory. Run with `uvicorn --factory aibos_api.app:create_app`."""

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime

import httpx
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncEngine

from aibos_api.core import health
from aibos_api.core.body_limit import BodyLimitMiddleware
from aibos_api.core.correlation import RequestContextMiddleware
from aibos_api.core.credentials import CredentialKeyring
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
from aibos_api.core.rate_limit import DatabaseLimits, LimitStore, RequestLimits, settle
from aibos_api.core.settings import (
    LOCAL_TEST_APP_SECRET,
    LOCAL_TEST_VERIFY_TOKEN,
    Settings,
    load_settings,
)
from aibos_api.core.storage import StoragePort
from aibos_api.core.storage_s3 import s3_storage
from aibos_api.core.storage_settings import (
    StorageNotConfigured,
    load_upload_storage_settings,
)
from aibos_api.core.turns import TurnRunner
from aibos_api.core.webhook_only import WebhookOnly
from aibos_api.modules.billing.card_setup import CardSetups
from aibos_api.modules.billing.demo_payments import DemoPayments
from aibos_api.modules.billing.jobs import CARD_JOBS
from aibos_api.modules.billing.payment_port import PaymentPort
from aibos_api.modules.billing.router import router as billing_router
from aibos_api.modules.brain.router import router as brain_router
from aibos_api.modules.channels.connect_routes import router as whatsapp_router
from aibos_api.modules.channels.door import DatabaseDoor, WebhookDoor
from aibos_api.modules.channels.fake_graph import FakeGraph
from aibos_api.modules.channels.inbox_routes import router as inbox_router
from aibos_api.modules.channels.jobs import CHANNEL_JOBS
from aibos_api.modules.channels.router import router as channels_router
from aibos_api.modules.channels.whatsapp_connect import (
    WhatsappConnections,
    WhatsappGateReader,
)
from aibos_api.modules.diary.calendar_adapter import OwnDiaries
from aibos_api.modules.diary.router import router as diary_router
from aibos_api.modules.diary.router import shared_router as diary_shared_router
from aibos_api.modules.diary.switch_routes import router as diary_switch_router
from aibos_api.modules.diary.team_hours import DiaryTeamHours
from aibos_api.modules.diary.waitlist_routes import router as diary_waitlist_router
from aibos_api.modules.identity.router import router as identity_router
from aibos_api.modules.identity.service import create_token_verifier
from aibos_api.modules.integrations.calendar_port import CalendarPort
from aibos_api.modules.integrations.calendars import (
    CalendarDirectory,
    demo_directory,
    same_calendar_for_all,
)
from aibos_api.modules.integrations.connections import GoogleCalendars
from aibos_api.modules.integrations.fake_google import FakeGoogle
from aibos_api.modules.integrations.router import router as integrations_router
from aibos_api.modules.llm import SinkBinder
from aibos_api.modules.onboarding.router import router as onboarding_router
from aibos_api.modules.proposals.router import brain_router as brain_writes_router
from aibos_api.modules.proposals.router import router as proposals_router
from aibos_api.modules.receptionist.deps import process_llm
from aibos_api.modules.receptionist.router import router as receptionist_router
from aibos_api.modules.simulation.jobs import SIMULATION_JOBS
from aibos_api.modules.simulation.router import router as simulation_router
from aibos_api.modules.simulation.service import RunsReader, agent_prompt_version
from aibos_api.modules.snapshots.router import router as snapshots_router
from aibos_api.modules.sources.jobs import SOURCE_JOBS
from aibos_api.modules.sources.router import router as sources_router
from aibos_api.modules.tools.switch_reads import SwitchBookings

# One request to Google (a refresh, a free/busy, an insert): inside the 10 s bound of
# one calendar call in `tools.booking`.
GOOGLE_HTTP_SECONDS = 8.0


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    # Creating the engine opens no connection, so the app starts with the database down
    # and `/health` reports it. The one engine is disposed of at shutdown. The webhook
    # listener (`create_webhook_listener`) builds NO such engine (S8): its one path uses
    # the door below, on the worker's login, and holds nothing of the API's login.
    engine: AsyncEngine | None = None
    if not app.state.webhook_only:
        engine = create_engine(
            app.state.settings,
            connections=app.state.settings.api_database_connections,
        )
        app.state.engine = engine
        app.state.session_factory = create_session_factory(engine)
    # T043 (ADR-044 decision 2): the webhook door is the one part of the API that opens
    # a job scope, which the API's own login cannot do. Where the webhook is on and no
    # door was handed over, the door gets an engine of its own on the worker's login,
    # used by nothing else; with the webhook off no such engine exists, even where
    # `.env` holds the worker's URL. A missing `WORKER_DATABASE_URL` stops the start
    # (fixed text), never a fall back to the API's login. Residual, recorded on
    # purpose: a process that serves the webhook reaches what the worker login reaches.
    # The listener under `make start-live` holds that login and nothing of the API's;
    # the one API process of `make start` and of e2e holds both logins.
    door_engine: AsyncEngine | None = None
    try:
        if (
            app.state.webhook_door is None
            and app.state.settings.whatsapp_webhook_enabled
        ):
            door_engine = create_engine(
                app.state.settings,
                login="worker",
                connections=app.state.settings.api_webhook_connections,
            )
            # The webhook's two doors on the door's own engine (T315, ADR-032):
            # nothing connects until a webhook arrives.
            app.state.webhook_door = DatabaseDoor(door_engine)
        # A reachable database whose login can bypass RLS stops the app here. An
        # unreachable one does not: every later connection is checked as it is made,
        # by the engine's own connect event (S7). Each engine is checked by its own
        # rule: the API's login must not be a member of the job or queue role, the
        # door's must not be a member of `authenticated`.
        if engine is not None:
            await check_role_at_startup(engine)
        if door_engine is not None:
            await check_role_at_startup(door_engine, "worker")
        yield
    finally:
        # Turns that are running get a moment to finish, then end `interrupted`; the
        # engine is still there for them to write it. Alongside, not after (the stop
        # must fit `scripts/start.sh`'s kill), a salon's places are given back (T383).
        await asyncio.gather(
            app.state.turn_runner.shutdown(), settle(app.state.limits.store)
        )
        if engine is not None:
            await engine.dispose()
        if door_engine is not None:
            await door_engine.dispose()
        if app.state.owns_google_http:
            await app.state.google_http.aclose()
        if app.state.owns_graph_http:
            await app.state.graph_http.aclose()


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
    google_http: httpx.AsyncClient | None = None,
    graph_http: httpx.AsyncClient | None = None,
    webhook_only: bool = False,
    payments: PaymentPort | None = None,
    limits: LimitStore | None = None,
) -> FastAPI:
    # Only the real process, `create_app()` with nothing given, builds the Claude port
    # (one client, bounded by the platform cap read from the database); an app given
    # settings gets the `llm` it is handed, or none (T105 decision 11). A missing key
    # is none too: routes answer 503. The same holds for Storage and the job queue
    # (T206, T378): an app given settings gets what it is handed, or none, and the
    # upload answers 503 `unavailable`.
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
    # The webhook listener's app (S8): no API engine on `DATABASE_URL`; only the door.
    app.state.webhook_only = webhook_only
    if webhook_only:
        app.state.engine = None
        app.state.session_factory = None
    app.state.turn_runner = TurnRunner()
    app.state.llm = (
        llm if llm is not None else (process_llm(settings) if real_process else None)
    )
    # The adapters open nothing until used: Storage signs with no request, the queue
    # only enqueues (on the caller's own transaction), so the app starts with either
    # down. Documents go straight from the browser to storage (T378). The webhook
    # listener signs no upload, so it never loads the keys.
    app.state.storage = storage
    app.state.storage_missing = None
    if storage is None and real_process and not webhook_only:
        # With the API's own key pair, never the worker's. Where it is not set up, the
        # start of an upload answers 503 and says why then (the text names settings,
        # never a value).
        try:
            app.state.storage = s3_storage(load_upload_storage_settings())
        except StorageNotConfigured as error:
            app.state.storage_missing = str(error)
    app.state.job_queue = (
        jobs
        if jobs is not None
        else (
            ProcrastinateJobQueue(
                settings,
                (*SOURCE_JOBS, *CHANNEL_JOBS, *SIMULATION_JOBS, *CARD_JOBS),
            )
            if real_process
            else None
        )
    )
    # The webhook's database door (T315): None here means the lifespan builds the real
    # one on the engine; a test hands over a fake or one on a throwaway database.
    app.state.webhook_door = webhook_door
    # The publish gate's reader of simulation runs (T306 D7): `snapshots` knows only the
    # Protocol, this is where it meets the module that implements it.
    app.state.simulation_reader = RunsReader(
        agent_prompt_version(receptionist_v2=settings.receptionist_v2)
    )
    # The same for the business's own WhatsApp number (T318): `channels` implements it.
    app.state.whatsapp_reader = WhatsappGateReader()
    # The day the daily cap of new sources counts: the clock is injected so a test can
    # say what day it is.
    app.state.clock = clock or (lambda: datetime.now(UTC))
    # T051, T383: the per-account rate limits, counted in the database so every copy
    # shares them (`core/rate_limit.py`); a test may hand over the fake.
    app.state.limits = RequestLimits.from_settings(settings, limits or DatabaseLimits())
    # T303: Google, through one HTTP client for the process (closed at shutdown when
    # it is ours): the fake Google when `GOOGLE_CALENDAR_FAKE` is on (`Settings`
    # already refused it outside an explicit `APP_ENV=local`), else the real one. Each
    # call has its own bound inside the 10 s of one calendar call (ADR-030).
    app.state.owns_google_http = google_http is None
    if google_http is None:
        google_http = (
            FakeGoogle(redirect_uri=settings.google_calendar_redirect_uri).client()
            if settings.google_calendar_fake
            else httpx.AsyncClient(timeout=GOOGLE_HTTP_SECONDS)
        )
    app.state.google_http = google_http
    app.state.google = GoogleCalendars.from_settings(
        settings, google_http, app.state.clock
    )
    # T318: the owner's own WhatsApp number, proved with Meta through one HTTP client
    # for the process (`trust_env=False`: no proxy variable can carry a token elsewhere;
    # closed at shutdown when it is ours). `WHATSAPP_GRAPH_FAKE` makes it a permissive
    # fake Graph, so the e2e test reaches each outcome by the token it types (`Settings`
    # already refused it outside an explicit `APP_ENV=local`).
    app.state.owns_graph_http = graph_http is None
    if graph_http is None:
        graph_http = (
            FakeGraph(version=settings.whatsapp_graph_version, permissive=True).client()
            if settings.whatsapp_graph_fake
            else httpx.AsyncClient(trust_env=False)
        )
    app.state.graph_http = graph_http
    app.state.whatsapp = WhatsappConnections.from_settings(settings, graph_http)
    # T460: adding a card. The only gateway before a real adapter is the local demo's
    # (`PAYMENTS_DEMO`, refused without an explicit `APP_ENV=local`); with none, no
    # card can be added here. The worker's `configure_payments` makes the same choice.
    if payments is None and settings.payments_demo:
        payments = DemoPayments()
    app.state.card_setups = CardSetups(
        payments,
        CredentialKeyring.from_setting(settings.connection_credentials_key),
        settings.billing_card_return_url,
        app.state.clock,
    )
    # The calendar behind booking (T301), one for each business (review S1): what the
    # caller handed over for every business (a test), else per turn our own diary for a
    # business whose mode is `own` (T352), else the business's Google connection (T303),
    # else the local demo calendar, a separate one per business, when `CALENDAR_DEMO` is
    # on (`Settings` already refused it outside an explicit `APP_ENV=local`), else none:
    # booking is off and she takes a message.
    app.state.diaries = OwnDiaries(as_job=False)  # the publish gate asks it too (T354)
    app.state.calendars = (
        calendars
        if calendars is not None
        else (
            same_calendar_for_all(calendar)
            if calendar is not None
            else demo_directory(
                settings,
                app.state.clock,
                google=app.state.google,
                diaries=app.state.diaries,
            )
        )
    )
    # Who of the team works when, for the short test of a small change (T385).
    app.state.team_hours = DiaryTeamHours()
    # Her own bookings, as a switch of diaries asks for them (T354): `diary` knows only
    # the Protocol.
    app.state.own_bookings = SwitchBookings()
    # Fetches nothing until the first token, so the app starts while Auth is down.
    app.state.token_verifier = create_token_verifier(settings)
    # Inside the request-context middleware, so a 413 carries the request ID; before
    # anything else, so a body over the cap is refused before sign-in or a connection.
    app.add_middleware(BodyLimitMiddleware, max_bytes=settings.request_body_max_bytes)
    app.add_middleware(RequestContextMiddleware)
    install_error_handlers(app)
    app.include_router(health.router)
    app.include_router(identity_router)
    app.include_router(brain_router)
    app.include_router(brain_writes_router)
    app.include_router(proposals_router)
    app.include_router(snapshots_router)
    app.include_router(simulation_router)
    app.include_router(receptionist_router)
    app.include_router(onboarding_router)
    app.include_router(sources_router)
    app.include_router(channels_router)
    app.include_router(inbox_router)
    app.include_router(whatsapp_router)
    app.include_router(integrations_router)
    app.include_router(billing_router)
    app.include_router(diary_router)
    app.include_router(diary_shared_router)
    app.include_router(diary_switch_router)
    app.include_router(diary_waitlist_router)
    install_event_streams(app)
    return app


def create_webhook_listener() -> WebhookOnly:
    """The process the tunnel reaches (T318 step 6): the real application, wrapped so it
    answers only the WhatsApp webhook (`core/webhook_only.py`). It refuses to start with
    the webhook off (a listener that answers 404 to everything is a mistake),
    with an empty app secret or verify token, and with either of the repository's
    public test values WHATEVER `APP_ENV` says: this is the one process the internet
    can reach, and anyone can forge a signed POST with a value that is in the
    repository. `uvicorn --factory aibos_api.app:create_webhook_listener`; `make
    start-live` runs it on its own port beside the normal API, with the model key, the
    credentials key and the Google client secret blanked on its command line (it needs
    none of them). It holds the worker's login (`WORKER_DATABASE_URL`) for its door and
    refuses to start without it, and builds no engine on the API's login; under `make
    start-live` the normal API has the webhook off and holds none."""
    settings = load_settings()
    if not settings.whatsapp_webhook_enabled:
        raise RuntimeError(
            "The webhook listener needs WHATSAPP_WEBHOOK_ENABLED=1 (with the app "
            "secret and the verify token); `make start-live` sets it."
        )
    secret = settings.whatsapp_app_secret.get_secret_value()
    token = settings.whatsapp_verify_token.get_secret_value()
    if not secret.strip() or not token.strip():
        raise RuntimeError(
            "The webhook listener needs WHATSAPP_APP_SECRET and WHATSAPP_VERIFY_TOKEN."
        )
    if secret == LOCAL_TEST_APP_SECRET or token == LOCAL_TEST_VERIFY_TOKEN:
        raise RuntimeError(
            "The webhook listener is reachable from the internet and will not run on "
            "the repository's public test app secret or verify token, whatever "
            "APP_ENV is: put Meta's real values in .env."
        )
    # T043 (ADR-044 decision 2): the door logs in as the worker, and this is the process
    # that serves the webhook under `make start-live`. Without `WORKER_DATABASE_URL` it
    # does not start, with the settings' fixed line (no URL); never the API's login.
    _ = settings.worker_engine_url
    # S8: no engine on the API's login (`DATABASE_URL`) is built or checked here; the
    # webhook path uses the door's, on the worker's login, and nothing else.
    return WebhookOnly(create_app(webhook_only=True))
