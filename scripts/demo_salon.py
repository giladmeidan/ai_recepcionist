"""The demo salon for the owner to try on a laptop: `make demo-salon` and
`make demo-versions`.

    uv run --locked --all-packages python scripts/demo_salon.py salon
    uv run --locked --all-packages python scripts/demo_salon.py versions

`salon` signs in (or signs up) the demo account, makes the Hebrew salon "מספרת דנה"
from `packages/domain-schemas/demo-salon.he.json`, publishes it and prints it.
`versions` raises one price, publishes, shows what is live, rolls back, shows what is
live again and puts the Brain back.

THE SAME WAY IN AS THE APP. Both commands act as the demo user, through the user's own
session (`user_session_scope`) and the services of `identity`, `brain` and `snapshots`:
no service-role key, no SQL of their own. The one exception is a read-only look at the
catalog (`to_regclass`) that says whether the tables exist, so that a stack without them
stops before an account is made. No route exists yet (T102), so there is no HTTP to the
API.

LOCAL ONLY. The account's password below is a test value for the local stack. The
commands refuse to start unless `APP_ENV` is `local` and both the Auth address and the
database address are on this computer. That check is the first thing that runs: nothing
is sent anywhere before it.

CAN BE REPEATED. `salon` only adds what is missing and publishes only when the Brain
differs from the live version. `versions` begins by putting its one price back to the
file's value and publishing if that differs from live, so a run that was stopped half
way (price raised, version 2 live) is repaired by the next run of either command.

HEBREW IN A TERMINAL. Most terminals (Terminal.app, the one in the Claude app) do not
reorder right-to-left text, so Hebrew typed in its logical order shows letter by letter
backwards. By default each Hebrew run is therefore printed in visual order and long text
is wrapped first. A terminal that does the reordering itself shows that backwards: run
with `HEBREW=logical` (make) or `--hebrew logical`.
"""

import argparse
import asyncio
import ipaddress
import json
import os
import re
import sys
import textwrap
from collections.abc import Callable, Sequence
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
from aibos_api.core.settings import ENV_FILE, Settings, load_settings
from aibos_api.modules.brain.models import (
    Brain,
    EmployeeData,
    EntryData,
    FaqData,
    HoursData,
    LocationData,
    PolicyData,
    PreferencesData,
    PriceKind,
    ServiceData,
)
from aibos_api.modules.brain.service import create_entry, read_brain, update_entry
from aibos_api.modules.identity.businesses import (
    BusinessView,
    CreateBusinessRequest,
    Role,
    create_business,
    list_businesses,
)
from aibos_api.modules.identity.service import (
    UserContext,
    create_token_verifier,
    user_session_scope,
)
from aibos_api.modules.snapshots.document import PolicyTopic
from aibos_api.modules.snapshots.service import (
    PublishRefused,
    Snapshot,
    SnapshotSummary,
    get_live_snapshot,
    publish,
    rollback,
)
from dotenv import dotenv_values
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

REPO_ROOT = Path(__file__).resolve().parents[1]
DATA_FILE = REPO_ROOT / "packages/domain-schemas/demo-salon.he.json"

# The demo account. A TEST VALUE for the local stack only: it is the one place the
# password is written, the commands refuse to run anywhere but a local stack, and the
# web app of that stack is the only place it works. Not a secret.
DEMO_EMAIL = "demo-salon@example.com"
DEMO_PASSWORD = "demo-salon-local-only"
WEB_ADDRESS = "http://127.0.0.1:3000"

# The tables these commands need (`brain` and `snapshots` migrations).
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
)

REQUEST_SECONDS = 10


class DemoError(Exception):
    """Something the owner can act on. The message is plain words and holds no secret,
    no address and no password."""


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


def refusal(settings: Settings) -> str | None:
    """Why these commands must not run with `settings`, or None. Looks at nothing but
    the settings: no file is read and nothing is sent."""
    if settings.app_env != "local":
        return "APP_ENV is not 'local'."
    if not is_loopback(urlsplit(settings.supabase_url).hostname):
        return "The sign-in service (Auth) is not on this computer."
    if not is_loopback(settings.engine_url.host):
        return "The database is not on this computer."
    return None


# --- Hebrew in a terminal ------------------------------------------------------------

# A Hebrew run inside a line: from its first Hebrew letter (the geresh and gershayim
# count) to the last Hebrew letter or digit of a stretch with no Latin letter in it, so
# spaces, digits and punctuation between belong to it. Punctuation after the end stays
# where it is. A line is written so that a Latin word (a label, `price`) stands between
# a run and any number that is not part of it.
_HEBREW = "\u05d0-\u05ea\u05f3\u05f4"
_HEBREW_RUN = re.compile(f"[{_HEBREW}](?:[^A-Za-z]*[{_HEBREW}\\d])?")
# What moves as one piece when a run is reversed: a number, a Latin word, a character.
_PIECE = re.compile(r"\d+(?:[.,:/]\d+)*|[A-Za-z]+(?: [A-Za-z]+)*|.", re.DOTALL)
_MIRROR = str.maketrans("()[]{}<>", ")(][}{><")


