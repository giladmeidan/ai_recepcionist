"""The simulation tables and the draft rows of `snapshots` (T306 step 1, ADR-036): what
the database itself refuses. THROWAWAY ONLY, like `test_snapshots.py`: a fresh database
`t306s_*`, never the shared one. The isolation matrix, the append-only rule and the
policies' shape are in `tests/tenant-isolation`; the readers' filters and `store_draft`
are in `test_snapshot_drafts.py`.
"""

import uuid
from collections.abc import AsyncIterator, Iterator

import pytest
from aibos_api.core.db import SessionFactory, create_engine, create_session_factory
from sqlalchemy import text

from tests.integration.test_businesses import (
    AuthUsers,
    Seed,
    Target,
    read_ids,
    refusal,
    seed,
    throwaway,
)
from tests.integration.test_snapshots import HASH, snapshot_sql
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["throwaway"]

pytestmark = pytest.mark.anyio

DB_PREFIX = "t306s_"
CHECK, UNIQUE, FOREIGN_KEY, DENIED = "23514", "23505", "23503", "42501"
OTHER_HASH = "b" * 64
GENERATED = "428C9"


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


@pytest.fixture
async def sessions(throwaway: Target) -> AsyncIterator[SessionFactory]:
    engine = create_engine(throwaway.settings)
    try:
        yield create_session_factory(engine)
    finally:
        await engine.dispose()


def draft_sql(
    business: uuid.UUID, *, content_hash: str = HASH, draft_id: str = ""
) -> str:
    """A draft snapshot row (no version) as `postgres`."""
    return (
        "insert into public.snapshots (business_id, schema_version, document, "
        f"content_hash, size_chars, published_by{', id' if draft_id else ''}) "
        f"values ('{business}', 1, '{{}}'::jsonb, '{content_hash}', 2, "
        f"'{business}'{', ' + repr(draft_id) if draft_id else ''})"
    )


def run_sql(
    business: uuid.UUID,
    snapshot: uuid.UUID,
    *,
    run_id: uuid.UUID | None = None,
    mode: str = "text",
    count: int = 3,
    who: str | None = None,
) -> str:
    columns = "business_id, snapshot_id, mode, scenario_count, generator_version, "
    columns += "prompt_version, clock_at, started_by" + (", id" if run_id else "")
    values = (
        f"'{business}', '{snapshot}', '{mode}', {count}, 'scenarios-v1', "
        f"'receptionist-v7', '2027-03-01 08:00+00', {who or repr(str(business))}"
        + (f", '{run_id}'" if run_id else "")
    )
    return f"insert into public.simulation_runs ({columns}) values ({values})"


def result_sql(
    business: uuid.UUID,
    run: uuid.UUID,
    key: str = "unknown",
    ordinal: int = 1,
    *,
    checks: str = "'[]'",
    cost: str = "0.01",
    conversation: str = "null",
) -> str:
    return (
        "insert into public.simulation_results (business_id, run_id, scenario_key, "
        "ordinal, kind, conversation_id, passed, checks, cost_usd) values "
        f"('{business}', '{run}', '{key}', {ordinal}, 'unknown', {conversation}, true, "
        f"{checks}::jsonb, {cost})"
    )


def point(business: uuid.UUID, snapshot: uuid.UUID) -> str:
    return (
        "insert into public.active_snapshots (business_id, snapshot_id) "
        f"values ('{business}', '{snapshot}')"
    )


# --- D1: a draft is a snapshot row with no version ---------------------------------


