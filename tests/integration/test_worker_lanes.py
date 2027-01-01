"""The worker's lanes (T379): the two enqueue functions that write a job's lane,
priority and place, and what the adapter asks them for.

The database cases run on a throwaway database with every migration applied, so the
real grants file is what gives each role its EXECUTE. Every case is rolled back unless
it says otherwise.
"""

import json
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import psycopg
import pytest
from aibos_api.core.db import create_engine, create_session_factory, session_scope
from aibos_api.core.jobs.business import apply_job_business, business_scope
from aibos_api.core.jobs.port import (
    LANE_PRIORITIES,
    MAX_PLACES,
    Binding,
    JobContext,
    Lane,
)
from aibos_api.core.jobs.procrastinate_adapter import ProcrastinateJobQueue
from aibos_api.core.settings import load_settings
from aibos_api.modules.billing.jobs import SAVE_CARD, SaveCardPayload
from aibos_api.modules.channels.jobs import WHATSAPP_TURN, WhatsappTurnPayload
from aibos_workers.sample import PING, PingPayload
from sqlalchemy import text

from tests.integration.test_businesses import settings_for
from tests.integration.test_queue_schema import (
    GOOD_PAYLOAD,
    GOOD_TASK,
    PLANT_SQL,
    PLANTED,
    REFUSALS,
    set_job_business_sql,
)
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
def principal_db() -> Iterator[tuple[str, JobPrincipal]]:
    with throwaway_database_with_principal("t379_") as (name, principal):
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
