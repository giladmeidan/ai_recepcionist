"""Attacks on the clean-up of old data (T384, criterion 3): who may call what, that a
salon's functions reach the job's own salon only, and that the switch, the floor and the
bounds hold whatever a caller sends. THROWAWAY ONLY."""

import json
from collections.abc import Callable, Iterator
from typing import Any

import psycopg
import pytest

from tests.integration.test_businesses import AuthUsers
from tests.integration.test_queue_schema import set_job_business_sql
from tests.support.retention_world import DAYS, DAYS_SQL, Salon, World
from tests.support.throwaway_db import (
    JobPrincipal,
    login_connection,
    throwaway_database_with_principal,
)

SOME_ID = "00000000-0000-0000-0000-000000000001"
DELETE = "select private.retention_delete('{kind}', {days}, {limit})"
DELETE_CHATS = DELETE.format(kind="chats", days=DAYS_SQL, limit=10)
# One salon's, for its job.
JOB_CALLS = (
    f"select private.retention_start({DAYS_SQL})",
    DELETE_CHATS,
    f"select * from private.retention_files({DAYS_SQL}, 10)",
    f"select private.retention_file_deleted('{SOME_ID}', {DAYS_SQL})",
    "select private.retention_finish()",
)
# T394: how a waiting request ends. The job's too, and the switch says nothing of them.
WAITLIST_CALLS = (
    f"select * from private.waitlist_asks('{SOME_ID}')",
    f"select private.waitlist_end('{SOME_ID}', array['{SOME_ID}']::uuid[])",
    "select private.waitlist_clean()",
)
# Across salons, for the worker's login.
WORKER_CALLS = (
    "select * from private.retention_due(10)",
    f"select private.retention_jobs({DAYS_SQL}, 10)",
)
# What they are built on, and erasing one customer: nobody's.
OWNER_CALLS = (
    f"select private.retention_since({DAYS_SQL}, 'chats')",
    f"select * from private.retention_chats('{SOME_ID}', {DAYS_SQL}, 'chats')",
    f"select * from private.retention_taken('{SOME_ID}', '{{}}')",
    f"select * from private.retention_messages('{SOME_ID}', {DAYS_SQL})",
    f"select * from private.retention_base('{SOME_ID}')",
    f"select * from private.retention_simulations('{SOME_ID}', {DAYS_SQL})",
    f"select * from private.retention_snapshots('{SOME_ID}', {DAYS_SQL}, 'drafts')",
    f"select * from private.retention_diary_links('{SOME_ID}')",
    f"select * from private.retention_appointments('{SOME_ID}', {DAYS_SQL})",
    f"select * from private.retention_contacts('{SOME_ID}', {DAYS_SQL})",
    f"select * from private.retention_suggestions('{SOME_ID}', {DAYS_SQL})",
    f"select * from private.retention_sources('{SOME_ID}', {DAYS_SQL})",
    f"select * from private.retention_finished_jobs({DAYS_SQL})",
    f"select private.retention_counts('{SOME_ID}', {DAYS_SQL})",
    "select private.retention_salon(false)",
    f"select private.retention_drop_chats('{SOME_ID}', '{{}}', now())",
    f"select private.retention_hold_identities('{SOME_ID}', '{SOME_ID}')",
    f"select private.retention_drop_contacts('{SOME_ID}', '{{}}')",
    f"select private.retention_add('{SOME_ID}', 'chats', 1)",
    f"select private.erase_customer('{SOME_ID}', null, '+972501234567')",
    f"select private.erase_customer('{SOME_ID}', null, '+972501234567', true)",
    "insert into private.retention_switch default values",
    "delete from private.retention_switch",
    "select * from private.retention_runs",
)
# Tables the clean-up deletes from, which no role may.
TABLES = (
    "conversations",
    "channel_messages",
    "conversation_events",
    "contacts",
    "bookings",
    "diary_appointments",
    "diary_waitlist",
    "snapshots",
    "proposals",
    "simulation_runs",
)


