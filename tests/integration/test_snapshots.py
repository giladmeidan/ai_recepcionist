"""The snapshot tables (T101 step 1): what the database itself refuses, and the way two
publishes of one business are made to take turns.

THROWAWAY ONLY, like `test_brain.py`: a fresh database `t101s_*`, never the shared one.
The isolation matrix, the append-only rule of the self-check and the policies' shape are
in `tests/tenant-isolation`. Step 3 adds the service tests (publish, rollback, audit) to
this file.
"""

import asyncio
import uuid
from collections.abc import AsyncIterator, Iterator
from typing import Any

import pytest
from aibos_api.core.db import SessionFactory, create_engine, create_session_factory
from aibos_api.modules.identity.service import UserContext, user_session_scope
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from tests.integration.test_businesses import (
    AuthUsers,
    Seed,
    Target,
    refusal,
    seed,
    throwaway,
)
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["throwaway"]

pytestmark = pytest.mark.anyio

DB_PREFIX = "t101s_"
CHECK, UNIQUE, FOREIGN_KEY, NOT_NULL = "23514", "23505", "23503", "23502"
HASH = "a" * 64
COLUMNS = "business_id, version, schema_version, document, content_hash, size_chars"


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    """A fresh database `t101s_*` with every migration applied; dropped at the end."""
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


def snapshot_sql(
    business: uuid.UUID,
    version: int = 1,
    *,
    schema_version: str = "1",
    document: str = "'{}'",
    content_hash: str | None = None,
    size_chars: str = "2",
    published_by: str | None = None,
    snapshot_id: uuid.UUID | None = None,
) -> str:
    """One snapshot row as `postgres` (which has no caller, so it names `published_by`
    unless the case is about its absence)."""
    columns = (
        COLUMNS
        + (", id" if snapshot_id else "")
        + (", published_by" if published_by else "")
    )
    values = (
        f"'{business}', {version}, {schema_version}, {document}::jsonb, "
        f"'{content_hash or HASH}', {size_chars}"
        + (f", '{snapshot_id}'" if snapshot_id else "")
        + (f", '{published_by}'" if published_by else "")
    )
    return f"insert into public.snapshots ({columns}) values ({values})"


