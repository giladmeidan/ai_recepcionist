# ruff: noqa: F811 - the fixtures of `test_channel_tables.py` are imported by name
"""The billing shadow check, attacked from business A's job transaction (T458, AC11).

The check runs as the job principal of ONE business: it reads that business's
subscription and conversation, and writes one audit event. This file runs it for A
(active, nothing limited) and for B (suspended, limited), and passes B's id from inside
A's scope on purpose: A's job reads nothing of B's subscription or conversation, a
verdict written for B from A's scope is refused by Row-Level Security, and B's own job
writes only into B. The matrix files attack every table by role; this one attacks the
check's own reads and its one write.

THROWAWAY ONLY (`t315_*`), the fixtures of `tests/integration/test_channel_tables.py`.
"""

import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest
from aibos_api.core.db import create_engine
from aibos_api.core.jobs.business import business_scope
from aibos_api.core.settings import Settings
from aibos_api.modules.billing import entitlements, subscriptions
from aibos_api.modules.billing.entitlements import Reason
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.test_businesses import (
    AuthUsers,
    Target,
    worker_settings,
)
from tests.integration.test_channel_tables import (  # noqa: F401 - fixtures
    World,
    built,
    throwaway,
)
from tests.support.throwaway_db import JobPrincipal

pytestmark = pytest.mark.anyio

# Inside the period [10 May, 10 June) of the subscriptions below; a fixed clock.
NOW = datetime(2027, 5, 31, 12, 0, tzinfo=UTC)
INSUFFICIENT_PRIVILEGE = "42501"
WOULD_LIMIT = "billing_entitlement.would_limit"
PLAN = "plan.placeholder.monthly.ils.v1"
ADDON = "addon.placeholder-booking.monthly.ils.v1"


@pytest.fixture
def world(throwaway: Target, auth_users: AuthUsers) -> World:
    made = World(throwaway, auth_users)
    for business, status in ((made.a, "active"), (made.b, "suspended")):
        made.target.sql(
            "insert into public.billing_subscriptions (id, business_id, status, "
            "cycle, anchor_date, catalog_version) values "
            f"('{business}', '{business}', '{status}', 'monthly', '2027-05-10', 1); "
            "insert into public.billing_accounts (business_id, legal_name) "
            f"values ('{business}', 'Seed Ltd')"
        )
        for price in (PLAN, ADDON):
            made.target.sql(
                "insert into public.billing_subscription_items (business_id, "
                "subscription_id, price_id, active_from) values "
                f"('{business}', '{business}', '{price}', '2027-05-10')"
            )
    made.target.sql(
        "update public.conversations set channel = 'whatsapp' "
        f"where business_id in ('{made.a}', '{made.b}')"
    )
    return made


@pytest.fixture
async def engine(
    throwaway: Target, built: tuple[str, JobPrincipal], settings: Settings
) -> AsyncIterator[AsyncEngine]:
    """An engine on the worker login (T043): a job scope cannot open on the API's."""
    made = create_engine(worker_settings(settings, built[0], built[1]), login="worker")
    try:
        yield made
    finally:
        await made.dispose()


def events(world: World, business: uuid.UUID) -> list[dict[str, object]]:
    """The business's would-limit events, as `postgres` reads them."""
    return [
        json.loads(line)
        for line in world.target.sql(
            "select payload::text from public.audit_events "
            f"where business_id = '{business}' and action = '{WOULD_LIMIT}'"
        )
    ]


async def test_a_job_of_a_reads_nothing_of_bs_subscription_or_conversation(
    world: World, engine: AsyncEngine, built: tuple[str, JobPrincipal]
) -> None:
    scope = business_scope(engine, job_role=built[1].role)
    async with scope(world.a) as session:
        own = await subscriptions.read_live(session, world.a)
        other = await subscriptions.read_live(session, world.b)
        facts = await entitlements.read_facts(session, world.b, NOW)
        # B's conversation is not there for A's job, so it is not a customer's to judge.
        from_b = await entitlements.would_limit(
            session, world.b, world.conv_b, event="turn", now=NOW
        )
        # A's own customer is not limited: active, with both features.
        own_turn = await entitlements.would_limit(
            session, world.a, world.conv_a, event="turn", now=NOW
        )
    assert own is not None and other is None
    assert facts.status is None and facts.items == ()
    assert from_b is None and own_turn is None


async def test_a_verdict_for_b_from_a_scope_is_refused_and_writes_nothing(
    world: World, engine: AsyncEngine, built: tuple[str, JobPrincipal]
) -> None:
    scope = business_scope(engine, job_role=built[1].role)
    async with scope(world.b) as session:
        verdict = await entitlements.would_limit(
            session, world.b, world.conv_b, event="turn", now=NOW
        )
    assert verdict is not None and verdict.reason is Reason.SUSPENDED
    with pytest.raises(DBAPIError) as refused:
        async with scope(world.a) as session:
            await entitlements.record_would_limit(
                session,
                world.b,
                verdict,
                event="turn",
                conversation_id=world.conv_b,
            )
    assert getattr(refused.value.orig, "sqlstate", None) == INSUFFICIENT_PRIVILEGE
    assert events(world, world.a) == [] and events(world, world.b) == []


async def test_bs_own_job_writes_one_event_in_b_and_none_in_a(
    world: World, engine: AsyncEngine, built: tuple[str, JobPrincipal]
) -> None:
    scope = business_scope(engine, job_role=built[1].role)
    async with scope(world.b) as session:
        verdict = await entitlements.would_limit(
            session, world.b, world.conv_b, event="turn", now=NOW
        )
        assert verdict is not None
        await entitlements.record_would_limit(
            session, world.b, verdict, event="turn", conversation_id=world.conv_b
        )
    (payload,) = events(world, world.b)
    assert set(payload) == set(entitlements.PAYLOAD_KEYS)
    assert payload["reason"] == "suspended" and payload["status"] == "suspended"
    assert payload["conversation_id"] == str(world.conv_b)
    assert events(world, world.a) == []
