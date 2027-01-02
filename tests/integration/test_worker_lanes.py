"""The worker's lanes (T379): the two enqueue functions that write a job's lane,
priority and place, what the adapter asks them for, and what processes that serve the
lanes then do: who waits for whom, who runs at once, and what a killed or an older one
leaves behind.

The database cases run on a throwaway database with every migration applied, so the
real grants file is what gives each role its EXECUTE. The functions' cases are rolled
back. The lanes' run the worker's own `_run`, one or two of them in this process, on
WhatsApp's real turn with a scripted model and the fake messaging port; the kills and
the stops need a process of their own. Nothing is timed: a job is held until the test
has looked, and a wait has an end.
"""

import asyncio
import gc
import json
import logging
import os
import re
import secrets
import signal
import subprocess
import sys
import uuid
from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import procrastinate
import psycopg
import pytest
from aibos_api.core.db import create_engine, create_session_factory, session_scope
from aibos_api.core.jobs.business import JobScope, apply_job_business, business_scope
from aibos_api.core.jobs.port import (
    LANE_PRIORITIES,
    MAX_PLACES,
    Binding,
    JobContext,
    JobDefinition,
    Lane,
)
from aibos_api.core.jobs.procrastinate_adapter import ProcrastinateJobQueue
from aibos_api.core.settings import load_settings
from aibos_api.core.storage import FakeStorage, StoragePort
from aibos_api.core.storage_s3 import S3Storage
from aibos_api.modules.billing.jobs import SAVE_CARD, SaveCardPayload
from aibos_api.modules.channels.fake import FakeMessaging
from aibos_api.modules.channels.jobs import (
    WHATSAPP_TURN,
    WhatsappTurnPayload,
    turn_lock_name,
)
from aibos_api.modules.integrations.calendar_port import (
    CalendarCapabilities,
    CalendarEvent,
)
from aibos_api.modules.integrations.calendars import same_calendar_for_all
from aibos_api.modules.integrations.fake_calendar import FakeCalendar
from aibos_api.modules.llm import (
    Budget,
    LLMRequest,
    PlatformCapReached,
    PlatformSpendGate,
    ToolCall,
    ToolResultBlock,
    Usage,
    build_platform_gate,
    scripted_reply,
)
from aibos_api.modules.llm.runner import CallRunner
from aibos_api.modules.receptionist import whatsapp_texts as texts
from aibos_api.modules.receptionist.loop import MAX_MODEL_CALLS
from aibos_api.modules.sources import extract as sources_extract
from aibos_api.modules.sources.jobs import EXTRACT, ExtractPayload
from aibos_api.modules.sources.parse_process import ReadingProcess
from aibos_workers import extract, lanes, whatsapp
from aibos_workers.billing import (
    ClosePayload,
    CollectPayload,
)
from aibos_workers.calendar_reconcile import CALENDAR_RECONCILE
from aibos_workers.retention import CleanPayload
from aibos_workers.sample import PING, PingPayload
from aibos_workers.simulation import SIMULATION_SCENARIO
from aibos_workers.worker import Options, _run
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.conftest import REPO_ROOT
from tests.integration.test_booking_tools import publish
from tests.integration.test_businesses import (
    AuthUsers,
    Seed,
    Target,
    seed,
    settings_for,
)
from tests.integration.test_queue_schema import (
    GOOD_PAYLOAD,
    GOOD_TASK,
    PLANT_SQL,
    PLANTED,
    REFUSALS,
    set_job_business_sql,
)
from tests.integration.test_receptionist_turn import Model, answer, asking
from tests.integration.test_whatsapp_turn import LIMITS
from tests.integration.test_worker_process import Child, db_password
from tests.support.booking_world import HAIRCUT, MONDAY_MORNING, NO_RULE, TUESDAY, at
from tests.support.slow_server import IN_THE_BODY, slow_server
from tests.support.throwaway_db import (
    JobPrincipal,
    login_connection,
    psql,
    throwaway_database_with_principal,
)

pytestmark = pytest.mark.anyio

BUSINESS = uuid.UUID("44444444-4444-4444-8444-444444444444")
OTHER = uuid.UUID("55555555-5555-4555-8555-555555555555")
PLAIN, ONCE = "aibos_enqueue_v3", "aibos_enqueue_v4"
CALLS = {
    PLAIN: (
        "select procrastinate.aibos_enqueue_v3(%(task)s, %(payload)s::jsonb, "
        "%(lane)s, %(priority)s, %(place)s)"
    ),
    ONCE: (
        "select procrastinate.aibos_enqueue_v4(%(task)s, %(payload)s::jsonb, "
        "%(lane)s, %(priority)s, %(place)s, %(lock)s, %(delay)s)"
    ),
}
GOOD: dict[str, Any] = {
    "task": GOOD_TASK,
    "payload": GOOD_PAYLOAD,
    "lane": "background",
    "priority": 20,
    "place": 0,
    "lock": "contact:1",
    "delay": 0.0,
}
ROW = (
    "select queue_name, priority, lock, lock_mode::text, queueing_lock, "
    "status::text, args, extract(epoch from scheduled_at - now())::float8 "
    "from procrastinate.procrastinate_jobs where id = %s"
)


@pytest.fixture(scope="module")
def principal_db(auth_users: AuthUsers) -> Iterator[tuple[str, JobPrincipal]]:
    with throwaway_database_with_principal(
        "t379_", auth_user_ids=[user.id for user in auth_users]
    ) as (name, principal):
        assert principal is not None
        yield name, principal


@pytest.fixture
def worker(
    principal_db: tuple[str, JobPrincipal],
) -> Iterator[psycopg.Connection[Any]]:
    """The worker's login; it becomes the job role to enqueue and the queue role to
    look."""
    with login_connection(*principal_db) as connection:
        yield connection
        connection.rollback()


@pytest.fixture
def api(principal_db: tuple[str, JobPrincipal]) -> Iterator[psycopg.Connection[Any]]:
    with login_connection(*principal_db, api=True) as connection:
        yield connection
        connection.rollback()


def as_job(
    connection: psycopg.Connection[Any],
    principal: JobPrincipal,
    business: uuid.UUID = BUSINESS,
) -> None:
    """The open transaction, as a job of `business`."""
    connection.execute(set_job_business_sql(str(business), CURRENT))
    connection.execute(f"set local role {principal.role}")


CURRENT = "pg_current_xact_id()::text"


def call(connection: psycopg.Connection[Any], function: str, **over: Any) -> int | None:
    row = connection.execute(CALLS[function], {**GOOD, **over}).fetchone()
    assert row is not None
    return None if row[0] is None else int(row[0])


def queued(
    connection: psycopg.Connection[Any], principal: JobPrincipal, job: int | None
) -> tuple[Any, ...]:
    connection.execute("reset role")
    connection.execute(f"set local role {principal.queue_role}")
    row = connection.execute(ROW, (job,)).fetchone()
    assert row is not None
    return tuple(row)


# What a call may write ----------------------------------------------------------------

EDGES = [
    (lane.value, priority, place)
    for lane, priorities in LANE_PRIORITIES.items()
    for priority in sorted(priorities)
    for place in ((0, MAX_PLACES - 1) if lane is Lane.CUSTOMERS else (0,))
]


def test_the_lists_are_the_ones_of_the_design() -> None:
    assert EDGES == [
        ("customers", 40, 0),
        ("customers", 40, 7),
        ("background", 0, 0),
        ("background", 10, 0),
        ("background", 20, 0),
        ("background", 30, 0),
    ]


@pytest.mark.parametrize("function", [PLAIN, ONCE])
@pytest.mark.parametrize(("lane", "priority", "place"), EDGES)
def test_a_job_is_written_in_its_lane_with_its_priority_and_the_business_s_lock(
    worker: psycopg.Connection[Any],
    principal_db: tuple[str, JobPrincipal],
    function: str,
    lane: str,
    priority: int,
    place: int,
) -> None:
    principal = principal_db[1]
    as_job(worker, principal)
    job = call(
        worker, function, lane=lane, priority=priority, place=place, delay=86400.0
    )
    row = queued(worker, principal, job)
    once = function == ONCE
    assert row == (
        lane,
        priority,
        f"{BUSINESS}:{lane}:{place}",
        "mutex",
        f"{BUSINESS}:contact:1" if once else None,
        "todo",
        {"business_id": str(BUSINESS), "payload": json.loads(GOOD_PAYLOAD)},
        86400.0 if once else None,
    )


