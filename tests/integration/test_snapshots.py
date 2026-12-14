"""The snapshot tables (T101 step 1): what the database itself refuses, and the way two
publishes of one business are made to take turns.

THROWAWAY ONLY, like `test_brain.py`: a fresh database `t101s_*`, never the shared
one. The isolation matrix, the append-only rule of the self-check and the policies'
shape are in `tests/tenant-isolation`. Step 3's service tests (publish, rollback,
audit, the races of criterion 9, the roles) follow the database tests and run as the
business's real users.
"""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from aibos_api.app import create_app
from aibos_api.core.db import (
    SessionFactory,
    create_engine,
    create_session_factory,
    is_database_unavailable,
)
from aibos_api.core.errors import AppError
from aibos_api.modules.brain.models import ConfigurationData, EntryKind, OutsideHours
from aibos_api.modules.brain.service import read_brain
from aibos_api.modules.identity import _auth_context
from aibos_api.modules.identity.service import (
    UserContext,
    UserSessionDep,
    user_session_scope,
)
from aibos_api.modules.proposals.entries import match_key
from aibos_api.modules.proposals.owner import save_configuration
from aibos_api.modules.snapshots import service as snapshots
from aibos_api.modules.snapshots.service import (
    PublishRefused,
    SnapshotCorrupt,
    get_live_snapshot,
    get_snapshot,
    list_snapshots,
    publish,
    publish_view,
    rollback,
    take_publish_lock,
)
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from tests.integration.test_brain import events, scope
from tests.integration.test_businesses import (
    AuthUsers,
    Seed,
    Target,
    refusal,
    seed,
    throwaway,
)
from tests.support.publishable import (
    READER,
    complete_critical_facts,
    publish_draft,
    run_on_draft,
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


def test_the_stored_document_is_bounded_whatever_size_chars_says(
    throwaway: Target, auth_users: AuthUsers
) -> None:
    """`size_chars` is written by the caller, so the database also bounds the document
    it stores: at most 500,000 bytes of its text form (review N1: 20 MB beside a size
    of 2). The limit is generous: the largest legal document, 60,000 characters of
    4-byte emoji, and the worst whitespace blow-up of jsonb's text form, both fit."""
    (business,) = seed(throwaway, Seed(auth_users[0].id))
    who = str(auth_users[0].id)

    def padded(octets: int) -> str:
        # `{"a": "xxx"}` is 9 bytes more than the string inside it.
        return f"jsonb_build_object('a', repeat('x', {octets - 9}))"

    cases = {
        # The edge: exactly 500,000 bytes is kept, one more is refused.
        "at_the_limit": (
            snapshot_sql(business, 1, document=padded(500_000), published_by=who),
            None,
        ),
        "one_byte_over": (
            snapshot_sql(business, 2, document=padded(500_001), published_by=who),
            CHECK,
        ),
        # What the caller says about the size does not matter.
        "twenty_megabytes": (
            snapshot_sql(
                business,
                3,
                document=padded(20_000_000),
                size_chars="2",
                published_by=who,
            ),
            CHECK,
        ),
        # The largest legal documents: 60,000 emoji (4 bytes each, 240,000 bytes)...
        "legal_emoji": (
            snapshot_sql(
                business,
                4,
                document="jsonb_build_object('a', repeat('😀', 59_990))",
                size_chars="60000",
                published_by=who,
            ),
            None,
        ),
        # ... and 30,000 one-digit numbers, where jsonb adds a space after each comma
        # (about 60,000 characters compact, 90,000 bytes as jsonb prints it).
        "legal_numbers": (
            snapshot_sql(
                business,
                5,
                document=(
                    "(select jsonb_build_object('a', jsonb_agg(1)) "
                    "from generate_series(1, 29_995))"
                ),
                size_chars="60000",
                published_by=who,
            ),
            None,
        ),
    }
    # The statements pass `document` as a jsonb expression, which `snapshot_sql` casts.
    found = throwaway.sqlstates({name: sql for name, (sql, _) in cases.items()})
    assert found == {name: state for name, (_, state) in cases.items()}
    kept = throwaway.sql(
        f"select version, octet_length(document::text) from public.snapshots "
        f"where business_id = '{business}' order by 1"
    )
    assert [line.split("|")[0] for line in kept] == ["1", "4", "5"]
    assert kept[0] == "1|500000"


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


# --- the services (T101 step 3) -----------------------------------------------

CUT = "תספורת"


def fill(target: Target, business: uuid.UUID, *, services: bool = True) -> None:
    """A complete Brain, as `postgres` (the Brain services are step 2's tests): weekly
    hours Sunday to Thursday, a closed Saturday, four services (one priced fixed, one
    `from`, one on consultation, one `from` with no duration), a location, and what
    the gates need besides (`complete_critical_facts`: Friday, a phone and five
    policies; the handoff gate passes on T301's default rules)."""
    sql = [
        (
            "insert into public.business_hours "
            "(business_id, weekday, opens_at, closes_at) "
            f"select '{business}', d, '09:00', '17:00' from generate_series(0, 4) d"
        ),
        (
            "insert into public.business_hours (business_id, weekday, is_closed) "
            f"values ('{business}', 6, true)"
        ),
        (
            "insert into public.business_locations (business_id, city) "
            f"values ('{business}', 'תל אביב')"
        ),
    ]
    if services:
        sql.append(
            "insert into public.services (business_id, name, price_kind, "
            "price_amount, duration_minutes) values "
            f"('{business}', '{CUT}', 'fixed', 180, 45), "
            f"('{business}', 'צבע', 'from', 250.5, 90), "
            f"('{business}', 'ייעוץ', 'on_consultation', null, null), "
            f"('{business}', 'פן', 'from', 70, null)"
        )
    target.sql("; ".join(sql))
    complete_critical_facts(target, business)


def set_price(target: Target, business: uuid.UUID, amount: str) -> None:
    target.sql(
        f"update public.services set price_amount = {amount} "
        f"where business_id = '{business}' and name = '{CUT}'"
    )


def state(target: Target, business: uuid.UUID) -> tuple[list[str], list[str], int]:
    """Snapshot rows (md5 of each, by version), the pointer, and the publish events."""
    rows = target.sql(
        f"select version || ':' || md5(s::text) from public.snapshots s "
        f"where business_id = '{business}' and version is not null order by version"
    )
    pointer = target.sql(
        "select snapshot_id from public.active_snapshots "
        f"where business_id = '{business}'"
    )
    audit = int(
        target.sql(
            "select count(*) from public.audit_events "
            f"where business_id = '{business}' and action like 'snapshot.%'"
        )[0]
    )
    return rows, pointer, audit


def snapshot_events(target: Target, business: uuid.UUID) -> list[Any]:
    return [e for e in events(target, business) if e[0].startswith("snapshot.")]


async def test_publish_makes_version_one_live_and_audits_codes_only(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    owner = auth_users[0].id
    (business,) = seed(throwaway, Seed(owner))
    fill(throwaway, business)
    async with scope(sessions, owner) as session:
        assert await get_live_snapshot(session, business) is None  # nothing yet
        result = await publish_draft(session, business)
    assert result.created and result.snapshot.version == 1 and result.snapshot.is_live
    async with scope(sessions, owner) as session:
        live = await get_live_snapshot(session, business)
        by_id = await get_snapshot(session, business, result.snapshot.id)
        listed = await list_snapshots(session, business)
    assert live is not None and live == by_id  # read back, verified against its hash
    assert live.content_hash == result.snapshot.content_hash
    assert [(s.version, s.is_live) for s in listed] == [(1, True)]
    assert live.document.business.name == "Salon"
    # What the database holds is the document as the model made it, in characters.
    assert throwaway.sql(
        f"select size_chars, length(document::text) > 0 from public.snapshots "
        f"where business_id = '{business}' and version is not null"
    ) == [f"{live.size_chars}|t"]
    (event,) = snapshot_events(throwaway, business)
    assert event[:4] == ("snapshot.published", "snapshot", str(live.id), str(owner))
    assert event[4] == {
        "version": 1,
        "previous_version": None,
        "schema_version": 2,
        "size_chars": live.size_chars,
    }
    assert all(isinstance(v, int | type(None)) for v in event[4].values())


async def test_a_failing_audit_write_leaves_no_snapshot_and_no_pointer_move(
    throwaway: Target,
    auth_users: AuthUsers,
    sessions: SessionFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = auth_users[0].id
    (business,) = seed(throwaway, Seed(owner))
    fill(throwaway, business)

    async def failing(*_: Any, **__: Any) -> None:
        raise RuntimeError("the audit write failed")

    with monkeypatch.context() as broken:
        broken.setattr(snapshots, "record", failing)
        async with scope(sessions, owner) as session:
            with pytest.raises(RuntimeError, match="audit"):
                await publish_draft(session, business)  # the first publish
            # The caller carries on in the same transaction: nothing was kept.
    assert state(throwaway, business) == ([], [], 0)
    async with scope(sessions, owner) as session:
        assert (await publish_draft(session, business)).snapshot.version == 1  # not 2
    set_price(throwaway, business, "190")
    async with scope(sessions, owner) as session:
        assert (await publish_draft(session, business)).snapshot.version == 2
    set_price(throwaway, business, "200")
    before = state(throwaway, business)
    with monkeypatch.context() as broken:
        broken.setattr(snapshots, "record", failing)
        async with scope(sessions, owner) as session:
            with pytest.raises(RuntimeError, match="audit"):
                await publish_draft(session, business)  # the pointer stays on v2
            with pytest.raises(RuntimeError, match="audit"):
                await rollback(session, business, 1)  # and does not move to v1
    assert state(throwaway, business) == before


async def test_publishing_again_with_nothing_changed_returns_the_live_version(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    owner = auth_users[0].id
    (business,) = seed(throwaway, Seed(owner))
    fill(throwaway, business)
    async with scope(sessions, owner) as session:
        first = await publish_draft(session, business)
    before = state(throwaway, business)
    async with scope(sessions, owner) as session:
        again = await publish_draft(session, business)
    assert not again.created and again.snapshot == first.snapshot
    assert state(throwaway, business) == before


async def test_publish_writes_a_version_two_document_with_the_configuration(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    """T301: no configuration row publishes the defaults; saving the defaults changes
    nothing; a chosen configuration is the next version, whole, and the older version
    stays as it was."""
    owner = auth_users[0].id
    (business,) = seed(throwaway, Seed(owner))
    fill(throwaway, business)
    async with scope(sessions, owner) as session:
        first = await publish_draft(session, business)
        live = await get_live_snapshot(session, business)
    assert live is not None and first.snapshot.schema_version == 2
    assert live.document.schema_version == 2
    assert live.document.configuration is not None
    assert live.document.configuration.book is False
    assert live.document.configuration.handoff_rules[0].condition == "asks_for_person"
    assert throwaway.sql(
        f"select document->>'schema_version', document->'configuration'->>'book' "
        f"from public.snapshots where business_id = '{business}' "
        "and version is not null"
    ) == ["2|false"]
    # The defaults saved are the same document: nothing new to publish.
    async with scope(sessions, owner) as session:
        await save_configuration(session, business, ConfigurationData())
        same = await publish_draft(session, business)
    assert not same.created and same.snapshot == first.snapshot
    # A chosen configuration is the next version.
    async with scope(sessions, owner) as session:
        await save_configuration(
            session,
            business,
            ConfigurationData(book=True, outside_hours=OutsideHours.MESSAGE_ONLY),
        )
    # Its own transaction: the run of the draft reads what was committed.
    async with scope(sessions, owner) as session:
        second = await publish_draft(session, business)
        newest = await get_snapshot(session, business, second.snapshot.id)
        older = await get_snapshot(session, business, first.snapshot.id)
    assert second.created and second.snapshot.version == 2
    assert newest.document.configuration is not None
    assert newest.document.configuration.book is True
    assert newest.document.configuration.outside_hours == "message_only"
    assert older.document.configuration is not None
    assert older.document.configuration.book is False


async def test_an_old_version_stays_as_it_was_and_the_new_one_has_the_new_price(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    owner = auth_users[0].id
    (business,) = seed(throwaway, Seed(owner))
    fill(throwaway, business)
    async with scope(sessions, owner) as session:
        first = (await publish_draft(session, business)).snapshot
        old = await get_snapshot(session, business, first.id)
    set_price(throwaway, business, "190.5")
    async with scope(sessions, owner) as session:
        still_live = await get_live_snapshot(session, business)
        assert still_live == old  # the Brain moved on; the live version did not
        second = await publish_draft(session, business)
    assert second.created and second.snapshot.version == 2
    async with scope(sessions, owner) as session:
        old_again = await get_snapshot(session, business, first.id)
        live = await get_live_snapshot(session, business)
        listed = await list_snapshots(session, business)
    # The same document and hash; only "is it live" moved.
    assert (old_again.document, old_again.content_hash) == (
        old.document,
        first.content_hash,
    )
    assert old.is_live and not old_again.is_live
    assert live is not None and live.version == 2
    prices = {
        v.version: next(s for s in v.document.services if s.name == CUT).price
        for v in (old_again, live)
    }
    assert [p.amount for p in prices.values() if p] == ["180.00", "190.50"]
    assert [(s.version, s.is_live) for s in listed] == [(2, True), (1, False)]
    # Unknown stays unknown in what was stored, not only in what was compiled.
    blow = next(s for s in live.document.services if s.name == "פן")
    # A price must be known now (a gate); a duration need not.
    assert blow.duration_minutes is None
    assert [d.day.value for d in live.document.hours.weekly] == [
        "sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday",
    ]  # fmt: skip


async def test_rollback_moves_the_pointer_only_and_the_next_publish_takes_a_new_number(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    owner = auth_users[0].id
    (business,) = seed(throwaway, Seed(owner))
    fill(throwaway, business)
    async with scope(sessions, owner) as session:
        v1 = (await publish_draft(session, business)).snapshot
    set_price(throwaway, business, "190")
    async with scope(sessions, owner) as session:
        v2 = (await publish_draft(session, business)).snapshot
    rows_before = state(throwaway, business)[0]
    async with scope(sessions, owner) as session:
        back = await rollback(session, business, 1)
    assert back.changed and back.snapshot.id == v1.id and back.snapshot.is_live
    rows, pointer, _ = state(throwaway, business)
    assert rows == rows_before  # no snapshot row changed
    assert pointer == [str(v1.id)]
    assert snapshot_events(throwaway, business)[-1][0] == "snapshot.rolled_back"
    assert snapshot_events(throwaway, business)[-1][2] == str(v1.id)
    assert snapshot_events(throwaway, business)[-1][4] == {
        "from_version": 2,
        "to_version": 1,
    }
    # Rolling back to what is live does nothing; an unknown version is not found.
    before = state(throwaway, business)
    async with scope(sessions, owner) as session:
        again = await rollback(session, business, 1)
    assert not again.changed and again.snapshot.id == v1.id
    for version in (3, 0, -1):
        async with scope(sessions, owner) as session:
            with pytest.raises(AppError) as refused:
                await rollback(session, business, version)
        assert (refused.value.code, refused.value.status_code) == ("not_found", 404)
    assert state(throwaway, business) == before
    # v1 is live again and the Brain equals v2: that is a change from the LIVE version.
    async with scope(sessions, owner) as session:
        v3 = await publish_draft(session, business)
    assert v3.created and v3.snapshot.version == 3
    assert v3.snapshot.content_hash == v2.content_hash  # the same Brain as v2
    assert v3.snapshot.id not in (v1.id, v2.id)
    assert [e[0] for e in snapshot_events(throwaway, business)] == [
        "snapshot.published",
        "snapshot.published",
        "snapshot.rolled_back",
        "snapshot.published",
    ]
    assert snapshot_events(throwaway, business)[-1][4]["previous_version"] == 1


async def test_a_brain_that_cannot_be_published_is_refused_and_writes_nothing(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    owner = auth_users[0].id
    empty, no_hours, big = seed(
        throwaway, Seed(owner, "E"), Seed(owner, "H"), Seed(owner, "B")
    )
    throwaway.sql(
        f"insert into public.business_locations (business_id, city) "
        f"values ('{empty}', 'Haifa')"
    )
    throwaway.sql(
        f"insert into public.services (business_id, name) values ('{no_hours}', 'Cut');"
        f"insert into public.business_hours (business_id, on_date, is_closed) "
        f"values ('{no_hours}', date '2027-04-22', true)"
    )
    fill(throwaway, big)
    throwaway.sql(
        f"insert into public.services (business_id, name, description) "
        f"select '{big}', 'S' || g, repeat('x', 1000) from generate_series(1, 70) g"
    )
    # The document gate says why the document cannot be published at all; the facts
    # gates say what else is missing (every case here is also missing critical facts).
    cases = {
        empty: ["no_services", "no_weekly_hours"],
        no_hours: ["no_weekly_hours"],  # dated days are not weekly hours
        big: ["document_too_large"],
    }
    for business, reasons in cases.items():
        before = state(throwaway, business)
        async with scope(sessions, owner) as session:
            with pytest.raises(PublishRefused) as refused:
                await publish_draft(session, business, run=False)
        details = {d.type: d.loc for d in refused.value.details or []}
        assert details["document"] == ["document", *reasons]
        assert "critical_facts" in details
        assert state(throwaway, business) == before == ([], [], 0)


async def test_only_the_owner_publishes_and_rolls_back_and_every_member_reads(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    owner, member = auth_users[0].id, auth_users[1].id
    (business,) = seed(throwaway, Seed(owner))
    fill(throwaway, business)
    async with scope(sessions, owner) as session:
        v1 = (await publish_draft(session, business)).snapshot
    set_price(throwaway, business, "190")
    async with scope(sessions, owner) as session:
        await publish_draft(session, business)
    for role in ("administrator", "operator", "viewer"):
        throwaway.sql(
            "delete from public.business_members "
            f"where business_id = '{business}' and user_id = '{member}'; "
            "insert into public.business_members (business_id, user_id, role) "
            f"values ('{business}', '{member}', '{role}')"
        )
        before = state(throwaway, business)
        for call in (
            lambda s: publish_draft(s, business),
            lambda s: rollback(s, business, 1),
        ):
            async with scope(sessions, member) as session:
                with pytest.raises(AppError) as refused:
                    await call(session)
            assert (refused.value.code, refused.value.status_code) == (
                "forbidden",
                403,
            ), role
        assert state(throwaway, business) == before
        async with scope(sessions, member) as session:
            assert (await get_live_snapshot(session, business)) is not None
            assert [s.version for s in await list_snapshots(session, business)] == [
                2,
                1,
            ]
            assert (await get_snapshot(session, business, v1.id)).version == 1


async def test_a_non_member_gets_the_answer_for_a_business_that_does_not_exist(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    owner, stranger = auth_users[0].id, auth_users[1].id
    (business,) = seed(throwaway, Seed(owner))
    fill(throwaway, business)
    async with scope(sessions, owner) as session:
        v1 = (await publish_draft(session, business)).snapshot
    before = state(throwaway, business)

    async def answers(target: uuid.UUID) -> list[tuple[str, int, str]]:
        found = []
        for call in (
            lambda s: publish_draft(s, target, run=False),
            lambda s: rollback(s, target, 1),
            lambda s: get_live_snapshot(s, target),
            lambda s: get_snapshot(s, target, v1.id),
            lambda s: list_snapshots(s, target),
        ):
            async with scope(sessions, stranger) as session:
                with pytest.raises(AppError) as refused:
                    await call(session)
            e = refused.value
            found.append((str(e.code), e.status_code, e.message))
        return found

    real, missing = await answers(business), await answers(uuid.uuid4())
    assert real == missing
    assert {(code, status) for code, status, _ in real} == {("not_found", 404)}
    assert state(throwaway, business) == before
    # A member of another business cannot read this one's snapshot through their own.
    (theirs,) = seed(throwaway, Seed(stranger, "Theirs"))
    async with scope(sessions, stranger) as session:
        with pytest.raises(AppError) as refused:
            await get_snapshot(session, theirs, v1.id)
    assert refused.value.code == "not_found"


FROZEN = Path(__file__).parents[2] / "packages/domain-schemas/snapshot-v1.frozen.json"


async def test_a_stored_version_one_snapshot_is_read_back_whatever_the_code_became(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    """The frozen v1 document, put in as a row exactly as an old publish left it, comes
    back through the service with its hash verified. The unit test proves the model
    parses it; this proves `get_snapshot` (the hash check, `jsonb`, the typed read)
    does."""
    owner = auth_users[0].id
    (business,) = seed(throwaway, Seed(owner))
    frozen = json.loads(FROZEN.read_text(encoding="utf-8"))
    row = uuid.uuid4()
    throwaway.sql(
        snapshot_sql(
            business,
            1,
            document="$j$" + json.dumps(frozen["document"], ensure_ascii=False) + "$j$",
            content_hash=frozen["content_hash"],
            size_chars=str(frozen["size_chars"]),
            published_by=str(owner),
            snapshot_id=row,
        )
        + f"; insert into public.active_snapshots (business_id, snapshot_id) "
        f"values ('{business}', '{row}')"
    )
    async with scope(sessions, owner) as session:
        live = await get_live_snapshot(session, business)
        by_id = await get_snapshot(session, business, row)
    assert live is not None and live == by_id
    assert (live.content_hash, live.size_chars) == (
        frozen["content_hash"],
        frozen["size_chars"],
    )
    assert live.document.business.name == "מספרת דנה"
    assert len(live.document.services) == 4
    # T301: a version 1 has no configuration; the reader says so and nothing else.
    assert (live.schema_version, live.document.schema_version) == (1, 1)
    assert live.document.configuration is None


async def test_a_member_of_two_businesses_cannot_reach_a_snapshot_through_the_other(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    """Row-Level Security lets this owner see both businesses, so only the service's own
    `business_id` filter keeps A's id away from B's snapshot (review Q7). B has two
    versions, A one: A's version 2 and B's snapshot ids are not A's."""
    user = auth_users[0].id
    a, b = seed(throwaway, Seed(user, "A"), Seed(user, "B"))
    fill(throwaway, a)
    fill(throwaway, b)
    async with scope(sessions, user) as session:
        a1 = (await publish_draft(session, a)).snapshot
        b1 = (await publish_draft(session, b)).snapshot
    set_price(throwaway, b, "190")
    async with scope(sessions, user) as session:
        b2 = (await publish_draft(session, b)).snapshot
    before = (state(throwaway, a), state(throwaway, b))
    for call in (
        lambda s: get_snapshot(s, a, b1.id),
        lambda s: get_snapshot(s, a, b2.id),
        lambda s: rollback(s, a, 2),  # B's version number, which A does not have
    ):
        async with scope(sessions, user) as session:
            with pytest.raises(AppError) as refused:
                await call(session)
        assert (refused.value.code, refused.value.status_code) == ("not_found", 404)
    assert (state(throwaway, a), state(throwaway, b)) == before
    # The controls: the same ids through their own business work, and A's own reads
    # show only A's snapshots.
    async with scope(sessions, user) as session:
        assert (await get_snapshot(session, b, b2.id)).version == 2
        assert [s.id for s in await list_snapshots(session, a)] == [a1.id]
        live = await get_live_snapshot(session, a)
    assert live is not None and live.id == a1.id


async def test_a_stored_snapshot_that_does_not_match_its_hash_or_size_is_never_served(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    """Nothing in the API can change a stored snapshot, so a mismatch is a fault (a
    restore gone wrong, someone's SQL as `postgres`): it is raised, never served to the
    receptionist (review Q9). Each case changes one thing, so each check is proved."""
    owner = auth_users[0].id
    (business,) = seed(throwaway, Seed(owner))
    fill(throwaway, business)
    async with scope(sessions, owner) as session:
        v1 = (await publish_draft(session, business)).snapshot
    where = f"where id = '{v1.id}'"

    def swap(where: str, old: str, new: str) -> str:
        return (
            "update public.snapshots set document = "
            f"replace(document::text, '\"{old}\"', '\"{new}\"')::jsonb {where}"
        )

    async def reads() -> list[bool]:
        """Whether each way of reading the document is refused."""
        refused = []
        calls: list[Callable[[Any], Awaitable[Any]]] = [
            lambda s: get_live_snapshot(s, business),
            lambda s: get_snapshot(s, business, v1.id),
        ]
        for call in calls:
            async with scope(sessions, owner) as session:
                try:
                    await call(session)
                except SnapshotCorrupt:
                    refused.append(True)
                else:
                    refused.append(False)
        return refused

    assert await reads() == [False, False]  # the control: the snapshot as published
    cases = {
        "a wrong hash": (
            f"update public.snapshots set content_hash = '{'b' * 64}' {where}",
            f"update public.snapshots set content_hash = '{v1.content_hash}' {where}",
        ),
        # The document changed (a price, the same length) and the hash is the old one.
        "a changed document with the old hash": (
            swap(where, "180.00", "190.00"),
            swap(where, "190.00", "180.00"),
        ),
        "a wrong size": (
            f"update public.snapshots set size_chars = size_chars - 1 {where}",
            f"update public.snapshots set size_chars = size_chars + 1 {where}",
        ),
    }
    for name, (damage, repair) in cases.items():
        throwaway.sql(damage)
        assert await reads() == [True, True], name
        async with scope(sessions, owner) as session:
            # A list holds no document, so it does not read one.
            assert [s.version for s in await list_snapshots(session, business)] == [1]
        throwaway.sql(repair)
        assert await reads() == [False, False], f"{name}: the repair did not hold"


# --- two publishes at once, through the real service (criterion 9) --------------------


HOLDS_A_LOCK = (
    "select exists (select 1 from pg_locks where locktype = 'advisory' "
    "and granted and pid = pg_backend_pid())"
)


class Gate:
    """Pauses the FIRST publish of `business` after it has read the Brain, holding the
    business's lock, until `release` is set. `read_brain` is the one step of `publish`
    that comes after the lock and before the insert, so a test can start a second
    publish and change the Brain while the first one is stopped there. The view that
    comes first (`publish_draft`) reads the Brain too, holding no lock: it is not
    paused."""

    def __init__(self, business: uuid.UUID) -> None:
        self.business = business
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.used = False

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:

        async def gated(session: Any, business_id: uuid.UUID) -> Any:
            brain = await read_brain(session, business_id)
            locked = (await session.execute(text(HOLDS_A_LOCK))).scalar_one()
            if business_id == self.business and locked and not self.used:
                self.used = True
                self.entered.set()
                await self.release.wait()
            return brain

        monkeypatch.setattr(snapshots, "read_brain", gated)


async def wait_for_a_waiter(target: Target) -> None:
    """Return once some session of this database is waiting for an advisory lock. An
    observable condition, not a sleep: the Postgres is shared and can be slow."""
    waiting = (
        "select count(*) from pg_locks where locktype = 'advisory' and not granted "
        "and database = "
        "(select oid from pg_database where datname = current_database())"
    )
    for _ in range(200):
        if (await asyncio.to_thread(target.sql, waiting)) != ["0"]:
            return
        await asyncio.sleep(0.05)
    raise AssertionError("no publish is waiting for the lock")


async def run_publish(
    sessions: SessionFactory, user: uuid.UUID, business: uuid.UUID
) -> Any:
    async with scope(sessions, user) as session:
        return await publish_draft(session, business)


async def test_two_first_publishes_at_once_with_the_same_brain_make_one_version(
    throwaway: Target,
    auth_users: AuthUsers,
    sessions: SessionFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = auth_users[0].id
    (business,) = seed(throwaway, Seed(owner))
    fill(throwaway, business)
    # No pointer row exists yet: there is nothing a row lock could hold.
    assert state(throwaway, business)[1] == []
    gate = Gate(business)
    gate.install(monkeypatch)
    tasks = [
        asyncio.create_task(run_publish(sessions, owner, business)) for _ in range(2)
    ]
    await asyncio.wait_for(gate.entered.wait(), 5)
    await wait_for_a_waiter(throwaway)  # the other one is queued behind the lock
    assert not any(t.done() for t in tasks)
    gate.release.set()
    results = await asyncio.wait_for(asyncio.gather(*tasks), 10)
    assert sorted(r.created for r in results) == [False, True]
    assert {r.snapshot.version for r in results} == {1}
    assert results[0].snapshot.id == results[1].snapshot.id
    rows, pointer, audit = state(throwaway, business)
    assert len(rows) == 1 and pointer == [str(results[0].snapshot.id)] and audit == 1


async def test_a_publish_that_waited_for_another_checks_the_draft_again_and_is_refused(
    throwaway: Target,
    auth_users: AuthUsers,
    sessions: SessionFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two owners (or tabs) were shown the same draft. The first publishes it; an edit
    commits while the second waits for the lock. The second approved a draft that is
    not the draft now, so it writes nothing (`draft_changed`); shown the new one, it
    publishes the next version."""
    owner = auth_users[0].id
    (business,) = seed(throwaway, Seed(owner))
    fill(throwaway, business)
    gate = Gate(business)
    gate.install(monkeypatch)
    first = asyncio.create_task(run_publish(sessions, owner, business))
    await asyncio.wait_for(gate.entered.wait(), 5)  # it has read the old Brain
    second = asyncio.create_task(run_publish(sessions, owner, business))
    await wait_for_a_waiter(throwaway)
    set_price(throwaway, business, "190")  # an edit that commits while they queue
    gate.release.set()
    results = await asyncio.wait_for(
        asyncio.gather(first, second, return_exceptions=True), 10
    )
    one, refused = results[0], results[1]
    assert not isinstance(one, BaseException)
    assert (one.created, one.snapshot.version) == (True, 1)
    assert isinstance(refused, PublishRefused)
    assert [d.type for d in refused.details or []] == ["draft_changed"]
    assert (
        len(state(throwaway, business)[0]) == 1
    )  # nothing of the second's was written
    two = await run_publish(sessions, owner, business)  # shown the new draft
    assert (two.created, two.snapshot.version) == (True, 2)
    async with scope(sessions, owner) as session:
        old = await get_snapshot(session, business, one.snapshot.id)
        live = await get_live_snapshot(session, business)
    assert live is not None and live.id == two.snapshot.id
    amounts = [
        next(s for s in v.document.services if s.name == CUT).price for v in (old, live)
    ]
    assert [p.amount for p in amounts if p] == ["180.00", "190.00"]
    rows, pointer, audit = state(throwaway, business)
    assert len(rows) == 2 and pointer == [str(live.id)] and audit == 2


async def test_a_publish_that_waited_checks_the_gates_again_and_a_new_conflict_refuses(
    throwaway: Target, auth_users: AuthUsers, sessions: SessionFactory
) -> None:
    """The owner was shown a draft that passed every gate; while her publish waits for
    the lock a source's price for a service arrives. The draft is the same (the hash is
    still its own) but a gate now fails: nothing is written."""
    owner = auth_users[0].id
    (business,) = seed(throwaway, Seed(owner))
    fill(throwaway, business)
    await run_on_draft(sessions, throwaway.database, business)
    async with scope(sessions, owner) as session:
        shown = await publish_view(session, business, READER)
    assert all(g.passed for g in shown.gates)
    fields = {"name": CUT, "price_kind": "fixed", "price_amount": "250.00"}
    async with scope(sessions, owner) as holder:
        await take_publish_lock(holder, business)

        async def waiting() -> Any:
            async with scope(sessions, owner) as session:
                return await publish(session, business, shown.draft_hash, READER)

        task = asyncio.create_task(waiting())
        await wait_for_a_waiter(throwaway)
        throwaway.sql(
            "insert into public.proposals (business_id, kind, source, suggested, "
            f"match_key, quote) values ('{business}', 'service', 'website', "
            f"'{json.dumps(fields, ensure_ascii=False)}', "
            f"'{match_key(EntryKind.SERVICE, fields)}', 'q')"
        )
    with pytest.raises(PublishRefused) as refused:
        await asyncio.wait_for(task, 10)
    assert [(d.type, d.loc) for d in refused.value.details or []] == [
        ("critical_conflicts", ["critical_conflicts", "services.prices"])
    ]
    assert state(throwaway, business) == ([], [], 0)


async def test_a_rollback_waits_for_a_publish_of_the_same_business_and_runs_after_it(
    throwaway: Target,
    auth_users: AuthUsers,
    sessions: SessionFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`rollback` takes the same lock as `publish`. Without it a rollback to the live
    version would find nothing to do while a publish is in flight, and then the publish
    would move the pointer past what the owner just chose. With it the rollback is seen
    waiting, and runs after the publish: v1 is live in the end, and the audit trail
    reads published v2, then rolled back from v2 to v1 (review C5)."""
    owner = auth_users[0].id
    (business,) = seed(throwaway, Seed(owner))
    fill(throwaway, business)
    async with scope(sessions, owner) as session:
        v1 = (await publish_draft(session, business)).snapshot
    set_price(throwaway, business, "190")
    gate = Gate(business)
    gate.install(monkeypatch)
    publishing = asyncio.create_task(run_publish(sessions, owner, business))
    await asyncio.wait_for(gate.entered.wait(), 5)  # the publish holds the lock

    async def run_rollback() -> Any:
        async with scope(sessions, owner) as session:
            return await rollback(session, business, 1)

    rolling = asyncio.create_task(run_rollback())
    await wait_for_a_waiter(throwaway)  # the rollback is queued behind it
    assert not rolling.done() and not publishing.done()
    assert state(throwaway, business)[1] == [str(v1.id)]  # nothing has moved yet
    gate.release.set()
    published, rolled = await asyncio.wait_for(asyncio.gather(publishing, rolling), 10)
    assert (published.created, published.snapshot.version) == (True, 2)
    assert rolled.changed and rolled.snapshot.id == v1.id  # v2 was live when it ran
    rows, pointer, audit = state(throwaway, business)
    assert len(rows) == 2 and pointer == [str(v1.id)] and audit == 3
    found = snapshot_events(throwaway, business)
    assert [e[0] for e in found] == [
        "snapshot.published",
        "snapshot.published",
        "snapshot.rolled_back",
    ]
    assert found[-1][4] == {"from_version": 2, "to_version": 1}


async def test_the_lock_of_one_business_does_not_hold_another_business_back(
    throwaway: Target,
    auth_users: AuthUsers,
    sessions: SessionFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    a, b = seed(throwaway, Seed(auth_users[0].id, "A"), Seed(auth_users[1].id, "B"))
    fill(throwaway, a)
    fill(throwaway, b)
    gate = Gate(a)
    gate.install(monkeypatch)
    holding = asyncio.create_task(run_publish(sessions, auth_users[0].id, a))
    await asyncio.wait_for(gate.entered.wait(), 5)  # A's publish holds A's lock
    other = await asyncio.wait_for(run_publish(sessions, auth_users[1].id, b), 5)
    assert (other.created, other.snapshot.version) == (True, 1)
    gate.release.set()
    assert (await asyncio.wait_for(holding, 5)).snapshot.version == 1


async def test_a_publish_that_waits_longer_than_the_statement_timeout_is_a_clean_503(
    throwaway: Target,
    auth_users: AuthUsers,
    sessions: SessionFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = auth_users[0].id
    (business,) = seed(throwaway, Seed(owner))
    fill(throwaway, business)
    monkeypatch.setattr(_auth_context, "USER_STATEMENT_TIMEOUT", "300ms")
    held, release = asyncio.Event(), asyncio.Event()

    async def hold_the_lock() -> None:
        async with scope(sessions, owner) as session:
            await take_publish_lock(session, business)
            held.set()
            await release.wait()

    holder = asyncio.create_task(hold_the_lock())
    await asyncio.wait_for(held.wait(), 5)
    # The service raises what the database says: a cancelled statement, 57014, which
    # `is_database_unavailable` counts as unavailable.
    with pytest.raises(OperationalError) as refused:
        async with scope(sessions, owner) as session:
            await publish_draft(session, business)
    assert getattr(refused.value.orig, "sqlstate", None) == "57014"
    assert is_database_unavailable(refused.value)
    # And a route answers it as the existing typed 503, never a 500 or a raw error.
    app = create_app(throwaway.settings)

    @app.post("/v1/probe-publish")
    async def probe(session: UserSessionDep) -> dict[str, int]:
        return {"version": (await publish_draft(session, business)).snapshot.version}

    app.state.session_factory = sessions
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as http:
        waited = await http.post(
            "/v1/probe-publish",
            headers={"Authorization": f"Bearer {auth_users[0].token}"},
        )
        assert waited.status_code == 503, waited.text
        assert waited.json()["error"]["code"] == "database_unavailable"
        release.set()
        await asyncio.wait_for(holder, 5)
        monkeypatch.undo()
        done = await http.post(
            "/v1/probe-publish",
            headers={"Authorization": f"Bearer {auth_users[0].token}"},
        )
    assert done.status_code == 200, done.text
    assert done.json() == {"version": 1}  # the two waits left nothing behind
    assert len(state(throwaway, business)[0]) == 1
    assert state(throwaway, business)[2] == 1
