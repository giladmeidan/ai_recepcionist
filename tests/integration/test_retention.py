"""Old data goes on time (T384, ADR-053): what is due, that the count says exactly what
then goes, and that a run may be cut anywhere. THROWAWAY ONLY: every migration on a
database of its own, rows aged by their dates, and the clean-up run as the worker runs
it: the job's scope on the worker's login, the real functions, storage in memory."""

import json
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from aibos_api.core import retention_store
from aibos_api.core.db import create_engine, create_session_factory
from aibos_api.core.jobs.business import business_scope
from aibos_api.core.jobs.port import Binding, JobId, execute_job
from aibos_api.core.retention_settings import RetentionSettings
from aibos_api.core.settings import Settings
from aibos_api.core.storage import FakeStorage
from aibos_api.modules.audit.service import AuditAction
from aibos_api.modules.channels import inbox_reads, overview_reads
from aibos_api.modules.identity.service import UserContext, user_session_scope
from aibos_api.modules.llm import spend
from aibos_api.modules.simulation import service as simulation_service
from aibos_api.modules.simulation.short import SHORT_MARK
from aibos_api.modules.tools import contact_bookings, diary_change
from aibos_workers import retention
from aibos_workers.retention import RETENTION_CLEAN, STEPS, handle_retention_clean
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from tests.integration.test_businesses import AuthUsers, settings_for, worker_engine
from tests.integration.test_large_tables import connection
from tests.support.retention_world import DAYS, HASH_LIVE, KINDS, Salon, World
from tests.support.throwaway_db import (
    JobPrincipal,
    throwaway_database_with_principal,
)

pytestmark = pytest.mark.anyio


@pytest.fixture(scope="module")
def principal_db(auth_users: AuthUsers) -> Iterator[tuple[str, JobPrincipal]]:
    with throwaway_database_with_principal(
        "t384_", auth_user_ids=[user.id for user in auth_users]
    ) as (name, principal):
        assert principal is not None
        yield name, principal


@pytest.fixture
def world(
    principal_db: tuple[str, JobPrincipal], auth_users: AuthUsers
) -> Iterator[World]:
    made = World(principal_db[0], auth_users[0].id)
    made.clear()
    yield made
    made.clear()


@dataclass
class Rig:
    """The clean-up as the worker runs it, and a member's own sessions."""

    world: World
    scope: Any
    worker: Any
    users: Any
    storage: FakeStorage

    async def clean(
        self, salon: Salon, *, clock: Callable[[], float] = lambda: 0.0
    ) -> None:
        """One job of one salon."""

        async def handler(context: Any, payload: Any) -> None:
            await handle_retention_clean(
                context, payload, storage=lambda: self.storage, clock=clock
            )

        await execute_job(
            Binding(RETENTION_CLEAN, handler),
            self.scope,
            {"business_id": str(salon.business), "payload": {}},
            job_id=JobId(1),
            attempt=1,
        )

    async def delete(self, salon: Salon, kind: str, limit: int = 1000) -> int:
        """One step of one kind."""
        async with self.scope(salon.business) as session:
            return await retention_store.delete(session, kind, DAYS, limit)

    def went(self, salon: Salon) -> dict[str, int]:
        """What the salon's last run wrote of itself."""
        (found,) = self.world.sql(
            "select mode || '|' || (finished_at is not null) || '|' || counts "
            f"from private.retention_runs where business_id = '{salon.business}'"
        )
        mode, over, counts = found.split("|")
        assert (mode, over) == ("delete", "true")
        made: dict[str, int] = json.loads(counts)
        return made

    @asynccontextmanager
    async def member(self) -> AsyncIterator[AsyncSession]:
        async with user_session_scope(
            self.users, UserContext(user_id=self.world.owner)
        ) as session:
            yield session


