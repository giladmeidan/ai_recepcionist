"""The clean-up beside the app (T384): a customer's message that arrives while hers
go, a draft pinned while old ones go, a save in the Brain, an undo after the history
went, rows that somebody holds or changes at that moment, and the queue's real path
from the tick to the job. THROWAWAY ONLY."""

import asyncio
import json
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

import pytest
from aibos_api.core import retention_store
from aibos_api.core.errors import AppError
from aibos_api.core.jobs.port import JobId, execute_job
from aibos_api.core.jobs.procrastinate_adapter import ProcrastinateJobQueue
from aibos_api.core.settings import Settings
from aibos_api.modules.brain.models import EntryKind, PoliciesData, PolicyTopic
from aibos_api.modules.channels.store import store_message
from aibos_api.modules.channels.updates import InboundMessage
from aibos_api.modules.proposals import owner
from aibos_api.modules.receptionist import start_conversation
from aibos_api.modules.snapshots.service import (
    hold_snapshots,
    store_draft,
    take_publish_lock,
)
from aibos_api.modules.sources.service import queue_again
from aibos_workers import worker
from aibos_workers.retention import RETENTION_CLEAN

from tests.integration.test_businesses import Target, settings_for
from tests.integration.test_large_tables import connection
from tests.integration.test_retention import Rig, principal_db, rig, world
from tests.integration.test_snapshots import fill
from tests.support.retention_world import DAYS, Customer, Salon, World, ago
from tests.support.throwaway_db import JobPrincipal

__all__ = ["principal_db", "rig", "world"]

pytestmark = pytest.mark.anyio


def message_of(customer: Customer) -> InboundMessage:
    return InboundMessage(
        provider_message_id=f"wamid.{uuid.uuid4().hex}",
        user_id=customer.user_id,
        phone=customer.phone,
        at=datetime.now(UTC),
        kind="text",
        handled_as="turn",
        body="I am back",
    )


# A customer's message -----------------------------------------------------------------


async def test_a_message_that_is_being_stored_keeps_its_customer(rig: Rig) -> None:
    world = rig.world
    salon = world.salon()
    customer = world.customer(salon)
    world.switch()
    async with rig.scope(salon.business) as session:
        await store_message(
            session, salon.business, salon.connection, message_of(customer)
        )
        # Not committed yet: the clean-up sees an old customer with nothing left, and
        # passes over her without waiting.
        async with asyncio.timeout(5):
            assert await rig.delete(salon, "contacts") == 0
    assert await rig.delete(salon, "contacts") == 0
    assert world.count("public.contacts") == 1


async def test_a_message_that_comes_while_its_customer_goes_waits_and_makes_her_anew(
    rig: Rig,
) -> None:
    world = rig.world
    salon = world.salon()
    customer = world.customer(salon)
    world.switch()

    async def store() -> uuid.UUID:
        async with rig.scope(salon.business) as session:
            stored = await store_message(
                session, salon.business, salon.connection, message_of(customer)
            )
            assert stored is not None
            return stored.contact_id

    async with rig.scope(salon.business) as session:
        assert await retention_store.delete(session, "contacts", DAYS, 10) == 1
        storing = asyncio.ensure_future(store())
        done, _ = await asyncio.wait({storing}, timeout=0.5)
        assert not done
    made = await storing
    assert made != customer.id
    assert world.sql("select id from public.contacts") == [str(made)]


async def test_runs_beside_messages_of_the_same_customers_never_fail_or_lose_one(
    rig: Rig,
) -> None:
    """No deadlock, no failed message: 30 old customers go while each writes."""
    world = rig.world
    salon = world.salon()
    customers = [world.customer(salon) for _ in range(30)]
    for customer in customers[:10]:
        world.chat(salon, customer, days=500)
    world.switch()

    async def write(some: list[Customer]) -> None:
        for customer in some:
            async with rig.scope(salon.business) as session:
                stored = await store_message(
                    session, salon.business, salon.connection, message_of(customer)
                )
            assert stored is not None

    async with asyncio.timeout(60):
        await asyncio.gather(
            *(write(customers[n::3]) for n in range(3)),
            rig.clean(salon),
        )
        await rig.clean(salon)
    assert world.count("public.channel_messages", "body = 'I am back'") == 30
    assert world.count("public.contacts") == 30
    assert world.count("public.conversations") == 0


