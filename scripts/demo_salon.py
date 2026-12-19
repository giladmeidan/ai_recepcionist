"""The demo salon for the owner to try on a laptop: `make demo`, `make demo-salon`,
`make demo-versions` and `make demo-proposals`.

    uv run --locked --all-packages python scripts/demo_salon.py demo
    uv run --locked --all-packages python scripts/demo_salon.py salon
    uv run --locked --all-packages python scripts/demo_salon.py versions
    uv run --locked --all-packages python scripts/demo_salon.py proposals

`demo` (T108) is the one for the owner's conversations with the receptionist: with no
live version it is `salon`; with a live version it writes NOTHING (the owner's own
deletions and unpublished edits stay as they are) and says whether the Brain has changes
that are not live. Either way it prints the sign-in, the next command and the address of
the playground, and says whether `ANTHROPIC_API_KEY` is set (never its value).

`salon` signs in (or signs up) the demo account, makes the Hebrew salon "מספרת דנה"
from `packages/domain-schemas/demo-salon.he.json`, publishes it and prints it.
`versions` raises one price, publishes, shows what is live, rolls back, shows what is
live again and undoes the raise, so the Brain is what it was: the same values and the
same source (a price approved from the website is still the website's, T201).

`proposals` (T201) adds about a dozen suggested facts, as if read from a sample website
and a price list (`packages/domain-schemas/demo-suggestions.he.json`), for the owner to
review on "המוח העסקי". It goes in through `suggest`, as the setup agent will, and
changes nothing else: not the Brain, not a version. Run again, what waits is not
doubled, what the Brain already says is skipped, and what was rejected comes back. It
needs the salon (`salon` first) and never makes the account.

THE SAME WAY IN AS THE APP. The commands act as the demo user, through the user's own
session (`user_session_scope`) and the services behind the app's own routes (`identity`,
`brain`, `proposals` and `snapshots`): no service-role key, no SQL of their own. The one
exception is a read-only look at the catalog (`to_regclass`) that says whether the
tables exist, so that a stack without them stops before an account is made. They call
the services and not the API over HTTP, so they work with the API stopped.

LOCAL ONLY. The account's password below is a test value for the local stack. The
commands refuse to start unless `APP_ENV` is `local` and both the Auth address and the
database address are on this computer, the database address carries nothing the driver
could read as "connect somewhere else" (`?host=`, `?hostaddr=`, `?service=` ...) and
none of the variables that can do the same is set (`PGHOSTADDR`, `PGSERVICE` ...). That
check is the first thing that runs: nothing is sent anywhere before it. The sign-in
client ignores proxy settings of the environment (`trust_env=False`).

CAN BE REPEATED. `salon` adds what is missing, puts back the price an interrupted
`versions` left raised, and publishes when the Brain differs from the live version (the
owner's own unpublished edits included: it is the publish of the demo salon). `versions`
works on the salon as it is and puts back what it found.

THE OWNER'S OWN EDITS. The one thing either command puts back on its own is the exact
state an interrupted `versions` leaves: the file's service with nothing changed but its
price, and that price the file's `demo_price_change.new_price`. Any other value of that
service is the owner's: `salon` leaves it alone, and `versions` starts from it, raises
that value, rolls back, and restores that same value with every other field untouched.
If the Brain differs from the live version in anything else (unpublished edits),
`versions` stops before writing anything, because its publish would put those edits live
for a moment; the message says to publish them first.

WHAT A STOP LEAVES. Ctrl-C or an error part way puts the live version and the price
back in a `finally`. A kill (power, `kill -9`) cannot; the next run then undoes the
raise if the service is in the exact state above, so whatever price it had before comes
back. (With no such change on record, the file's value is put back.) If the owner had
changed another field too, the raised service is no longer exactly the demo's, so it
counts as the owner's: the demo says the price is already ₪140, writes nothing, and the
owner puts the price right in the app.
"""

import argparse
import asyncio
import contextlib
import datetime
import ipaddress
import json
import os
import sys
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
from aibos_api.core.db import (
    SessionFactory,
    create_engine,
    create_session_factory,
    is_database_unavailable,
    session_scope,
)
from aibos_api.core.errors import AppError
from aibos_api.core.jobs.business import JOB_ROLE, business_scope
from aibos_api.core.settings import (
    ENV_FILE,
    Settings,
    WorkerDatabaseUrlMissing,
    load_settings,
)
from aibos_api.modules.billing.subscriptions import read_live, start_trial
from aibos_api.modules.brain.models import (
    Brain,
    ConfigurationData,
    EmployeeData,
    EntryData,
    EntryKind,
    FaqData,
    HoursData,
    LocationData,
    PolicyData,
    PreferencesData,
    PriceKind,
    ServiceData,
)
from aibos_api.modules.brain.service import read_brain
from aibos_api.modules.identity.businesses import (
    BusinessView,
    CreateBusinessRequest,
    Role,
    business_zone,
    create_business,
    list_businesses,
)
from aibos_api.modules.identity.service import (
    UserContext,
    create_token_verifier,
    user_session_scope,
)
from aibos_api.modules.proposals.owner import (
    create_entry,
    newest_change_of,
    undo_change,
    update_entry,
)
from aibos_api.modules.proposals.suggest import Suggestion, SuggestResult, suggest
from aibos_api.modules.snapshots.compiler import compile_document
from aibos_api.modules.snapshots.document import BusinessFacts, PolicyTopic
from aibos_api.modules.snapshots.service import (
    LocalToolRefused,
    PublishRefused,
    Snapshot,
    SnapshotSummary,
    get_draft,
    get_live_snapshot,
    publish_from_local_tool,
    rollback,
)
from dotenv import dotenv_values
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

REPO_ROOT = Path(__file__).resolve().parents[1]
DATA_FILE = REPO_ROOT / "packages/domain-schemas/demo-salon.he.json"
SUGGESTIONS_FILE = REPO_ROOT / "packages/domain-schemas/demo-suggestions.he.json"