@pytest.mark.parametrize("function", [PLAIN, ONCE])
@pytest.mark.parametrize(
    "over",
    [
        {"lane": "default"},
        {"lane": "Customers", "priority": 40},
        {"lane": "customers ", "priority": 40},
        {"lane": ""},
        {"lane": None},
        {"priority": None},
        {"place": None},
        {"priority": 40},  # a customer's priority in the background lane
        {"priority": 5},
        {"priority": -10},
        {"priority": 31},
        {"place": 1},
        {"place": -1},
        {"lane": "customers", "priority": 30},
        {"lane": "customers", "priority": 41},
        {"lane": "customers", "priority": 40, "place": 8},
        {"lane": "customers", "priority": 40, "place": -1},
    ],
    ids=str,
)
def test_a_lane_priority_or_place_off_the_lists_is_refused(
    worker: psycopg.Connection[Any],
    principal_db: tuple[str, JobPrincipal],
    function: str,
    over: dict[str, Any],
) -> None:
    as_job(worker, principal_db[1])
    with pytest.raises(psycopg.Error) as raised:
        call(worker, function, **over)
    assert_the_fixed_refusal(raised.value)


def assert_the_fixed_refusal(error: psycopg.Error) -> None:
    """One text for everything, and nothing of what was passed."""
    assert error.sqlstate == "22023"
    assert error.diag.message_primary == "job rejected"
    assert error.diag.message_detail is None and error.diag.message_hint is None
    for said in (str(BUSINESS), json.loads(GOOD_PAYLOAD)["note"], "contact:1"):
        assert said not in str(error)


@pytest.mark.parametrize("function", [PLAIN, ONCE])
@pytest.mark.parametrize(
    ("setting", "task", "payload"),
    [pytest.param(c, t, p, id=name) for name, c, t, p in REFUSALS]
    + [
        pytest.param(
            (str(BUSINESS), CURRENT), "procrastinate.x", "{}", id="the library's name"
        )
    ],
)
def test_the_first_version_s_refusals_hold(
    worker: psycopg.Connection[Any],
    principal_db: tuple[str, JobPrincipal],
    function: str,
    setting: tuple[str | None, str | None] | None,
    task: str | None,
    payload: str | None,
) -> None:
    """No marker, a stale one, a business that is not an id, a bad name or payload."""
    if setting is not None:
        worker.execute(set_job_business_sql(*setting))
    worker.execute(f"set local role {principal_db[1].role}")
    with pytest.raises(psycopg.Error) as raised:
        call(worker, function, task=task, payload=payload)
    assert_the_fixed_refusal(raised.value)


@pytest.mark.parametrize(
    "over",
    [
        {"lock": None},
        {"lock": ""},
        {"lock": "x" * 129},
        {"delay": None},
        {"delay": -0.5},
        {"delay": 86400.5},
        {"delay": float("nan")},
    ],
    ids=["lock null", "lock empty", "lock long", "null", "negative", "long", "nan"],
)
def test_a_bad_queueing_lock_or_delay_is_refused(
    worker: psycopg.Connection[Any],
    principal_db: tuple[str, JobPrincipal],
    over: dict[str, Any],
) -> None:
    as_job(worker, principal_db[1])
    with pytest.raises(psycopg.Error) as raised:
        call(worker, ONCE, **over)
    assert_the_fixed_refusal(raised.value)


@pytest.mark.parametrize("function", [PLAIN, ONCE])
def test_no_argument_names_another_business(
    worker: psycopg.Connection[Any],
    principal_db: tuple[str, JobPrincipal],
    function: str,
) -> None:
    """Another business's id wherever a caller can write one: the job, its lock and its
    queueing lock are still the transaction's own business's."""
    principal = principal_db[1]
    as_job(worker, principal)
    job = call(
        worker,
        function,
        payload=json.dumps({"business_id": str(OTHER)}),
        lock=f"{OTHER}:contact:1",
    )
    row = queued(worker, principal, job)
    assert row[2] == f"{BUSINESS}:background:0"
    assert row[4] == (f"{BUSINESS}:{OTHER}:contact:1" if function == ONCE else None)
    assert row[6]["business_id"] == str(BUSINESS)


def test_one_job_waits_for_a_queueing_lock_whichever_version_queued_it(
    worker: psycopg.Connection[Any], principal_db: tuple[str, JobPrincipal]
) -> None:
    """Old and new code side by side join the same waiting job."""
    principal = principal_db[1]
    old = (
        "select procrastinate.aibos_enqueue_v2(%(task)s, %(payload)s::jsonb, "
        "%(lock)s, %(delay)s)"
    )
    as_job(worker, principal)
    assert worker.execute(old, GOOD).fetchone() != (None,)
    assert call(worker, ONCE) is None
    assert call(worker, ONCE, lock="contact:2") is not None
    assert worker.execute(old, {**GOOD, "lock": "contact:2"}).fetchone() == (None,)
    count = "select count(*) from procrastinate.procrastinate_jobs"
    worker.execute("reset role")
    worker.execute(f"set local role {principal.queue_role}")
    assert worker.execute(count).fetchone() == (2,)


# Who may call them --------------------------------------------------------------------


def test_the_functions_shape_and_their_callers(
    principal_db: tuple[str, JobPrincipal],
) -> None:
    """Definer, owned by postgres, empty search path, no business and no lock argument;
    the plain one for the API's login and the job role, the other for the job role."""
    database, principal = principal_db
    found = psql(
        database,
        "select p.proname, p.prosecdef, pg_get_userbyid(p.proowner), "
        "p.proconfig::text, pg_get_function_identity_arguments(p.oid), "
        "(select string_agg(a.grantee::regrole::text || '=' || a.privilege_type, ',' "
        "order by a.grantee::regrole::text) from aclexplode(p.proacl) a "
        "where a.grantee <> p.proowner) "
        "from pg_proc p where p.pronamespace = 'procrastinate'::regnamespace "
        "and p.proname in ('aibos_enqueue_v3', 'aibos_enqueue_v4') order by 1",
    )
    common = 't|postgres|{"search_path=\\"\\""}|'
    arguments = "task_name text, payload jsonb, lane text, priority integer, place inte"
    both = ",".join(
        sorted([f"{principal.api_login}=EXECUTE", f"{principal.role}=EXECUTE"])
    )
    assert found == [
        f"{PLAIN}|{common}{arguments}ger|{both}",
        (
            f"{ONCE}|{common}{arguments}ger, queueing_lock text, "
            f"delay_seconds double precision|{principal.role}=EXECUTE"
        ),
    ]


def test_the_api_s_login_calls_the_plain_one_only(api: psycopg.Connection[Any]) -> None:
    api.execute(set_job_business_sql(str(BUSINESS), CURRENT))
    assert call(api, PLAIN) is not None
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        call(api, ONCE)


@pytest.mark.parametrize("function", [PLAIN, ONCE])
@pytest.mark.parametrize("who", ["worker", "queue", "authenticated"])
def test_nobody_else_may_call_them(
    worker: psycopg.Connection[Any],
    api: psycopg.Connection[Any],
    principal_db: tuple[str, JobPrincipal],
    function: str,
    who: str,
) -> None:
    """The worker's login as itself, the queue role, a signed-in user: each with the
    job's business and its right marker set."""
    connection = api if who == "authenticated" else worker
    connection.execute(set_job_business_sql(str(BUSINESS), CURRENT))
    if who == "queue":
        connection.execute(f"set local role {principal_db[1].queue_role}")
    if who == "authenticated":
        connection.execute("set local role authenticated")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        call(connection, function)


@pytest.mark.parametrize("function", [PLAIN, ONCE])
def test_a_type_or_cast_planted_in_pg_temp_never_runs_inside_them(
    worker: psycopg.Connection[Any],
    principal_db: tuple[str, JobPrincipal],
    function: str,
) -> None:
    """C1 of T019, for the two functions: the caller plants `pg_temp.uuid` and
    `pg_temp.text` with casts of its own."""
    role = principal_db[1].role
    read = f"select pg_catalog.current_setting('{PLANTED}', true)"
    as_job(worker, principal_db[1])
    for statement in PLANT_SQL:
        worker.execute(statement)
    # Control: the plant works in this session, as this caller.
    worker.execute("select 'x'::pg_catalog.text::pg_temp.uuid")
    assert worker.execute(read).fetchone() == (role,)
    worker.execute(f"select pg_catalog.set_config('{PLANTED}', '', true)")
    sql = CALLS[function].replace("::jsonb", "::pg_catalog.jsonb")
    row = worker.execute(sql, GOOD).fetchone()
    assert row is not None and isinstance(row[0], int)
    assert worker.execute(read).fetchone() in ((None,), ("",))


# The adapter -------------------------------------------------------------------------