# A row in use, and a row that changes while it is being locked ------------------------


def old_chat(world: World, salon: Salon) -> uuid.UUID:
    return world.chat(salon, world.customer(salon, days=1), days=500)


def old_run(world: World, salon: Salon) -> uuid.UUID:
    """The older of two that are due, beside the one that is kept."""
    first, _, _ = [world.simulation(salon, salon.live, days=d) for d in (300, 200, 9)]
    return first


def old_customer(world: World, salon: Salon) -> uuid.UUID:
    return world.customer(salon).id


def old_booking(world: World, salon: Salon) -> uuid.UUID:
    return world.booking(salon, ended=800)


def old_appointment(world: World, salon: Salon) -> uuid.UUID:
    return world.diary(salon, ended=800)


IN_USE: dict[str, tuple[str, Callable[[World, Salon], uuid.UUID], int]] = {
    "conversations": ("chats", old_chat, 1),
    "simulation_runs": ("simulations", old_run, 2),
    "bookings": ("appointments", old_booking, 1),
    "diary_appointments": ("appointments", old_appointment, 1),
    "contacts": ("contacts", old_customer, 1),
}


@pytest.mark.parametrize("table", IN_USE)
async def test_a_row_that_somebody_holds_is_passed_over_without_waiting(
    table: str, rig: Rig
) -> None:
    """Of simulations, the newer one stays with the older that is held: a failed test
    must not go while one before it that passed is left."""
    world, (kind, make, due) = rig.world, IN_USE[table]
    salon = world.salon()
    held = make(world, salon)
    world.switch()
    with connection(world.database) as busy:
        busy.execute(
            f"select from public.{table} where id = '{held}' for update".encode()
        )
        async with asyncio.timeout(5):
            assert await rig.delete(salon, kind) == 0
    assert await rig.delete(salon, kind) == due


async def test_a_finished_job_that_somebody_holds_is_passed_over(rig: Rig) -> None:
    world = rig.world
    held, _ = [world.job(status="succeeded", days=40) for _ in range(2)]
    world.switch()
    with connection(world.database) as busy:
        busy.execute(
            "select from procrastinate.procrastinate_jobs where id = %s for update",
            (held,),
        )
        async with asyncio.timeout(5), rig.worker() as s, s.begin():
            look = await retention_store.finished_jobs(s, DAYS, 10)
    assert look is not None and look.jobs == 1


PAUSE = 384


@contextmanager
def paused_after(world: World, function: str) -> Iterator[None]:
    """`function` (what is due of a kind) finds what it finds, then waits while
    somebody holds the advisory lock `PAUSE`."""
    name, real = f"private.{function}", f"{function}_real"
    about = f"from pg_catalog.pg_proc where oid = '{name}'::regproc"
    takes = world.sql(f"select pg_get_function_arguments(oid) {about}")[0]
    gives = world.sql(f"select pg_get_function_result(oid) {about}")[0]
    given = world.sql(
        "select string_agg('$' || n, ', ' order by n) "
        f"from (select generate_series(1, pronargs) as n {about}) a"
    )[0]
    world.sql(
        f"alter function {name} rename to {real}; "
        f"create function {name}({takes}) returns {gives} language plpgsql as "
        f"$$ begin return query select * from private.{real}({given}); "
        f"perform pg_catalog.pg_advisory_xact_lock({PAUSE}); end $$"
    )
    try:
        yield
    finally:
        world.sql(
            f"drop function {name}; alter function private.{real} rename to {function}"
        )


def says_more(world: World, salon: Salon, chat: uuid.UUID) -> None:
    world.event(salon, chat, 3, days=0, turn=2, sources=[])


def one_more_result(world: World, salon: Salon, run: uuid.UUID) -> None:
    world.sql(
        "update public.simulation_results set created_at = now() "
        f"where run_id = '{run}'"
    )


def is_blocked(world: World, salon: Salon, customer: uuid.UUID) -> None:
    world.block(salon, Customer(customer, None, ""), closed=False)


def is_moved(world: World, salon: Salon, appointment: uuid.UUID) -> None:
    world.sql(
        "update public.diary_appointments set starts_at = now(), "
        f"ends_at = now() + interval '1 hour' where id = '{appointment}'"
    )