@pytest.fixture
async def rig(
    world: World,
    principal_db: tuple[str, JobPrincipal],
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[Rig]:
    monkeypatch.setattr(retention, "_periods", [RetentionSettings()])
    name, principal = principal_db
    worker = worker_engine(settings, name, principal)
    api = create_engine(settings_for(settings, name))
    try:
        yield Rig(
            world,
            business_scope(worker, job_role=principal.role),
            create_session_factory(worker),
            create_session_factory(api),
            FakeStorage(),
        )
    finally:
        await worker.dispose()
        await api.dispose()


# One day too young, one day too old ---------------------------------------------------


def chat(world: World, salon: Salon, days: float) -> dict[str, int]:
    world.chat(salon, world.customer(salon), days=days)
    return {"chats": 1, "messages": 2, "contacts": 1}


def lone_message(world: World, salon: Salon, days: float) -> dict[str, int]:
    """One that no chat took (a picture, or a message of a blocked customer)."""
    customer = world.customer(salon)
    world.chat(salon, customer, days=3)
    world.message(salon, customer, days=days)
    return {"messages": 1}


def customer_alone(world: World, salon: Salon, days: float) -> dict[str, int]:
    world.customer(salon, days=days)
    return {"contacts": 1}


def practice_chat(world: World, salon: Salon, days: float) -> dict[str, int]:
    made = world.bare_chat(salon, None, days=days, channel="playground")
    world.event(salon, made, 1, days=days, sources=[])
    world.booking(salon, ended=days - 2, made=days, chat=made) if days > 92 else None
    return {"practice": 1}


def simulation(world: World, salon: Salon, days: float) -> dict[str, int]:
    world.simulation(salon, salon.live, days=3)  # the one that is always kept
    world.simulation(salon, salon.live, days=days)
    return {"simulations": 1}


def draft(world: World, salon: Salon, days: float) -> dict[str, int]:
    world.snapshot(salon, days=days)
    return {"drafts": 1}


def booking(world: World, salon: Salon, days: float) -> dict[str, int]:
    world.booking(salon, ended=days)
    return {"appointments": 1}


def diary_appointments(world: World, salon: Salon, days: float) -> dict[str, int]:
    for number, status in enumerate(("booked", "cancelled", "no_show")):
        world.diary(salon, ended=days + number / 24, status=status)
    return {"appointments": 3}


def version(world: World, salon: Salon, days: float) -> dict[str, int]:
    """Version 1 of the salon, replaced by version 2 `days` ago."""
    world.go_live(salon, world.version(salon, 2, days=days))
    return {"versions": 1}


def rejected(world: World, salon: Salon, days: float) -> dict[str, int]:
    world.suggestion(salon, status="rejected", decided=days, created=900)
    return {"suggestions": 1}


def deleted_fact(world: World, salon: Salon, days: float) -> dict[str, int]:
    """Every decided row of a fact that is gone from the Brain, by its newest."""
    gone = uuid.uuid4()
    world.suggestion(salon, status="approved", decided=900, entry=gone)
    world.suggestion(salon, status="superseded", decided=days, entry=gone)
    return {"suggestions": 2}


def file(world: World, salon: Salon, days: float) -> dict[str, int]:
    world.file(salon, days=days)
    return {"files": 1}


PERIOD_OF: list[tuple[Callable[[World, Salon, float], dict[str, int]], str]] = [
    (chat, "chats"),
    (lone_message, "chats"),
    (customer_alone, "chats"),
    (practice_chat, "practice"),
    (simulation, "practice"),
    (draft, "practice"),
    (booking, "appointments"),
    (diary_appointments, "appointments"),
    (version, "versions"),
    (rejected, "suggestions"),
    (deleted_fact, "suggestions"),
    (file, "files"),
]


@pytest.mark.parametrize(
    ("make", "period"), [pytest.param(m, p, id=m.__name__) for m, p in PERIOD_OF]
)
async def test_each_kind_goes_a_day_after_its_period_and_not_a_day_before(
    make: Callable[[World, Salon, float], dict[str, int]], period: str, rig: Rig
) -> None:
    world = rig.world
    young, old = world.salon(), world.salon()
    due = make(world, old, DAYS[period] + 1)
    make(world, young, DAYS[period] - 1)
    assert (world.counts(young), world.counts(old)) == ({}, due)
    world.switch()
    before = rows(world, young)
    for salon in (young, old):
        await rig.clean(salon)
    assert (rig.went(young), rig.went(old)) == ({}, due)
    assert world.counts(old) == {}
    assert rows(world, young) == before


# A whole salon: the count, the run, the other salon -----------------------------------


def rows(world: World, salon: Salon) -> dict[str, list[str]]:
    """Every row of the salon in every table that has `business_id`."""
    tables = world.sql(
        "select c.table_name from information_schema.columns c "
        "join information_schema.tables t using (table_schema, table_name) "
        "where c.table_schema = 'public' and c.column_name = 'business_id' "
        "and t.table_type = 'BASE TABLE' order by 1"
    )
    return {
        table: world.sql(
            f"select to_jsonb(t) from public.{table} t "
            f"where t.business_id = '{salon.business}' order by to_jsonb(t)::text"
        )
        for table in tables
    }


def sizes(world: World, salon: Salon) -> dict[str, int]:
    return {table: len(found) for table, found in rows(world, salon).items() if found}


# What `everything` makes due.
DUE = {
    "chats": 3,
    "messages": 7,
    "practice": 2,
    "simulations": 2,
    "drafts": 3,
    "appointments": 3,
    "contacts": 3,
    "versions": 1,
    "suggestions": 4,
    "files": 2,
}


def everything(world: World) -> Salon:
    """Old and recent rows of every kind in one salon."""
    salon = world.salon()
    for number in (2, 3):
        world.go_live(salon, world.version(salon, number, days=1500 - 300 * number))
    live = world.sql(
        "select snapshot_id from public.active_snapshots "
        f"where business_id = '{salon.business}'"
    )[0]
    second = world.sql(
        f"select id from public.snapshots where business_id = '{salon.business}' "
        "and version = 2"
    )[0]
    # Two customers who left, one of them with an old appointment, and a third row that
    # only has a closed block; one came back; one wrote last week.
    gone = world.customer(salon)
    for days in (800, 500):
        world.chat(salon, gone, days=days, snapshot=salon.live)
    left = world.customer(salon)
    old_chat = world.chat(salon, left, days=900)
    world.booking(salon, customer=left, chat=old_chat, ended=880)
    world.block(salon, world.customer(salon, phone=None), closed=True)
    back = world.customer(salon)
    world.message(salon, back, days=700)
    world.chat(salon, back, days=5, snapshot=uuid.UUID(second))
    now = uuid.UUID(live)
    world.chat(salon, world.customer(salon), days=60, snapshot=now)
    recent = world.customer(salon)
    chat_id = world.chat(salon, recent, days=6, snapshot=now)
    world.booking(salon, customer=recent, chat=chat_id, ended=-2, made=6)
    world.booking(salon, ended=800)
    world.diary(salon, ended=900)
    world.diary(salon, ended=-3)
    # Practice: two old chats, one of this week; old drafts, one still in use.
    draft = world.snapshot(salon, days=200)
    world.snapshot(salon, days=200)
    used = world.snapshot(salon, days=200)
    for days, snapshot in ((120, draft), (110, salon.live), (4, used)):
        made = world.bare_chat(
            salon, None, days=days, channel="playground", snapshot=snapshot
        )
        world.event(salon, made, 1, days=days, sources=[])
    world.simulation(salon, world.snapshot(salon, days=300), days=300)
    world.simulation(salon, now, days=250, passed=(True, False))
    world.simulation(salon, now, days=10)
    # Suggestions and files.
    kept, lost = world.service(salon), uuid.uuid4()
    for entry in (kept, lost):
        world.suggestion(salon, status="approved", decided=600, entry=entry)
        world.suggestion(salon, status="superseded", decided=500, entry=entry)
    for days in (500, 400, 10):
        world.suggestion(salon, status="rejected", decided=days)
    world.suggestion(salon, status="proposed", decided=None, created=900)
    for days in (300, 100, 50):
        world.file(salon, days=days)
    world.file(salon, days=300, status="failed")
    # What is never deleted.
    world.sql(
        "insert into public.usage_events (business_id, metric, quantity, source_kind, "
        f"source_id, recorded_at) values ('{salon.business}', 'chat.contact', 1, "
        f"'contact', '{gone.id}', now() - interval '800 days')"
    )
    world.bill(salon, days=900)
    return salon


NEVER_DELETED = (
    "audit_events",
    "usage_events",
    "billing_subscriptions",
    "billing_statements",
    "billing_statement_lines",
    "billing_charges",
)


async def reads(rig: Rig, salon: Salon) -> tuple[Any, ...]:
    """What the owner sees: the overview, the inbox and what the day cost."""
    async with rig.member() as session:
        business, now = salon.business, datetime.now(UTC)
        return (
            await overview_reads.read_overview(session, business, now=now),
            await inbox_reads.count_waiting(session, business),
            await spend.spent_since(session, business, ["reply"], timedelta(days=3000)),
        )


async def test_what_goes_is_what_was_counted_and_the_other_salon_keeps_every_row(
    rig: Rig,
) -> None:
    world = rig.world
    salon, other = everything(world), everything(world)
    assert world.counts(salon) == DUE == world.counts(other)
    paths = world.sql(
        "select storage_path from public.knowledge_sources where kind = 'file'"
    )
    rig.storage.objects = {("documents", path): b"x" for path in paths}
    before, others, seen = (
        rows(world, salon),
        rows(world, other),
        await reads(rig, salon),
    )

    await rig.clean(salon)  # the switch is off: it is counted, and nothing goes
    assert rows(world, salon) == before and len(rig.storage.objects) == len(paths)
    assert world.sql(
        "select mode, counts = private.retention_counts(business_id, "
        f"'{json.dumps(DAYS)}') from private.retention_runs"
    ) == ["count|t"]

    world.switch()
    await rig.clean(salon)
    assert rig.went(salon) == DUE
    assert world.counts(salon) == {}
    after = rows(world, salon)
    for table in NEVER_DELETED:
        assert before[table] and after[table] == before[table], table
    # A model call keeps its row and its cost; only the chat's id is gone.
    costs = "select sum(cost_usd), count(*) from public.llm_calls where business_id = "
    assert world.sql(f"{costs}'{salon.business}'") == world.sql(
        f"{costs}'{other.business}'"
    )
    assert len(after["llm_calls"]) == len(before["llm_calls"])
    assert await reads(rig, salon) == seen
    assert rows(world, other) == others
    # The files of the two due readings, and no other, are gone from storage.
    left = [p for p in paths if ("documents", p) in rig.storage.objects]
    assert len(left) == len(paths) - DUE["files"]
    assert sum(p.startswith(str(other.business)) for p in left) == 4

    await rig.clean(salon)  # a second run finds nothing
    assert rows(world, salon) == after and rig.went(salon) == {}


class Cut(BaseException):
    """A process that was killed."""


async def test_a_run_cut_after_any_step_ends_the_same(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Killed at the 1st step, the next run at its 2nd, and so on until one run ends:
    nothing is half gone (the foreign keys hold at each cut) and the end is a whole
    run's."""
    world = rig.world
    whole, pieces = everything(world), everything(world)
    world.switch()
    await rig.clean(whole)

    async def killed_after(steps: int) -> bool:
        left = steps
        real = retention._Run.step

        async def step(self: Any, kind: str, size: int) -> int:
            nonlocal left
            if left == 0:
                raise Cut
            left -= 1
            return await real(self, kind, 1)  # the smallest step there is

        with monkeypatch.context() as patch:
            patch.setattr(retention._Run, "step", step)
            try:
                await rig.clean(pieces)
            except Cut:
                return True
        return False

    cuts = 0
    while await killed_after(cuts):
        cuts += 1
        assert cuts < 60
    assert cuts > len(STEPS)
    assert rig.went(pieces) == rig.went(whole) == DUE
    assert sizes(world, pieces) == sizes(world, whole)


async def test_a_run_whose_time_is_up_goes_on_at_the_next(rig: Rig) -> None:
    salon = everything(rig.world)
    rig.world.switch()
    runs = 0
    due = "select business_id from private.retention_due(10)"
    while rig.world.sql(due):
        ticks = iter([0.0] * (runs + 1))
        await rig.clean(salon, clock=lambda t=ticks: next(t, 100.0))  # type: ignore[misc]
        runs += 1
        assert runs < 30
    assert runs > len(STEPS) and rig.went(salon) == DUE
    assert rig.world.counts(salon) == {}


# What stays ---------------------------------------------------------------------------


async def cleaned(rig: Rig, salon: Salon) -> dict[str, int]:
    """The salon's counts, checked to be what a run then deletes."""
    counted = rig.world.counts(salon)
    rig.world.switch()
    await rig.clean(salon)
    assert rig.went(salon) == counted and rig.world.counts(salon) == {}
    return counted


async def test_a_message_two_chats_name_stays_until_the_last_of_them_goes(
    rig: Rig,
) -> None:
    world = rig.world
    salon = world.salon()
    customer = world.customer(salon)
    shared = world.message(salon, customer, days=500)
    old = world.bare_chat(salon, customer, days=500)
    world.event(salon, old, 1, days=500, sources=[shared])
    # Her newer chat took it again. (A lone value counts as a list, as in the app.)
    newer = world.bare_chat(salon, customer, days=340)
    world.event(salon, newer, 1, days=340, sources=shared)
    assert await cleaned(rig, salon) == {"chats": 1}
    assert world.count("public.channel_messages") == 1
    world.sql(
        "update public.conversations set created_at = created_at - interval '60 days';"
        "update public.conversation_events "
        "set created_at = created_at - interval '60 days'"
    )
    assert world.counts(salon) == {"chats": 1, "messages": 1, "contacts": 1}


async def test_one_new_part_keeps_the_whole_chat(rig: Rig) -> None:
    world = rig.world
    salon = world.salon()
    for table, column in (
        ("conversation_events", "created_at"),
        ("staff_replies", "created_at"),
        ("channel_messages", "created_at"),
    ):
        made = world.chat(salon, world.customer(salon), days=400)
        world.sql(
            f"update public.{table} set {column} = now() - interval '364 days' "
            f"where conversation_id = '{made}'"
        )
    booked = world.customer(salon)
    made = world.chat(salon, booked, days=400)
    world.booking(salon, customer=booked, chat=made, ended=360)
    assert world.counts(salon) == {}


async def test_an_appointment_outlives_its_chat_and_its_customer_stays_with_it(
    rig: Rig,
) -> None:
    world = rig.world
    salon = world.salon()
    customer = world.customer(salon)
    made = world.chat(salon, customer, days=420)
    booked = world.booking(salon, customer=customer, chat=made, ended=400)
    assert await cleaned(rig, salon) == {"chats": 1, "messages": 2}
    assert world.sql(
        "select id, conversation_id is null, contact_id from public.bookings"
    ) == [f"{booked}|t|{customer.id}"]
    # The chat she opens next lists it, with no chat to link to.
    now = world.chat(salon, customer, days=0.01)
    async with rig.member() as session:
        detail = await inbox_reads.read_detail(
            session, salon.business, now, list_limit=50, bookings_limit=50
        )
        assert [(b.id, b.conversation_id) for b in detail.bookings] == [(booked, None)]


async def test_a_booking_with_no_chat_is_another_chat_s_to_the_receptionist(
    rig: Rig,
) -> None:
    """Her later chat is told of it, and may move it only as one it did not make."""
    world = rig.world
    salon = world.salon()
    customer = world.customer(salon)
    chat_id = world.chat(salon, customer, days=0.01)
    world.booking(salon, customer=customer, chat=chat_id, ended=-3, provider="diary")
    world.sql("update public.bookings set conversation_id = null")
    async with rig.scope(salon.business) as session:
        found = await contact_bookings.upcoming_bookings(
            session, salon.business, chat_id, customer.id, datetime.now(UTC)
        )
        own = await session.execute(
            text(diary_change.OWN_SQL),
            {"business": salon.business, "conversation": chat_id},
        )
        assert len(found.rows) == 1
        assert [row.own for row in own] == [False]


async def test_a_waiting_chat_is_never_due_even_at_the_shortest_period(
    rig: Rig,
) -> None:
    """Who waits (handed off, not given back, active in the last day) by the app's own
    rule; the floor of 30 days is what keeps them."""
    world = rig.world
    salon = world.salon()
    customer = world.customer(salon)
    made = world.chat(salon, customer, days=400)
    world.sql("delete from public.conversation_resumes")
    world.message(salon, customer, days=0.5)
    world.event(salon, made, 3, days=0.5, turn=2, sources=[])
    async with rig.member() as session:
        waiting = await inbox_reads.count_waiting(session, salon.business)
    assert waiting.waiting == 1
    shortest = json.dumps(dict.fromkeys(DAYS, 30))
    (found,) = world.sql(
        f"select private.retention_counts('{salon.business}', '{shortest}')"
    )
    counts = json.loads(found)
    assert (counts["chats"], counts["contacts"]) == (0, 0)


async def test_a_customer_with_a_coming_appointment_or_a_block_stays(rig: Rig) -> None:
    world = rig.world
    salon = world.salon()
    blocked = world.customer(salon)
    world.block(salon, blocked, closed=False)
    coming = world.customer(salon)
    world.diary(salon, phone=coming.phone or "", ended=-10)  # in our diary only
    booked = world.customer(salon)
    world.booking(salon, phone=booked.phone, ended=100)  # by her number only
    unblocked = world.customer(salon)
    world.block(salon, unblocked, closed=True)
    world.sql(
        "insert into private.watch_pickups (business_id, contact_id, message_id, "
        f"attempts) values ('{salon.business}', '{unblocked.id}', "
        f"'{uuid.uuid4()}', 1)"
    )
    assert await cleaned(rig, salon) == {"contacts": 1}
    assert set(world.sql("select id from public.contacts")) == {
        str(c.id) for c in (blocked, coming, booked)
    }
    assert world.count("private.watch_pickups") == 0


async def test_a_moved_appointment_keeps_its_booking_until_the_new_time_is_old(
    rig: Rig,
) -> None:
    """The booking's row keeps the time first booked; the diary knows the new one."""
    world = rig.world
    salon = world.salon()
    world.booking(salon, ended=740, made=760, provider="diary")
    world.diary(salon, ended=700, made=760)
    assert world.counts(salon) == {}
    world.booking(salon, ended=740, made=750, provider="diary")  # another booking
    assert await cleaned(rig, salon) == {"appointments": 1}


async def test_a_booking_that_moved_here_from_google_stays_as_long_as_its_appointment(
    rig: Rig,
) -> None:
    """T354: made long before the move, and the link says which row it became."""
    world = rig.world
    salon = world.salon()
    booking = world.booking(salon, ended=740, made=900)
    world.same(salon, booking, world.diary(salon, ended=700, made=760))
    assert world.counts(salon) == {}


async def test_which_versions_stay(rig: Rig) -> None:
    world = rig.world
    salon = world.salon()  # version 1, 2000 days ago
    second, third, fourth, _, _ = [
        world.version(salon, n, days=1000 - 100 * n) for n in range(2, 7)
    ]
    world.snapshot(salon, days=2500, version=7)  # the log says nothing of it
    world.version(salon, 8, days=390)  # the highest: the next publish counts from it
    world.moved(salon, second, days=380, action="snapshot.rolled_back")
    world.go_live(salon, second)
    # 3 is pinned by a chat that stays, 4 by one that goes now, 1, 5 and 6 by none.
    customer = world.customer(salon)
    world.chat(salon, customer, days=10, snapshot=third)
    world.chat(salon, customer, days=500, snapshot=fourth)
    counted = await cleaned(rig, salon)
    assert counted["versions"] == 4
    assert world.sql("select version from public.snapshots order by 1") == [
        "2",
        "3",
        "7",
        "8",
    ]


async def test_a_version_that_was_live_twice_counts_from_the_last_time(
    rig: Rig,
) -> None:
    """Version 2 was replaced 800 days ago, came back, and was replaced last winter."""
    world = rig.world
    salon = world.salon()
    second = world.version(salon, 2, days=900)
    third = world.version(salon, 3, days=800)
    world.moved(salon, second, days=200, action="snapshot.rolled_back")
    world.moved(salon, third, days=100, action="snapshot.rolled_back")
    world.go_live(salon, third)
    assert await cleaned(rig, salon) == {"versions": 1}
    assert world.sql("select version from public.snapshots order by 1") == ["2", "3"]


@pytest.mark.parametrize(
    "other",
    [
        {"passed": (True, False)},
        {"unsafe": True},
        {"passed": (True,) * 9, "scenarios": 10},
        {"short": True},
    ],
    ids=["below the mark", "unsafe", "not finished", "short"],
)
async def test_what_a_short_test_builds_on_stays_with_its_chats(
    other: dict[str, Any], rig: Rig
) -> None:
    """Version 1 is the base: the full test of the newer version 2 is not one that
    opens the gate. The newest run is of a draft nobody published."""
    world = rig.world
    salon = world.salon()
    draft = world.snapshot(salon, days=700, content=HASH_LIVE)  # published as 1
    world.simulation(salon, draft, days=700)  # made again since
    base = world.simulation(salon, draft, days=600)
    old_prompt = world.simulation(salon, draft, days=590, prompt="p0")
    second = world.version(salon, 2, days=500)
    world.simulation(salon, second, days=450, **other)
    world.go_live(salon, world.version(salon, 3, days=400))
    newest = world.simulation(salon, world.snapshot(salon, days=300), days=300)
    assert world.counts(salon).get("versions") == (None if "short" in other else 1)
    await cleaned(rig, salon)
    kept = set(world.sql("select id from public.simulation_runs"))
    assert {str(base), str(old_prompt), str(newest)} <= kept
    assert len(kept) == (4 if "short" in other else 3)
    assert str(salon.live) in world.sql("select id from public.snapshots")
    assert (
        world.count(
            "public.simulation_results r join public.conversations c "
            "on c.id = r.conversation_id",
            f"r.run_id = '{base}'",
        )
        == 2
    )


async def test_a_version_replaced_by_a_recent_rollback_is_not_old(rig: Rig) -> None:
    """Version 2 was made 900 days ago and replaced last month: kept."""
    world = rig.world
    salon = world.salon()
    world.version(salon, 2, days=900)
    world.version(salon, 3, days=900.5)
    world.moved(salon, salon.live, days=30, action="snapshot.rolled_back")
    assert world.counts(salon) == {}


async def test_which_simulations_stay(rig: Rig) -> None:
    world = rig.world
    salon = world.salon()
    other = world.snapshot(salon, days=10)
    live = salon.live
    make = world.simulation
    gone = [make(salon, live, days=300 + n) for n in range(2)]
    gone.append(make(salon, live, days=295, short=True))
    # The newest that passed on the live content is older than one that failed: both.
    passed = make(salon, live, days=290)
    gone.append(make(salon, other, days=280, passed=(False, True)))
    failed = make(salon, other, days=270, passed=(False,))  # stalled with a failure
    gone.append(make(salon, other, days=260, passed=(True,)))  # stalled, none failed
    # Of its own kind, and of its own prompt version.
    short = make(salon, live, days=250, short=True)
    prompt = make(salon, live, days=240, prompt="p0")
    assert await cleaned(rig, salon) == {"simulations": len(gone)}
    assert set(world.sql("select id from public.simulation_runs")) == {
        str(run) for run in (passed, failed, short, prompt)
    }


async def test_an_older_run_waits_for_nothing_but_a_newer_one_waits_for_it(
    rig: Rig,
) -> None:
    """If a run that passed stayed while the newer one that failed went, a short test
    would be offered on it: a run is only old when everything before it is."""
    world = rig.world
    salon = world.salon()
    # Its last result came yesterday, in a test that stood still for months.
    world.simulation(salon, salon.live, days=300, passed=(True,), result_days=1)
    world.simulation(salon, salon.live, days=290, passed=(False, False))
    world.simulation(salon, salon.live, days=280)
    assert world.counts(salon) == {}


def test_the_short_mark_and_the_log_s_word_are_the_app_s(world: World) -> None:
    for function, words in (
        ("private.retention_simulations", [f"'{SHORT_MARK}'"]),
        (
            "private.retention_base",
            [
                f"'{SHORT_MARK}'",
                f"r.scenario_count * {round(simulation_service.MARK * 100)} ",
            ],
        ),
        ("private.erase_customer", [f"'{AuditAction.CUSTOMER_ERASED}'"]),
        (
            "private.retention_snapshots",
            [
                f"'{AuditAction.SNAPSHOT_PUBLISHED}'",
                f"'{AuditAction.SNAPSHOT_ROLLED_BACK}'",
            ],
        ),
    ):
        (body,) = world.sql(
            "select replace(prosrc, chr(10), ' ') from pg_proc "
            f"where oid = '{function}'::regproc"
        )
        for word in words:
            assert word in body


async def test_a_simulation_s_chat_with_no_result_is_practice(rig: Rig) -> None:
    """Its job died between the chat and the result."""
    world = rig.world
    salon = world.salon()
    world.bare_chat(salon, None, days=91, channel="simulation")
    world.bare_chat(salon, None, days=89, channel="simulation")
    assert await cleaned(rig, salon) == {"practice": 1}


async def test_an_approved_suggestion_of_a_fact_that_lives_stays(rig: Rig) -> None:
    world = rig.world
    salon = world.salon()
    live, gone = world.service(salon), uuid.uuid4()
    world.suggestion(salon, status="approved", decided=2000, entry=live)
    world.suggestion(salon, status="superseded", decided=2000, entry=live)
    # An entry that was deleted and put back by undo, a year ago.
    world.suggestion(salon, status="undone", decided=900, entry=live)
    # A deleted fact that was suggested again last week, and one still waiting.
    world.suggestion(salon, status="approved", decided=2000, entry=gone)
    world.suggestion(salon, status="proposed", decided=None, created=7, entry=gone)
    world.suggestion(salon, status="superseded", decided=2000)
    assert world.counts(salon) == {}


async def test_the_history_of_every_kind_of_fact_that_lives_stays(rig: Rig) -> None:
    world = rig.world
    salon = world.salon()
    facts = {
        "hours": ("business_hours (weekday, is_closed,", "6, true,"),
        "employee": ("employees (name,", "'Dana',"),
        "faq": ("faqs (question, answer,", "'Parking?', 'Yes',"),
        "policy": ("policies (topic, statement,", "'pets', 'No dogs',"),
    }
    for kind, (table, values) in facts.items():
        entry = uuid.uuid4()
        world.sql(
            f"insert into public.{table} id, business_id) values "
            f"({values} '{entry}', '{salon.business}')"
        )
        world.suggestion(
            salon, status="superseded", decided=900, entry=entry, kind=kind
        )
    assert world.counts(salon) == {}


async def test_an_old_suggestion_that_still_waits_stays_whatever_its_fact(
    rig: Rig,
) -> None:
    world = rig.world
    salon, gone = world.salon(), uuid.uuid4()
    world.suggestion(salon, status="approved", decided=900, entry=gone)
    waits = world.suggestion(
        salon, status="proposed", decided=None, created=800, entry=gone
    )
    assert await cleaned(rig, salon) == {"suggestions": 1}
    assert world.sql("select id from public.proposals") == [str(waits)]


async def test_a_kept_simulation_keeps_its_bookings_however_old(rig: Rig) -> None:
    world = rig.world
    salon = world.salon()
    world.simulation(salon, salon.live, days=800)
    assert await cleaned(rig, salon) == {}
    assert world.count("public.bookings", "simulated") == 2


async def test_a_member_cannot_make_a_young_file_old_or_say_it_is_gone(
    rig: Rig,
) -> None:
    """They may write what the app writes as them (reading a file again), and the day
    it was sent is not of it."""
    world = rig.world
    salon = world.salon()
    world.file(salon, days=10)
    table = "update public.knowledge_sources set"
    async with rig.member() as session:
        await session.execute(
            text(f"{table} finished_at = now() - interval '900 days'")
        )
    assert world.counts(salon) == {}
    for column, value in (
        ("file_deleted_at", "now()"),
        ("created_at", "now() - interval '900 days'"),
    ):
        with pytest.raises(DBAPIError) as refused:
            async with rig.member() as session:
                await session.execute(text(f"{table} {column} = {value}"))
        assert getattr(refused.value.orig, "sqlstate", None) == "42501", column
    may = world.sql(
        "select column_name from information_schema.column_privileges "
        "where table_name = 'knowledge_sources' and grantee = 'authenticated' "
        "and privilege_type = 'UPDATE' order by 1"
    )
    assert may == [
        "dropped_count",
        "failure_code",
        "finished_at",
        "known_count",
        "over_cap_count",
        "rejected_before_count",
        "started_at",
        "status",
        "suggested_count",
        "suggested_kinds",
        "updated_at",
    ]


async def test_only_an_uploaded_file_that_was_read_is_old(rig: Rig) -> None:
    world = rig.world
    salon = world.salon()
    for status in ("queued", "failed"):
        world.file(salon, days=500, status=status)
    world.file(salon, days=500, kind="website")
    read = world.file(salon, days=500)
    assert await cleaned(rig, salon) == {"files": 1}
    assert world.sql(
        "select id, file_deleted_at is not null, characters "
        "from public.knowledge_sources where file_deleted_at is not null"
    ) == [f"{read}|t|10"]


async def test_the_file_mark_looks_again_that_the_source_is_due(rig: Rig) -> None:
    world = rig.world
    world.switch()
    salon, other = world.salon(), world.salon()
    young, theirs = world.file(salon, days=10), world.file(other, days=500)
    async with rig.scope(salon.business) as session:
        for source in (young, theirs, uuid.uuid4()):
            assert not await retention_store.file_deleted(session, source, DAYS)
        assert await retention_store.files(session, DAYS, 10) == []
    assert world.count("public.knowledge_sources", "file_deleted_at is not null") == 0


# The queue's finished jobs, and who is due a look -------------------------------------


async def test_waiting_requests_that_are_over_go_with_the_switch_off(rig: Rig) -> None:
    """T394, criterion 10. Nothing else goes, and nothing of another salon."""
    world = rig.world
    salon, other = world.salon(), world.salon()
    cut = uuid.uuid4()

    def visited(
        of: Salon, number: int, status: str = "booked", **fields: Any
    ) -> uuid.UUID:
        """Written three days ago, by a number that was here yesterday for the cut."""
        phone = f"+97250111111{number}"
        ended = 1 + number / 20
        world.diary(of, ended=ended, phone=phone, service=cut, status=status)
        wait: dict[str, Any] = {"made": 3, "any_time": True, "service": cut}
        return world.waits(of, phone=phone, **{**wait, **fields})

    for one in (salon, other):
        world.waits(one, last=-1)
        visited(one, 1)
    kept = {
        world.waits(salon, last=0),  # its last day is today
        visited(salon, 2, any_time=False),  # chose days
        visited(salon, 3, service=uuid.uuid4()),  # waits for another treatment
        visited(salon, 4, made=0.5),  # written after the visit
        visited(salon, 5, status="cancelled"),
    }
    coming = {"phone": "+972502222222", "service": cut}
    world.diary(salon, ended=-3, **coming)  # type: ignore[arg-type]
    kept.add(world.waits(salon, made=3, any_time=True, **coming))  # type: ignore[arg-type]
    world.chat(salon, world.customer(salon), days=900)
    before = rows(world, other)

    def left(of: Salon) -> set[str]:
        return set(
            world.sql(
                "select id from public.diary_waitlist "
                f"where business_id = '{of.business}'"
            )
        )

    # One that is in use stays for another day, and nobody waits for it.
    with connection(world.database) as busy:
        busy.execute(
            "select from public.diary_waitlist where last_day < now() for update"
        )
        await rig.clean(salon)
    assert len(left(salon)) == len(kept) + 1
    await rig.clean(salon)
    assert left(salon) == {str(one) for one in kept}
    assert rows(world, other) == before
    assert world.count("public.conversations") == 1  # T384's switch is off
    world.switch()
    await rig.clean(other)
    assert left(other) == set()


# At any hour one of the two has another day than UTC.
@pytest.mark.parametrize("zone", ["Pacific/Kiritimati", "Etc/GMT+12"])
async def test_a_request_is_over_at_the_salon_s_midnight(zone: str, rig: Rig) -> None:
    salon = rig.world.salon()
    rig.world.sql(f"update public.businesses set time_zone = '{zone}'")
    rig.world.waits(salon, last=-1, zone=zone)
    stays = rig.world.waits(salon, last=0, zone=zone)
    await rig.clean(salon)
    assert rig.world.sql("select id from public.diary_waitlist") == [str(stays)]


async def test_a_time_zone_the_database_does_not_know_deletes_nothing_early(
    rig: Rig,
) -> None:
    salon = rig.world.salon()
    rig.world.waits(salon, last=-3)
    stays = rig.world.waits(salon, last=0)
    rig.world.sql("update public.businesses set time_zone = 'No/Where'")
    await rig.clean(salon)
    assert rig.world.sql("select id from public.diary_waitlist") == [str(stays)]


async def test_finished_jobs_go_by_their_last_event_and_no_other(rig: Rig) -> None:
    world = rig.world
    gone = [
        world.job(status=status, days=31)
        for status in ("succeeded", "failed", "cancelled", "aborted")
    ]
    world.job(status="succeeded", days=40, last=29)
    for status in ("todo", "doing", "aborting"):
        world.job(status=status, days=400)

    async def tidy() -> Any:
        async with rig.worker() as s, s.begin():
            return await retention_store.finished_jobs(s, DAYS, 3)

    look = await tidy()
    assert (look.mode, look.jobs, look.over) == ("count", 4, True)
    assert world.count("procrastinate.procrastinate_jobs") == 8
    assert await tidy() is None  # once a day
    world.switch()  # and at once after the switch
    first, second, third = [await tidy() for _ in range(3)]
    assert (first.mode, first.jobs, first.over) == ("delete", 3, False)
    assert (second.jobs, second.over, third) == (4, True, None)
    assert world.count("procrastinate.procrastinate_jobs") == 4
    assert (
        world.count(
            "procrastinate.procrastinate_events",
            f"job_id in ({', '.join(map(str, gone))})",
        )
        == 0
    )


async def test_a_salon_is_due_once_in_23_hours_and_after_the_switch_is_turned_on(
    rig: Rig,
) -> None:
    world = rig.world
    a, b = world.salon(), world.salon()
    due = "select business_id from private.retention_due(10)"
    assert set(world.sql(due)) == {str(a.business), str(b.business)}
    await rig.clean(a)
    assert world.sql(due) == [str(b.business)]
    world.sql(
        "update private.retention_runs "
        "set started_at = now() - interval '24 hours', "
        "finished_at = now() - interval '23 hours 1 minute'"
    )
    assert world.sql(due) == [str(b.business), str(a.business)]  # never looked at first
    await rig.clean(a)
    world.switch()
    assert str(a.business) in world.sql(due)
    await rig.clean(a)
    assert world.sql(due) == [str(b.business)]


@pytest.mark.parametrize("kind", [kind for kind, _ in STEPS])
async def test_nothing_goes_with_the_switch_off(kind: str, rig: Rig) -> None:
    salon = everything(rig.world) if kind == "chats" else rig.world.salon()
    with pytest.raises(DBAPIError) as refused:
        await rig.delete(salon, kind)
    assert getattr(refused.value.orig, "sqlstate", None) == "55000"
    assert set(KINDS) == {kind for kind, _ in STEPS} | {"files"}
