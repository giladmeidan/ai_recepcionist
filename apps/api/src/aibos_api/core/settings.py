"""Settings read from the single repo-root `.env`; real environment variables win."""

import ipaddress
import re
from decimal import Decimal
from pathlib import Path
from types import EllipsisType
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError

from aibos_api.core.credentials import InvalidCredentialsKey, parse_credentials_key

# core/ -> aibos_api/ -> src/ -> api/ -> apps/ -> repo root. Computed from this file so
# it works from any working directory; test_settings.py fails loudly if the file moves.
ENV_FILE = Path(__file__).resolve().parents[5] / ".env"

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR"]

# The engine always uses psycopg 3; `postgresql://` is only a spelling of it (we do not
# rely on SQLAlchemy's default driver).
ENGINE_DRIVER = "postgresql+psycopg"
_ACCEPTED_DRIVERS = ("postgresql", ENGINE_DRIVER)

# Fixed text: these messages reach the terminal, so they never contain the value.
_HOSTNAME = re.compile(r"[A-Za-z0-9._-]+")
_MISSING = "DATABASE_URL is required. Run make up to start the local database."
_MALFORMED = "DATABASE_URL is not a valid postgresql:// URL."
_WRONG_SCHEME = (
    "DATABASE_URL must be a postgresql:// URL; only postgresql:// and "
    "postgresql+psycopg:// are accepted."
)
# T043 (ADR-044 decision 3): the worker's own login. Optional here (the API never reads
# it unless the webhook is on, step 4); the worker and the webhook door ask for it
# through `Settings.worker_engine_url`, which fails with the fixed text below, never
# the value.
_WORKER_MISSING = (
    "WORKER_DATABASE_URL is required here. Run make up (it writes the worker login "
    "once the aibos_worker role exists, T043)."
)
_WORKER_MALFORMED = "WORKER_DATABASE_URL is not a valid postgresql:// URL."
_WORKER_WRONG_SCHEME = (
    "WORKER_DATABASE_URL must be a postgresql:// URL; only postgresql:// and "
    "postgresql+psycopg:// are accepted."
)
_CALENDAR_DEMO_REFUSED = (
    "CALENDAR_DEMO is on, and the demo calendar is for a local stack that says so: "
    "it needs APP_ENV=local set explicitly."
)
_PAYMENTS_DEMO_REFUSED = (
    "PAYMENTS_DEMO is on, and the demo payment gateway is for a local stack that "
    "says so: it needs APP_ENV=local set explicitly."
)
_WHATSAPP_REFUSED = (
    "WHATSAPP_WEBHOOK_ENABLED is on, and the webhook cannot check a request without "
    "WHATSAPP_APP_SECRET and WHATSAPP_VERIFY_TOKEN: set both (a local test value for "
    "development) or turn the webhook off."
)
_WHATSAPP_SIM_REFUSED = (
    "WHATSAPP_SIM is on, and the WhatsApp simulator is for a local stack that says so: "
    "it needs APP_ENV=local set explicitly."
)
_WHATSAPP_TEST_VALUES_REFUSED = (
    "WHATSAPP_APP_SECRET or WHATSAPP_VERIFY_TOKEN is the committed local test value, "
    "which anyone who can read the repository knows: it is accepted only with "
    "APP_ENV=local set explicitly. Use the real values, or turn the webhook off."
)
_RECEPTIONIST_V2_REFUSED = (
    "RECEPTIONIST_V2 is on, and the second receptionist is for a local stack that "
    "says so: it needs APP_ENV=local set explicitly."
)
_GRAPH_FAKE_REFUSED = (
    "WHATSAPP_GRAPH_FAKE is on, and the fake Graph API is for a local stack that says "
    "so: it needs APP_ENV=local set explicitly."
)
_GRAPH_CONNECT_ABOVE_SEND = (
    "WHATSAPP_GRAPH_CONNECT_SECONDS is above WHATSAPP_GRAPH_SEND_SECONDS, the whole "
    "send's deadline: lower it or raise the deadline."
)
_GOOGLE_FAKE_REFUSED = (
    "GOOGLE_CALENDAR_FAKE is on, and the fake Google is for a local stack that says "
    "so: it needs APP_ENV=local set explicitly."
)
_CREDENTIALS_KEY_INVALID = (
    "CONNECTION_CREDENTIALS_KEY does not parse: it is one or two entries "
    "<key_id>:<32 bytes in base64url>, comma-separated. Run make up to write this "
    "machine's key."
)
_REDIRECT_URI_INVALID = (
    "GOOGLE_CALENDAR_REDIRECT_URI must be a plain http:// or https:// address such as "
    "http://127.0.0.1:3000/auth/google-calendar: no user name, query or fragment."
)
_CARD_RETURN_URL_INVALID = (
    "BILLING_CARD_RETURN_URL must be a plain http:// or https:// address such as "
    "http://127.0.0.1:3000/auth/billing-card: no user name, query or fragment."
)
_PLATFORM_CAP_REQUIRED = (
    "LLM_PLATFORM_DAILY_CAP_USD is required: it is the most the whole platform may "
    "spend on model calls in the spend window, and without it no model call is "
    "allowed. Set it in .env (US dollars, 0 to 100); only an explicit "
    "APP_ENV=local has a default."
)
_CEILING_ABOVE_CAP = (
    "LLM_PLATFORM_PER_BUSINESS_CEILING_USD must not be above "
    "LLM_PLATFORM_DAILY_CAP_USD "
    "(one business may add at most its ceiling to the platform's sum, so a ceiling "
    "above the cap would let one business's rows stop everyone). Lower the ceiling or "
    "raise the cap."
)
# The platform cap's default, for a local stack that says so (T323, ADR-039): above
# what one business can spend at all of its own caps.
LOCAL_PLATFORM_CAP_USD = Decimal("5.00")
# The two committed test values (`.env.example`, `make start`, the simulator window):
# they sign a webhook for the local stack and nothing else.
LOCAL_TEST_APP_SECRET = "local-test-app-secret"
LOCAL_TEST_VERIFY_TOKEN = "local-test-verify-token"
_SUPABASE_MISSING = (
    "SUPABASE_URL is required. Run make up to write the local stack's URL to .env."
)
_SUPABASE_INVALID = (
    "SUPABASE_URL must be a bare http:// or https:// address such as "
    "http://127.0.0.1:54321: no user name, path, query or fragment."
)
# Where Supabase Auth serves tokens and keys, under the stack's address.
_AUTH_PATH = "/auth/v1"
_JWKS_PATH = f"{_AUTH_PATH}/.well-known/jwks.json"


