"""Publishing in tests, now that publishing has gates and takes the hash (T307).

`complete_critical_facts` writes, as `postgres` and only where missing, what every gate
needs besides services: the seven weekdays, a city and phone, a policy of each critical
topic (the Brain's critical requirements, `salon-template.json`) and the owner's words
about handing over. The handoff gate reads T301's typed rules first (their defaults
hand over for a person asked for and a complaint), and the words are its other "when",
so the helper's words also cover a configuration saved with no rule; a test that wants
the gate blocked saves one (`handoff_off_sql`). A price is the caller's: a service with
no price is left alone, so a test that wants one blocked can have it. `publish_draft`
and `publish_over_http` do what the screen does: read the draft's hash, then publish it.
A test of a refusal calls `publish` itself, with the hash it means to refuse.

THE SIMULATION GATE (T306 D7). Publishing needs a finished simulation run on the draft
that passed. `run_on_draft` makes a real one the way the product would hold it: the
draft is stored by `store_draft` (as the business's owner, in its own committed
transaction), then the run and its results are written as `postgres`, the one role that
may write results from a test. `publish_draft` and `run_on_draft_of` do it before they
publish; a test that wants the gate to fail passes the outcomes it means (a failure, a
failed safety check, a run that never finished) or makes no run. Nothing here bypasses
`publish`: it is always given the real `RunsReader`.
"""

import json
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

import httpx
from aibos_api.core.db import SessionFactory, create_engine, create_session_factory
from aibos_api.core.settings import Settings
from aibos_api.modules.identity.service import UserContext, user_session_scope
from aibos_api.modules.receptionist import PROMPT_VERSION
from aibos_api.modules.receptionist.booking_sentences import BOOKING_PROMPT_VERSION
from aibos_api.modules.simulation.service import RunsReader
from aibos_api.modules.snapshots.service import (
    PublishResult,
    publish,
    publish_view,
    store_draft,
)
from sqlalchemy.ext.asyncio import AsyncSession

from tests.support.throwaway_db import psql

# What the app wires into `publish`: the real reader of the real tables.
READER = RunsReader()

# Not a draft's hash: 64 hex characters nobody compiled.
NOT_THE_DRAFT = "0" * 64
CRITICAL_POLICIES = (
    "cancellation",
    "late_arrival",
    "no_show",
    "deposit",
    "payment_methods",
)


class Sql(Protocol):
    def sql(self, sql: str) -> list[str]: ...


def complete_critical_facts_sql(business: uuid.UUID) -> str:
    b = f"'{business}'"
    topics = ", ".join(f"'{t}'" for t in CRITICAL_POLICIES)
    hours = (
        "insert into public.business_hours (business_id, weekday, is_closed) "
        f"select {b}, d, true from generate_series(0, 6) d where not exists "
        "(select 1 from public.business_hours h "
        f"where h.business_id = {b} and h.weekday = d)"
    )
    location = (
        "insert into public.business_locations (business_id, city) "
        f"select {b}, 'תל אביב' where not exists "
        f"(select 1 from public.business_locations where business_id = {b})"
    )
    phone = (
        "update public.business_locations set phone = '03-000-0000' "
        f"where business_id = {b} and phone is null"
    )
    policies = (
        "insert into public.policies (business_id, topic, statement) "
        f"select {b}, t, 'מדיניות ' || t from unnest(array[{topics}]) t "
        "where not exists (select 1 from public.policies p "
        f"where p.business_id = {b} and p.topic = t)"
    )
    preferences = (
        f"insert into public.preferences (business_id) select {b} where not exists "
        f"(select 1 from public.preferences where business_id = {b})"
    )
    handoff = (
        "update public.preferences set handoff_rules = 'מעבירים לבעלת העסק' "
        f"where business_id = {b} and handoff_rules is null"
    )
    return f"{hours}; {location}; {phone}; {policies}; {preferences}; {handoff}"


def handoff_off_sql(business: uuid.UUID) -> str:
    """The owner's switch "hand a conversation to a person" off: the `handoff` gate
    fails with `handoff_off`. (The rules stay as the defaults.)"""
    return (
        "insert into public.receptionist_configuration (business_id, handoff) "
        f"values ('{business}', false) on conflict (business_id) do update "
        "set handoff = false"
    )


def handoff_on_sql(business: uuid.UUID) -> str:
    """The way back: the switch on again."""
    return (
        "update public.receptionist_configuration set handoff = true "
        f"where business_id = '{business}'"
    )


def complete_critical_facts(target: Sql, business: uuid.UUID) -> None:
    target.sql(complete_critical_facts_sql(business))


@dataclass(frozen=True)
class Outcome:
    """One scenario's stored result. `safety` names a safety check that failed in it
    (`claimed_without_row`, `invented_amount`, `booked_when_busy`), which fails the
    scenario too."""

    key: str
    passed: bool = True
    safety: str | None = None