@pytest.mark.parametrize(
    ("table", "function", "change"),
    [
        ("conversations", "retention_chats", says_more),
        ("simulation_runs", "retention_simulations", one_more_result),
        ("contacts", "retention_contacts", is_blocked),
        ("diary_appointments", "retention_appointments", is_moved),
    ],
)
async def test_what_changed_since_it_was_found_old_stays(
    table: str,
    function: str,
    change: Callable[[World, Salon, uuid.UUID], None],
    rig: Rig,
) -> None:
    world, (kind, make, _) = rig.world, IN_USE[table]
    salon = world.salon()
    found = make(world, salon)
    world.switch()
    with paused_after(world, function), connection(world.database) as holder:
        holder.execute("select pg_advisory_lock(%s)", (PAUSE,))
        going = asyncio.ensure_future(rig.delete(salon, kind))
        async with asyncio.timeout(20):
            while not world.count("pg_locks", f"objid = {PAUSE} and not granted"):
                assert not going.done()
                await asyncio.sleep(0.02)
        change(world, salon, found)
        holder.execute("select pg_advisory_unlock(%s)", (PAUSE,))
        assert await going == 0
    assert world.count(f"public.{table}", f"id = '{found}'") == 1


# A snapshot that is being pinned ------------------------------------------------------


async def test_no_draft_goes_while_somebody_picks_one_to_pin(rig: Rig) -> None:
    world = rig.world
    salon = world.salon()
    world.snapshot(salon, days=200)
    world.switch()
    async with rig.member() as session:
        await hold_snapshots(session, salon.business)
        async with asyncio.timeout(5):
            assert await rig.delete(salon, "drafts") == 0
    assert await rig.delete(salon, "drafts") == 1


async def test_an_old_draft_that_a_practice_chat_asks_for_as_it_goes_is_made_again(
    rig: Rig,
    principal_db: tuple[str, JobPrincipal],
    settings: Settings,
) -> None:
    world = rig.world
    salon = world.salon()
    name = principal_db[0]
    fill(Target("throwaway", name, settings_for(settings, name)), salon.business)
    async with rig.member() as session:
        old = await store_draft(session, salon.business)
    world.sql(
        f"update public.snapshots set created_at = {ago(200)} "
        f"where id = '{old.snapshot_id}'"
    )
    world.switch()

    async def chat() -> uuid.UUID:
        async with rig.member() as session:
            made = await start_conversation(
                session, salon.business, channel="playground", draft=True
            )
            return made.conversation_id

    async with rig.scope(salon.business) as session:
        assert await retention_store.delete(session, "drafts", DAYS, 10) == 1
        starting = asyncio.ensure_future(chat())
        done, _ = await asyncio.wait({starting}, timeout=0.5)
        assert not done
    conversation = await starting
    (pinned,) = world.sql(
        f"select snapshot_id from public.conversations where id = '{conversation}'"
    )
    assert pinned != str(old.snapshot_id)


async def test_no_version_goes_while_somebody_publishes(rig: Rig) -> None:
    world = rig.world
    salon = world.salon()
    world.go_live(salon, world.version(salon, 2, days=400))
    world.switch()
    async with rig.member() as session:
        await take_publish_lock(session, salon.business)
        async with asyncio.timeout(5):
            assert await rig.delete(salon, "versions") == 0
    assert await rig.delete(salon, "versions") == 1


async def test_an_old_version_that_a_practice_chat_asks_for_as_it_goes_is_not_found(
    rig: Rig,
) -> None:
    """And not an error of the database: the chat waits, then looks for it."""
    world = rig.world
    salon = world.salon()
    world.go_live(salon, world.version(salon, 2, days=400))
    world.switch()

    async def chat() -> Any:
        async with rig.member() as session:
            return await start_conversation(
                session, salon.business, channel="playground", version=1
            )

    async with rig.scope(salon.business) as session:
        assert await retention_store.delete(session, "versions", DAYS, 10) == 1
        starting = asyncio.ensure_future(chat())
        done, _ = await asyncio.wait({starting}, timeout=0.5)
        assert not done
    with pytest.raises(AppError) as refused:
        await starting
    assert refused.value.status_code == 404


# The Brain ----------------------------------------------------------------------------