def reverse_pieces(run: str) -> str:
    """`run` in visual order: its pieces reversed, each number and Latin word kept
    readable, brackets mirrored."""
    return "".join(reversed(_PIECE.findall(run))).translate(_MIRROR)


def visual(line: str) -> str:
    """`line` as a terminal without right-to-left support must be given it, so that it
    reads right: each Hebrew run reversed. A line with no Hebrew stays as it is."""
    return _HEBREW_RUN.sub(lambda m: reverse_pieces(m.group(0)), line)


class Terminal:
    """Everything printed goes through here, so Hebrew is put in visual order in one
    place. `visual` (the default) is for terminals that do not do right-to-left; in
    `logical` the text is printed as it is stored."""

    def __init__(self, hebrew: str = "visual", width: int = 78) -> None:
        self.hebrew = hebrew
        self.width = width

    def line(self, text_: str = "") -> str:
        return visual(text_) if self.hebrew == "visual" else text_

    def say(self, text_: str = "") -> None:
        print(self.line(text_), flush=True)

    def paragraph(self, label: str, body: str, indent: int = 2) -> None:
        """`label`, then `body` as a block of its own. Wrapped first, so lines break in
        reading order; in visual mode each line is reversed whole and set against the
        right edge, the way Hebrew is read."""
        print(" " * indent + label, flush=True)
        width = self.width - indent - 2
        for chunk in textwrap.wrap(body, width=width, break_long_words=False):
            if self.hebrew == "visual":
                print(reverse_pieces(chunk).rjust(self.width), flush=True)
            else:
                print(" " * (indent + 2) + chunk, flush=True)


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


STACK_DOWN = "The local stack is not running. Run:  make up   and then try again."


async def get_token(
    settings: Settings,
    transport: httpx.AsyncBaseTransport | None,
    *,
    may_sign_up: bool,
) -> str:
    """The demo account's access token: sign in; and, only when `may_sign_up`, make the
    account if it is not there. Auth is the local stack's own."""
    headers = {"apikey": publishable_key()}
    body = {"email": DEMO_EMAIL, "password": DEMO_PASSWORD}
    base = f"{settings.supabase_url}/auth/v1"
    try:
        async with httpx.AsyncClient(
            transport=transport, timeout=REQUEST_SECONDS, headers=headers
        ) as http:
            signed_in = await http.post(
                f"{base}/token", params={"grant_type": "password"}, json=body
            )
            if signed_in.status_code == 200:
                return str(signed_in.json()["access_token"])
            if signed_in.status_code != 400:
                raise DemoError("The sign-in service did not answer as expected.")
            if not may_sign_up:
                raise DemoError(NO_SALON)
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
) -> UserContext:
    token = await get_token(settings, transport, may_sign_up=may_sign_up)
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


@dataclass
class SalonOutcome:
    business: BusinessView
    business_created: bool
    counts: Counts
    published: bool
    live: Snapshot


async def find_salon(
    factory: SessionFactory, user: UserContext, name: str
) -> BusinessView | None:
    """The demo user's own business with the demo's name, the oldest if several."""
    async with user_session_scope(factory, user) as session:
        for business in await list_businesses(session):
            if business.name == name and business.role is Role.OWNER:
                return business
    return None


async def add_missing(
    factory: SessionFactory, user: UserContext, business_id: Any, demo: Demo
) -> Counts:
    """Create the file's entries the Brain does not have. One transaction per entry (a
    user transaction is short), so a stop leaves whole entries, and the next run
    carries on. Entries that are there are left as they are, the owner's edits too."""
    async with user_session_scope(factory, user) as session:
        have = {
            key_of(e)
            for e in existing_entries_of(await read_brain(session, business_id))
        }
    counts = Counts()
    for entry in demo.entries:
        if key_of(entry) in have:
            counts.unchanged += 1
            continue
        async with user_session_scope(factory, user) as session:
            await create_entry(session, business_id, entry)
        counts.created += 1
    return counts


def existing_entries_of(brain: Brain) -> list[Any]:
    found: list[Any] = [*brain.hours, *brain.services, *brain.employees]
    found += [*brain.policies, *brain.faqs]
    found += [e for e in (brain.location, brain.preferences) if e is not None]
    return found


async def publish_brain(
    factory: SessionFactory, user: UserContext, business_id: Any
) -> tuple[SnapshotSummary, bool]:
    try:
        async with user_session_scope(factory, user) as session:
            result = await publish(session, business_id)
    except PublishRefused as refused:
        raise DemoError(
            "The salon cannot be published: "
            + ", ".join(r.value for r in refused.reasons)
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


async def seed_salon(
    factory: SessionFactory,
    user: UserContext,
    demo: Demo,
    say: Callable[[str], None] = lambda _: None,
) -> SalonOutcome:
    """Make the salon if it is not there, add what is missing, publish if the Brain
    differs from the live version. A second run writes nothing."""
    business = await find_salon(factory, user, demo.business.name)
    made = business is None
    if business is None:
        say("Making the salon ...")
        async with user_session_scope(factory, user) as session:
            business = await create_business(session, user, demo.business)
    say("Filling in the salon ...")
    counts = await add_missing(factory, user, business.id, demo)
    say("Publishing ...")
    _, created = await publish_brain(factory, user, business.id)
    live = await live_snapshot(factory, user, business.id)
    return SalonOutcome(business, made, counts, created, live)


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
) -> bool:
    """Make the Brain's service of this name equal `data`. True when it changed."""
    async with user_session_scope(factory, user) as session:
        brain = await read_brain(session, business_id)
    current = next((s for s in brain.services if s.name == data.name), None)
    if current is None:
        raise DemoError(NO_SALON)
    if same_values(current, data):
        return False
    async with user_session_scope(factory, user) as session:
        await update_entry(session, business_id, data, current.id)
    return True