def test_a_draft_has_no_version_and_one_row_per_hash_in_a_business(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    a, b = seed(throwaway, Seed(auth_users[0].id, "A"), Seed(auth_users[1].id, "B"))
    who = str(auth_users[0].id)
    ok = {
        "draft_a": draft_sql(a),
        "another_hash": draft_sql(a, content_hash=OTHER_HASH),
        "same_hash_in_b": draft_sql(b),
        # Published rows are numbered and not in the draft index: a published row with a
        # draft's hash is allowed (store_draft reuses it, in code), and so is a second.
        "published_same_hash": snapshot_sql(a, 1, published_by=who),
        "published_again": snapshot_sql(a, 2, published_by=who),
    }
    assert throwaway.sqlstates(ok) == dict.fromkeys(ok)
    assert throwaway.sqlstates({"second_draft_same_hash": draft_sql(a)}) == {
        "second_draft_same_hash": UNIQUE
    }
    # Two drafts never collide on `(business_id, version)`: null is never equal to null.
    assert throwaway.sql(
        f"select count(*) from public.snapshots where business_id = '{a}' "
        "and version is null"
    ) == ["2"]


def test_a_version_number_is_still_unique_and_positive_beside_drafts(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    (a,) = seed(throwaway, Seed(auth_users[0].id))
    who = str(auth_users[0].id)
    throwaway.sql(draft_sql(a))
    throwaway.sql(snapshot_sql(a, 1, published_by=who, content_hash=OTHER_HASH))
    found = throwaway.sqlstates(
        {
            "version_again": snapshot_sql(
                a, 1, published_by=who, content_hash="c" * 64
            ),
            "version_zero": snapshot_sql(a, 0, published_by=who, content_hash="d" * 64),
        }
    )
    assert found == {"version_again": UNIQUE, "version_zero": CHECK}


def test_the_live_pointer_can_never_name_a_draft_even_as_postgres(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    (a,) = seed(throwaway, Seed(auth_users[0].id))
    who = str(auth_users[0].id)
    draft, published = uuid.uuid4(), uuid.uuid4()
    throwaway.sql(draft_sql(a, draft_id=str(draft)))
    throwaway.sql(snapshot_sql(a, 1, published_by=who, snapshot_id=published))
    # The control: a pointer at a published row works, and so does moving it.
    assert throwaway.sqlstates({"published": point(a, published)}) == {
        "published": None
    }
    found = throwaway.sqlstates(
        {
            "move_to_draft": (
                f"update public.active_snapshots set snapshot_id = '{draft}' "
                f"where business_id = '{a}'"
            ),
        }
    )
    assert found == {"move_to_draft": FOREIGN_KEY}
    throwaway.sql(f"delete from public.active_snapshots where business_id = '{a}'")
    assert throwaway.sqlstates({"first_pointer_at_draft": point(a, draft)}) == {
        "first_pointer_at_draft": FOREIGN_KEY
    }
    assert throwaway.sql(
        f"select count(*) from public.active_snapshots where business_id = '{a}'"
    ) == ["0"]


def test_published_id_is_generated_and_cannot_be_written(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    (a,) = seed(throwaway, Seed(auth_users[0].id))
    snapshot = uuid.uuid4()
    throwaway.sql(
        snapshot_sql(a, 1, published_by=str(auth_users[0].id), snapshot_id=snapshot)
    )
    throwaway.sql(draft_sql(a, content_hash=OTHER_HASH))
    assert throwaway.sql(
        "select (published_id = id)::text from public.snapshots "
        f"where id = '{snapshot}'"
    ) == ["true"]
    assert throwaway.sql(
        f"select count(*) from public.snapshots where business_id = '{a}' "
        "and version is null and published_id is null"
    ) == ["1"]
    write = (
        "insert into public.snapshots (business_id, version, schema_version, document, "
        "content_hash, size_chars, published_by, published_id) values "
        f"('{a}', 2, 1, '{{}}'::jsonb, '{'e' * 64}', 2, '{auth_users[0].id}', "
        f"'{snapshot}')"
    )
    # A generated column refuses a value (SQLSTATE 428C9).
    assert throwaway.sqlstates({"write_it": write}) == {"write_it": GENERATED}


# --- D2: the two tables ----------------------------------------------------------


def test_a_run_and_its_results_are_checked_and_keyed_by_run_and_scenario(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    a, b = seed(throwaway, Seed(auth_users[0].id, "A"), Seed(auth_users[1].id, "B"))
    snap_a, snap_b, run = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    throwaway.sql(draft_sql(a, draft_id=str(snap_a)))
    throwaway.sql(draft_sql(b, draft_id=str(snap_b)))
    ok = {
        "run": run_sql(a, snap_a, run_id=run),
        "run_whatsapp": run_sql(a, snap_a, mode="whatsapp"),
    }
    assert throwaway.sqlstates(ok) == dict.fromkeys(ok)
    found = throwaway.sqlstates(
        {
            "mode": run_sql(a, snap_a, mode="voice"),
            "no_scenarios": run_sql(a, snap_a, count=0),
            "too_many": run_sql(a, snap_a, count=201),
            "other_business_snapshot": run_sql(a, snap_b),
            "unknown_snapshot": run_sql(a, uuid.uuid4()),
        }
    )
    assert found == {
        "mode": CHECK,
        "no_scenarios": CHECK,
        "too_many": CHECK,
        "other_business_snapshot": FOREIGN_KEY,
        "unknown_snapshot": FOREIGN_KEY,
    }
    assert throwaway.sqlstates({"first": result_sql(a, run)}) == {"first": None}
    found = throwaway.sqlstates(
        {
            "same_key_again": result_sql(a, run, "unknown", 2),
            "same_ordinal": result_sql(a, run, "other", 1),
            "unknown_run": result_sql(a, uuid.uuid4(), "k", 2),
            "other_business_run": result_sql(b, run, "k", 2),
            "bad_key": result_sql(a, run, "Bad Key", 2),
            "ordinal_zero": result_sql(a, run, "k0", 0),
            "checks_not_array": result_sql(a, run, "k1", 2, checks="'{}'"),
            "checks_too_big": result_sql(
                a, run, "k2", 3, checks="('[\"' || repeat('x', 17000) || '\"]')"
            ),
            "negative_cost": result_sql(a, run, "k3", 4, cost="-1"),
            "other_business_chat": result_sql(
                a, run, "k4", 5, conversation=f"'{uuid.uuid4()}'"
            ),
        }
    )
    assert found == {
        "same_key_again": UNIQUE,
        "same_ordinal": UNIQUE,
        "unknown_run": FOREIGN_KEY,
        "other_business_run": FOREIGN_KEY,
        "bad_key": CHECK,
        "ordinal_zero": CHECK,
        "checks_not_array": CHECK,
        "checks_too_big": CHECK,
        "negative_cost": CHECK,
        "other_business_chat": FOREIGN_KEY,
    }
    # A scenario of a second run may use the same key.
    other = uuid.uuid4()
    throwaway.sql(run_sql(a, snap_a, run_id=other))
    assert throwaway.sqlstates({"again": result_sql(a, other)}) == {"again": None}


async def test_only_an_owner_or_an_administrator_starts_a_run_naming_themselves(
    throwaway: Target, sessions: SessionFactory, auth_users: AuthUsers
) -> None:
    user, other = auth_users[0].id, auth_users[1].id
    owner, admin, operator, viewer = seed(
        throwaway,
        Seed(user, "O", role="owner"),
        Seed(user, "Ad", role="administrator"),
        Seed(user, "Op", role="operator"),
        Seed(user, "V", role="viewer"),
    )
    snapshots = {}
    for business in (owner, admin, operator, viewer):
        snapshots[business] = uuid.uuid4()
        throwaway.sql(draft_sql(business, draft_id=str(snapshots[business])))

    def run(business: uuid.UUID, who: uuid.UUID) -> str:
        return run_sql(business, snapshots[business], who=f"'{who}'")

    assert await refusal(sessions, user, run(owner, user)) is None
    assert await refusal(sessions, user, run(admin, user)) is None
    assert await refusal(sessions, user, run(operator, user)) == DENIED
    assert await refusal(sessions, user, run(viewer, user)) == DENIED
    # Naming another member as the starter is refused too.
    assert await refusal(sessions, user, run(owner, other)) == DENIED
    # Every member reads the runs, as `authenticated` through RLS (an owner-only SELECT
    # policy turns this red); nobody rewrites or removes one.
    runs = "select business_id from public.simulation_runs"
    for business in (operator, viewer):  # the owner's and the administrator's are there
        throwaway.sql(run_sql(business, snapshots[business]))
    seen = await read_ids(sessions, user, runs)
    assert sorted(seen) == sorted([owner, admin, operator, viewer]), seen
    # The stranger of all four sees none.
    assert await read_ids(sessions, other, runs) == []
    for sql in (
        "update public.simulation_runs set scenario_count = 1",
        "delete from public.simulation_runs",
        "truncate table public.simulation_runs",
    ):
        assert await refusal(sessions, user, sql) == DENIED, sql


async def test_a_viewer_and_an_operator_read_results_and_nobody_writes_one(
    throwaway: Target, sessions: SessionFactory, auth_users: AuthUsers
) -> None:
    user, stranger = auth_users[0].id, auth_users[1].id
    (viewer_of, operator_of) = seed(
        throwaway, Seed(user, "V", role="viewer"), Seed(user, "Op", role="operator")
    )
    business = viewer_of
    runs: dict[uuid.UUID, uuid.UUID] = {}
    for member in (viewer_of, operator_of):
        snapshot, runs[member] = uuid.uuid4(), uuid.uuid4()
        throwaway.sql(draft_sql(member, draft_id=str(snapshot)))
        throwaway.sql(run_sql(member, snapshot, run_id=runs[member]))
        throwaway.sql(result_sql(member, runs[member]))
    run = runs[viewer_of]
    # The member reads runs and results through RLS as `authenticated`: both tables, a
    # viewer and an operator alike (an owner-only SELECT policy turns this red).
    for table in ("simulation_runs", "simulation_results"):
        sql = f"select business_id from public.{table}"
        assert sorted(await read_ids(sessions, user, sql)) == sorted(
            [viewer_of, operator_of]
        ), table
        assert await read_ids(sessions, stranger, sql) == [], table
    for sql in (
        result_sql(business, run, "another", 2),
        "update public.simulation_results set passed = false",
        "delete from public.simulation_results",
    ):
        assert await refusal(sessions, user, sql) == DENIED, sql
    assert throwaway.sql(
        "select passed::text from public.simulation_results "
        f"where business_id = '{business}'"
    ) == ["true"]


def test_deleting_a_business_deletes_its_runs_and_results(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    (business,) = seed(throwaway, Seed(auth_users[0].id))
    snapshot, run = uuid.uuid4(), uuid.uuid4()
    throwaway.sql(draft_sql(business, draft_id=str(snapshot)))
    throwaway.sql(run_sql(business, snapshot, run_id=run))
    throwaway.sql(result_sql(business, run))
    throwaway.sql(f"delete from public.businesses where id = '{business}'")
    for table in ("simulation_results", "simulation_runs", "snapshots"):
        assert throwaway.sql(
            f"select count(*) from public.{table} where business_id = '{business}'"
        ) == ["0"]


_ = text
