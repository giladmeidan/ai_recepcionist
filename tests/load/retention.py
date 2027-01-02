"""T384's criterion 5: while 300,000 old messages are deleted, a customer's message is
stored and the inbox opens as fast as without it, within 100 ms. Run by hand, once.

    uv run --all-packages python -m tests.load.retention [--chats N]

A throwaway database on the local stack (`make up`) holds one salon: N old chats
(10,000) of 30 messages from the customer and 10 answers each, and 500 customers of this
month. The worker's own job deletes what is due, run after run as the tick queues it,
while customers' messages are stored (`store_message`, in a job's scope, as the webhook
does) and the inbox is opened (`read_page`, signed in as the owner), one after the
other. The same is measured first with nothing else running. It ends 1 when the
criterion is missed."""

import argparse
import asyncio
import statistics
import sys
import time
import uuid
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any, cast

from aibos_api.core.db import create_engine, create_session_factory
from aibos_api.core.jobs.business import JobScope, business_scope
from aibos_api.core.jobs.port import JobContext
from aibos_api.core.retention_settings import RetentionSettings
from aibos_api.core.settings import load_settings
from aibos_api.core.storage import FakeStorage
from aibos_api.modules.channels.inbox_reads import read_page
from aibos_api.modules.channels.store import store_message
from aibos_api.modules.channels.updates import InboundMessage
from aibos_api.modules.identity.service import UserContext, user_session_scope
from aibos_workers import retention
from aibos_workers.retention import CleanPayload, handle_retention_clean

from tests.integration.conftest import run_admin_sql
from tests.integration.test_businesses import settings_for, worker_engine
from tests.support.retention_world import Salon, World
from tests.support.throwaway_db import throwaway_database_with_principal

PER_CHAT, TURNS, RECENT = 30, 10, 500
ALLOWED = 0.100
PAUSE = 0.05  # between two measurements: a busy salon, not a flood
QUIET_ROUNDS = 150
# `n` chats of `days` days ago and more, each of its own customer, set by set.
SEED = """
create temp table seeded as
  select gen_random_uuid() as chat, gen_random_uuid() as contact, n,
         now() - interval '{days} days' - n * interval '{apart}' as at
  from generate_series(1, {chats}) n;
insert into public.contacts (id, business_id, phone, phone_verified, created_at)
  select contact, '{b}', '+97250' || lpad(({first} + n)::text, 7, '0'), true, at
  from seeded;
insert into public.contact_identities
    (business_id, channel, provider_user_id, contact_id, created_at)
  select '{b}', 'whatsapp', 'IL.' || contact, contact, at from seeded;
insert into public.conversations
    (id, business_id, snapshot_id, channel, contact_id, created_at)
  select chat, '{b}', '{live}', 'whatsapp', contact, at from seeded;
insert into public.channel_messages (business_id, connection_id, contact_id, direction,
    provider_message_id, kind, handled_as, body, provider_timestamp, received_at,
    created_at)
  select '{b}', '{connection}', contact, 'inbound', 'w.' || chat || '.' || m, 'text',
         'turn', repeat('hello ', 8) || m, at, at + m * interval '1 second', at
  from seeded, generate_series(1, {per_chat}) m;
insert into public.channel_messages (business_id, connection_id, contact_id,
    conversation_id, direction, kind, delivery_status, turn, part, received_at,
    created_at)
  select '{b}', '{connection}', contact, chat, 'outbound', 'text', 'read', t, 1, at, at
  from seeded, generate_series(1, {turns}) t;
insert into public.conversation_events (business_id, conversation_id, seq, turn, kind,
    payload, message_key, created_at)
  select '{b}'::uuid, chat, t * 2 - 1, t, 'customer_message',
         jsonb_build_object('text', repeat('hello ', 24), 'sources', (
           select jsonb_agg('w.' || chat || '.' || m)
           from generate_series((t - 1) * {each} + 1, t * {each}) m)),
         gen_random_uuid(), at
  from seeded, generate_series(1, {turns}) t
  union all
  select '{b}'::uuid, chat, t * 2, t, 'reply',
         '{{"outcome": "answered", "parts": [], "facts": []}}'::jsonb, null, at
  from seeded, generate_series(1, {turns}) t;
insert into public.tool_invocations (business_id, conversation_id, turn, status,
    error_code, created_at)
  select '{b}', chat, t, 'refused', 'x', at
  from seeded, generate_series(1, 3) t;
insert into public.llm_calls (business_id, conversation_id, provider, requested_model,
    prompt_version, purpose, input_tokens, output_tokens, cache_read_tokens,
    cache_creation_tokens, cost_usd, latency_ms, outcome, created_at)
  select '{b}', chat, 'anthropic', 'claude-haiku-5-5', 'p1', 'reply', 1, 1, 0, 0, 0.001,
         1, 'success', at
  from seeded, generate_series(1, {turns}) t;
drop table seeded
"""


def say(line: str) -> None:
    print(line, flush=True)


def seed(world: World, salon: Salon, *, chats: int, days: int, apart: str) -> None:
    world.sql(
        SEED.format(
            b=salon.business,
            live=salon.live,
            connection=salon.connection,
            chats=chats,
            days=days,
            apart=apart,
            first=0 if days > 100 else 5_000_000,
            per_chat=PER_CHAT,
            turns=TURNS,
            each=PER_CHAT // TURNS,
        )
    )