async def run_versions(
    factory: SessionFactory,
    user: UserContext,
    demo: Demo,
    say: Callable[[str], None],
) -> VersionsOutcome:
    """Raise a price, publish, roll back, restore. Every step is its own transaction and
    is said as it is done."""
    business = await find_salon(factory, user, demo.business.name)
    if business is None:
        raise DemoError(NO_SALON)
    await live_snapshot(factory, user, business.id)  # no live version: NO_SALON
    name = demo.price_change.service
    base = demo.service(name)
    assert base is not None  # load_demo checked it
    raised = ServiceData.model_validate(
        {**base.model_dump(), "price_amount": demo.price_change.new_price}
    )

    # Start from the salon as `make demo-salon` leaves it: this puts the price back and
    # publishes it, so an earlier run that stopped half way cannot confuse this one.
    changed = await set_service(factory, user, business.id, base)
    _, created = await publish_brain(factory, user, business.id)
    repaired = changed or created
    if repaired:
        say("An earlier run of this demo stopped half way. Put the salon back first.")
    start = await live_snapshot(factory, user, business.id)
    price_start = price_text(start, name)
    say(f"1. Live is version {start.version}. {name}: {price_start}.")

    await set_service(factory, user, business.id, raised)
    say(
        f"2. Raised the price in the Brain to ₪{demo.price_change.new_price:.0f}. "
        "Customers still hear the live version, so nothing changed for them."
    )
    new_snapshot, _ = await publish_brain(factory, user, business.id)
    after_raise = price_text(await live_snapshot(factory, user, business.id), name)
    say(
        f"3. Published version {new_snapshot.version}. Live now says: {after_raise}. "
        f"(Version {start.version} is kept, untouched.)"
    )

    async with user_session_scope(factory, user) as session:
        await rollback(session, business.id, start.version)
    back = await live_snapshot(factory, user, business.id)
    after_rollback = price_text(back, name)
    say(f"4. Rolled back to version {start.version}. Live now says: {after_rollback}.")

    await set_service(factory, user, business.id, base)
    say(f"5. Put the price in the Brain back to {price_start}.")
    return VersionsOutcome(
        repaired=repaired,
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
            term.paragraph("Getting here: ", doc.location.arrival_notes, 2)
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
        term.paragraph(label, policy.statement, 2)
    known = {p.topic for p in doc.policies}
    for topic in PolicyTopic:
        if topic not in known:
            word = topic.value.replace("_", " ").capitalize()
            say(f"  {word}: not in the salon; the receptionist says it does not know.")
    say()
    say(f"Frequently asked questions ({len(doc.faqs)})")
    for faq in doc.faqs:
        term.paragraph("Q: ", faq.question, 2)
        term.paragraph("A: ", faq.answer, 2)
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
                term.paragraph(label, value, 2)
        say(f"  Languages: {', '.join(pref.languages)}")


def show_signin(term: Terminal) -> None:
    term.say("SIGN IN TO THE WEB APP (local only)")
    term.say("-" * 56)
    term.say(f"  Address:   {WEB_ADDRESS}   (start it with:  make start)")
    term.say(f"  Email:     {DEMO_EMAIL}")
    term.say(f"  Password:  {DEMO_PASSWORD}")


# --- the commands --------------------------------------------------------------------


async def command_salon(
    settings: Settings, transport: httpx.AsyncBaseTransport | None, term: Terminal
) -> None:
    demo = load_demo()
    engine = create_engine(settings)
    try:
        factory = create_session_factory(engine)
        term.say("Checking the local database ...")
        await check_database(factory)
        term.say("Signing in as the demo account ...")
        user = await demo_user(settings, transport, may_sign_up=True)
        outcome = await seed_salon(factory, user, demo, term.say)
    finally:
        await engine.dispose()
    term.say()
    if outcome.business_created or outcome.counts.created or outcome.published:
        term.say(
            f"Done. Added {outcome.counts.created} entries "
            f"({outcome.counts.unchanged} were already there)."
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
    term.say(
        "If the Hebrew above reads backwards, run:  make demo-salon HEBREW=logical"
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


COMMANDS = {"salon": command_salon, "versions": command_versions}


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
    parser.add_argument("--hebrew", choices=("visual", "logical"), default="visual")
    args = parser.parse_args(argv)
    term = Terminal(args.hebrew)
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
        term.say("Stopped. Run the same command again: it picks up where it left off.")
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
