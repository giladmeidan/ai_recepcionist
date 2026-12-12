# ruff: noqa: F811 - the fixtures of `test_channel_tables.py` are imported by name
"""Where the webhook writes, attacked from business A's job transaction (T315 step 3).

The webhook stores under `business_scope`: the job principal of ONE business, whose rows
are the only ones it can see or write. `store.py` and `contacts.py` also name the
business in every statement, so a bug that passed another business's id would be caught
twice. This file passes B's id on purpose, from inside A's scope, and shows that the
database refuses it (Row-Level Security) and that nothing of B moved. The matrix files
attack every table by role; this one attacks the webhook's own statements.

THROWAWAY ONLY (`t315_*`), the fixtures of
`tests/integration/test_channel_tables.py`."""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest
from aibos_api.core.db import create_engine
from aibos_api.core.jobs.business import business_scope
from aibos_api.core.jobs.port import JobRejected
from aibos_api.core.jobs.procrastinate_adapter import ProcrastinateJobQueue
from aibos_api.modules.channels import CHANNEL_JOBS, WHATSAPP_TURN, WhatsappTurnPayload
from aibos_api.modules.channels.fake import FakeMessaging
from aibos_api.modules.channels.store import apply_status, store_message
from aibos_api.modules.channels.turn import TurnDeps, run_whatsapp_turn
from aibos_api.modules.channels.updates import (
    HANDLED_TURN,
    InboundMessage,
    StatusUpdate,
)
from aibos_api.modules.receptionist import resolve_contact
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.test_businesses import AuthUsers, Target
from tests.integration.test_channel_tables import (  # noqa: F401 - fixtures
    World,
    built,
    throwaway,
)
from tests.support.throwaway_db import JobPrincipal

pytestmark = pytest.mark.anyio

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
INSUFFICIENT_PRIVILEGE = "42501"


def message(message_id: str, user: str = "IL.5555") -> InboundMessage:
    return InboundMessage(
        provider_message_id=message_id,
        user_id=user,
        phone="972505555555",
        at=NOW,
        kind="text",
        handled_as=HANDLED_TURN,
        body="שלום",
    )


@pytest.fixture
def world(throwaway: Target, auth_users: AuthUsers) -> World:
    return World(throwaway, auth_users)


@pytest.fixture
async def engine(throwaway: Target) -> AsyncIterator[AsyncEngine]:
    made = create_engine(throwaway.settings)
    try:
        yield made
    finally:
        await made.dispose()


def b_state(world: World) -> list[str]:
    """Everything of business B the webhook could touch, as `postgres` sees it."""
    return world.target.sql(
        "select 'm', count(*)::text from public.channel_messages "
        f"where business_id = '{world.b}' "
        "union all select 'c', count(*)::text from public.contacts "
        f"where business_id = '{world.b}' "
        "union all select 'i', count(*)::text from public.contact_identities "
        f"where business_id = '{world.b}'"
    )


async def test_a_job_of_a_cannot_store_a_message_or_a_contact_for_b(
    world: World, engine: AsyncEngine, built: tuple[str, JobPrincipal]
) -> None:
    before = b_state(world)
    scope = business_scope(engine, job_role=built[1].role)
    with pytest.raises(DBAPIError) as refused:
        async with scope(world.a) as session:
            await store_message(session, world.b, world.connection_b, message("w.1"))
    assert getattr(refused.value.orig, "sqlstate", None) == INSUFFICIENT_PRIVILEGE
    with pytest.raises(DBAPIError) as contact:
        async with scope(world.a) as session:
            await resolve_contact(session, world.b, "whatsapp", "IL.5555", "972501")
    assert getattr(contact.value.orig, "sqlstate", None) == INSUFFICIENT_PRIVILEGE
    assert b_state(world) == before


async def test_a_job_of_a_sees_none_of_bs_rows_and_a_status_for_one_moves_nothing(
    world: World, engine: AsyncEngine, built: tuple[str, JobPrincipal]
) -> None:
    world.target.sql(
        "insert into public.channel_messages (business_id, connection_id, contact_id, "
        "conversation_id, direction, kind, turn, part, delivery_status, "
        f"provider_message_id) values ('{world.b}', '{world.connection_b}', "
        f"'{world.contact_b}', '{world.conv_b}', 'outbound', 'text', 1, 1, 'sent', "
        "'wamid.out.b')"
    )
    scope = business_scope(engine, job_role=built[1].role)
    async with scope(world.a) as session:
        seen = {
            table: (
                await session.execute(
                    text(f"select count(*) from public.{table} where business_id = :b"),
                    {"b": world.b},
                )
            ).scalar_one()
            for table in (
                "channel_messages",
                "contacts",
                "contact_identities",
                "channel_connections",
                "conversations",
            )
        }
        moved = await apply_status(
            session, world.b, StatusUpdate("wamid.out.b", "read", NOW)
        )
    assert seen == dict.fromkeys(seen, 0)
    assert not moved
    assert world.target.sql(
        "select delivery_status from public.channel_messages "
        "where provider_message_id = 'wamid.out.b'"
    ) == ["sent"]