def _return_address(value: str, invalid: str) -> str:
    """An address a provider sends the browser back to: plain http(s), with a host, no
    user name, query or fragment. Raises `ValueError` with `invalid` (fixed text)."""
    raw = value.strip()
    if "?" in raw or "#" in raw:
        raise ValueError(invalid)
    try:
        parts = urlsplit(raw)
        parts.port  # noqa: B018 - raises ValueError for a port that is not a number
    except ValueError:
        raise ValueError(invalid) from None
    if (
        parts.scheme not in ("http", "https")
        or not parts.hostname
        or "@" in parts.netloc
    ):
        raise ValueError(invalid)
    return raw


class Settings(BaseSettings):
    """Only what the API uses. The root `.env` also holds keys for other apps; they are
    ignored on purpose (`extra="ignore"`) and never declared here."""

    # No env_file here: `load_settings` passes it, so `Settings()` is hermetic in tests.
    model_config = SettingsConfigDict(extra="ignore", hide_input_in_errors=True)

    app_env: str = "local"
    log_level: LogLevel = "INFO"
    # Required. The empty default exists only so a missing value reaches the validator
    # below and gets our message ("run make up") instead of "Field required".
    database_url: SecretStr = Field(default=SecretStr(""), validate_default=True)
    # T043 (ADR-044): the worker's login (`aibos_worker`), a per-machine password
    # written by `make up`. Empty means "not set": only the code that needs it (the job
    # worker, the webhook door) refuses, by `worker_engine_url`. A set value is checked
    # like DATABASE_URL, with a text that never holds it.
    worker_database_url: SecretStr = Field(default=SecretStr(""))
    # T383: the most database connections one copy of the API opens, with no overflow:
    # its requests and turns, its reads of the platform's spend, and the webhook's
    # door. Every copy and worker shares `max_connections`: the sum is in
    # docs/runbooks/job-queue.md, and was measured by `tests/load/two_copies.py`.
    # Read by the API at start.
    api_database_connections: int = Field(default=12, ge=2, le=100)
    api_spend_gate_connections: int = Field(default=2, ge=1, le=20)
    api_webhook_connections: int = Field(default=3, ge=1, le=50)
    # Required, for the same reason. The address of Supabase Auth, which the API uses to
    # check access tokens. It is not a secret and holds no key (invariant 3).
    supabase_url: str = Field(default="", validate_default=True)
    # T301: the local demo calendar the playground books in (`make start` turns it on).
    # On with anything but an explicit `APP_ENV=local` and the settings do not load, so
    # the API does not start (same rule as the worker's WEBSITE_DEMO_SITES).
    calendar_demo: bool = False
    # T315 (ADR-031 decision 2): the platform's one Meta app. The app secret checks the
    # webhook's signature and the verify token answers its GET handshake; both are
    # settings, never database rows, and local test values in development. With the
    # webhook off (the default) both routes answer 404 and neither value is read; on
    # with either one empty the settings do not load, so the API does not start.
    whatsapp_webhook_enabled: bool = False
    # T315 step 5: the simulator's messaging adapter (the worker posts her replies to
    # the `make whatsapp-sim` window instead of to Meta). On with anything but an
    # explicit `APP_ENV=local` and the settings do not load: the API and the worker
    # refuse to start.
    whatsapp_sim: bool = False
    whatsapp_app_secret: SecretStr = SecretStr("")
    whatsapp_verify_token: SecretStr = SecretStr("")
    # T318 (ADR-031 decision 1): Meta's Graph API, which sends her replies for a
    # business's own number. The version is part of every address (v25.0 is listed
    # until 2028-07-29: docs/references/whatsapp-cloud-api.md). The whole send has
    # `whatsapp_graph_send_seconds`, connecting at most `..._connect_seconds` of it; the
    # send's bound stays under `RECOVER_AFTER_SECONDS` (20 s, `channels/jobs.py`: a
    # turn that ended that long ago is recovered, and a send still in flight must have
    # given up by then), pinned by a test. Never a limit in code (owner, 2026-12-16).
    whatsapp_graph_version: str = Field(
        default="v25.0", pattern=r"^v[1-9][0-9]?\.[0-9]$"
    )
    whatsapp_graph_send_seconds: float = Field(default=10.0, ge=1, le=15)
    whatsapp_graph_connect_seconds: float = Field(default=3.0, ge=0.5, le=10)
    # T326: the typing indicator ("מקליד/ה…" on the customer's phone, shown while the
    # model works) is one best-effort call with a deadline of its own, short because the
    # turn never waits for it longer than this.
    whatsapp_graph_typing_seconds: float = Field(default=3.0, ge=0.5, le=10)
    # T318: a fake Graph API in the process, for the e2e test (no byte leaves the
    # machine). On with anything but an explicit `APP_ENV=local` and the settings do
    # not load, as `GOOGLE_CALENDAR_FAKE`.
    whatsapp_graph_fake: bool = False
    # T315 (owner's Q2 and Q3, 2026-12-11): what one business's WhatsApp turns may cost
    # in a day (the last 24 hours, summed from `llm_calls`; at the cap there is no model
    # call), and how long a customer is quiet before the receptionist answers, so a
    # burst of messages is one turn. Read by the worker.
    whatsapp_daily_cap_usd: float = Field(default=1.0, ge=0, le=100)
    whatsapp_quiet_gap_seconds: float = Field(default=3.0, ge=0, le=30)
    # T320 (owner, 2026-12-16): what ONE customer (contact) of a business may use, so
    # one cannot silence the salon for the others. Every limit is a setting, none a
    # constant in the code: each can change as the pilot measures. They are read by the
    # worker when it starts (a change takes effect at its next start; per business is
    # not built). The contact's spend share is a part of `whatsapp_daily_cap_usd`;
    # parts are the outbound messages Meta bills; a reply at most `reply_max_parts`
    # parts (more is not sent: the apology goes); the short window slows (never stops);
    # a repeat of a typed text of at least `duplicate_min_chars` characters within
    # `duplicate_window_seconds` of a sent reply is not answered once each of the last
    # `duplicate_repeats` sent replies answered that same text (the first repeat is
    # answered); `day_seconds` is the roll of the per-day counts. See
    # `docs/plan/whatsapp-protection-plan.md` section 3.
    whatsapp_contact_spend_share: float = Field(default=0.25, gt=0, le=1)
    whatsapp_contact_parts_per_day: int = Field(default=60, ge=1, le=1000)
    whatsapp_contact_replies_per_day: int = Field(default=40, ge=1, le=1000)
    whatsapp_contact_turns_per_window: int = Field(default=12, ge=1, le=100)
    whatsapp_contact_window_seconds: float = Field(default=600.0, ge=10, le=3600)
    whatsapp_contact_day_seconds: float = Field(default=86400.0, ge=3600, le=604800)
    whatsapp_reply_max_parts: int = Field(default=4, ge=1, le=20)
    whatsapp_duplicate_window_seconds: float = Field(default=600.0, ge=0, le=3600)
    whatsapp_duplicate_min_chars: int = Field(default=20, ge=1, le=1000)
    whatsapp_duplicate_repeats: int = Field(default=2, ge=1, le=10)
    # T381: a WhatsApp turn that met a passing fault of the model (down, slow, busy,
    # our key refused) is tried again by the worker: after `..._first_seconds`, then
    # twice as long each time up to `..._max_gap_seconds`, until `..._for_seconds`
    # after the first failure; then a person is asked (0: at once). Read by the worker
    # when it starts.
    whatsapp_retry_first_seconds: float = Field(default=30.0, ge=5, le=300)
    whatsapp_retry_max_gap_seconds: float = Field(default=480.0, ge=30, le=1800)
    whatsapp_retry_for_seconds: float = Field(default=3600.0, ge=0, le=14400)
    # T309 (ADR-042): how many customers one page of "שיחות" lists (one row per
    # customer;
    # the next page is a cursor). 10 to 100; read by the API at each request.
    inbox_page_size: int = Field(default=25, ge=10, le=100)
    # T309 review S2/R7: the longest list inside one chat's detail (her chats, the
    # owner's replies, handoffs, messages taken, leads): 20 to 1,000; and how many of
    # the customer's bookings it lists: 5 to 200. Read by the API at each request.
    inbox_detail_limit: int = Field(default=200, ge=20, le=1000)
    inbox_bookings_limit: int = Field(default=50, ge=5, le=200)
    # T347 (ADR-046): our own diary. How many people a business can have, and how many
    # times off that have not ended; the longest range one list answers for and the most
    # days of free times in one request (the shared free-time rules stop at 14); how far
    # back and ahead of now the desk may write an appointment. Read by the API at each
    # request.
    diary_staff_limit: int = Field(default=50, ge=1, le=200)
    diary_time_off_limit: int = Field(default=500, ge=10, le=2000)
    diary_range_days: int = Field(default=62, ge=7, le=366)
    diary_free_days: int = Field(default=14, ge=1, le=14)
    diary_days_back: int = Field(default=31, ge=0, le=366)
    diary_days_ahead: int = Field(default=366, ge=30, le=731)
    # T394: how many customers can wait in one salon's waiting list. Read by the API at
    # each request.
    diary_waitlist_limit: int = Field(default=200, ge=10, le=1000)
    # T354 (ADR-046): a move between Google and our own diary. How many days ahead
    # Google is read, and how many events one move to our diary may hold; how long one
    # whole read of Google may take, and how long a press waits for a booking that is
    # being made; how old the list a press was made on may be before it is read anew
    # from now. On the way back: how many appointments one batch copies, the seconds
    # after which it begins no new one, and the most one appointment and one call of
    # Google may take. The tops of the days and the events are what
    # `integrations/calendar_list.py` lists (and the press's body holds). THE PAGE WAITS
    # 75 SECONDS FOR AN ANSWER: a press waits and then reads at most three times, a
    # batch may begin its last appointment at its end, so the tops keep the first at 70
    # and the second at 60 (a test holds them to it). Read by the API at each request.
    diary_switch_days: int = Field(default=180, ge=30, le=366)
    diary_switch_events: int = Field(default=500, ge=10, le=500)
    diary_switch_read_seconds: float = Field(default=20, ge=5, le=20)
    diary_switch_wait_seconds: float = Field(default=10, ge=1, le=10)
    diary_switch_list_minutes: int = Field(default=60, ge=5, le=240)
    diary_switch_batch: int = Field(default=5, ge=1, le=20)
    diary_switch_copy_seconds: float = Field(default=15, ge=1, le=30)
    diary_switch_item_seconds: float = Field(default=20, ge=10, le=30)
    diary_switch_call_seconds: float = Field(default=10, ge=3, le=10)
    # T306 (D9, ADR-036): what one business's simulations may cost in the spend window
    # (`llm_spend_window_seconds`, 24 hours by default), summed from
    # `simulation_results`. At the cap a new run is refused (429
    # `simulation_cap_reached`) and a scenario that starts over it ends failed
    # `daily_cap`, with no model call. Read by the API and the worker.
    simulation_daily_cap_usd: float = Field(default=1.0, ge=0, le=100)
    # T455 (ADR-040): how often a serving worker asks which businesses have a billing
    # period to close (seconds). The close itself is a job per business; this only finds
    # them. Read by the worker; a draining worker never ticks.
    billing_tick_seconds: float = Field(default=300, ge=1, le=86400)
    # T331 (ADR-030 note): the calendar reconciler. A serving worker looks every
    # `calendar_reconcile_tick_seconds` for businesses with booking claims to settle and
    # queues one `calendar.reconcile` job per business (at most
    # `calendar_reconcile_businesses_per_tick` of them). A run handles at most
    # `calendar_reconcile_claims_per_run` claims. A claim is looked at only once it is
    # older than the grace, which must stay above `BOOKING_SECONDS` (60, the bound of a
    # booking's phases B and C; a test pins the floor of 120 above it); any claim past
    # `calendar_claims_keep_days` is deleted with no calendar call (so its slot has
    # ended: the floor is `HORIZON_DAYS` + 2). The delete margin is how much of the
    # reconciler's own 60-second lease must be left for a delete to start: at least one
    # calendar call (10 s) and a second look, and short enough that a delete can still
    # start. Every bound sits inside what `ReconcilePolicy` accepts and what
    # `private.calendar_claims_due` accepts (grace 61 to 86400, keep age above the grace
    # and at most 365 days, max 1 to 1000), so no legal set of settings crashes the job.
    # `calendar_reconcile_touch_tolerance_seconds` is how long after an event's
    # creation its last change (`updated`) may be and still read as untouched: Google's
    # real gap on a fresh insert has not been observed, and if it exceeds the tolerance
    # the job removes nothing (the safe failure; the log line's `changed` count shows
    # it). The API reads it too: the way back from our diary removes its own copies by
    # the same rule (T354).
    # `calendar_reconcile_run_seconds` is the time after which a run starts no new key.
    # Read by the worker; a draining worker never ticks.
    calendar_reconcile_tick_seconds: float = Field(default=300, ge=30, le=86400)
    calendar_reconcile_grace_seconds: int = Field(default=600, ge=120, le=86400)
    calendar_reconcile_claims_per_run: int = Field(default=20, ge=1, le=200)
    calendar_reconcile_businesses_per_tick: int = Field(default=100, ge=1, le=1000)
    calendar_claims_keep_days: int = Field(default=30, ge=16, le=365)
    calendar_reconcile_delete_margin_seconds: int = Field(default=30, ge=15, le=45)
    calendar_reconcile_touch_tolerance_seconds: int = Field(default=10, ge=1, le=60)
    calendar_reconcile_run_seconds: int = Field(default=60, ge=10, le=600)
    # T379 (ADR-047): how many jobs a worker process runs at the same moment: the one
    # for the customers' WhatsApp turns, the one for everything else (readings,
    # simulations, billing), or the sum of both in a process that serves both. Its
    # connection pools are sized from them (`aibos_workers/lanes.py`; the sums are in
    # docs/runbooks/job-queue.md): raise one only where the database has the room.
    worker_customer_jobs: int = Field(default=8, ge=2, le=32)
    worker_background_jobs: int = Field(default=2, ge=1, le=16)
    # How many of ONE business's customers the worker answers at the
    # same moment: the places its WhatsApp turns are spread over, by the customer. Every
    # process must have the same value, because whoever queues a turn (the API, or the
    # worker for a turn that comes back) chooses its place: while two differ, the
    # highest is the real limit, and two turns of one contact can start together (her
    # open turn still keeps the second waiting). The top is `MAX_PLACES`
    # (`core/jobs/port.py`), the database's list. It must be lower than
    # `worker_customer_jobs`, or one business could hold them all; a process checks that
    # on its own two values only.
    worker_turns_per_business: int = Field(default=3, ge=1, le=8)
    # T457 (ADR-041): the demo payment gateway, a fake that reads its outcome from the
    # demo card: the worker charges on it (`make billing-card`), and the API and the
    # worker add a card with it, on the app's marked test page (T460). On with anything
    # but an explicit `APP_ENV=local` and the settings do not load, so neither process
    # starts (as CALENDAR_DEMO). Off (the default), no gateway is configured: no card
    # can be added and nothing is charged.
    payments_demo: bool = False
    # T460 (ADR-041 note): where the payment provider sends the owner's browser after
    # the card page: the web app's own route. From configuration only, never from a
    # request's headers. The demo gateway ignores it (its test page is ours).
    billing_card_return_url: str = "http://127.0.0.1:3000/auth/billing-card"
    # T458 (ADR-038 note, plan 3.8): what the worker does with the plan's limits on a
    # customer's WhatsApp turn. `off` (the default): nothing. `shadow`: after the reply
    # is delivered, one audit record when the plan would have limited it; the customer
    # gets exactly what `off` gives. Nothing else is accepted (no `enforce`: that is its
    # own row and the owner's yes), so a typo or a premature value stops the settings
    # from loading. Read by the worker only.
    billing_enforcement: Literal["off", "shadow"] = "off"
    # T323 (ADR-039, owner 2026-12-16): the most the WHOLE platform may spend on model
    # calls in the spend window, summed from every business's `llm_calls`; at the cap no
    # paid path runs (a circuit breaker, so one business cannot cost the platform more
    # than this). 0 refuses every call. No default except under an explicit
    # `APP_ENV=local` (`platform_cap_usd`): the API and the worker refuse to start
    # without it. `llm_spend_window_seconds` is the rolling window of this cap and of
    # every per-business cap read from `llm_calls`.
    llm_platform_daily_cap_usd: float | None = Field(default=None, ge=0, le=100)
    llm_spend_window_seconds: int = Field(default=86400, ge=3600, le=604800)
    # T323 review S1: the most ONE business adds to the platform's sum, however much
    # its `llm_calls` rows say (a member may insert a row with any cost): one
    # business's caps plus a margin. Not above the platform cap
    # (`platform_per_business_ceiling_usd` refuses it at start). 0 counts no business.
    llm_platform_per_business_ceiling_usd: float = Field(default=5.0, ge=0, le=100)
    # T323 review R2: how long one read of the platform's sum may take before the call
    # is refused (fail closed), the pool wait included.
    llm_spend_read_deadline_seconds: float = Field(default=3.0, gt=0, le=30)
    # T230 (owner, 2026-12-12): what one business's setup interview may cost in a day
    # (the spend window, summed from `llm_calls` of the interview's two purposes,
    # checked at the start of each turn; at the cap the turn fails `budget_exhausted`
    # with no model call). 0 refuses every turn. Separate from the WhatsApp cap.
    setup_daily_cap_usd: float = Field(default=0.5, ge=0, le=100)
    # T323 (ADR-039, owner 2026-12-16, Q3): what one business may spend in the spend
    # window on each of the three paths that had no cap, each summed from `llm_calls`
    # of that path only and checked at the path's start (a reading or a turn already
    # in flight can pass it): the playground's turns, the reading of documents and
    # websites together (one purpose, `document_extract`), the preferences suggestion.
    # 0 refuses every call. Read by the API and the worker.
    playground_daily_cap_usd: float = Field(default=0.5, ge=0, le=100)
    sources_daily_cap_usd: float = Field(default=0.5, ge=0, le=100)
    preferences_daily_cap_usd: float = Field(default=0.1, ge=0, le=100)
    # T351 (ADR-039): the same, for the reading of the team's notes when the diary's
    # draft is made. At the cap the draft opens with what code knows.
    diary_draft_daily_cap_usd: float = Field(default=0.1, ge=0, le=100)
    # T373 (ADR-039): the same, for the gift page's suggestion by AI (one press is one
    # call). At the cap the page keeps the suggestion code computes.
    diary_gift_daily_cap_usd: float = Field(default=0.01, ge=0, le=100)
    # T233 (ADR-035 D7): the setup agent's v2 turn (memory, answers, replies that may
    # ask nothing). Off by default; the whole API process, read once when a turn is
    # claimed, so a turn in flight finishes on the path it began. Unset it and restart
    # to go back: both paths use the same tables.
    setup_agent_v2: bool = False
    # T344 (ADR-045): the second receptionist. Off by default and local only: on with
    # anything but an explicit `APP_ENV=local` and the settings do not load. Read by
    # the API (the playground) and the worker (WhatsApp, simulation) at start, and
    # carried by each turn they claim. Effort is one value for a whole chat (a change
    # can drop the prompt cache); thinking counts in the output tokens.
    receptionist_v2: bool = False
    receptionist_v2_effort: Literal["low", "medium", "high"] = "high"
    receptionist_v2_max_calls: int = Field(default=6, ge=2, le=8)
    receptionist_v2_max_output_tokens: int = Field(default=8000, ge=2000, le=16000)
    receptionist_v2_reserve_seconds: float = Field(default=5.0, ge=1, le=15)
    # T051 (owner, 2026-12-17): request limits. Every number is a setting, none a
    # constant in the code. The body cap is checked before any parsing (the upload and
    # the webhook cap their own bodies while reading and are exempt, `core/body_limit`);
    # an error's `details` carry at most `error_details_max_items` items, each text cut
    # to `error_details_max_chars`. The rate limits count per ACCOUNT (the verified user
    # id), in the database, one count for every copy of the API (T383,
    # `core/rate_limit`): Brain writes, and publish with rollback as one counter; one
    # account may create at most `max_businesses_per_account` businesses. Read by the
    # API at start: every copy needs the same numbers.
    request_body_max_bytes: int = Field(default=262144, ge=1024, le=4194304)
    error_details_max_items: int = Field(default=50, ge=1, le=500)
    error_details_max_chars: int = Field(default=200, ge=20, le=2000)
    brain_write_rate_limit: int = Field(default=120, ge=1, le=100000)
    brain_write_rate_window_seconds: float = Field(default=60.0, ge=1, le=86400)
    publish_rate_limit: int = Field(default=20, ge=1, le=100000)
    publish_rate_window_seconds: float = Field(default=600.0, ge=1, le=86400)
    # T368: starts of a practice chat on the draft. Each may keep a snapshot row for
    # good and calls no model, so no spending cap counts it.
    draft_start_rate_limit: int = Field(default=30, ge=1, le=100000)
    draft_start_rate_window_seconds: float = Field(default=600.0, ge=1, le=86400)
    max_businesses_per_account: int = Field(default=10, ge=1, le=1000)
    # T303 (ADR-033): the key that seals a connection's secrets, a card's token (T457)
    # and a card setup's attempt (T460), made once per machine by `make up`
    # (`~/.config/aibos/`). Empty: connecting a calendar is "not set up on this
    # machine", and no card can be added. A value that does not parse stops the settings
    # from loading.
    connection_credentials_key: SecretStr = SecretStr("")
    # T303 (ADR-034 decision 1): the calendar's own Google Web client, read by the API
    # and the worker (a refresh needs the secret), never by the web app. Either one
    # empty: the card says "not set up on this machine". The redirect URI is the one
    # address listed in that client.
    google_oauth_client_id: str = ""
    google_oauth_client_secret: SecretStr = SecretStr("")
    google_calendar_redirect_uri: str = "http://127.0.0.1:3000/auth/google-calendar"
    # T303: a fake Google in the API process for the e2e test. On with anything but an
    # explicit `APP_ENV=local` and the settings do not load (as CALENDAR_DEMO).
    google_calendar_fake: bool = False
    # --- T381 (ADR-051): alerts to the operator, the watch and the health address ---
    # The mail server. An empty host: mail is off and an alert is the log line only. The
    # password is a secret of the server's `.env`, never printed.
    alert_smtp_host: str = ""
    alert_smtp_port: int = Field(default=587, ge=1, le=65535)
    alert_smtp_user: str = ""
    alert_smtp_password: SecretStr = SecretStr("")
    alert_mail_from: str = ""
    alert_mail_to: str = ""
    # `none` (clear text) only to this machine: the local mailbox.
    alert_smtp_tls: Literal["starttls", "tls", "none"] = "starttls"
    alert_smtp_timeout_seconds: int = Field(default=10, ge=1, le=30)
    # How often each worker process says it is alive, and how often it looks; how long a
    # lane, a message and the model may be silent or failing before it is an alert (and
    # the watch itself without a complete look); how often an open one is repeated; and
    # how often a waiting message gets its job again. A dead lane is told within
    # `watch_lane_silent_seconds` plus one look: under 3 minutes by default.
    watch_beat_seconds: int = Field(default=15, ge=1, le=60)
    watch_interval_seconds: int = Field(default=30, ge=1, le=300)
    watch_lane_silent_seconds: int = Field(default=120, ge=30, le=3600)
    watch_look_stale_seconds: int = Field(default=300, ge=60, le=3600)
    watch_unanswered_seconds: int = Field(default=300, ge=60, le=3600)
    watch_model_window_seconds: int = Field(default=600, ge=60, le=3600)
    watch_model_min_failures: int = Field(default=3, ge=1, le=1000)
    watch_model_failure_share: float = Field(default=0.5, gt=0, le=1)
    watch_model_quiet_seconds: int = Field(default=3600, ge=60, le=86400)
    watch_spend_near_share: float = Field(default=0.9, gt=0, le=1)
    watch_job_failed_window_seconds: int = Field(default=3600, ge=60, le=86400)
    watch_reminder_seconds: int = Field(default=21600, ge=600, le=86400)
    watch_pickup_max: int = Field(default=3, ge=1, le=10)
    watch_pickup_limit_per_tick: int = Field(default=100, ge=1, le=1000)
    # `GET /health/service` for an outside monitor: absent unless the key is set, and
    # then asked for in the `X-Health-Key` header. Its answer is kept this long.
    health_service_key: SecretStr = SecretStr("")
    health_service_cache_seconds: int = Field(default=10, ge=1, le=60)

    @model_validator(mode="after")
    def _check_alert_mail(self) -> Self:
        given = (
            self.alert_smtp_host,
            self.alert_smtp_user,
            self.alert_mail_from,
            self.alert_mail_to,
        )
        if any(not value.isprintable() for value in given):
            raise ValueError("An ALERT_ setting holds a control character.")
        if not self.alert_smtp_host:
            return self
        if not _is_host(self.alert_smtp_host):
            raise ValueError("ALERT_SMTP_HOST is not a host name or an IP address.")
        if not (self.alert_mail_from and self.alert_mail_to):
            raise ValueError(
                "ALERT_SMTP_HOST is set, so ALERT_MAIL_FROM and ALERT_MAIL_TO are "
                "needed too."
            )
        if self.alert_smtp_tls == "none" and self.alert_smtp_host not in (
            "127.0.0.1",
            "localhost",
            "::1",
        ):
            raise ValueError(
                "ALERT_SMTP_TLS=none sends in clear text and is for a mail server on "
                "this machine only: use starttls or tls."
            )
        return self

    @model_validator(mode="after")
    def _check_watch(self) -> Self:
        if self.watch_lane_silent_seconds < 2 * self.watch_beat_seconds:
            raise ValueError(
                "WATCH_LANE_SILENT_SECONDS is below two of WATCH_BEAT_SECONDS, so a "
                "healthy lane would be called silent."
            )
        if self.watch_look_stale_seconds < 2 * self.watch_interval_seconds:
            raise ValueError(
                "WATCH_LOOK_STALE_SECONDS is below two of WATCH_INTERVAL_SECONDS, so a "
                "healthy watch would be called stale."
            )
        if self.watch_model_quiet_seconds < self.watch_model_window_seconds:
            raise ValueError(
                "WATCH_MODEL_QUIET_SECONDS is below WATCH_MODEL_WINDOW_SECONDS."
            )
        key = self.health_service_key.get_secret_value()
        if key and len(key) < 16:
            raise ValueError("HEALTH_SERVICE_KEY needs at least 16 characters.")
        return self

    @model_validator(mode="after")
    def _check_whatsapp_webhook(self) -> Self:
        if self.whatsapp_webhook_enabled and not (
            self.whatsapp_app_secret.get_secret_value().strip()
            and self.whatsapp_verify_token.get_secret_value().strip()
        ):
            raise ValueError(_WHATSAPP_REFUSED)
        return self

    @model_validator(mode="after")
    def _check_whatsapp_test_values(self) -> Self:
        # T315 review S3: the committed values are public, so a webhook that runs on
        # them anywhere but a local stack that says so would accept anyone's request.
        test_value = (
            self.whatsapp_app_secret.get_secret_value() == LOCAL_TEST_APP_SECRET
            or self.whatsapp_verify_token.get_secret_value() == LOCAL_TEST_VERIFY_TOKEN
        )
        local = "app_env" in self.model_fields_set and self.app_env == "local"
        if self.whatsapp_webhook_enabled and test_value and not local:
            raise ValueError(_WHATSAPP_TEST_VALUES_REFUSED)
        return self

    @model_validator(mode="after")
    def _check_contact_parts_hold_one_reply(self) -> Self:
        # T320: a turn starts only when one more reply of the largest size still fits
        # under the parts limit, so a limit below that size would refuse every turn.
        if self.whatsapp_contact_parts_per_day < self.whatsapp_reply_max_parts:
            raise ValueError(
                "WHATSAPP_CONTACT_PARTS_PER_DAY is below WHATSAPP_REPLY_MAX_PARTS, "
                "so no turn could ever start: raise it or lower the reply ceiling."
            )
        return self

    @model_validator(mode="after")
    def _check_one_business_never_fills_the_lane(self) -> Self:
        if self.worker_turns_per_business >= self.worker_customer_jobs:
            raise ValueError(
                "WORKER_TURNS_PER_BUSINESS is not below WORKER_CUSTOMER_JOBS, so one "
                "business could keep every other business's customers waiting: lower "
                "it or raise the jobs."
            )
        return self

    @model_validator(mode="after")
    def _check_whatsapp_sim(self) -> Self:
        if self.whatsapp_sim and not (
            "app_env" in self.model_fields_set and self.app_env == "local"
        ):
            raise ValueError(_WHATSAPP_SIM_REFUSED)
        return self

    @model_validator(mode="after")
    def _check_whatsapp_graph(self) -> Self:
        if self.whatsapp_graph_connect_seconds > self.whatsapp_graph_send_seconds:
            raise ValueError(_GRAPH_CONNECT_ABOVE_SEND)
        if self.whatsapp_graph_fake and not (
            "app_env" in self.model_fields_set and self.app_env == "local"
        ):
            raise ValueError(_GRAPH_FAKE_REFUSED)
        return self

    @model_validator(mode="after")
    def _check_calendar_demo(self) -> Self:
        # `app_env` defaults to "local", so only a value that was given counts.
        if self.calendar_demo and not (
            "app_env" in self.model_fields_set and self.app_env == "local"
        ):
            raise ValueError(_CALENDAR_DEMO_REFUSED)
        return self

    @model_validator(mode="after")
    def _check_receptionist_v2(self) -> Self:
        if self.receptionist_v2 and not (
            "app_env" in self.model_fields_set and self.app_env == "local"
        ):
            raise ValueError(_RECEPTIONIST_V2_REFUSED)
        return self

    @model_validator(mode="after")
    def _check_payments_demo(self) -> Self:
        if self.payments_demo and not (
            "app_env" in self.model_fields_set and self.app_env == "local"
        ):
            raise ValueError(_PAYMENTS_DEMO_REFUSED)
        return self

    @model_validator(mode="after")
    def _check_google_calendar_fake(self) -> Self:
        if self.google_calendar_fake and not (
            "app_env" in self.model_fields_set and self.app_env == "local"
        ):
            raise ValueError(_GOOGLE_FAKE_REFUSED)
        return self

    def platform_cap_usd(self) -> Decimal:
        """The platform's spend cap in US dollars. Raises `ValueError` (naming the
        variable) when it is not set outside an explicit `APP_ENV=local`: the real API
        and worker processes call this at start and do not run without it."""
        if self.llm_platform_daily_cap_usd is not None:
            return Decimal(str(self.llm_platform_daily_cap_usd))
        if "app_env" in self.model_fields_set and self.app_env == "local":
            return LOCAL_PLATFORM_CAP_USD
        raise ValueError(_PLATFORM_CAP_REQUIRED)

    def platform_per_business_ceiling_usd(self) -> Decimal:
        """What one business adds to the platform's sum at most, in US dollars. Raises
        `ValueError` (naming both variables) when it is above the platform cap: the real
        processes call this at start, with `platform_cap_usd`."""
        ceiling = Decimal(str(self.llm_platform_per_business_ceiling_usd))
        if ceiling > self.platform_cap_usd():
            raise ValueError(_CEILING_ABOVE_CAP)
        return ceiling

    @field_validator("connection_credentials_key")
    @classmethod
    def _check_credentials_key(cls, value: SecretStr) -> SecretStr:
        try:
            parse_credentials_key(value.get_secret_value())
        except InvalidCredentialsKey:
            raise ValueError(_CREDENTIALS_KEY_INVALID) from None
        return value

    @field_validator("google_calendar_redirect_uri")
    @classmethod
    def _check_redirect_uri(cls, value: str) -> str:
        return _return_address(value, _REDIRECT_URI_INVALID)

    @field_validator("billing_card_return_url")
    @classmethod
    def _check_card_return_url(cls, value: str) -> str:
        return _return_address(value, _CARD_RETURN_URL_INVALID)

    @field_validator("database_url")
    @classmethod
    def _check_database_url(cls, value: SecretStr) -> SecretStr:
        raw = value.get_secret_value().strip()
        if not raw:
            raise ValueError(_MISSING)
        return _normalised_url(raw, _MALFORMED, _WRONG_SCHEME)

    @field_validator("worker_database_url")
    @classmethod
    def _check_worker_database_url(cls, value: SecretStr) -> SecretStr:
        raw = value.get_secret_value().strip()
        if not raw:
            return SecretStr(
                ""
            )  # not set: `worker_engine_url` says so when it is needed
        return _normalised_url(raw, _WORKER_MALFORMED, _WORKER_WRONG_SCHEME)

    @field_validator("supabase_url")
    @classmethod
    def _check_supabase_url(cls, value: str) -> str:
        raw = value.strip()
        if not raw:
            raise ValueError(_SUPABASE_MISSING)
        # `urlsplit` drops an empty "?" or "#", so those are looked for in the text.
        if "?" in raw or "#" in raw:
            raise ValueError(_SUPABASE_INVALID)
        try:
            parts = urlsplit(raw)
            parts.port  # noqa: B018 - raises ValueError for a port that is not a number
        except ValueError:
            raise ValueError(_SUPABASE_INVALID) from None
        if (
            parts.scheme not in ("http", "https")
            or not parts.hostname
            or "@" in parts.netloc
            or parts.path not in ("", "/")
        ):
            raise ValueError(_SUPABASE_INVALID)
        return f"{parts.scheme}://{parts.netloc}"

    @property
    def supabase_issuer(self) -> str:
        """The `iss` of every access token Supabase Auth issues."""
        return f"{self.supabase_url}{_AUTH_PATH}"

    @property
    def supabase_jwks_url(self) -> str:
        """Where the public keys that sign those tokens are published."""
        return f"{self.supabase_url}{_JWKS_PATH}"

    @property
    def engine_url(self) -> URL:
        """The database URL as a SQLAlchemy `URL` (its `repr` hides the password)."""
        return make_url(self.database_url.get_secret_value())

    @property
    def worker_engine_url(self) -> URL:
        """The worker's login (T043) as a SQLAlchemy `URL`. Raises
        `WorkerDatabaseUrlMissing` (fixed text, no value) when it is not set."""
        raw = self.worker_database_url.get_secret_value()
        if not raw:
            raise WorkerDatabaseUrlMissing(_WORKER_MISSING)
        return make_url(raw)