# The demo account. A TEST VALUE for the local stack only: it is the one place the
# password is written, the commands refuse to run anywhere but a local stack, and the
# web app of that stack is the only place it works. Not a secret.
DEMO_EMAIL = "demo-salon@example.com"
DEMO_PASSWORD = "demo-salon-local-only"
WEB_ADDRESS = "http://127.0.0.1:3000"
# T452: the plan of the salon's trial: the placeholder catalog's monthly plan (invented
# numbers, ADR-038).
DEMO_PLAN = "plan.placeholder.monthly.ils.v1"

# The tables these commands need (`brain`, `snapshots` and `proposals` migrations).
NEEDED_TABLES = (
    "business_locations",
    "business_hours",
    "services",
    "employees",
    "policies",
    "faqs",
    "preferences",
    "snapshots",
    "active_snapshots",
    "proposals",
)

REQUEST_SECONDS = 10


class DemoError(Exception):
    """Something the owner can act on. The message is plain words and holds no secret,
    no address and no password."""


WORKER_LOGIN_MISSING = (
    "WORKER_DATABASE_URL is not set, and the job steps of this command need the "
    "worker's own login (T043). Run make up, then try again."
)


def worker_engine(settings: Settings) -> AsyncEngine:
    """The engine on the worker's login (T043, ADR-044): what a job scope, and the
    worker's billing lookups, run on. Never the API's: `aibos_api` cannot become the job
    role. A command that opens a job scope builds this beside its API engine and
    disposes both. `DemoError` (plain words, no URL) when the login is not set."""
    try:
        return create_engine(settings, login="worker")
    except WorkerDatabaseUrlMissing:
        raise DemoError(WORKER_LOGIN_MISSING) from None


# --- the data file -------------------------------------------------------------------


@dataclass(frozen=True)
class PriceChange:
    """The one service `versions` raises, by name, and the price it is raised to."""

    service: str
    new_price: Decimal


@dataclass(frozen=True)
class Demo:
    business: CreateBusinessRequest
    entries: tuple[EntryData, ...]
    price_change: PriceChange

    def service(self, name: str) -> ServiceData | None:
        for entry in self.entries:
            if isinstance(entry, ServiceData) and entry.name == name:
                return entry
        return None