def test_a_snapshot_row_has_a_version_a_hash_a_size_and_a_document_object(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    a, b = seed(throwaway, Seed(auth_users[0].id, "A"), Seed(auth_users[1].id, "B"))
    who = str(auth_users[0].id)
    ok = {
        "a1": snapshot_sql(a, 1, published_by=who),
        "a2": snapshot_sql(a, 2, published_by=who, size_chars="60000"),
        # The same version in another business is a different key.
        "b1": snapshot_sql(b, 1, published_by=who),
    }
    assert throwaway.sqlstates(ok) == dict.fromkeys(ok)
    bad = {
        "second_version_one": (snapshot_sql(a, 1, published_by=who), UNIQUE),
        "version_zero": (snapshot_sql(a, 0, published_by=who), CHECK),
        "schema_version_zero": (
            snapshot_sql(a, 3, schema_version="0", published_by=who),
            CHECK,
        ),
        "document_is_an_array": (
            snapshot_sql(a, 3, document="'[]'", published_by=who),
            CHECK,
        ),
        "document_is_a_string": (
            snapshot_sql(a, 3, document="'\"x\"'", published_by=who),
            CHECK,
        ),
        "hash_in_capitals": (
            snapshot_sql(a, 3, content_hash="A" * 64, published_by=who),
            CHECK,
        ),
        "hash_too_short": (
            snapshot_sql(a, 3, content_hash="a" * 63, published_by=who),
            CHECK,
        ),
        "empty_size": (snapshot_sql(a, 3, size_chars="0", published_by=who), CHECK),
        "size_over_the_limit": (
            snapshot_sql(a, 3, size_chars="60001", published_by=who),
            CHECK,
        ),
        "nobody_published_it": (snapshot_sql(a, 3), NOT_NULL),
    }
    assert throwaway.sqlstates({k: sql for k, (sql, _) in bad.items()}) == {
        k: state for k, (_, state) in bad.items()
    }
    assert throwaway.sql(
        f"select version from public.snapshots where business_id = '{a}' order by 1"
    ) == ["1", "2"]


def test_a_live_pointer_to_another_business_s_snapshot_is_refused_even_as_postgres(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    a, b = seed(throwaway, Seed(auth_users[0].id, "A"), Seed(auth_users[1].id, "B"))
    who = str(auth_users[0].id)
    mine, theirs = uuid.uuid4(), uuid.uuid4()
    throwaway.sql(snapshot_sql(a, 1, published_by=who, snapshot_id=mine))
    throwaway.sql(snapshot_sql(b, 1, published_by=who, snapshot_id=theirs))

    def point(business: uuid.UUID, snapshot: uuid.UUID) -> str:
        return (
            "insert into public.active_snapshots (business_id, snapshot_id) "
            f"values ('{business}', '{snapshot}')"
        )

    # The control: a pointer inside its business works.
    assert throwaway.sqlstates({"own_snapshot": point(a, mine)}) == {
        "own_snapshot": None
    }
    # B has no pointer yet, so each refusal below is about the snapshot's business.
    found = throwaway.sqlstates(
        {
            "other_business_for_b": point(b, mine),
            "random_snapshot": point(b, uuid.uuid4()),
            "move_a_to_b_s_snapshot": (
                f"update public.active_snapshots set snapshot_id = '{theirs}' "
                f"where business_id = '{a}'"
            ),
            "move_a_s_row_to_b": (
                f"update public.active_snapshots set business_id = '{b}' "
                f"where business_id = '{a}'"
            ),
        }
    )
    assert found == dict.fromkeys(found, FOREIGN_KEY)
    assert throwaway.sql(
        f"select snapshot_id from public.active_snapshots where business_id = '{a}'"
    ) == [str(mine)]
    assert throwaway.sql(
        f"select count(*) from public.active_snapshots where business_id = '{b}'"
    ) == ["0"]


def test_deleting_a_business_deletes_its_snapshots_and_its_live_pointer(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    (business,) = seed(throwaway, Seed(auth_users[0].id))
    snapshot = uuid.uuid4()
    throwaway.sql(
        snapshot_sql(
            business, 1, published_by=str(auth_users[0].id), snapshot_id=snapshot
        )
    )
    throwaway.sql(
        "insert into public.active_snapshots (business_id, snapshot_id) "
        f"values ('{business}', '{snapshot}')"
    )
    throwaway.sql(f"delete from public.businesses where id = '{business}'")
    for table in ("snapshots", "active_snapshots"):
        assert throwaway.sql(
            f"select count(*) from public.{table} where business_id = '{business}'"
        ) == ["0"]


async def test_the_owner_may_read_and_add_snapshots_and_never_change_or_remove_one(
    throwaway: Target, sessions: SessionFactory, auth_users: AuthUsers
) -> None:
    owner = auth_users[0].id
    (business,) = seed(throwaway, Seed(owner, role="owner"))
    snapshot = uuid.uuid4()
    insert = (
        f"insert into public.snapshots (id, {COLUMNS}) "
        f"values (:id, :b, 1, 1, cast('{{}}' as jsonb), '{HASH}', 2)"
    )
    async with user_session_scope(sessions, UserContext(user_id=owner)) as db:
        await db.execute(text(insert), {"id": snapshot, "b": business})
    # The control: the owner reads it back, as its own publisher (the default).
    async with user_session_scope(sessions, UserContext(user_id=owner)) as db:
        row = (
            await db.execute(
                text(
                    "select version, published_by from public.snapshots where id = :id"
                ),
                {"id": snapshot},
            )
        ).one()
    assert tuple(row) == (1, owner)
    hashes = (
        f"select md5(s::text) from public.snapshots s where business_id = '{business}'"
    )
    before = throwaway.sql(hashes)
    for sql in (
        "update public.snapshots set size_chars = 3 where id = :id",
        "update public.snapshots set document = '[]'::jsonb where id = :id",
        "delete from public.snapshots where id = :id",
    ):
        assert await refusal(sessions, owner, sql, id=snapshot) == "42501", sql
    assert await refusal(sessions, owner, "truncate table public.snapshots") == "42501"
    assert throwaway.sql(hashes) == before


# --- the schema supports a race-free version number (criterion 9, used by step 3) -----


def next_version(business: uuid.UUID) -> tuple[str, dict[str, Any]]:
    sql = (
        "select coalesce(max(version), 0) + 1 from public.snapshots "
        "where business_id = :b"
    )
    return sql, {"b": business}


async def publish_like(
    sessions: SessionFactory,
    user: uuid.UUID,
    business: uuid.UUID,
    *,
    entered: asyncio.Event | None = None,
    hold: asyncio.Event | None = None,
) -> int:
    """What publish does with the privileges the publisher has: take the business's
    advisory lock, compute the next version, insert the snapshot, and insert the pointer
    or move it. `entered` is set once the lock is held, and the transaction waits on
    `hold` before it goes on (so a test can start a second publish in between)."""
    async with user_session_scope(sessions, UserContext(user_id=user)) as db:
        await take_publish_lock(db, business)
        if entered is not None:
            entered.set()
        if hold is not None:
            await hold.wait()
        sql, params = next_version(business)
        version = int((await db.execute(text(sql), params)).scalar_one())
        snapshot = (
            await db.execute(
                text(
                    f"insert into public.snapshots ({COLUMNS}) values "
                    f"(:b, :v, 1, cast('{{}}' as jsonb), '{HASH}', 2) returning id"
                ),
                {"b": business, "v": version},
            )
        ).scalar_one()
        await db.execute(
            text(
                "insert into public.active_snapshots (business_id, snapshot_id) "
                "values (:b, :s) on conflict (business_id) do update set "
                "snapshot_id = excluded.snapshot_id, updated_at = now()"
            ),
            {"b": business, "s": snapshot},
        )
        return version


async def take_publish_lock(db: AsyncSession, business: uuid.UUID) -> None:
    await db.execute(
        text(
            "select pg_advisory_xact_lock(hashtext('snapshots.publish'), hashtext(:b))"
        ),
        {"b": str(business)},
    )


async def test_two_publishes_of_one_business_take_turns_and_never_share_a_version(
    throwaway: Target, sessions: SessionFactory, auth_users: AuthUsers
) -> None:
    owner = auth_users[0].id
    (business,) = seed(throwaway, Seed(owner))
    # No pointer row exists yet: this is the very first publish, so there is nothing a
    # row lock could hold, and the advisory lock is what keeps the second one behind it.
    assert throwaway.sql(
        f"select count(*) from public.active_snapshots where business_id = '{business}'"
    ) == ["0"]
    entered, hold = asyncio.Event(), asyncio.Event()
    first = asyncio.create_task(
        publish_like(sessions, owner, business, entered=entered, hold=hold)
    )
    await asyncio.wait_for(entered.wait(), 3)
    second = asyncio.create_task(publish_like(sessions, owner, business))
    await asyncio.sleep(0.5)
    assert not second.done(), "the second publish went on while the first held the lock"
    hold.set()
    assert await asyncio.wait_for(first, 3) == 1
    assert await asyncio.wait_for(second, 3) == 2
    assert throwaway.sql(
        "select version from public.snapshots "
        f"where business_id = '{business}' order by 1"
    ) == ["1", "2"]
    # The pointer is one row and ends at the second publish, inserted once, then moved.
    assert throwaway.sql(
        f"select s.version from public.active_snapshots a join public.snapshots s "
        f"on s.business_id = a.business_id and s.id = a.snapshot_id "
        f"where a.business_id = '{business}'"
    ) == ["2"]


async def test_the_lock_of_one_business_does_not_hold_another_business_back(
    throwaway: Target, sessions: SessionFactory, auth_users: AuthUsers
) -> None:
    a, b = seed(throwaway, Seed(auth_users[0].id, "A"), Seed(auth_users[1].id, "B"))
    entered, hold = asyncio.Event(), asyncio.Event()
    holding = asyncio.create_task(
        publish_like(sessions, auth_users[0].id, a, entered=entered, hold=hold)
    )
    await asyncio.wait_for(entered.wait(), 3)
    # B publishes while A's transaction is open and holding its lock.
    assert await asyncio.wait_for(publish_like(sessions, auth_users[1].id, b), 3) == 1
    hold.set()
    assert await asyncio.wait_for(holding, 3) == 1