class Times:
    """What each of the two took, in seconds."""

    def __init__(self) -> None:
        self.stored: list[float] = []
        self.opened: list[float] = []

    def print(self, when: str) -> None:
        for what, times in (("stored", self.stored), ("opened", self.opened)):
            say(f"  {when:<8} {what}: {len(times):>4} times, " + figures(times))


def p95(times: list[float]) -> float:
    return statistics.quantiles(times, n=20)[-1]


def figures(times: list[float]) -> str:
    return (
        f"median {statistics.median(times) * 1000:6.1f} ms, "
        f"95% under {p95(times) * 1000:6.1f} ms, slowest {max(times) * 1000:6.1f} ms"
    )


async def timed(into: list[float], work: Callable[[], Awaitable[object]]) -> None:
    started = time.perf_counter()
    await work()
    into.append(time.perf_counter() - started)
    await asyncio.sleep(PAUSE)


class Salons:
    def __init__(self, world: World, salon: Salon, scope: JobScope, api: Any) -> None:
        self.world, self.salon, self.scope, self.api = world, salon, scope, api
        self.users = world.sql(
            "select provider_user_id from public.contact_identities "
            "where created_at > now() - interval '60 days' order by 1"
        )
        self.written = 0

    async def store(self) -> None:
        """A customer of this month writes."""
        self.written += 1
        async with self.scope(self.salon.business) as session:
            assert await store_message(
                session,
                self.salon.business,
                self.salon.connection,
                InboundMessage(
                    provider_message_id=f"new.{uuid.uuid4().hex}",
                    user_id=self.users[self.written % len(self.users)],
                    phone=None,
                    at=datetime.now(UTC),
                    kind="text",
                    handled_as="turn",
                    body="hello",
                ),
            )

    async def open(self) -> None:
        async with user_session_scope(
            self.api, UserContext(user_id=self.world.owner)
        ) as session:
            page = await read_page(session, self.salon.business, page_size=30)
            assert len(page.rows) == 30

    async def measure(self, times: Times, until: Callable[[], bool]) -> None:
        while not until():
            await timed(times.stored, self.store)
            await timed(times.opened, self.open)

    async def clean(self) -> tuple[int, float]:
        """The job, again and again, until nothing is due: how many runs, and how
        long."""
        context = cast(
            JobContext,
            SimpleNamespace(
                business_id=self.salon.business,
                side_transaction=lambda: self.scope.side(self.salon.business),
            ),
        )
        started, runs = time.perf_counter(), 0
        while not runs or self.world.count(
            "private.retention_runs", "finished_at is null"
        ):
            await handle_retention_clean(context, CleanPayload(), storage=FakeStorage)
            runs += 1
        return runs, time.perf_counter() - started


@asynccontextmanager
async def made(world: World, principal: Any) -> Any:
    settings = load_settings()
    worker = worker_engine(settings, world.database, principal)
    api = create_engine(settings_for(settings, world.database))
    try:
        yield (
            business_scope(worker, job_role=principal.role),
            create_session_factory(api),
        )
    finally:
        await worker.dispose()
        await api.dispose()


async def run(world: World, principal: Any, chats: int) -> bool:
    started = time.perf_counter()
    salon = world.salon()
    seed(world, salon, chats=chats, days=400, apart="10 minutes")
    seed(world, salon, chats=RECENT, days=1, apart="1 hour")
    world.sql("vacuum analyze")
    old = "direction = 'inbound' and received_at < now() - interval '365 days'"
    say(
        f"{world.count('public.channel_messages', old):,} old messages from customers "
        f"in {chats:,} chats, and {RECENT} customers of this month; made in "
        f"{time.perf_counter() - started:.0f} s"
    )
    retention.configure(RetentionSettings())
    async with made(world, principal) as (scope, api):
        salons = Salons(world, salon, scope, api)
        quiet, beside = Times(), Times()
        await salons.measure(Times(), lambda: salons.written >= 10)  # warm
        await salons.measure(quiet, lambda: len(quiet.stored) >= QUIET_ROUNDS)
        quiet.print("without")
        world.switch()
        cleaning = asyncio.ensure_future(salons.clean())
        await salons.measure(beside, cleaning.done)
        runs, seconds = await cleaning
    beside.print("during")
    left = world.count("public.channel_messages", old)
    (counts,) = world.sql("select counts from private.retention_runs")
    say(f"deleted in {seconds:.0f} s, {runs} runs of the job: {counts}; {left} left")
    held = left == 0
    for what, without, during in (
        ("a message stored", quiet.stored, beside.stored),
        ("the inbox opened", quiet.opened, beside.opened),
    ):
        for figure in (statistics.median, p95):
            slower = figure(during) - figure(without)
            held = held and slower <= ALLOWED
            say(
                f"  {'held  ' if slower <= ALLOWED else 'MISSED'} {what}, "
                f"{'median' if figure is statistics.median else '95%'}: "
                f"{slower * 1000:+.1f} ms (100 allowed)"
            )
    return held


def main() -> int:
    parser = argparse.ArgumentParser(prog="tests.load.retention")
    parser.add_argument("--chats", type=int, default=10_000)
    args = parser.parse_args()
    owner = uuid.UUID(run_admin_sql("select gen_random_uuid()")[0])
    with throwaway_database_with_principal("t384l_", auth_user_ids=[owner]) as (
        name,
        principal,
    ):
        held = asyncio.run(run(World(name, owner), principal, args.chats))
    return 0 if held else 1


if __name__ == "__main__":
    sys.exit(main())