def load_demo(path: Path = DATA_FILE) -> Demo:
    """The file as typed models, so every row is checked by the same rules as a write.
    A bad file raises the model's own `ValidationError`."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    entries: list[EntryData] = [LocationData.model_validate(raw["location"])]
    entries += [HoursData.model_validate(day) for day in raw["hours"]]
    entries += [ServiceData.model_validate(item) for item in raw["services"]]
    entries += [EmployeeData.model_validate(item) for item in raw["employees"]]
    entries += [PolicyData.model_validate(item) for item in raw["policies"]]
    entries += [FaqData.model_validate(item) for item in raw["faqs"]]
    entries.append(PreferencesData.model_validate(raw["preferences"]))
    # What the receptionist may do (T301): booking and keeping a lead are on, so the
    # playground can book in the local demo calendar.
    entries.append(ConfigurationData.model_validate(raw["configuration"]))
    change = PriceChange(
        service=raw["demo_price_change"]["service"],
        new_price=Decimal(raw["demo_price_change"]["new_price"]),
    )
    demo = Demo(
        business=CreateBusinessRequest.model_validate(raw["business"]),
        entries=tuple(entries),
        price_change=change,
    )
    base = demo.service(change.service)
    if (
        base is None
        or base.price_kind is not PriceKind.FIXED
        or base.price_amount == change.new_price
    ):
        raise ValueError("demo_price_change must name a fixed-price service")
    return demo


def load_suggestions(
    today: datetime.date, path: Path = SUGGESTIONS_FILE
) -> list[Suggestion]:
    """The sample suggestions as `suggest` takes them. Each names its source (`from`,
    the file's `sources`), which gives the name and date; the date `today` is "the day
    it was read" (a fixed one is a document's own date). `case` is a label for the test
    that keeps the file honest. A bad file raises the model's own `ValidationError`."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    made: list[Suggestion] = []
    for item in raw["suggestions"]:
        given = {k: v for k, v in item.items() if k not in ("case", "from")}
        merged = {**raw["sources"][item["from"]], **given}
        if merged.get("source_date") == "today":
            merged["source_date"] = today
        made.append(Suggestion.model_validate(merged))
    return made


def key_of(entry: EntryData) -> tuple[Any, ...]:
    """What names an entry inside the salon (the same as its unique key). A `*Data` and
    the `*Entry` read back from the Brain give the same key."""
    if isinstance(entry, HoursData):
        return ("hours", entry.weekday, entry.on_date)
    if isinstance(entry, ServiceData):
        return ("service", entry.name)
    if isinstance(entry, EmployeeData):
        return ("employee", entry.name)
    if isinstance(entry, PolicyData):
        return ("policy", entry.topic)
    if isinstance(entry, FaqData):
        return ("faq", entry.question)
    if isinstance(entry, LocationData):
        return ("location",)
    if isinstance(entry, ConfigurationData):
        return ("configuration",)
    return ("preferences",)  # one row per business, like the location


def same_values(existing: Any, data: EntryData) -> bool:
    fields = type(data).model_fields
    return bool(existing.model_dump(include=set(fields)) == data.model_dump())


# --- the safety check ----------------------------------------------------------------


def is_loopback(host: str | None) -> bool:
    if host is None:
        return False
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


# What the database address may carry after a `?`. Everything else is refused: a name
# the driver reads as "connect here instead" (`host`, `hostaddr`, `port`, `service`,
# and whatever a later driver adds) would make a loopback host a lie.
HARMLESS_URL_PARTS = frozenset({"sslmode", "application_name", "connect_timeout"})
# The variables libpq (the driver's engine) reads to decide where to connect. Set to
# anything, they can move the connection although the address says 127.0.0.1:
# `PGHOSTADDR` wins over the host in the address; a service file (`PGSERVICE`, found
# through `PGSERVICEFILE` or `PGSYSCONFDIR`) can name a host address too.
CONNECTION_VARIABLES = (
    "PGHOST",
    "PGHOSTADDR",
    "PGPORT",
    "PGSERVICE",
    "PGSERVICEFILE",
    "PGSYSCONFDIR",
)


def refusal(settings: Settings, environ: Mapping[str, str] | None = None) -> str | None:
    """Why these commands must not run with `settings`, or None. Looks at nothing but
    the settings and the environment variables: no file is read and nothing is sent.
    The messages name a setting or a variable, never its value (an address can hold a
    password)."""
    environ = os.environ if environ is None else environ
    # `app_env` defaults to "local": only a value that was GIVEN counts (the `make`
    # targets that publish set `APP_ENV=local` themselves; T306 review S3).
    if "app_env" not in settings.model_fields_set or settings.app_env != "local":
        return "APP_ENV is not set to 'local'."
    if not is_loopback(urlsplit(settings.supabase_url).hostname):
        return "The sign-in service (Auth) is not on this computer."
    if not is_loopback(settings.engine_url.host):
        return "The database is not on this computer."
    # T043: the worker's login (when set) must point at this computer too.
    if settings.worker_database_url.get_secret_value() and not is_loopback(
        settings.worker_engine_url.host
    ):
        return "The database is not on this computer."
    odd = sorted(
        str(name)
        for name in settings.engine_url.query
        if str(name).lower() not in HARMLESS_URL_PARTS
    )
    if odd:
        return (
            f"The database address has extra settings ({', '.join(odd)}) that could "
            "send the connection somewhere else."
        )
    set_here = [name for name in CONNECTION_VARIABLES if environ.get(name)]
    if set_here:
        return (
            f"The environment variable {', '.join(set_here)} could send the database "
            "connection somewhere else. Unset it for this command."
        )
    return None


# --- what is printed ---------------------------------------------------------------


class Terminal:
    """Everything printed goes through here. Hebrew is printed as it is stored; a line
    that mixes it with numbers or English keeps the Hebrew value on its own, or after a
    short English label, so it stays easy to read."""

    def say(self, text_: str = "") -> None:
        print(text_, flush=True)

    def paragraph(self, label: str, body: str) -> None:
        """A label, then the text on a line of its own, indented."""
        self.say(f"  {label}")
        self.say(f"      {body}")


# --- Auth ----------------------------------------------------------------------------


def publishable_key() -> str:
    """The local stack's publishable key, as a browser holds it (`make up` writes
    it)."""
    key = os.environ.get("SUPABASE_PUBLISHABLE_KEY") or dotenv_values(ENV_FILE).get(
        "SUPABASE_PUBLISHABLE_KEY"
    )
    if not key:
        raise DemoError(STACK_DOWN)
    return key


def anthropic_key_is_set() -> bool:
    """Whether the receptionist's key is there (the environment first, then the root
    `.env`, as the API reads it). Says yes or no; the value is never kept or shown."""
    value = os.environ.get("ANTHROPIC_API_KEY") or dotenv_values(ENV_FILE).get(
        "ANTHROPIC_API_KEY"
    )
    return bool(value and value.strip())


STACK_DOWN = "The local stack is not running. Run:  make up   and then try again."


class NoAccount(DemoError):
    """The account does not exist (the sign-in said "no") and the caller did not let
    it be made."""


async def get_token(
    settings: Settings,
    transport: httpx.AsyncBaseTransport | None,
    *,
    may_sign_up: bool,
    email: str = DEMO_EMAIL,
    password: str = DEMO_PASSWORD,
) -> str:
    """The demo account's access token: sign in; and, only when `may_sign_up`, make the
    account if it is not there. Auth is the local stack's own. `email` and `password`
    are another demo's own test account (`make demo-brain`, T212)."""
    headers = {"apikey": publishable_key()}
    body = {"email": email, "password": password}
    base = f"{settings.supabase_url}/auth/v1"
    try:
        # `trust_env=False`: the password goes to the address checked above, never to a
        # proxy named by HTTP_PROXY, ALL_PROXY or a .netrc file.
        async with httpx.AsyncClient(
            transport=transport,
            timeout=REQUEST_SECONDS,
            headers=headers,
            trust_env=False,
        ) as http:
            signed_in = await http.post(
                f"{base}/token", params={"grant_type": "password"}, json=body
            )
            if signed_in.status_code == 200:
                return str(signed_in.json()["access_token"])
            if signed_in.status_code != 400:
                raise DemoError("The sign-in service did not answer as expected.")
            if not may_sign_up:
                raise NoAccount(NO_SALON)
            made = await http.post(f"{base}/signup", json=body)
            if made.status_code == 200 and "access_token" in made.json():
                return str(made.json()["access_token"])
            raise DemoError(
                "The demo account exists but not with this password. Ask the "
                "developer to remove it from the local stack."
            )
    except httpx.TransportError:
        raise DemoError(STACK_DOWN) from None


NO_SALON = "There is no demo salon yet. Run:  make demo-salon   first."


async def demo_user(
    settings: Settings,
    transport: httpx.AsyncBaseTransport | None,
    *,
    may_sign_up: bool,
    email: str = DEMO_EMAIL,
    password: str = DEMO_PASSWORD,
) -> UserContext:
    token = await get_token(
        settings,
        transport,
        may_sign_up=may_sign_up,
        email=email,
        password=password,
    )
    verifier = create_token_verifier(settings)
    try:
        verified = await asyncio.to_thread(verifier.verify, token)
    except Exception:  # noqa: BLE001 - any failure here is told the same way
        raise DemoError(
            "Signed in, but the sign-in token could not be checked. Run make up again."
        ) from None
    return UserContext(user_id=verified.user_id, claims=verified.claims)


# --- the database --------------------------------------------------------------------


async def missing_tables(factory: SessionFactory) -> list[str]:
    """The needed tables the database does not have. A read of the catalog, not of any
    tenant data; it is how a stack without the Brain tables is told apart from one that
    is down, before anything is created."""
    async with session_scope(factory) as session:
        rows = await session.execute(
            text(
                "select n from unnest(cast(:names as text[])) as t(n) "
                "where to_regclass('public.' || n) is null"
            ),
            {"names": list(NEEDED_TABLES)},
        )
        return [row[0] for row in rows.all()]


async def check_database(factory: SessionFactory) -> None:
    try:
        missing = await missing_tables(factory)
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        if isinstance(exc, SQLAlchemyError) and not is_database_unavailable(exc):
            raise
        raise DemoError(STACK_DOWN) from None
    if missing:
        raise DemoError(
            "The database does not have the Brain tables yet, so the demo cannot "
            "run on this stack. They arrive with the next database update. "
            "Nothing was created or changed."
        )


# --- the logic: salon ----------------------------------------------------------------


@dataclass
class Counts:
    created: int = 0
    unchanged: int = 0
    completed: int = 0  # a service of the demo that lacked a field the file now has


@dataclass
class SalonOutcome:
    business: BusinessView
    business_created: bool
    counts: Counts
    published: bool
    live: Snapshot
    repaired: bool = False


async def find_salon(
    factory: SessionFactory, user: UserContext, name: str
) -> BusinessView | None:
    """The demo user's own business with the demo's name, the oldest if several."""
    async with user_session_scope(factory, user) as session:
        for business in await list_businesses(session):
            if business.name == name and business.role is Role.OWNER:
                return business
    return None


def completed_service(current: Any, wanted: ServiceData) -> ServiceData | None:
    """The Brain's service with each field it lacks (null) filled from the demo's own
    definition of it; None when it lacks nothing the file has, or when the result would
    not be a valid service. A field that has a value is never touched: the owner's edit
    stays. A salon made before a field was in the file (T301's price kind) is brought up
    to it this way."""
    values = {name: getattr(current, name) for name in ServiceData.model_fields}
    filled = {
        name: getattr(wanted, name)
        for name, value in values.items()
        if value is None and getattr(wanted, name) is not None
    }
    if not filled:
        return None
    try:
        return ServiceData.model_validate({**values, **filled})
    except ValidationError:
        return None


async def add_missing(
    factory: SessionFactory, user: UserContext, business_id: Any, demo: Demo
) -> Counts:
    """Create the file's entries the Brain does not have, and fill the empty fields of
    the file's own services that are there. One transaction per entry (a user
    transaction is short), so a stop leaves whole entries, and the next run carries on.
    Entries that are there are left as they are, the owner's edits too: only a field
    that has no value at all is filled, from the file."""
    async with user_session_scope(factory, user) as session:
        brain = await read_brain(session, business_id)
    have = {key_of(e) for e in existing_entries_of(brain)}
    counts = Counts()
    for entry in demo.entries:
        if key_of(entry) in have:
            current = fixed = None
            if isinstance(entry, ServiceData):
                current = service_of(brain, entry.name)
                fixed = completed_service(current, entry)
            if current is None or fixed is None:
                counts.unchanged += 1
                continue
            async with user_session_scope(factory, user) as session:
                await update_entry(session, business_id, fixed, current.id)
            counts.completed += 1
            continue
        async with user_session_scope(factory, user) as session:
            await create_entry(session, business_id, entry)
        counts.created += 1
    return counts


def existing_entries_of(brain: Brain) -> list[Any]:
    found: list[Any] = [*brain.hours, *brain.services, *brain.employees]
    found += [*brain.policies, *brain.faqs]
    one_row = (brain.location, brain.preferences, brain.configuration)
    found += [e for e in one_row if e is not None]
    return found


async def publish_brain(
    factory: SessionFactory,
    user: UserContext,
    business_id: Any,
    *,
    settings: Settings | None = None,
) -> tuple[SnapshotSummary, bool]:
    """Publish the Brain the way the owner does (read the draft, publish its hash) but
    as a local tool: every release gate except the simulation's, which needs a model run
    (T306 Q1; the audit event says `simulation: skipped_local_tool`). It refuses unless
    `APP_ENV=local` was given (`settings`, else the ones loaded from the environment and
    `.env`; the `make` targets that publish set it)."""
    settings = settings or load_settings()
    try:
        async with user_session_scope(factory, user) as session:
            shown = await get_draft(session, business_id)
            result = await publish_from_local_tool(
                session, business_id, shown.content_hash, settings=settings
            )
    except LocalToolRefused as refused:
        raise DemoError(str(refused)) from None
    except PublishRefused as refused:
        raise DemoError(
            "The salon cannot be published; these release gates are not passed: "
            + "; ".join(
                f"{d.type} ({', '.join(str(i) for i in d.loc[1:])})"
                if d.loc[1:]
                else d.type
                for d in refused.details or []
            )
        ) from None
    return result.snapshot, result.created


async def live_snapshot(
    factory: SessionFactory, user: UserContext, business_id: Any
) -> Snapshot:
    async with user_session_scope(factory, user) as session:
        live = await get_live_snapshot(session, business_id)
    if live is None:
        raise DemoError(NO_SALON)
    return live


def raised_of(original: ServiceData, change: PriceChange) -> ServiceData:
    """`original` with its price raised to the demo's new price. A `from` price stays a
    `from` price; any other kind (none, on consultation) becomes a fixed price, because
    only those two kinds hold an amount. Built without validation: `original` may be a
    row the owner edited, and the new price is the data file's."""
    kind = (
        original.price_kind
        if original.price_kind in (PriceKind.FIXED, PriceKind.FROM)
        else PriceKind.FIXED
    )
    return ServiceData.model_construct(
        **{
            **original.model_dump(),
            "price_kind": kind,
            "price_amount": change.new_price,
        }
    )


def as_data(entry: Any) -> ServiceData:
    """A service as read from the Brain, as the data to write back, untouched."""
    return ServiceData.model_construct(
        **{name: getattr(entry, name) for name in ServiceData.model_fields}
    )


def service_of(brain: Brain, name: str) -> Any:
    return next((s for s in brain.services if s.name == name), None)


def is_demos_raise(current: Any, demo: Demo) -> bool:
    """True only for the exact state `make demo-versions` leaves when it stops after
    raising the price: the file's service with nothing but the price changed, and that
    price the demo's new price. Anything else is the owner's own edit."""
    base = demo.service(demo.price_change.service)
    assert base is not None  # load_demo checked it
    return same_values(current, raised_of(base, demo.price_change))


async def read_the_brain(
    factory: SessionFactory, user: UserContext, business_id: Any
) -> Brain:
    async with user_session_scope(factory, user) as session:
        return await read_brain(session, business_id)


async def put_back_demo_raise(
    factory: SessionFactory,
    user: UserContext,
    business_id: Any,
    demo: Demo,
) -> Brain | None:
    """If the Brain's demo service is exactly the demo's raised state, undo the raise,
    and return the Brain as it was before (raised). Otherwise leave everything as it is
    and return None. When the newest change of the service was not a raise of its price
    alone, there is nothing to undo, and the file's value is put back."""
    brain = await read_the_brain(factory, user, business_id)
    current = service_of(brain, demo.price_change.service)
    if current is None or not is_demos_raise(current, demo):
        return None
    async with user_session_scope(factory, user) as session:
        last = await newest_change_of(
            session, business_id, EntryKind.SERVICE, current.id
        )
        if last is not None and last.before is not None:
            raised = raised_of(as_data(last.before), demo.price_change)
            if same_values(current, raised):
                await undo_change(session, business_id, last.change_id)
                return brain
    base = demo.service(demo.price_change.service)
    assert base is not None
    await set_service(factory, user, business_id, base)
    return brain


async def seed_salon(
    factory: SessionFactory,
    user: UserContext,
    demo: Demo,
    say: Callable[[str], None] = lambda _: None,
) -> SalonOutcome:
    """Make the salon if it is not there, add what is missing, put back the price an
    interrupted `demo-versions` left raised (only that exact state: any other value of
    it is the owner's), and publish if the Brain differs from the live version. A second
    run writes nothing."""
    business = await find_salon(factory, user, demo.business.name)
    made = business is None
    if business is None:
        say("Making the salon ...")
        async with user_session_scope(factory, user) as session:
            business = await create_business(session, user, demo.business)
    say("Filling in the salon ...")
    counts = await add_missing(factory, user, business.id, demo)
    repaired = await put_back_demo_raise(factory, user, business.id, demo) is not None
    if repaired:
        say(
            "An earlier run of demo-versions stopped half way: put the price of "
            f"{demo.price_change.service} back."
        )
    say("Publishing ...")
    _, created = await publish_brain(factory, user, business.id)
    live = await live_snapshot(factory, user, business.id)
    return SalonOutcome(business, made, counts, created, live, repaired)


async def ensure_trial(
    engine: AsyncEngine,
    business: BusinessView,
    *,
    job_role: str = JOB_ROLE,
    now: datetime.datetime | None = None,
) -> str:
    """The salon has a billing trial on the placeholder plan (T452). `started`, `kept`
    (a live subscription is there, whatever its plan or state: nothing is changed) or
    `missing` (this database has no billing tables yet; the demo goes on without). It is
    the job principal's write, as the billing service makes it: no member writes a
    subscription. `engine` is the worker's (`worker_engine`): the job role is reached
    through that login only."""
    async with session_scope(create_session_factory(engine)) as session:
        present = await session.execute(
            text("select to_regclass('public.billing_subscriptions') is not null")
        )
        if not present.scalar_one():
            return "missing"
    zone = business_zone(business.time_zone)
    today = (now or datetime.datetime.now(datetime.UTC)).astimezone(zone).date()
    scope = business_scope(engine, job_role=job_role)
    async with scope(business.id) as session:
        if await read_live(session, business.id) is not None:
            return "kept"
        await start_trial(session, business.id, [DEMO_PLAN], today)
    return "started"


# --- the logic: versions -------------------------------------------------------------


def price_text(snapshot: Snapshot, service: str) -> str:
    """The service's price as the snapshot holds it, for people: `₪120`, `from ₪90`."""
    for item in snapshot.document.services:
        if item.name == service:
            if item.price is None:
                return "not known"
            if item.price.amount is None:
                return "on consultation"
            amount = "₪" + item.price.amount.removesuffix(".00")
            return f"from {amount}" if item.price.kind.value == "from" else amount
    return "not in the salon"


@dataclass
class VersionsOutcome:
    repaired: bool
    own_value: bool  # the service was not the file's: the demo started from yours
    start_version: int
    raised_version: int
    price_start: str
    price_raised: str
    price_after_raise: str
    price_after_rollback: str
    final_version: int
    brain_price: str


async def set_service(
    factory: SessionFactory,
    user: UserContext,
    business_id: Any,
    data: ServiceData,
) -> uuid.UUID | None:
    """Make the Brain's service of this name equal `data`. The change, to undo it; None
    when nothing changed."""
    brain = await read_the_brain(factory, user, business_id)
    current = service_of(brain, data.name)
    if current is None:
        raise DemoError(NO_SALON)
    if same_values(current, data):
        return None
    async with user_session_scope(factory, user) as session:
        await update_entry(session, business_id, data, current.id)
        # In the save's own transaction, so it is this save and nobody else's.
        change = await newest_change_of(
            session, business_id, EntryKind.SERVICE, current.id
        )
    return None if change is None else change.change_id


async def undo(
    factory: SessionFactory,
    user: UserContext,
    business_id: Any,
    change_id: uuid.UUID | None,
) -> None:
    if change_id is not None:
        async with user_session_scope(factory, user) as session:
            await undo_change(session, business_id, change_id)


def brain_hash(business: BusinessView, brain: Brain) -> str:
    """The hash `publish` would give this Brain: equal to the live version's hash
    exactly when there is nothing unpublished."""
    facts = BusinessFacts(
        name=business.name, category=business.category, time_zone=business.time_zone
    )
    return compile_document(facts, brain).content_hash


UNPUBLISHED = (
    "The salon has changes that are not published yet. This demo publishes, so they "
    "would go live for a moment. Publish them first (in the app, or run:  make "
    "demo-salon), then run this again. Nothing was changed."
)


@dataclass
class DemoOutcome:
    business: BusinessView
    live: Snapshot
    seeded: (
        SalonOutcome | None
    )  # None: a live version was there and nothing was written
    unpublished: bool  # the Brain differs from the live version


async def run_demo(
    factory: SessionFactory,
    user: UserContext,
    demo: Demo,
    say: Callable[[str], None],
) -> DemoOutcome:
    """No live version: `seed_salon` (make, fill, publish). A live version: read only.
    `seed_salon` is not called then, because it would publish the owner's edits and put
    back entries the owner deleted."""
    business = await find_salon(factory, user, demo.business.name)
    if business is not None:
        async with user_session_scope(factory, user) as session:
            live = await get_live_snapshot(session, business.id)
        if live is not None:
            brain = await read_the_brain(factory, user, business.id)
            return DemoOutcome(
                business, live, None, brain_hash(business, brain) != live.content_hash
            )
    seeded = await seed_salon(factory, user, demo, say)
    return DemoOutcome(seeded.business, seeded.live, seeded, False)


async def run_versions(
    factory: SessionFactory,
    user: UserContext,
    demo: Demo,
    say: Callable[[str], None],
) -> VersionsOutcome:
    """Raise a price, publish, roll back, restore. Every step is its own transaction and
    is said as it is done.

    It works on the salon as it is, not as the file says. The service starts at whatever
    the Brain holds (the owner's own edit of it included): that value is raised, and the
    raise is undone (every field and the source). Two cases are decided up front:

    - The service is exactly what an interrupted run of this demo leaves (the file's
      value with only the price raised): that is undone first, and published if the live
      version still says the raised price.
    - The Brain differs from the live version in anything else (the owner's unpublished
      edits): the demo STOPS and writes nothing, because its publish would put those
      edits live, however briefly.

    An error or Ctrl-C part way puts the live version and the price back as far as it
    can (`finally`)."""
    business = await find_salon(factory, user, demo.business.name)
    if business is None:
        raise DemoError(NO_SALON)
    live_before = await live_snapshot(factory, user, business.id)  # none: NO_SALON
    name = demo.price_change.service

    raised_brain = await put_back_demo_raise(factory, user, business.id, demo)
    repaired = raised_brain is not None
    if repaired:
        say("An earlier run of this demo stopped half way. Put the salon back first.")
    brain = await read_the_brain(factory, user, business.id)
    current = service_of(brain, name)
    if current is None:
        raise DemoError(NO_SALON)
    if brain_hash(business, brain) != live_before.content_hash:
        # Live is not the Brain. Either the earlier run stopped after its publish (live
        # is exactly the raised Brain), which is put right now, or the owner has
        # unpublished edits, which the demo must not publish.
        live_is_the_raise = (
            raised_brain is not None
            and brain_hash(business, raised_brain) == live_before.content_hash
        )
        if not live_is_the_raise:
            raise DemoError(UNPUBLISHED)
        await publish_brain(factory, user, business.id)

    raised = raised_of(as_data(current), demo.price_change)
    if same_values(current, raised):
        raise DemoError(
            f"The price of {name} is already ₪{demo.price_change.new_price:.0f}, so "
            "the demo has nothing to raise. Change it in the app and run this again. "
            "Nothing was changed."
        )
    base = demo.service(name)
    own_value = base is None or not same_values(current, base)

    start = await live_snapshot(factory, user, business.id)
    price_start = price_text(start, name)
    say(f"1. Live is version {start.version}. {name}: {price_start}.")
    if own_value:
        say(
            "   (This is the salon as it is now, not the file's: the demo raises this "
            "value and puts the very same value back.)"
        )

    raise_is_live = False  # the raised version is live and not yet rolled back
    restored = False
    change: uuid.UUID | None = None  # the raise
    try:
        change = await set_service(factory, user, business.id, raised)
        say(
            f"2. Raised the price in the Brain to ₪{demo.price_change.new_price:.0f}. "
            "Customers still hear the live version, so nothing changed for them."
        )
        new_snapshot, _ = await publish_brain(factory, user, business.id)
        raise_is_live = True
        after_raise = price_text(await live_snapshot(factory, user, business.id), name)
        say(
            f"3. Published version {new_snapshot.version}. Live now says: "
            f"{after_raise}. (Version {start.version} is kept, untouched.)"
        )

        async with user_session_scope(factory, user) as session:
            await rollback(session, business.id, start.version)
        raise_is_live = False
        back = await live_snapshot(factory, user, business.id)
        after_rollback = price_text(back, name)
        say(
            f"4. Rolled back to version {start.version}. Live now says: "
            f"{after_rollback}."
        )

        await undo(factory, user, business.id, change)
        restored = True
        say(f"5. Put the price in the Brain back to {price_start}.")
    finally:
        if not restored:
            # Stopped part way: put things back as far as possible. A second failure
            # here must not hide the first, so it is dropped (the next run repairs the
            # demo's own raise, see the module docstring for what it cannot).
            with contextlib.suppress(Exception):
                if raise_is_live:
                    async with user_session_scope(factory, user) as session:
                        await rollback(session, business.id, start.version)
                await undo(factory, user, business.id, change)
    return VersionsOutcome(
        repaired=repaired,
        own_value=own_value,
        start_version=start.version,
        raised_version=new_snapshot.version,
        price_start=price_start,
        price_raised=f"₪{demo.price_change.new_price:.0f}",
        price_after_raise=after_raise,
        price_after_rollback=after_rollback,
        final_version=back.version,
        brain_price=price_start,
    )


# --- what is printed -----------------------------------------------------------------

_DAYS = (
    "sunday",
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
)


def hours_text(day: Any) -> str:
    if day.is_closed:
        return "closed"
    text_ = f"{day.opens_at}-{day.closes_at}"
    if day.break_starts_at:
        text_ += f" (break {day.break_starts_at}-{day.break_ends_at})"
    return text_


def show_salon(term: Terminal, snapshot: Snapshot) -> None:
    doc = snapshot.document
    say = term.say
    say(f"THE SALON, as live version {snapshot.version} holds it")
    say("-" * 56)
    say(f"  Name:      {doc.business.name}")
    if doc.location is not None:
        where = ", ".join(p for p in (doc.location.street, doc.location.city) if p)
        say(f"  Address:   {where}")
        for label, value in (
            ("Phone", doc.location.phone),
            ("Email", doc.location.email),
            ("Website", doc.location.website),
        ):
            if value:
                say(f"  {label + ':':<10} {value}")
        if doc.location.arrival_notes:
            term.paragraph("Getting here: ", doc.location.arrival_notes)
    say()
    say("Opening hours")
    for day in doc.hours.weekly:
        note = f"   {day.note}" if day.note else ""
        say(f"  {day.day.value.capitalize():<10} {hours_text(day)}{note}")
    for dated in doc.hours.dates:
        note = f"   {dated.note}" if dated.note else ""
        say(f"  {dated.date.isoformat():<10} {hours_text(dated)}{note}")
    say()
    say(f"Services ({len(doc.services)})")
    for service in doc.services:
        price = "not known"
        if service.price is not None:
            if service.price.amount is None:
                price = "on consultation"
            else:
                amount = "₪" + service.price.amount.removesuffix(".00")
                price = (
                    f"from {amount}" if service.price.kind.value == "from" else amount
                )
        minutes = (
            f"{service.duration_minutes} min"
            if service.duration_minutes
            else "length not known"
        )
        say(f"  {service.name}    price {price}, {minutes}")
    say()
    say(f"Staff ({len(doc.employees)})")
    for person in doc.employees:
        extra = f" - {person.role}" if person.role else ""
        say(f"  {person.name}{extra}")
    say()
    say(f"Policies ({len(doc.policies)})")
    for policy in doc.policies:
        label = policy.topic.value.replace("_", " ").capitalize() + ": "
        term.paragraph(label, policy.statement)
    known = {p.topic for p in doc.policies}
    for topic in PolicyTopic:
        if topic not in known:
            word = topic.value.replace("_", " ").capitalize()
            say(f"  {word}: not in the salon; the receptionist says it does not know.")
    say()
    say(f"Frequently asked questions ({len(doc.faqs)})")
    for faq in doc.faqs:
        term.paragraph("Q: ", faq.question)
        term.paragraph("A: ", faq.answer)
    if doc.preferences is not None:
        say()
        say("How the receptionist speaks")
        pref = doc.preferences
        for label, value in (
            ("Tone: ", pref.tone),
            ("Greeting: ", pref.greeting),
            ("Avoids: ", pref.topics_to_avoid),
            ("Hands over: ", pref.handoff_rules),
        ):
            if value:
                term.paragraph(label, value)
        say(f"  Languages: {', '.join(pref.languages)}")


def show_signin(term: Terminal) -> None:
    term.say("SIGN IN TO THE WEB APP (local only)")
    term.say("-" * 56)
    term.say(f"  Address:   {WEB_ADDRESS}   (start it with:  make start)")
    term.say(f"  Email:     {DEMO_EMAIL}")
    term.say(f"  Password:  {DEMO_PASSWORD}")


# --- the commands --------------------------------------------------------------------


TRIAL_LINES = {
    "started": "Billing: a trial on the placeholder plan was started (the screen is "
    "'חיוב').",
    "kept": "Billing: the salon already has its subscription. Nothing was changed.",
    "missing": "Billing: this database has no billing tables yet, so no trial was "
    "made.",
}


async def command_salon(
    settings: Settings, transport: httpx.AsyncBaseTransport | None, term: Terminal
) -> None:
    demo = load_demo()
    engine = create_engine(settings)
    jobs_engine = worker_engine(settings)
    try:
        factory = create_session_factory(engine)
        term.say("Checking the local database ...")
        await check_database(factory)
        term.say("Signing in as the demo account ...")
        user = await demo_user(settings, transport, may_sign_up=True)
        outcome = await seed_salon(factory, user, demo, term.say)
        term.say("Checking the billing trial ...")
        trial = await ensure_trial(jobs_engine, outcome.business)
    finally:
        await engine.dispose()
        await jobs_engine.dispose()
    term.say()
    term.say(TRIAL_LINES[trial])
    if (
        outcome.business_created
        or outcome.counts.created
        or outcome.counts.completed
        or outcome.published
        or outcome.repaired
    ):
        term.say(
            f"Done. Added {outcome.counts.created} entries "
            f"({outcome.counts.unchanged} were already there)."
            + (
                f" Filled in what {outcome.counts.completed} services were missing."
                if outcome.counts.completed
                else ""
            )
        )
    else:
        term.say("Everything was already in place. Nothing was changed.")
    term.say(f"The live version is {outcome.live.version}.")
    term.say()
    show_signin(term)
    term.say()
    show_salon(term, outcome.live)
    term.say()
    term.say(
        "Next:  make demo-versions   shows a price change, a publish and a rollback."
    )


async def command_versions(
    settings: Settings, transport: httpx.AsyncBaseTransport | None, term: Terminal
) -> None:
    demo = load_demo()
    engine = create_engine(settings)
    try:
        factory = create_session_factory(engine)
        term.say("Checking the local database ...")
        await check_database(factory)
        term.say("Signing in as the demo account ...")
        user = await demo_user(settings, transport, may_sign_up=False)
        term.say()
        term.say(f"Demo: price change, publish, rollback ({demo.price_change.service})")
        term.say("-" * 56)
        outcome = await run_versions(factory, user, demo, term.say)
    finally:
        await engine.dispose()
    term.say()
    term.say(
        f"Done. Version {outcome.final_version} is live again and the Brain is back "
        f"to {outcome.brain_price}."
    )
    term.say(
        f"Version {outcome.raised_version} stays in the history: versions are never "
        "deleted. Run it again as often as you like."
    )


async def command_proposals(
    settings: Settings, transport: httpx.AsyncBaseTransport | None, term: Terminal
) -> None:
    suggestions = load_suggestions(datetime.date.today())
    engine = create_engine(settings)
    try:
        factory = create_session_factory(engine)
        term.say("Checking the local database ...")
        await check_database(factory)
        term.say("Signing in as the demo account ...")
        user = await demo_user(settings, transport, may_sign_up=False)
        business = await find_salon(factory, user, load_demo().business.name)
        if business is None:
            raise DemoError(NO_SALON)
        term.say("Suggesting facts from the sample website and price list ...")
        async with user_session_scope(factory, user) as session:
            result = await suggest(session, business.id, suggestions)
    finally:
        await engine.dispose()
    show_suggested(term, result, f"{WEB_ADDRESS}/businesses/{business.id}/details")


def show_suggested(term: Terminal, result: SuggestResult, address: str) -> None:
    term.say()
    term.say(f"Done. Added {len(result.added)} suggestions.")
    term.say(f"  Already waiting, left as they are: {len(result.waiting)}")
    term.say(f"  Already in the Brain, skipped: {result.known}")
    if result.rejected_before:
        term.say(
            f"  You rejected them before, not suggested again: {result.rejected_before}"
        )
    if result.superseded:
        term.say(
            f"  Older ones closed, because the page changed: {len(result.superseded)}"
        )
    term.say("Nothing in the Brain was changed and nothing was published.")
    term.say()
    term.say("REVIEW THEM")
    term.say("-" * 56)
    term.say(f"  Open:  {address}")
    term.say("  (sign in first; start the app with  make start)")
    term.say("  One you reject comes back when you run this command again.")
    term.say()
    show_signin(term)


PLAYGROUND_GUIDE = "docs/runbooks/demo-phase-1.md"


async def command_demo(
    settings: Settings, transport: httpx.AsyncBaseTransport | None, term: Terminal
) -> None:
    demo = load_demo()
    engine = create_engine(settings)
    jobs_engine = worker_engine(settings)
    try:
        factory = create_session_factory(engine)
        term.say("Checking the local database ...")
        await check_database(factory)
        term.say("Signing in as the demo account ...")
        user = await demo_user(settings, transport, may_sign_up=True)
        outcome = await run_demo(factory, user, demo, term.say)
        term.say("Checking the billing trial ...")
        trial = await ensure_trial(jobs_engine, outcome.business)
    finally:
        await engine.dispose()
        await jobs_engine.dispose()
    term.say()
    term.say(TRIAL_LINES[trial])
    version = outcome.live.version
    if outcome.seeded is not None:
        term.say(f"Done. The salon is live as version {version}.")
    else:
        term.say(
            f"The salon is already live (version {version}). Nothing was changed: "
            "your edits and deletions are as you left them."
        )
    if outcome.unpublished:
        term.say(
            "Your salon has changes that are not published yet. They were kept. The "
            f"receptionist answers from version {version}, without them. Publish "
            "them in the app if you want them in the conversations."
        )
    term.say()
    show_signin(term)
    term.say()
    term.say("THE RECEPTIONIST'S KEY")
    term.say("-" * 56)
    if anthropic_key_is_set():
        term.say("  ANTHROPIC_API_KEY is set. Every message you send costs a little.")
    else:
        term.say("  ANTHROPIC_API_KEY is NOT set, so the receptionist cannot answer.")
        term.say("  Add the line  ANTHROPIC_API_KEY=...  to the .env file in this")
        term.say("  folder, then start the app (it reads .env when it starts).")
    term.say()
    term.say("TRY IT")
    term.say("-" * 56)
    term.say("  1. Start the app:   make start      (Ctrl-C stops it)")
    term.say("  2. Sign in at the address above, then open the playground:")
    term.say(f"     {WEB_ADDRESS}/businesses/{outcome.business.id}/playground")
    term.say(f"  3. Follow the guide: {PLAYGROUND_GUIDE}")


COMMANDS = {
    "demo": command_demo,
    "salon": command_salon,
    "versions": command_versions,
    "proposals": command_proposals,
}


def main(
    argv: Sequence[str] | None = None,
    *,
    settings: Settings | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> int:
    """0 on success, 1 when the owner has something to do first, 2 when refused."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="demo_salon")
    parser.add_argument("command", choices=sorted(COMMANDS))
    args = parser.parse_args(argv)
    term = Terminal()
    try:
        settings = settings or load_settings()
    except ValidationError:
        term.say(STACK_DOWN)
        return 1
    # First, before a key is read, an address is opened or a byte is sent.
    reason = refusal(settings)
    if reason is not None:
        term.say("Stopped: the demo only runs on your own computer's local stack.")
        term.say(f"  {reason}")
        term.say("Nothing was done.")
        return 2
    try:
        asyncio.run(COMMANDS[args.command](settings, transport, term))
    except DemoError as problem:
        term.say()
        term.say(str(problem))
        return 1
    except KeyboardInterrupt:
        term.say()
        term.say("Stopped. You can safely run the same command again.")
        return 1
    except AppError as error:
        term.say(
            f"\nThe app refused this ({error.code.value}). Run make demo-salon first."
        )
        return 1
    except Exception as error:  # noqa: BLE001 - the last net: plain words, no trace
        term.say(f"\nSomething unexpected went wrong ({type(error).__name__}). ")
        term.say("Run it again; if it repeats, tell the developer.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