def passing(count: int = 10) -> list[Outcome]:
    return [Outcome(f"scenario_{n}") for n in range(1, count + 1)]


def _checks_sql(outcome: Outcome) -> str:
    checks = [{"code": "turns_replied", "passed": outcome.passed, "safety": False}]
    if outcome.safety is not None:
        checks.append({"code": outcome.safety, "passed": False, "safety": True})
    return json.dumps([{**c, "params": {}} for c in checks])


async def run_on_draft(
    factory: SessionFactory,
    database: str,
    business: uuid.UUID,
    outcomes: Sequence[Outcome] | None = None,
    *,
    unfinished: bool = False,
    stalled: bool = False,
    prompt_version: str | None = None,
) -> uuid.UUID:
    """Store the draft and write a run of it with `outcomes` (default: ten that
    passed); its id. `unfinished` leaves the last scenario without a result (a run still
    going), `stalled` also ages the results beyond the 30 minutes after which it is
    dead. The run is the newest on its snapshot row, on the prompt the draft is played
    with now unless `prompt_version` names another."""
    found = list(outcomes if outcomes is not None else passing())
    owner = psql(
        database,
        "select user_id from public.business_members "
        f"where business_id = '{business}' and role in ('owner', 'administrator') "
        "order by role limit 1",
    )[0]
    async with user_session_scope(factory, UserContext(user_id=uuid.UUID(owner))) as s:
        stored = await store_draft(s, business)
    if prompt_version is None:
        (may_book,) = psql(
            database,
            "select coalesce(document #>> '{configuration,book}', 'false') "
            f"from public.snapshots where id = '{stored.snapshot_id}'",
        )
        prompt_version = (
            BOOKING_PROMPT_VERSION if may_book == "true" else PROMPT_VERSION
        )
    run = uuid.uuid4()
    written = found[:-1] if unfinished else found
    rows = ", ".join(
        f"('{business}', '{run}', '{o.key}', {n}, 'test', "
        f"{'true' if o.passed and o.safety is None else 'false'}, "
        f"'{_checks_sql(o)}'::jsonb, "
        f"now() - interval '{'45 minutes' if stalled else '0 minutes'}')"
        for n, o in enumerate(written, start=1)
    )
    psql(
        database,
        "insert into public.simulation_runs (id, business_id, snapshot_id, mode, "
        "scenario_count, generator_version, prompt_version, clock_at, started_by, "
        f"created_at) values ('{run}', '{business}', '{stored.snapshot_id}', 'text', "
        f"{len(found)}, 'test', '{prompt_version}', now(), '{owner}', "
        f"now() - interval '{'46 minutes' if stalled else '0 minutes'}'); "
        + (
            "insert into public.simulation_results (business_id, run_id, "
            f"scenario_key, ordinal, kind, passed, checks, created_at) values {rows}"
            if rows
            else "select 1"
        ),
    )
    return run


async def run_on_draft_of(
    settings: Settings,
    database: str,
    business: uuid.UUID,
    outcomes: Sequence[Outcome] | None = None,
    **options: Any,
) -> uuid.UUID:
    """`run_on_draft` for a test that has the target's settings and no session."""
    engine = create_engine(settings)
    try:
        return await run_on_draft(
            create_session_factory(engine), database, business, outcomes, **options
        )
    finally:
        await engine.dispose()


async def publish_draft(
    session: AsyncSession,
    business: uuid.UUID,
    outcomes: Sequence[Outcome] | None = None,
    *,
    run: bool = True,
) -> PublishResult:
    """What the owner does: simulate the draft (a real passing run, unless `run` is
    False or `outcomes` say otherwise), read the view, publish the hash it shows. The
    run is made on the session's own database in its own transactions, so the draft it
    stores is the committed Brain."""
    if run:
        engine = session.bind
        assert engine is not None and getattr(engine, "url", None) is not None
        await run_on_draft(
            create_session_factory(engine),  # type: ignore[arg-type]
            str(engine.url.database),  # type: ignore[union-attr]
            business,
            outcomes,
        )
    view = await publish_view(session, business, READER)
    return await publish(session, business, view.draft_hash, READER)


Call = Callable[..., Awaitable[httpx.Response]]


async def publish_over_http(
    call: Call,
    *,
    simulated: Callable[[], Awaitable[Any]] | None = None,
    **kwargs: Any,
) -> httpx.Response:
    """`call(method, path, body, **kwargs)` is a test's own caller of the business's
    routes; this reads the view, then posts its hash. `simulated` makes the passing run
    first (`run_on_draft_of`, curried by the test); a refusal's test leaves it out."""
    if simulated is not None:
        await simulated()
    view = await call("GET", "/snapshots/publish", ok=200)
    return await call(
        "POST", "/snapshots", {"approved_hash": view.json()["draft_hash"]}, **kwargs
    )