async def test_the_queue_puts_each_job_in_its_lane_and_one_worker_runs_them_all(
    principal_db: tuple[str, JobPrincipal],
) -> None:
    """Call sites name no lane: the definition does. And a worker that names no queue,
    as every worker did before T379, still takes every lane's jobs and those queued by
    the older functions (`default`), the highest priority first."""
    database, principal = principal_db
    settings = settings_for(load_settings(), database)
    definitions = [PING, SAVE_CARD, WHATSAPP_TURN]
    queue = ProcrastinateJobQueue(
        settings, definitions, queue_role=principal.queue_role, login="worker"
    )
    contact = uuid.UUID(int=5)
    ran: list[str] = []

    async def handle(context: JobContext, payload: object) -> None:
        ran.append(context.job_name)

    engine = create_engine(settings, login="worker")
    try:
        async with session_scope(create_session_factory(engine)) as session:
            await apply_job_business(session, BUSINESS)
            await session.execute(text(f"set local role {principal.role}"))
            await session.execute(
                text(
                    "select procrastinate.aibos_enqueue_v1('sample.ping', "
                    "cast(:payload as jsonb))"
                ),
                {"payload": '{"note": "old"}'},
            )
            await queue.enqueue(
                session, PING, business_id=BUSINESS, payload=PingPayload(note="new")
            )
            await queue.enqueue(
                session,
                SAVE_CARD,
                business_id=BUSINESS,
                payload=SaveCardPayload(
                    attempt_id=OTHER, reference="r", started_at=datetime.now(UTC)
                ),
            )
            await queue.enqueue_once(
                session,
                WHATSAPP_TURN,
                business_id=BUSINESS,
                payload=WhatsappTurnPayload(contact_id=contact, connection_id=OTHER),
                queueing_lock="whatsapp_turn:x",
            )
        assert psql(
            database,
            "select queue_name, task_name, priority, lock, lock_mode, queueing_lock "
            "from procrastinate.procrastinate_jobs order by id",
        ) == [
            "default|sample.ping|0||ordered|",
            f"background|sample.ping|10|{BUSINESS}:background:0|mutex|",
            f"background|billing.save_card|30|{BUSINESS}:background:0|mutex|",
            (
                f"customers|channels.whatsapp_turn|40|{BUSINESS}:customers:2|mutex|"
                f"{BUSINESS}:whatsapp_turn:x"
            ),
        ]
        await queue.run_worker(
            [Binding(definition, handle) for definition in definitions],
            business_scope(engine, job_role=principal.role),
            wait=False,
        )
    finally:
        await queue.close()
        await engine.dispose()
    assert ran == [
        "channels.whatsapp_turn",
        "billing.save_card",
        "sample.ping",
        "sample.ping",
    ]
    assert psql(
        database,
        "select distinct status from procrastinate.procrastinate_jobs",
    ) == ["succeeded"]
    psql(database, "delete from procrastinate.procrastinate_jobs")


# The lanes at work --------------------------------------------------------------------

FIRST_CUSTOMER = uuid.UUID("a0000000-0000-4000-8000-000000000000").int
WAIT_SECONDS = 20.0
# Every limit of one contact far away: these tests are about the queue.
WIDE = replace(
    LIMITS,
    contact_spend_share=Decimal(1),
    parts_per_day=1000,
    replies_per_day=1000,
    turns_per_window=100,
)


LETTERS = "אבגדהוזחטיכלמנסעפצקר"
WORD = re.compile(f"סימן[{LETTERS}]{{2}}")


class Customer:
    """One customer of one salon, with the ids a turn's payload holds."""

    def __init__(self, number: int, business: uuid.UUID, connection: uuid.UUID) -> None:
        # Ids in a row, so the customers of one salon are spread over all its places.
        self.contact = uuid.UUID(int=FIRST_CUSTOMER + number)
        self.business, self.connection = business, connection
        self.number, self.address = number, f"IL.{number}"
        # A word nobody else writes, so an answer that reached another one is seen.
        self.word = f"סימן{LETTERS[number // 20]}{LETTERS[number % 20]}"

    @property
    def payload(self) -> WhatsappTurnPayload:
        return WhatsappTurnPayload(
            contact_id=self.contact, connection_id=self.connection
        )


class Town:
    """The throwaway database with salons on WhatsApp, and the worker processes that
    serve them: `serve` is one process of a lane (the worker's own `_run`)."""

    customer: Callable[[int, uuid.UUID, uuid.UUID], Customer] = Customer

    def __init__(
        self,
        database: str,
        principal: JobPrincipal,
        owner: uuid.UUID,
        engine: AsyncEngine,
    ) -> None:
        self.database, self.principal, self.owner = database, principal, owner
        self.settings = settings_for(load_settings(), database)
        self.target = Target("throwaway", database, self.settings)
        self.scope: JobScope = business_scope(engine, job_role=principal.role)
        self.queue = ProcrastinateJobQueue(
            self.settings, [b.definition for b in lanes.HANDLERS]
        )
        self.messaging = FakeMessaging()
        self.written = 0

    def sql(self, statement: str) -> list[str]:
        return psql(self.database, statement)

    def salons(self, *customers: int) -> list[list[Customer]]:
        """A salon for each number, each with that many customers."""
        made: list[list[Customer]] = []
        number = 0
        businesses = seed(
            self.target, *(Seed(self.owner, f"S{n}") for n in range(len(customers)))
        )
        for business, count in zip(businesses, customers, strict=True):
            publish(self.target, business, self.owner)
            (connection,) = self.sql(
                "insert into public.channel_connections (business_id, channel, "
                f"provider, provider_account_id) values ('{business}', 'whatsapp', "
                f"'whatsapp_cloud', 'sim.{len(made)}') returning id"
            )
            them = [
                self.customer(number + n, business, uuid.UUID(connection))
                for n in range(count)
            ]
            number += count
            self.sql(
                "insert into public.contacts (id, business_id, phone, phone_verified) "
                "values "
                + ", ".join(
                    f"('{c.contact}', '{business}', '+97250{c.number:07d}', true)"
                    for c in them
                )
                + "; insert into public.contact_identities (business_id, channel, "
                "provider_user_id, contact_id) values "
                + ", ".join(
                    f"('{business}', 'whatsapp', '{c.address}', '{c.contact}')"
                    for c in them
                )
            )
            made.append(them)
        return made

    async def write(
        self,
        customers: Sequence[Customer],
        said: str,
        since: datetime = MONDAY_MORNING - timedelta(hours=1),
    ) -> None:
        """Each of them writes, `{word}` being her own, and the webhook's job waits for
        her turn. `since` is on the clock of the worker that answers."""
        rows = []
        for customer in customers:
            self.written += 1
            sent = since + timedelta(seconds=self.written)
            rows.append(
                f"('{customer.business}', '{customer.connection}', "
                f"'{customer.contact}', 'inbound', 'wamid.in.{self.written}', 'text', "
                f"'turn', $b${said.format(word=customer.word)}$b$, "
                f"'{sent.isoformat()}', now())"
            )
        self.sql(
            "insert into public.channel_messages (business_id, connection_id, "
            "contact_id, direction, provider_message_id, kind, handled_as, body, "
            f"provider_timestamp, received_at) values {', '.join(rows)}"
        )
        for customer in customers:
            await self.wake(customer)

    async def wake(self, customer: Customer, delay: float = 0.0) -> None:
        async with self.scope(customer.business) as session:
            await self.queue.enqueue_once(
                session,
                WHATSAPP_TURN,
                business_id=customer.business,
                payload=customer.payload,
                queueing_lock=turn_lock_name(customer.contact),
                delay_seconds=delay,
            )

    async def add(
        self, job: JobDefinition[Any], payload: Any, business: uuid.UUID
    ) -> int:
        async with self.scope(business) as session:
            return await self.queue.enqueue(
                session, job, business_id=business, payload=payload
            )

    @asynccontextmanager
    async def serve(
        self,
        lane: Lane | None,
        handlers: Sequence[Binding[Any]],
        *,
        drain: bool = False,
        **changes: Any,
    ) -> AsyncIterator["asyncio.Future[None]"]:
        """A worker process of `lane`, stopped (its jobs cut after a second) when the
        block ends. Its error, if it ends with one, is the block's."""
        running = asyncio.ensure_future(
            _run(
                self.settings.model_copy(update=changes),
                Options(lane=lane, drain=drain),
                schema="procrastinate",
                queue_role=self.principal.queue_role,
                job_role=self.principal.role,
                shutdown_timeout=1,
                handlers=handlers,
                sweep_interval=3600,
            )
        )
        try:
            yield running
        finally:
            running.cancel()
            (ended,) = await asyncio.gather(running, return_exceptions=True)
        assert ended is None or isinstance(ended, asyncio.CancelledError), ended

    def jobs(self, columns: str = "status", where: str = "true") -> list[str]:
        return self.sql(
            f"select {columns} from procrastinate.procrastinate_jobs where {where} "
            "order by id"
        )

    async def idle(self) -> None:
        """Until no job waits or runs."""
        await until(lambda: not self.jobs(where="status in ('todo', 'doing')"))

    def connections(self) -> int:
        """How many the worker's login has open on this database."""
        (count,) = self.sql(
            "select count(*) from pg_stat_activity where datname = current_database() "
            f"and usename = '{self.principal.login}'"
        )
        return int(count)

    def replies_to(self, customer: Customer) -> list[str]:
        """What she was sent, without the salon's greeting on her first reply."""
        return [
            sent.message.body.rpartition("\n\n")[2]
            for sent in self.messaging.sent
            if sent.to == customer.address
        ]