async def test_a_job_of_a_cannot_queue_a_turn_for_b(
    world: World,
    throwaway: Target,
    engine: AsyncEngine,
    built: tuple[str, JobPrincipal],
) -> None:
    queue = ProcrastinateJobQueue(throwaway.settings, CHANNEL_JOBS)
    scope = business_scope(engine, job_role=built[1].role)
    payload = WhatsappTurnPayload(
        contact_id=world.contact_b, connection_id=world.connection_b
    )
    before = world.target.sql("select count(*) from procrastinate.procrastinate_jobs")
    with pytest.raises(JobRejected):
        async with scope(world.a) as session:
            await queue.enqueue(
                session, WHATSAPP_TURN, business_id=world.b, payload=payload
            )
    assert (
        world.target.sql("select count(*) from procrastinate.procrastinate_jobs")
        == before
    )


async def test_a_message_id_is_unique_per_business_not_across_them(
    world: World, engine: AsyncEngine, built: tuple[str, JobPrincipal]
) -> None:
    scope = business_scope(engine, job_role=built[1].role)
    async with scope(world.b) as session:
        assert await store_message(session, world.b, world.connection_b, message("w.9"))
    async with scope(world.a) as session:
        stored = await store_message(
            session, world.a, world.connection_a, message("w.9")
        )
        again = await store_message(
            session, world.a, world.connection_a, message("w.9")
        )
    assert stored is not None and again is None
    unique_ids: list[uuid.UUID] = [world.a, world.b]
    assert [
        world.target.sql(
            "select count(*) from public.channel_messages "
            f"where business_id = '{b}' and provider_message_id = 'w.9'"
        )
        for b in unique_ids
    ] == [["1"], ["1"]]


async def test_a_turn_of_a_named_with_bs_contact_and_connection_changes_nothing(
    world: World, engine: AsyncEngine, built: tuple[str, JobPrincipal]
) -> None:
    """T315 review QA 11: a job payload carries two ids. Run as business A with B's
    contact and connection (a forged or corrupted job), the turn finds nothing of B,
    asks no model, sends nothing, and writes nothing in either business."""
    world.target.sql(
        world.message(
            business_id=f"'{world.b}'",
            connection_id=f"'{world.connection_b}'",
            contact_id=f"'{world.contact_b}'",
            provider_message_id="'wamid.in.b'",
            body="$b$שלום, רוצה תור$b$",
            handled_as="'turn'",
            received_at="now() - interval '60 seconds'",
        )
    )

    def everything() -> list[str]:
        counts = "business_id::text, count(*)::text"
        return world.target.sql(
            " union all ".join(
                f"select '{tag}', {counts} from public.{table} group by business_id"
                for tag, table in (
                    ("m", "channel_messages"),
                    ("e", "conversation_events"),
                    ("v", "conversations"),
                    ("a", "audit_events"),
                    ("l", "llm_calls"),
                )
            )
            + " order by 1, 2"
        )

    before = everything()
    scope = business_scope(engine, job_role=built[1].role)
    port = FakeMessaging()

    class NoModel:
        def __getattr__(self, name: str) -> object:
            raise AssertionError("the model was asked")

    async def no_calendar() -> None:
        return None

    async def no_defer(seconds: float) -> None:
        return None

    deps = TurnDeps(
        side=lambda: scope.side(world.a),
        messaging=port,
        llm=NoModel(),  # type: ignore[arg-type]
        calendar=no_calendar,
        clock=lambda: datetime.now(UTC),
        defer=no_defer,
        quiet_gap_seconds=0.0,
    )
    payload = WhatsappTurnPayload(
        contact_id=world.contact_b, connection_id=world.connection_b
    )
    try:
        report = await run_whatsapp_turn(deps, world.a, payload)
        assert (report.turns, report.sent.sent) == (0, 0)
    except (DBAPIError, LookupError):
        pass  # refusing is as good as finding nothing
    assert port.sent == []
    assert everything() == before