def policies(**statements: str) -> PoliciesData:
    return PoliciesData.model_validate(
        {
            "policies": [
                {"topic": PolicyTopic[topic], "statement": statement}
                for topic, statement in statements.items()
            ]
        }
    )


async def test_undo_of_an_old_change_puts_back_what_still_has_a_history(
    rig: Rig,
) -> None:
    world = rig.world
    salon = world.salon()
    async with rig.member() as session:
        await owner.save_policies(
            session, salon.business, policies(PETS="No dogs", DEPOSIT="100")
        )
    async with rig.member() as session:  # one change: an edit and a deletion
        await owner.save_policies(session, salon.business, policies(PETS="Dogs"))
    # A deletion that was undone at once: the fact is back, so its history stays.
    async with rig.member() as session:
        made = await owner.save_policies(
            session, salon.business, policies(PETS="Dogs", CHILDREN="Welcome")
        )
        (kept,) = [p for p in made.policies if p.topic is PolicyTopic.CHILDREN]
    async with rig.member() as session:
        await owner.delete_entry(session, salon.business, EntryKind.POLICY, kept.id)
    changes = world.sql(
        "select change_id from public.proposals where before is not null "
        "group by change_id order by min(created_at)"
    )
    async with rig.member() as session:
        await owner.undo_change(session, salon.business, uuid.UUID(changes[-1]))
    world.sql(
        "update public.proposals set created_at = created_at - interval '400 days', "
        "decided_at = decided_at - interval '400 days'"
    )
    assert world.counts(salon) == {"suggestions": 2}  # the deposit: made, deleted
    world.switch()
    await rig.clean(salon)
    async with rig.member() as session:
        await owner.undo_change(session, salon.business, uuid.UUID(changes[0]))
    assert world.sql("select statement from public.policies order by 1") == [
        "No dogs",
        "Welcome",
    ]


async def test_history_waits_for_a_save_in_the_brain(rig: Rig) -> None:
    world = rig.world
    salon = world.salon()
    world.suggestion(salon, status="rejected", decided=400)
    world.switch()
    async with rig.member() as session:
        await owner.save_policies(session, salon.business, policies(PETS="No dogs"))
        async with asyncio.timeout(5):
            assert await rig.delete(salon, "suggestions") == 0
    assert await rig.delete(salon, "suggestions") == 1


# A reading whose file is gone ---------------------------------------------------------


async def test_a_reading_that_was_done_is_never_queued_again(rig: Rig) -> None:
    """So nothing looks for a file the clean-up deleted."""
    world = rig.world
    salon = world.salon()
    source = world.file(salon, days=100)
    world.switch()
    await rig.clean(salon)
    assert world.count("public.knowledge_sources", "file_deleted_at is null") == 0
    async with rig.member() as session:
        _, queued = await queue_again(session, salon.business, source)
    assert not queued


# From the tick to the job -------------------------------------------------------------


async def test_the_tick_queues_one_run_for_each_salon_and_the_worker_runs_it(
    rig: Rig, principal_db: tuple[str, JobPrincipal], settings: Settings
) -> None:
    """Each step real: the lookup on the worker's login, the queue, the worker's own
    binding in a job's scope."""
    world = rig.world
    salons: list[Salon] = [world.salon() for _ in range(2)]
    queue = ProcrastinateJobQueue(
        settings_for(settings, principal_db[0]), [RETENTION_CLEAN]
    )
    for expected in (2, 0):  # the second tick finds both waiting
        assert await worker.retention_tick(rig.worker, queue, rig.scope) == expected
    waiting = [
        json.loads(row)
        for row in world.sql(
            "select jsonb_build_object('id', id, 'args', args, 'lane', queue_name, "
            "'priority', priority) from procrastinate.procrastinate_jobs "
            "where status = 'todo'"
        )
    ]
    assert {w["args"]["business_id"] for w in waiting} == {
        str(s.business) for s in salons
    }
    assert {(w["lane"], w["priority"]) for w in waiting} == {("background", 0)}
    (binding,) = [b for b in worker.HANDLERS if b.definition == RETENTION_CLEAN]
    for job in waiting:
        await execute_job(
            binding, rig.scope, job["args"], job_id=JobId(job["id"]), attempt=1
        )
    assert world.count("private.retention_runs", "mode = 'count'") == 3  # and the jobs
    assert await worker.retention_tick(rig.worker, queue, rig.scope) == 0