async def until(done: Callable[[], bool]) -> None:
    async with asyncio.timeout(WAIT_SECONDS):
        while not done():
            await asyncio.sleep(0.02)


@pytest.fixture
async def town(
    principal_db: tuple[str, JobPrincipal],
    auth_users: AuthUsers,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[Town]:
    """An empty town, and this process configured as a worker's, with the fake port, a
    calendar and a clock of its own and no quiet gap."""
    database, principal = principal_db
    # Of its own and only to seed and queue: a process's engines are its own.
    engine = create_engine(settings_for(load_settings(), database), login="worker")
    made = Town(database, principal, auth_users[0].id, engine)
    monkeypatch.setattr(
        whatsapp,
        "_config",
        [
            whatsapp.WhatsappConfig(
                limits=WIDE,
                quiet_gap_seconds=0.0,
                calendars=same_calendar_for_all(FakeCalendar()),
                messaging=made.messaging,
                clock=lambda: MONDAY_MORNING,
            )
        ],
    )
    monkeypatch.setattr(extract, "_gate", [])
    monkeypatch.setattr(extract, "_port", [None])
    # The processes of these tests share this one's signals: none may take them.
    real = procrastinate.App.run_worker_async

    async def without_signals(self: procrastinate.App, **kwargs: Any) -> None:
        await real(self, **{**kwargs, "install_signal_handlers": False})

    monkeypatch.setattr(procrastinate.App, "run_worker_async", without_signals)
    try:
        yield made
    finally:
        await engine.dispose()
        made.sql(
            "delete from procrastinate.procrastinate_jobs; "
            "delete from procrastinate.procrastinate_workers; "
            "delete from public.businesses"
        )


class Watched:
    """A handler with a count of what runs beside what. `hold` keeps every job that
    starts until `go`."""

    def __init__(self, handler: Any = None, *, hold: bool = False) -> None:
        self.handler = handler
        self.started: list[JobContext] = []
        self.running: Counter[uuid.UUID] = Counter()
        self.most = 0
        self.most_of: Counter[uuid.UUID] = Counter()
        self.contacts: list[uuid.UUID | None] = []  # with a turn running now
        self.overlaps: list[uuid.UUID | None] = []
        self.go = asyncio.Event()
        if not hold:
            self.go.set()

    def of(self, job: JobDefinition[Any]) -> Binding[Any]:
        return Binding(job, self)

    async def __call__(self, context: JobContext, payload: Any) -> None:
        business = context.business_id
        contact = getattr(payload, "contact_id", None)
        self.started.append(context)
        if contact in self.contacts:
            self.overlaps.append(contact)
        self.contacts.append(contact)
        self.running[business] += 1
        self.most = max(self.most, self.running.total())
        self.most_of[business] = max(self.most_of[business], self.running[business])
        try:
            await self.go.wait()
            if self.handler is not None:
                await self.handler(context, payload)
        finally:
            self.running[business] -= 1
            self.contacts.remove(contact)


class Receptionist(Model):
    """The scripted model of these tests: `say` answers a customer's line. What a call
    cost is the port's price for a small turn."""

    def __init__(
        self,
        monkeypatch: pytest.MonkeyPatch,
        say: Callable[[LLMRequest], Awaitable[Any]],
        platform: PlatformSpendGate | None = None,
    ) -> None:
        super().__init__()
        self.say = say
        port = CallRunner(
            self,
            default_model="claude-haiku-5-5",
            budget=Budget(Decimal(100)) if platform is None else None,
            platform=platform,
            sinks=(),
        )
        monkeypatch.setattr(extract, "_port", [port])

    async def send(self, request: LLMRequest, model: str) -> Any:
        self.requests.append(request)
        return await self.say(request)


def line_of(request: LLMRequest) -> str:
    """The customer's last words."""
    content = request.messages[-1].content
    if isinstance(content, str):
        return content
    return " ".join(getattr(block, "text", "") for block in content)


def word_of(request: LLMRequest) -> str:
    """The one customer whose words a request holds, anywhere in it."""
    words: set[str] = set(WORD.findall(f"{request.system} {request.messages}"))
    (word,) = words
    return word


def reply(said: str, outcome: str = "clarify") -> Any:
    return scripted_reply(
        answer(said, outcome=outcome, facts=()),
        usage=Usage(input_tokens=1000, output_tokens=100),
    )


async def hello(request: LLMRequest) -> Any:
    return reply("שלום, במה אפשר לעזור?")


TURN = Binding(WHATSAPP_TURN, whatsapp.handle_whatsapp_turn)
READING = ExtractPayload(source_id=OTHER, time_zone="Asia/Jerusalem")


async def test_a_customer_is_answered_while_another_salon_reads_a_file(
    town: Town, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Criterion 1: the reading never ends until the customer has her answer."""
    ((customer,),) = town.salons(1)
    Receptionist(monkeypatch, hello)
    reading = Watched(hold=True)
    handlers = (TURN, reading.of(EXTRACT))
    await town.add(EXTRACT, READING, OTHER)
    async with (
        town.serve(Lane.CUSTOMERS, handlers),
        town.serve(Lane.BACKGROUND, handlers, worker_background_jobs=1),
    ):
        await until(lambda: len(reading.started) == 1)
        await town.write([customer], "שלום")
        await until(lambda: bool(town.replies_to(customer)))
        assert town.jobs("task_name", "status = 'doing'")[0] == EXTRACT.name
        reading.go.set()
        await town.idle()
    assert town.jobs("status, attempts") == ["succeeded|1"] * 2


NEVER_READS = """
import os, sys, time
from aibos_api.modules.sources.parse_process import confine
confine(int(sys.argv[1]))
os.symlink(str(os.getpid()), {pid!r})
time.sleep(600)
"""


def running(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def upload(town: Town, business: uuid.UUID) -> tuple[ExtractPayload, str]:
    """A queued source with no page yet, as "finished" leaves it: its job's payload and
    its path in storage."""
    source = uuid.uuid4()
    town.sql(
        "insert into public.knowledge_sources (business_id, id, kind, name, "
        f"file_type, size_bytes) values ('{business}', '{source}', 'file', "
        "'list.txt', 'txt', 5)"
    )
    return (
        ExtractPayload(source_id=source, time_zone="Asia/Jerusalem"),
        f"{business}/{source}",
    )


@pytest.mark.parametrize("hangs", ["the storage fetch", "the reading process"])
async def test_a_customer_is_answered_while_another_salon_s_upload_hangs(
    hangs: str, town: Town, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """T378 criterion 6 with T379's lanes, through the worker's own handler of a
    document: storage that stalls inside a file's body, or a reading that never ends.
    Stopping the lane then leaves no reading process behind."""
    ((customer,), (other,)) = town.salons(1, 1)
    Receptionist(monkeypatch, hello)
    payload, path = upload(town, other.business)
    pid_file = tmp_path / "pid"
    handlers = (TURN, Binding(EXTRACT, extract.handle_extract))
    with slow_server(IN_THE_BODY, seconds=60) as endpoint:
        if hangs == "the storage fetch":
            stored: StoragePort = S3Storage(
                endpoint_url=endpoint,
                region="us-east-1",
                bucket="documents",
                key_id="id",
                key_secret=SecretStr("secret"),
            )
        else:
            stored = FakeStorage()
            stored.objects[("documents", path)] = b"hello"
            script = NEVER_READS.format(pid=str(pid_file))
            monkeypatch.setattr(
                sources_extract,
                "ReadingProcess",
                lambda: ReadingProcess(
                    (sys.executable, "-I", "-c", script), timeout_seconds=600
                ),
            )
        monkeypatch.setattr(extract, "_storage", [stored])
        await town.add(EXTRACT, payload, other.business)
        async with (
            town.serve(Lane.CUSTOMERS, handlers),
            town.serve(Lane.BACKGROUND, handlers, worker_background_jobs=1),
        ):
            reading = (
                "select status from public.knowledge_sources "
                f"where id = '{payload.source_id}'"
            )
            await until(lambda: town.sql(reading) == ["reading"])
            if hangs == "the reading process":
                await until(pid_file.is_symlink)
            await town.write([customer], "שלום")
            await until(lambda: bool(town.replies_to(customer)))
            # The file is still in hand.
            assert town.sql(reading) == ["reading"]
            assert EXTRACT.name in town.jobs("task_name", "status = 'doing'")
    if hangs == "the reading process":
        pid = int(os.readlink(pid_file))
        await until(lambda: not running(pid))


async def test_eight_customers_are_answered_at_once_and_never_four_of_one_salon(
    town: Town, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Criterion 2: 24 customers of 12 salons write at the same moment, and the salon
    with 6 of them gets its three places and no more. Each answer waits until eight are
    being written, and a little longer, in which a ninth would start."""
    salons = town.salons(6, *[2] * 7, *[1] * 4)
    everyone = [customer for salon in salons for customer in salon]
    turns = Watched(whatsapp.handle_whatsapp_turn)
    full = asyncio.Event()

    async def say(request: LLMRequest) -> Any:
        if turns.running.total() == 8:
            full.set()
        await asyncio.wait_for(full.wait(), WAIT_SECONDS)
        await asyncio.sleep(0.2)
        return reply(f"שלום {word_of(request)}, במה אפשר לעזור?")

    model = Receptionist(monkeypatch, say)
    opened: list[int] = []
    await town.write(everyone, "שלום, {word}")
    async with town.serve(Lane.CUSTOMERS, (turns.of(WHATSAPP_TURN),)):

        def answered() -> bool:
            opened.append(town.connections())
            return len(town.messaging.sent) == 24

        await until(answered)
        await town.idle()
    for customer in everyone:
        (body,) = town.replies_to(customer)
        assert WORD.findall(body) == [customer.word]
    salon_of = {customer.word: customer.business for customer in everyone}
    assert all(r.business_id == salon_of[word_of(r)] for r in model.requests)
    assert (len(everyone), turns.most) == (24, 8)
    assert turns.most_of[salons[0][0].business] == 3
    assert max(turns.most_of.values()) == 3
    assert town.jobs("status, attempts") == ["succeeded|1"] * 24
    # The runbook's sum: 18 for the jobs, 7 and 1 for the queue, and 2 for the watch
    # (T381); the test's engine seeds on one or two more.
    assert max(opened) <= 18 + 7 + 1 + 2 + 2, max(opened)


async def test_fifty_customers_of_one_salon_keep_no_other_salon_waiting(
    town: Town,
) -> None:
    """Criterion 3, by the order of starts: the other salon's customer writes last and
    her turn is the next to start, while the busy salon's three still run."""
    turns = Watched(hold=True)
    busy = [Customer(n, BUSINESS, OTHER) for n in range(50)]
    for customer in busy:
        await town.wake(customer)
    async with town.serve(Lane.CUSTOMERS, (turns.of(WHATSAPP_TURN),)):
        await until(lambda: len(turns.started) == 3)
        await town.wake(Customer(50, OTHER, OTHER))
        await until(lambda: len(turns.started) == 4)
        assert [c.business_id for c in turns.started] == [BUSINESS] * 3 + [OTHER]
        turns.go.set()
        await town.idle()
    assert turns.most_of == {BUSINESS: 3, OTHER: 1}
    assert len(turns.started) == 51


@pytest.mark.parametrize("places", [2, 5])
async def test_the_setting_is_how_many_of_one_salon_are_answered_at_once(
    places: int, town: Town
) -> None:
    """`WORKER_TURNS_PER_BUSINESS` of whoever queues: the places her salon's customers
    get, and so how many of them run together."""
    town.queue = ProcrastinateJobQueue(
        town.settings.model_copy(update={"worker_turns_per_business": places}),
        [WHATSAPP_TURN],
    )
    for number in range(12):
        await town.wake(Customer(number, BUSINESS, OTHER))
    assert set(town.jobs("lock, 0 as id")) == {
        f"{BUSINESS}:customers:{place}|0" for place in range(places)
    }
    turns = Watched(hold=True)
    async with town.serve(Lane.CUSTOMERS, (turns.of(WHATSAPP_TURN),)):
        await until(lambda: len(turns.started) == places)
        turns.go.set()
        await town.idle()
    assert (len(turns.started), turns.most) == (12, places)


async def test_two_customer_processes_answer_every_message_once_and_in_order(
    town: Town, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Criterion 4: 200 messages of 20 contacts, ten each, written while two processes
    answer. A turn may take several messages; its reply names the last one it read."""
    everyone = [c for salon in town.salons(5, 5, 5, 5) for c in salon]
    turns = Watched(whatsapp.handle_whatsapp_turn)

    async def say(request: LLMRequest) -> Any:
        last = re.findall(r"הודעה (\d+)", line_of(request))[-1]
        await asyncio.sleep(0.01)
        return reply(f"קיבלתי את הודעה {last} של {word_of(request)}, תודה.")

    Receptionist(monkeypatch, say)
    handlers = (turns.of(WHATSAPP_TURN),)
    async with (
        town.serve(Lane.CUSTOMERS, handlers),
        town.serve(Lane.CUSTOMERS, handlers),
    ):
        for number in range(1, 11):
            await town.write(everyone, f"הודעה {number} של {{word}}")
        await town.idle()
    assert turns.overlaps == [] and turns.most > 8  # both processes worked
    taken = town.sql(
        "select jsonb_array_elements_text(payload -> 'sources') "
        "from public.conversation_events where kind = 'customer_message'"
    )
    assert sorted(taken) == sorted(f"wamid.in.{n}" for n in range(1, 201))
    for customer in everyone:
        bodies = town.replies_to(customer)
        assert {word for body in bodies for word in WORD.findall(body)} == {
            customer.word
        }
        said = [int(re.findall(r"\d+", body)[0]) for body in bodies]
        assert said == sorted(set(said)) and said[-1] == 10, said
    assert town.jobs("distinct status, 0 as id") == ["succeeded|0"]


async def test_the_background_lane_runs_a_card_first_then_readings_then_the_rest(
    town: Town,
) -> None:
    """In scope 4, one job at a time, each of another business: simulations last."""
    jobs = Watched()
    kinds: tuple[JobDefinition[Any], ...] = (
        SIMULATION_SCENARIO,
        PING,
        EXTRACT,
        SAVE_CARD,
    )
    for job in kinds:
        await town.add(job, VALID[job.name], uuid.uuid4())
    async with town.serve(
        Lane.BACKGROUND,
        [jobs.of(job) for job in kinds],
        drain=True,
    ) as done:
        await asyncio.wait_for(asyncio.shield(done), WAIT_SECONDS)
    assert [c.job_name for c in jobs.started] == [
        "billing.save_card",
        "sources.extract",
        "sample.ping",
        "simulation.scenario",
    ]


async def test_a_drained_run_ends_only_when_the_queue_is_empty(town: Town) -> None:
    """Three jobs of one business share its one place: a run of two at once would find
    nothing to take beside the first and end there."""
    jobs = Watched()
    for _ in range(3):
        await town.add(EXTRACT, READING, BUSINESS)
    async with town.serve(Lane.BACKGROUND, [jobs.of(EXTRACT)], drain=True) as done:
        await asyncio.wait_for(asyncio.shield(done), WAIT_SECONDS)
    assert town.jobs() == ["succeeded"] * 3 and jobs.most == 1


async def test_a_turn_put_off_lets_another_customer_of_its_place_go_first(
    town: Town,
) -> None:
    turns = Watched()
    later, now = (Customer(n, BUSINESS, OTHER) for n in (0, 3))  # one place, of three
    await town.wake(later, delay=3600)
    await town.wake(now)
    assert len(set(town.jobs("lock, 0 as id"))) == 1
    async with town.serve(
        Lane.CUSTOMERS, [turns.of(WHATSAPP_TURN)], drain=True
    ) as done:
        await asyncio.wait_for(asyncio.shield(done), WAIT_SECONDS)
    assert town.jobs() == ["todo", "succeeded"]


class LikeGoogle(FakeCalendar):
    """Google's calendar as far as two bookings at once go: a call takes a moment, and
    it makes an event over another one. Only our own claim stands between them."""

    def __init__(self) -> None:
        super().__init__(
            capabilities=CalendarCapabilities(provider="google", refuses_overlap=False)
        )

    async def create_event(
        self,
        *,
        event_id: str,
        start: datetime,
        end: datetime,
        summary: str,
        description: str | None = None,
    ) -> CalendarEvent:
        await asyncio.sleep(0.05)
        made = CalendarEvent(event_id, start, end, summary, description or "")
        self.events[event_id] = made
        return made


async def test_two_customers_who_confirm_one_hour_together_get_one_booking(
    town: Town, monkeypatch: pytest.MonkeyPatch
) -> None:
    """New with three turns of a salon at once: both say yes before either is booked.
    One books; the other is told the time is taken."""
    ((one, two),) = town.salons(2)
    both = asyncio.Barrier(2)
    results: list[str] = []
    name = "דנה כהן"

    async def say(request: LLMRequest) -> Any:
        content = request.messages[-1].content
        done = [b for b in content if isinstance(b, ToolResultBlock)]
        if done:
            result = json.loads(done[0].content)
            if result.get("result") == "summary_ready":
                return reply("תודה.")  # code writes the summary (T386)
            results.append(str(result.get("error", "booked")))
            if "error" in result:
                return reply("השעה הזאת כבר נתפסה. להציע שעה אחרת?")
            return reply("התור נקבע: שלישי 1.6 בשעה 10:00.", "booked")
        yes = "כן" in line_of(request)
        if yes:
            await asyncio.wait_for(both.wait(), WAIT_SECONDS)
        return asking(
            ToolCall(
                id=f"toolu_{secrets.token_hex(4)}",
                name="create_booking" if yes else "propose_booking",
                input={
                    **({} if yes else NO_RULE),
                    "service_id": str(HAIRCUT),
                    "start": at(TUESDAY, 10).isoformat(),
                    "name": name,
                    "phone": "050-9999999",
                },
            )
        )

    Receptionist(monkeypatch, say)
    calendar = LikeGoogle()
    (config,) = whatsapp._config
    whatsapp._config[:] = [replace(config, calendars=same_calendar_for_all(calendar))]
    async with town.serve(Lane.CUSTOMERS, (TURN,)):
        await town.write([one, two], "אפשר תספורת אישה ביום שלישי בעשר?")
        await until(lambda: len(town.messaging.sent) == 2)
        await town.idle()
        await town.write([one, two], "כן, קבעי")
        await until(lambda: len(town.messaging.sent) == 4)
        await town.idle()
    assert sorted(results) == ["booked", "slot_taken"]
    assert town.sql("select count(*) from public.bookings") == ["1"]
    assert len(calendar.events) == 1
    told = {town.replies_to(customer)[-1].split()[0] for customer in (one, two)}
    assert told == {"התור", "השעה"}


# What is left behind: a lost write, an older worker's jobs ----------------------------


async def test_a_job_whose_end_could_not_be_written_frees_its_place(
    town: Town, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Design point 4. The first job's run ends and the write of its end fails, once: it
    stays `doing` under a live worker, and the next job of the business waits behind it.
    The sweep treats it like a stalled one, never before its time and never while the
    job runs again."""
    manager = procrastinate.manager.JobManager
    real, lost = manager.finish_job, asyncio.Event()

    async def fails_once(self: Any, *args: Any, **kwargs: Any) -> None:
        if not lost.is_set():
            lost.set()
            raise procrastinate.exceptions.ConnectorException("a short fault")
        await real(self, *args, **kwargs)

    monkeypatch.setattr(manager, "finish_job", fails_once)
    # The library leaves the fault in a task nobody reads, and the test runner fails a
    # test for that: this one fault is expected.
    loop = asyncio.get_running_loop()
    others = loop.get_exception_handler()

    def expected(loop: asyncio.AbstractEventLoop, context: dict[str, Any]) -> None:
        if str(context.get("exception")) != "a short fault" and others is not None:
            others(loop, context)

    loop.set_exception_handler(expected)
    jobs = Watched()
    queue = ProcrastinateJobQueue(
        town.settings,
        [EXTRACT],
        queue_role=town.principal.queue_role,
        login="worker",
        lane=Lane.BACKGROUND,
        jobs=2,
    )
    first = await town.add(EXTRACT, READING, BUSINESS)
    await queue.open()
    running = asyncio.ensure_future(
        queue.run_worker([jobs.of(EXTRACT)], town.scope, wait=True)
    )
    try:
        await asyncio.wait_for(lost.wait(), WAIT_SECONDS)
        second = await town.add(EXTRACT, READING, BUSINESS)
        assert (await queue.recover_stalled_jobs()).retried == ()  # 30 s first
        assert town.jobs() == ["doing", "todo"]

        jobs.go.clear()  # its next run is held
        swept = await queue.recover_stalled_jobs(seconds_since_end=0)
        assert (swept.retried, swept.failed) == ((first,), ())
        await until(lambda: len(jobs.started) == 2)
        again = await queue.recover_stalled_jobs(seconds_since_end=0)
        assert (again.retried, again.failed) == ((), ())

        jobs.go.set()
        await town.idle()
    finally:
        running.cancel()
        await asyncio.gather(running, return_exceptions=True)
        await queue.close()
        gc.collect()  # the unread fault is told now, to the handler above
        loop.set_exception_handler(others)
    assert [(c.job_id, c.attempt) for c in jobs.started] == [
        (first, 1),
        (first, 2),
        (second, 1),
    ]
    assert town.jobs("status, attempts") == ["succeeded|2", "succeeded|1"]


VALID: dict[str, Any] = {
    "sample.ping": PingPayload(note="old"),
    "sources.extract": READING,
    "sources.read_website": READING,
    "channels.whatsapp_turn": WhatsappTurnPayload(
        contact_id=uuid.UUID(int=5), connection_id=OTHER
    ),
    "simulation.scenario": SIMULATION_SCENARIO.payload_model(run_id=OTHER, index=1),
    "billing.close_period": ClosePayload(),
    "billing.collect": CollectPayload(),
    "billing.save_card": SaveCardPayload(
        attempt_id=OTHER, reference="r", started_at=datetime(2027, 1, 1, tzinfo=UTC)
    ),
    "calendar.reconcile": CALENDAR_RECONCILE.payload_model(),
    "retention.clean": CleanPayload(),
}


async def test_jobs_that_older_code_queued_run_in_their_lane(town: Town) -> None:
    """Criterion 6: every kind of job in `default`, as v1 and v2 write it, one with a
    time to wait, one a dead worker left `doing` and one that is no valid job. Each lane
    takes its own and leaves the other's."""

    def old(function: str, name: str, payload: str, more: str = "") -> int:
        (job, *_) = town.sql(
            f"begin; {set_job_business_sql(str(BUSINESS), CURRENT)}; "
            f"select 'id:' || procrastinate.{function}('{name}', '{payload}'{more}); "
            "commit"
        )[-1:]
        return int(job.removeprefix("id:"))

    turn = VALID[WHATSAPP_TURN.name].model_dump_json()
    for name, payload in VALID.items():
        old("aibos_enqueue_v1", name, payload.model_dump_json())
    later = old(
        "aibos_enqueue_v2", WHATSAPP_TURN.name, turn, ", 'whatsapp_turn:x', 3600"
    )
    broken = old("aibos_enqueue_v1", WHATSAPP_TURN.name, '{"note": "x"}')
    lost = old("aibos_enqueue_v1", EXTRACT.name, READING.model_dump_json())
    town.sql(
        "with dead as (insert into procrastinate.procrastinate_workers "
        "(last_heartbeat) values (now() - interval '1 minute') returning id) "
        "update procrastinate.procrastinate_jobs set status = 'doing', "
        f"worker_id = (select id from dead) where id = {lost}"
    )
    assert set(town.jobs("queue_name, lock, priority, 0 as id")) == {"default||0|0"}
    jobs = Watched()
    handlers = [jobs.of(b.definition) for b in lanes.HANDLERS]

    async with town.serve(Lane.CUSTOMERS, handlers):
        await until(
            lambda: (
                not town.jobs(
                    where=f"task_name = '{WHATSAPP_TURN.name}' and id <> {later} "
                    "and status in ('todo', 'doing')"
                )
            )
        )
    shown = "task_name, queue_name, priority, lock, lock_mode, status, attempts"
    place = f"{BUSINESS}:customers:2|mutex"  # 5 % 3
    of_customers = f"task_name = '{WHATSAPP_TURN.name}'"
    assert town.jobs(shown, of_customers) == [
        f"{WHATSAPP_TURN.name}|customers|40|{place}|succeeded|1",
        f"{WHATSAPP_TURN.name}|customers|40|{place}|todo|0",
        f"{WHATSAPP_TURN.name}|customers|40||mutex|failed|1",
    ]
    assert town.jobs("id", "status = 'failed'") == [str(broken)]
    assert town.jobs("queueing_lock, scheduled_at > now()", f"id = {later}") == [
        f"{BUSINESS}:whatsapp_turn:x|t"
    ]
    # The rest waits where it was; the dead worker's reading waits again.
    rest = f"not ({of_customers})"
    assert set(town.jobs("queue_name, status, 0 as id", rest)) == {"default|todo|0"}

    async with town.serve(Lane.BACKGROUND, handlers):
        await until(lambda: not town.jobs(where=f"{rest} and status <> 'succeeded'"))
    place = f"{BUSINESS}:background:0|mutex"
    assert sorted(town.jobs(shown, rest)) == sorted(
        [
            *(
                f"{job.name}|background|{job.priority}|{place}|succeeded|1"
                for job in (b.definition for b in lanes.HANDLERS)
                if job.lane is Lane.BACKGROUND
            ),
            f"{EXTRACT.name}|background|20|{place}|succeeded|2",
        ]
    )


# Spend --------------------------------------------------------------------------------


async def test_a_salon_s_cap_is_passed_by_its_running_turns_and_no_further(
    town: Town, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Criterion 7: three customers are being answered when the salon's day is almost
    spent; the fourth waits for a place, and by then the cap is read with their cost."""
    ((*three, fourth),) = town.salons(4)
    asked, go = asyncio.Event(), asyncio.Event()

    async def say(request: LLMRequest) -> Any:
        if len(model.requests) == 3:
            asked.set()
        await asyncio.wait_for(go.wait(), WAIT_SECONDS)
        return await hello(request)

    model = Receptionist(monkeypatch, say)
    spend(town, three[0].business, "0.9999")
    async with town.serve(Lane.CUSTOMERS, (TURN,)):
        await town.write([*three, fourth], "שלום")
        await asyncio.wait_for(asked.wait(), WAIT_SECONDS)
        assert town.messaging.sent == []
        go.set()
        await until(lambda: len(town.messaging.sent) == 4)
        await town.idle()
    assert len(model.requests) == 3
    assert town.replies_to(fourth) == [texts.CAP_REACHED["he"]]
    (over, one_turn) = town.sql(
        "select sum(cost_usd) - 1.00 from public.llm_calls union all "
        "select max(cost_usd) from public.llm_calls where cost_usd < 0.9"
    )
    assert Decimal(0) < Decimal(over) <= 3 * Decimal(one_turn)


def spend(town: Town, business: uuid.UUID, dollars: str) -> None:
    """What the salon's customers on WhatsApp have cost today."""
    town.sql(
        "with chat as (insert into public.conversations (business_id, snapshot_id, "
        f"channel) select '{business}', snapshot_id, 'whatsapp' "
        f"from public.active_snapshots where business_id = '{business}' returning id) "
        "insert into public.llm_calls (business_id, conversation_id, provider, "
        "requested_model, prompt_version, purpose, input_tokens, output_tokens, "
        "cache_read_tokens, cache_creation_tokens, cost_usd, latency_ms, outcome) "
        f"select '{business}', id, 'scripted', 'claude-haiku-5-5', 'v', "
        f"'receptionist', 1, 1, 0, 0, {dollars}, 1, 'ok' from chat"
    )


async def test_the_platform_s_cap_is_passed_by_what_the_other_process_has_in_flight(
    town: Town,
) -> None:
    """Criterion 7, the platform's cap (ADR-039) with one gate for each lane's process.
    Neither sees the other's calls in flight; both see them once they are written."""
    ((customer,),) = town.salons(1)
    settings = town.settings.model_copy(
        update={
            "llm_platform_daily_cap_usd": 1.0,
            "llm_platform_per_business_ceiling_usd": 1.0,
        }
    )
    customers, background = (
        build_platform_gate(settings, login="worker", connections=4) for _ in range(2)
    )
    call = Decimal("0.60")
    try:
        held = [await customers.acquire(call), await background.acquire(call)]
        for gate in (customers, background):  # its own are counted
            with pytest.raises(PlatformCapReached):
                await gate.acquire(call)
        spend(town, customer.business, "0.60")
        spend(town, customer.business, "0.60")
        for gate, reservation in zip((customers, background), held, strict=True):
            gate.release(reservation, call)
        for gate in (customers, background):
            with pytest.raises(PlatformCapReached):
                await gate.acquire(Decimal("0.01"))
    finally:
        for gate in (customers, background):
            await _engine_of(gate).dispose()


async def test_turns_that_run_pass_the_platform_s_cap_with_their_later_calls_too(
    town: Town, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Criterion 7, the whole bound (ADR-047): eight customers' first calls are in
    flight when the background's process, which cannot see them, takes what is left of
    the cap. Their turns are finished all the same, and by a model that never stops
    looking at the calendar: `MAX_MODEL_CALLS` each and no more. The ninth customer's
    turn does not start."""
    salons = town.salons(3, 3, 2, 1, 1)
    *eight, ninth = [customer for salon in salons[:4] for customer in salon]
    settings = town.settings.model_copy(
        update={
            "llm_platform_daily_cap_usd": 1.0,
            "llm_platform_per_business_ceiling_usd": 1.0,
        }
    )
    customers, background = (
        build_platform_gate(settings, login="worker", connections=2) for _ in range(2)
    )
    go = asyncio.Event()

    async def say(request: LLMRequest) -> Any:
        await asyncio.wait_for(go.wait(), WAIT_SECONDS)
        look = {"service_id": str(HAIRCUT), "from_date": TUESDAY.isoformat()}
        return asking(
            ToolCall(
                id=f"toolu_{secrets.token_hex(4)}",
                name="check_availability",
                input=look,
            )
        )

    model = Receptionist(monkeypatch, say, customers)
    try:
        async with town.serve(Lane.CUSTOMERS, (TURN,)):
            await town.write([*eight, ninth], "יש תור ביום שלישי?")
            await until(lambda: len(model.requests) == 8)
            taken = await background.acquire(customers.cap)
            spend(town, salons[4][0].business, str(customers.cap))
            background.release(taken, customers.cap)
            go.set()
            await town.idle()
    finally:
        for gate in (customers, background):
            await _engine_of(gate).dispose()
    calls = Counter(request.conversation_id for request in model.requests)
    assert list(calls.values()) == [MAX_MODEL_CALLS] * 8
    assert all(len(town.replies_to(customer)) == 1 for customer in eight)
    assert town.replies_to(ninth) == [texts.CAP_REACHED["he"]]
    (over, one_call) = town.sql(
        "select sum(cost_usd) - 1.00 from public.llm_calls union all "
        "select max(cost_usd) from public.llm_calls where cost_usd < 0.9"
    )
    assert Decimal(over) == 8 * MAX_MODEL_CALLS * Decimal(one_call) > 0


def _engine_of(gate: PlatformSpendGate) -> AsyncEngine:
    reader: Any = gate.reader
    engine: AsyncEngine = reader._factory.kw["bind"]
    return engine


# A process for each lane: killed, and stopped -----------------------------------------

LOG = logging.getLogger("t379.lane")
LANE_CHILD = """
import os, sys
from aibos_api.core.jobs.port import Lane
from aibos_workers.worker import Options, run_process
from tests.integration.test_worker_lanes import child_handlers
raise SystemExit(
    run_process(
        Options(lane=Lane(sys.argv[1])),
        queue_role=os.environ["T379_QUEUE_ROLE"],
        job_role=os.environ["T379_JOB_ROLE"],
        shutdown_timeout=1,
        handlers=child_handlers(hang=sys.argv[2] == "hang"),
        sweep_interval=0.5,
    )
)
"""

# The command line itself, with the process's own set-up and handlers. Ours are only the
# throwaway roles, the scripted model (no key is read) and the fake WhatsApp.
COMMAND_CHILD = """
import functools, os, sys
from aibos_api.modules.channels.fake import FakeMessaging
from aibos_workers import extract, worker
from tests.integration.test_worker_lanes import scripted_port
extract.build_claude_port = scripted_port
fake = FakeMessaging()
worker.simulator_messaging = lambda settings: fake
worker.run_process = functools.partial(
    worker.run_process,
    queue_role=os.environ["T379_QUEUE_ROLE"],
    job_role=os.environ["T379_JOB_ROLE"],
)
raise SystemExit(worker.main(["--lane", *sys.argv[1:]]))
"""


class Greeter(Model):
    async def send(self, request: LLMRequest, model: str) -> Any:
        return reply(f"שלום {word_of(request)}, במה אפשר לעזור?")


def scripted_port(*, platform: PlatformSpendGate) -> CallRunner:
    return CallRunner(
        Greeter(), default_model="claude-haiku-5-5", platform=platform, sinks=()
    )


def child_handlers(*, hang: bool) -> tuple[Binding[Any], ...]:
    """A job of each lane that says what becomes of it. With `hang` it never ends by
    itself, as a reading whose work is a program of its own (T378)."""

    async def handle(context: JobContext, payload: object) -> None:
        said = {"extra": {"fields": {"job_id": context.job_id}}}
        LOG.info("lane job started", **said)  # type: ignore[arg-type]
        if hang:
            try:
                await asyncio.Event().wait()
            finally:
                LOG.info("lane job cut", **said)  # type: ignore[arg-type]
        LOG.info("lane job done", **said)  # type: ignore[arg-type]

    return tuple(Binding(job, handle) for job in LANE_JOB.values())


LANE_JOB: dict[Lane, JobDefinition[Any]] = {
    Lane.CUSTOMERS: WHATSAPP_TURN,
    Lane.BACKGROUND: EXTRACT,
}


@pytest.fixture
def start(town: Town) -> Iterator[Callable[..., Child]]:
    """A worker process of a lane, on the throwaway database; killed after the test."""
    processes: list[subprocess.Popen[str]] = []
    url = town.settings.worker_database_url.get_secret_value()

    def child(lane: Lane, *, hang: bool = False, script: str = LANE_CHILD) -> Child:
        more = ["hang" if hang else "run"] if script == LANE_CHILD else []
        process = subprocess.Popen(
            [sys.executable, "-c", script, lane.value, *more],
            cwd=REPO_ROOT,
            env={
                "PATH": os.environ["PATH"],
                "DATABASE_URL": "postgresql://aibos_api:x@127.0.0.1:1/x",  # never used
                "WORKER_DATABASE_URL": url,
                "SUPABASE_URL": town.settings.supabase_url,
                "APP_ENV": "local",
                "LOG_LEVEL": "INFO",
                "ANTHROPIC_API_KEY": "",  # whatever the root .env holds
                "WHATSAPP_QUIET_GAP_SECONDS": "0",
                "T379_QUEUE_ROLE": town.principal.queue_role,
                "T379_JOB_ROLE": town.principal.role,
            },
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        processes.append(process)
        return Child(process, [db_password(url)])

    yield child
    for process in processes:
        if process.poll() is None:
            process.kill()
        process.wait(timeout=10)


async def test_the_customers_command_answers_a_customer(
    town: Town, start: Callable[..., Child]
) -> None:
    """`--lane customers` as production runs it, whose process sets itself up: two
    customers get their reply on WhatsApp, each her own."""
    (customers,) = town.salons(2)
    child = start(Lane.CUSTOMERS, script=COMMAND_CHILD)
    now = datetime.now(UTC) - timedelta(minutes=1)
    await town.write(customers, "שלום, {word}", since=now)
    await town.idle()
    child.process.send_signal(signal.SIGTERM)
    assert child.finish(10) == 0
    child.assert_clean_output()
    sent = town.sql(
        "select m.contact_id, e.payload -> 'parts' -> 0 ->> 'text' "
        "from public.channel_messages m join public.conversation_events e "
        "using (conversation_id, turn) where m.direction = 'outbound' "
        "and m.delivery_status = 'sent' and e.kind = 'reply' order by 1"
    )
    assert sent == [
        f"{customer.contact}|שלום {customer.word}, במה אפשר לעזור?"
        for customer in customers
    ]
    assert town.jobs() == ["succeeded"] * 2


def jobs_of(child: Child, message: str) -> list[int]:
    return [x["job_id"] for x in child.json_lines() if x["message"] == message]


@pytest.mark.parametrize("lane", list(Lane))
async def test_killing_one_lane_s_process_leaves_the_other_working(
    lane: Lane, town: Town, start: Callable[..., Child]
) -> None:
    """Criterion 5. The living lane does its own work, and puts the dead one's job back
    once its heartbeat is old, without running it; the lane started again runs it."""
    (other,) = [one for one in Lane if one is not lane]
    job = LANE_JOB[lane]
    lost = await town.add(job, VALID[job.name], BUSINESS)
    dead, living = start(lane, hang=True), start(other)
    await asyncio.to_thread(dead.wait_for_line, "lane job started")
    await asyncio.to_thread(living.wait_for_line, "worker started")
    dead.process.send_signal(signal.SIGKILL)
    assert dead.finish(5) == -signal.SIGKILL

    its_own = LANE_JOB[other]
    done = await town.add(its_own, VALID[its_own.name], BUSINESS)
    await until(
        lambda: town.jobs("status, attempts", f"id = {done}") == ["succeeded|1"]
    )
    assert town.jobs("status, attempts", f"id = {lost}") == ["doing|0"]
    town.sql(
        "update procrastinate.procrastinate_workers set last_heartbeat = "
        "now() - interval '1 minute' where id = (select worker_id from "
        f"procrastinate.procrastinate_jobs where id = {lost})"
    )
    await asyncio.to_thread(living.wait_for_line, "stalled jobs recovered")
    assert town.jobs("status, attempts", f"id = {lost}") == ["todo|1"]

    again = start(lane)
    await asyncio.to_thread(again.wait_for_line, "lane job done")
    await town.idle()
    for child in (living, again):
        child.process.send_signal(signal.SIGTERM)
        assert child.finish(5) == 0
        child.assert_clean_output()
    assert town.jobs("status, attempts", f"id = {lost}") == ["succeeded|2"]
    assert jobs_of(living, "lane job started") == [done]
    assert jobs_of(again, "lane job started") == [lost]


async def test_a_killed_turn_gives_its_place_to_the_customer_who_writes_again(
    town: Town, start: Callable[..., Child]
) -> None:
    """Her turn is queued as the webhook does, one waiting job for a customer, and dies
    with its process; she writes again. The dead job cannot wait again beside her new
    one, so the sweep closes it, or the two would hold each other and everyone in her
    place: she and the salon's next customer there are both answered."""
    her, next_one = (Customer(n, BUSINESS, OTHER) for n in (0, 3))  # one place
    await town.wake(her)
    dead = start(Lane.CUSTOMERS, hang=True)
    await asyncio.to_thread(dead.wait_for_line, "lane job started")
    dead.process.send_signal(signal.SIGKILL)
    assert dead.finish(5) == -signal.SIGKILL
    await town.wake(her)
    await town.wake(next_one)
    assert len(set(town.jobs("lock, 0 as id"))) == 1
    assert town.jobs() == ["doing", "todo", "todo"]
    lost, again, after = (int(job) for job in town.jobs("id"))

    town.sql(
        "update procrastinate.procrastinate_workers set last_heartbeat = "
        "now() - interval '1 minute'"
    )
    living = start(Lane.CUSTOMERS)
    await town.idle()
    living.process.send_signal(signal.SIGTERM)
    assert living.finish(5) == 0
    living.assert_clean_output()
    assert town.jobs("id, status") == [
        f"{lost}|failed",
        f"{again}|succeeded",
        f"{after}|succeeded",
    ]
    assert jobs_of(living, "lane job done") == [again, after]


@pytest.mark.parametrize("lane", list(Lane))
async def test_a_stopped_lane_waits_then_cuts_its_job_which_runs_again(
    lane: Lane, town: Town, start: Callable[..., Child]
) -> None:
    """The stop is the one-job worker's, for each lane: the running job gets the bound
    (1 s here), then a cancel it can answer, and goes back in the queue."""
    job = LANE_JOB[lane]
    cut = await town.add(job, VALID[job.name], BUSINESS)
    child = start(lane, hang=True)
    await asyncio.to_thread(child.wait_for_line, "lane job started")
    child.process.send_signal(signal.SIGTERM)
    assert await asyncio.to_thread(child.finish, 10) == 0
    child.assert_clean_output()
    lines = [x["message"] for x in child.json_lines()]
    assert jobs_of(child, "lane job cut") == [cut] and "lane job done" not in lines
    waited = [n for n, said in enumerate(lines) if said.startswith("Waiting for job")]
    assert waited and waited[0] < lines.index("lane job cut")
    assert lines[-1] == "worker stopped"
    assert town.jobs("status, attempts, worker_id") == ["todo|1|"]
    assert town.sql("select count(*) from procrastinate.procrastinate_workers") == ["0"]