@pytest.fixture(scope="module")
def principal_db(auth_users: AuthUsers) -> Iterator[tuple[str, JobPrincipal]]:
    with throwaway_database_with_principal(
        "t384i_", auth_user_ids=[user.id for user in auth_users]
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


type Call = Callable[..., Any]


@pytest.fixture
def job(principal_db: tuple[str, JobPrincipal]) -> Iterator[Call]:
    """One statement as the job of a salon, in a transaction of its own; the first
    value it returns."""
    with login_connection(*principal_db) as connection:

        def call(
            salon: Salon, statement: str, marker: str = "pg_current_xact_id()::text"
        ) -> Any:
            connection.rollback()
            connection.execute(set_job_business_sql(str(salon.business), marker))
            connection.execute(f"set local role {principal_db[1].role}")
            row = connection.execute(statement).fetchone()
            connection.execute("reset role")
            connection.commit()
            return None if row is None else row[0]

        yield call


def sqlstate(call: Callable[[], Any]) -> str | None:
    with pytest.raises(psycopg.Error) as refused:
        call()
    return refused.value.sqlstate


def test_each_function_is_called_by_the_one_role_it_is_for(
    world: World, principal_db: tuple[str, JobPrincipal], job: Call
) -> None:
    salon = world.salon()
    for statement in WAITLIST_CALLS:
        job(salon, statement)  # the switch is off
    world.switch()
    for statement in JOB_CALLS:
        job(salon, statement)
    for statement in (*WORKER_CALLS, *OWNER_CALLS):
        assert sqlstate(lambda s=statement: job(salon, s)) == "42501", statement  # type: ignore[misc]
    for api, role, allowed in (
        (False, None, WORKER_CALLS),
        (True, None, ()),
        (True, "authenticated", ()),
    ):
        with login_connection(*principal_db, api=api) as connection:
            connection.autocommit = True
            if role:
                connection.execute(f"set role {role}")
            for statement in (
                *JOB_CALLS,
                *WAITLIST_CALLS,
                *WORKER_CALLS,
                *OWNER_CALLS,
            ):
                if statement in allowed:
                    connection.execute(statement)
                    continue
                code = sqlstate(lambda s=statement: connection.execute(s))  # type: ignore[misc]
                assert code == "42501", (role, statement)


def test_a_job_deletes_in_its_own_salon_only_and_from_no_table_itself(
    world: World, job: Call
) -> None:
    mine, theirs = world.salon(), world.salon()
    for salon in (mine, theirs):
        world.chat(salon, world.customer(salon), days=500)
        world.file(salon, days=500)
    world.switch()
    assert job(mine, DELETE_CHATS) == 1
    assert world.sql("select business_id from public.conversations") == [
        str(theirs.business)
    ]
    (source,) = world.sql(
        "select id from public.knowledge_sources "
        f"where business_id = '{theirs.business}'"
    )
    marked = f"select private.retention_file_deleted('{source}', {DAYS_SQL})"
    assert job(mine, marked) is False
    assert job(theirs, marked) is True
    for table in TABLES:
        code = sqlstate(lambda t=table: job(mine, f"delete from public.{t}"))  # type: ignore[misc]
        assert code == "42501", table


def test_a_salon_set_outside_a_job_s_own_transaction_is_no_job(
    world: World, job: Call
) -> None:
    """The marker of another transaction, as a setting left on a connection would be."""
    salon = world.salon()
    world.chat(salon, world.customer(salon), days=500)
    world.switch()
    for statement in (*JOB_CALLS, *WAITLIST_CALLS):
        assert sqlstate(lambda s=statement: job(salon, s, "'1'")) == "42501", statement  # type: ignore[misc]
    assert world.count("public.conversations") == 1


def with_days(**over: Any) -> str:
    return f"'{json.dumps({**DAYS, **over})}'::jsonb"


@pytest.mark.parametrize(
    "value", [0, 29, 29.9, -365, 3651, 1e9, None, "365", [365], True]
)
def test_a_period_outside_30_to_3650_days_deletes_nothing(
    value: Any, world: World, job: Call, principal_db: tuple[str, JobPrincipal]
) -> None:
    salon = world.salon()
    world.chat(salon, world.customer(salon), days=500)
    world.job(status="succeeded", days=500)
    world.switch()
    kinds = {
        "chats": "chats",
        "messages": "chats",
        "practice": "practice",
        "simulations": "practice",
        "drafts": "practice",
        "appointments": "appointments",
        "contacts": "chats",
        "versions": "versions",
        "suggestions": "suggestions",
    }
    for kind, period in kinds.items():
        statement = DELETE.format(
            kind=kind, days=with_days(**{period: value}), limit=10
        )
        assert sqlstate(lambda s=statement: job(salon, s)) == "22023", kind  # type: ignore[misc]
    files = f"select * from private.retention_files({with_days(files=value)}, 10)"
    assert sqlstate(lambda: job(salon, files)) == "22023"
    with login_connection(*principal_db) as worker:
        jobs = f"select private.retention_jobs({with_days(jobs=value)}, 10)"
        assert sqlstate(lambda: worker.execute(jobs)) == "22023"
    assert world.count("public.conversations") == 1
    assert world.count("procrastinate.procrastinate_jobs") == 1


def test_a_number_or_a_kind_out_of_bounds_is_refused(
    world: World, job: Call, principal_db: tuple[str, JobPrincipal]
) -> None:
    salon = world.salon()
    world.switch()
    for limit in ("0", "-1", "5001", "null"):
        for statement in (
            DELETE.format(kind="chats", days=DAYS_SQL, limit=limit),
            f"select * from private.retention_files({DAYS_SQL}, {limit})",
        ):
            assert sqlstate(lambda s=statement: job(salon, s)) == "22023"  # type: ignore[misc]
        with login_connection(*principal_db) as worker:
            worker.autocommit = True
            for statement in (
                f"select * from private.retention_due({limit})",
                f"select private.retention_jobs({DAYS_SQL}, {limit})",
            ):
                assert sqlstate(lambda s=statement: worker.execute(s)) == "22023"  # type: ignore[misc]
    for kind in ("files", "jobs", "audit_events", ""):
        statement = DELETE.format(kind=kind, days=DAYS_SQL, limit=10)
        assert sqlstate(lambda s=statement: job(salon, s)) == "22023"  # type: ignore[misc]


def test_with_the_switch_off_a_job_may_only_count(world: World, job: Call) -> None:
    salon = world.salon()
    world.chat(salon, world.customer(salon), days=500)
    world.file(salon, days=500)
    started = job(salon, JOB_CALLS[0])
    assert (started["mode"], started["counts"]["chats"]) == ("count", 1)
    for statement in JOB_CALLS[1:]:
        assert sqlstate(lambda s=statement: job(salon, s)) == "55000", statement  # type: ignore[misc]
    assert world.count("public.conversations") == 1