class WorkerDatabaseUrlMissing(RuntimeError):
    """`WORKER_DATABASE_URL` is not set where the worker's login is needed. The message
    is fixed text and never holds a URL."""


def _normalised_url(raw: str, malformed: str, wrong_scheme: str) -> SecretStr:
    """The checked database URL on the psycopg driver, or a `ValueError` with the
    given fixed text (never the value)."""
    try:
        url = make_url(raw)
    except (ArgumentError, ValueError):
        raise ValueError(malformed) from None
    if url.drivername not in _ACCEPTED_DRIVERS:
        raise ValueError(wrong_scheme)
    if url.host is not None and not _is_host(url.host):
        # An unencoded "@" in the password splits it; the tail becomes the "host".
        raise ValueError(malformed)
    normalised = url.set(drivername=ENGINE_DRIVER)
    return SecretStr(normalised.render_as_string(hide_password=False))


def _is_host(value: str) -> bool:
    """A plain hostname or an IP address: nothing a password fragment could pass as."""
    if _HOSTNAME.fullmatch(value):
        return True
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return False
    return True


def load_settings(env_file: Path | EllipsisType | None = ...) -> Settings:
    """Load settings from `env_file` plus the environment.

    The default (`...`) is the repo-root `.env`, looked up when called; `None` means no
    file. Rejected values are never printed in validation errors.
    """
    return Settings(_env_file=ENV_FILE if env_file is ... else env_file)
