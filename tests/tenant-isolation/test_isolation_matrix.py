"""The two-tenant isolation matrix (T009), and the route walk.

Every registered tenant table (`REGISTRY` in `conftest.py`) is attacked as user B
against business A's rows, through the API's own database path: an engine from
`aibos_api.core.db.create_engine` (it refuses a bypass login) and
`identity.user_session_scope`, as `aibos_api`. Select, insert, update and delete each
have a case, plus the case with no user context at all. After every attack, A's rows
are read back as `postgres`, by id only, and compared with what was seeded.

Update and delete have two branches, chosen by the privileges the registry says
`authenticated` holds on the table (`entry.grants`, pinned to the catalog, so a grant
added or dropped is a reviewed edit). A privilege that is not granted is refused with
42501 for everyone. A privilege that is granted (T101: the seven Brain tables grant
UPDATE and DELETE, `active_snapshots` UPDATE only) is attacked in its granted branch:
B's statement on A's rows matches 0 rows and A's data is unchanged, B moving its own
row to A's business is refused by the policy's `with check` (42501, "row-level
security"), and A's own update or delete works (the control, so "0 rows" is not a
broken statement). TRUNCATE is refused for every table and every user. A table keyed
`(business_id, id)` also shows that an id which exists in A's business gets the same
answer from B, on insert and on re-key, as a random id (no oracle).

The residual that T009 pinned, B naming A's business id on insert (23505, an oracle for
"this id names a business"), is closed by T052: `authenticated` cannot name
`public.businesses.id` at all, so the answer is 42501 whether or not the id exists. See
`test_b_cannot_name_a_business_id_so_a_s_id_and_a_fresh_one_both_get_42501`.
Because naming `id` is refused before any policy runs there, no forged insert here names
it: each forge leg is refused by the policy ("row-level security").
"""

import base64
import inspect
import json
import os
import re
import uuid
from collections.abc import (
    AsyncIterator,
    Awaitable,
    Callable,
    Collection,
    Iterator,
    Mapping,
)
from contextlib import AbstractAsyncContextManager
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from enum import Enum
from types import MappingProxyType, UnionType
from typing import (
    Annotated,
    Any,
    Literal,
    NamedTuple,
    Protocol,
    TypeAliasType,
    Union,
    get_args,
    get_origin,
)
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from aibos_api.app import create_app
from aibos_api.core.credentials import CredentialKeyring
from aibos_api.core.db import (
    SessionFactory,
    create_engine,
    create_session_factory,
    session_scope,
)
from aibos_api.core.jobs.fake import InMemoryJobQueue
from aibos_api.core.settings import Settings
from aibos_api.core.storage import FakeStorage
from aibos_api.modules.brain.models import EntryKind
from aibos_api.modules.channels.jobs import WHATSAPP_TURN
from aibos_api.modules.identity.limits import diary_write_limit
from aibos_api.modules.identity.service import UserContext, user_session_scope
from aibos_api.modules.integrations.connections import GoogleCalendars
from aibos_api.modules.integrations.fake_google import FakeEvent, FakeGoogle
from aibos_api.modules.integrations.google_oauth import OAuthClient
from aibos_api.modules.llm import ScriptedLLM, scripted_reply
from aibos_api.modules.onboarding.preferences import PreferencesOut
from aibos_api.modules.proposals.entries import match_key
from aibos_api.modules.sources.jobs import EXTRACT, READ_WEBSITE
from fastapi import Cookie, Depends, FastAPI, Header, WebSocket
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute, iter_route_contexts
from pydantic import AliasChoices, AliasPath, BaseModel, Field, SecretStr
from pydantic.fields import FieldInfo
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.routing import WebSocketRoute
from starlette.testclient import TestClient

from tests.integration.test_businesses import (
    AuthUser,
    AuthUsers,
    Seed,
    Target,
    bearer,
    read_ids,
    refusal,
    refusal_message,
    seed,
    state,
)
from tests.support.migration_window import t207_applied, t378_applied
from tests.support.publishable import complete_critical_facts, run_on_draft_of
from tests.support.throwaway_db import API_LOGIN_OF, psql, run_psql

pytestmark = pytest.mark.anyio

SqlAndParams = tuple[str, dict[str, Any]]


class Entry(Protocol):
    """What the matrix uses of a registry entry (`IsolationEntry` in conftest.py, which
    no module can import: the directory name has a hyphen)."""

    @property
    def table(self) -> str: ...
    @property
    def key(self) -> str: ...
    @property
    def touch(self) -> str: ...
    @property
    def absent_on(self) -> frozenset[str]: ...
    @property
    def grants(self) -> frozenset[str]: ...
    @property
    def key_updatable(self) -> bool: ...
    @property
    def bump(self) -> str | None: ...
    @property
    def own_split(self) -> int: ...
    @property
    def own_prepare(self) -> Callable[[Target, uuid.UUID], None] | None: ...
    @property
    def id_insert(
        self,
    ) -> Callable[[uuid.UUID, uuid.UUID, int], SqlAndParams] | None: ...
    @property
    def forged_insert(
        self,
    ) -> Callable[[uuid.UUID, uuid.UUID, uuid.UUID], SqlAndParams]: ...
    @property
    def own_insert(self) -> Callable[[uuid.UUID], list[SqlAndParams]]: ...
    @property
    def seed_row(
        self,
    ) -> Callable[[Target, uuid.UUID, uuid.UUID], None] | None: ...


DECLARED_ABSENT = "declared absent in the registry"  # the marker conftest.py allows


def present_or_skip(target: Target, entry: Entry) -> None:
    exists = target.sql(f"select to_regclass('{entry.table}') is not null")
    if exists == ["t"]:
        return
    if target.name in entry.absent_on:
        pytest.skip(f"{entry.table} is not on the {target.name} ({DECLARED_ABSENT})")
    pytest.fail(f"{entry.table} is registered but absent from {target.name}")


def seed_two(
    target: Target, entry: Entry, auth_users: AuthUsers
) -> tuple[uuid.UUID, uuid.UUID]:
    """A's business and B's, each with exactly one row of the entry's table."""
    user_a, user_b = auth_users
    business_a, business_b = seed(target, Seed(user_a.id, "A"), Seed(user_b.id, "B"))
    if entry.seed_row is not None:
        entry.seed_row(target, business_a, user_a.id)
        entry.seed_row(target, business_b, user_b.id)
    return business_a, business_b


def snapshot(
    target: Target, entry: Entry, businesses: list[uuid.UUID]
) -> tuple[list[str], list[list[str]]]:
    """The seeded businesses and memberships, and a hash of each row of the entry's
    table for each business, as `postgres` sees them: by id only, never "all rows"
    (the shared database holds other runs' rows)."""
    rows = [
        target.sql(
            f"select md5(t::text) from {entry.table} t "
            f"where {entry.key} = '{business}' order by 1"
        )
        for business in businesses
    ]
    return state(target, businesses), rows


# --- the privileges `authenticated` holds, pinned to the registry -----------------

# What the registry can list for `authenticated`. TRUNCATE skips row-level security,
# so no table may hold it: the pin reads it too.
READ_PRIVILEGES = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE")


def grant_drift(
    held: dict[str, set[str]], expected: dict[str, frozenset[str]]
) -> list[str]:
    """`held` maps a table to the privileges `authenticated` holds on it, `expected` to
    what its registry entry says. Any difference is a finding that names the table."""
    return [
        f"{table}: `authenticated` holds {sorted(privileges)} but the registry says "
        f"{sorted(expected[table])}. A grant added or dropped is edited in the "
        "registry on purpose, in the same change, with its granted-branch case."
        for table, privileges in sorted(held.items())
        if privileges != set(expected[table])
    ]


# SELECT, INSERT and UPDATE can be held per column (T052: `authenticated` holds INSERT
# on the root's columns and not on the table), and `has_table_privilege` says no to a
# column grant, so the guard reads those three with `has_any_column_privilege` (true for
# a table or a column grant). DELETE and TRUNCATE exist only on the table.
COLUMN_LEVEL = ("SELECT", "INSERT", "UPDATE")


def held_sql(table: str, privilege: str) -> str:
    """The guard's own query: is `privilege` held by `authenticated` on `table`, whole
    or in part, and does the table exist."""
    function = (
        "has_any_column_privilege"
        if privilege in COLUMN_LEVEL
        else "has_table_privilege"
    )
    return (
        f"select to_regclass('{table}') is not null and "
        f"{function}('authenticated', '{table}', '{privilege}')"
    )


def held_by_authenticated(
    target: Target, tables: list[str], privileges: tuple[str, ...] = READ_PRIVILEGES
) -> dict[str, set[str]]:
    return {
        table: {
            privilege
            for privilege in privileges
            if target.sql(held_sql(table, privilege)) == ["t"]
        }
        for table in tables
    }


def test_the_grant_pin_names_the_table_and_what_differs() -> None:
    expected = {"public.x": frozenset({"SELECT", "INSERT"})}
    (message,) = grant_drift({"public.x": {"SELECT", "INSERT", "UPDATE"}}, expected)
    assert "public.x" in message and "UPDATE" in message and "registry" in message
    assert grant_drift({"public.x": {"SELECT"}}, expected) != []  # a dropped grant too
    assert grant_drift({"public.x": {"SELECT", "INSERT"}}, expected) == []


def test_the_registry_pins_the_grants_of_authenticated(
    target: Target, entry: Entry
) -> None:
    # Exact, per table: UPDATE or DELETE added to a table that does not list it, or
    # dropped from one that does, fails here. Not vacuous: the catalog read sees the
    # grants the entry lists and none of the others (TRUNCATE is never among them).
    present_or_skip(target, entry)
    held = held_by_authenticated(target, [entry.table], READ_PRIVILEGES)
    assert grant_drift(held, {entry.table: entry.grants}) == []
    assert "SELECT" in held[entry.table] and "TRUNCATE" not in held[entry.table]


def test_the_guard_sees_a_column_level_update_grant(throwaway_db: str) -> None:
    # `has_table_privilege` says no to `grant update (name)`; the guard's own SQL must
    # say yes. Planted and read in one transaction, rolled back.
    query = held_sql("public.businesses", "UPDATE")
    plant = "grant update (name) on public.businesses to authenticated;"
    planted = run_psql(throwaway_db, f"begin;\n{plant}\n{query};\nrollback;\n")
    assert planted.returncode == 0, planted.stderr
    assert planted.stdout.splitlines() == ["t"]
    assert psql(throwaway_db, query) == ["f"]  # nothing was kept
    table_level = psql(
        throwaway_db,
        "begin;\n" + plant + "\n"
        "select has_table_privilege('authenticated', 'public.businesses', 'UPDATE');\n"
        "rollback;\n",
    )
    assert table_level == ["f"]  # the table-level function alone would have missed it


# --- criteria 13 to 15, 17: the matrix --------------------------------------------


async def test_b_cannot_select_a_s_rows(
    target: Target, factory: SessionFactory, auth_users: AuthUsers, entry: Entry
) -> None:
    present_or_skip(target, entry)
    user_a, user_b = auth_users
    business_a, business_b = seed_two(target, entry, auth_users)
    before = snapshot(target, entry, [business_a, business_b])
    table, key = entry.table, entry.key
    # The positive control: A sees its own row, so "0 rows" is not a broken query.
    assert await read_ids(
        factory,
        user_a.id,
        f"select {key} from {table} where {key} = :id",
        id=business_a,
    ) == [business_a]
    # B sees its own business and none of A's, with and without naming A's id.
    assert await read_ids(factory, user_b.id, f"select {key} from {table}") == [
        business_b
    ]
    assert (
        await read_ids(
            factory,
            user_b.id,
            f"select {key} from {table} where {key} = :id",
            id=business_a,
        )
        == []
    )
    assert snapshot(target, entry, [business_a, business_b]) == before


async def test_b_cannot_insert_into_a_s_business(
    target: Target, factory: SessionFactory, auth_users: AuthUsers, entry: Entry
) -> None:
    present_or_skip(target, entry)
    user_a, user_b = auth_users
    business_a, business_b = seed_two(target, entry, auth_users)
    before = snapshot(target, entry, [business_a, business_b])
    if "INSERT" not in entry.grants:
        # A table only the webhook and the worker write (T315): a user's INSERT is
        # refused for the missing privilege, whichever business it names.
        for business, owner in ((business_a, user_a.id), (uuid.uuid4(), uuid.uuid4())):
            sql, params = entry.forged_insert(business, owner, user_b.id)
            refused = await trial(factory, user_b.id, sql, **params)
            assert refused.sqlstate == "42501", business
            assert "permission denied" in (refused.message or ""), refused.message
        assert snapshot(target, entry, [business_a, business_b]) == before
        return
    # The positive control: B can insert its own row. Without it, 42501 below could be
    # a revoked INSERT grant or a `with check (false)` policy that stops everybody.
    # The id is made by the server: the first statement returns it, later ones use it.
    mine: uuid.UUID | None = None
    statements = entry.own_insert(user_b.id)
    # A table whose insert names a row a user cannot make (T321's contact): the business
    # and its membership commit first, `postgres` makes the row, the rest runs after.
    first, rest = statements[: entry.own_split], statements[entry.own_split :]
    try:
        for part in (first, rest) if first else (rest,):
            async with user_session_scope(
                factory, UserContext(user_id=user_b.id)
            ) as db:
                for sql, params in part:
                    result = await db.execute(
                        text(sql),
                        params if mine is None else {**params, "business": mine},
                    )
                    if mine is None:
                        mine = result.scalar_one()
            if part is first and entry.own_prepare is not None:
                assert mine is not None
                entry.own_prepare(target, mine)
        assert mine is not None and mine not in (business_a, business_b)
        assert await read_ids(
            factory,
            user_b.id,
            f"select {entry.key} from {entry.table} where {entry.key} = :id",
            id=mine,
        ) == [mine]
    finally:
        if mine is not None:
            target.sql(f"delete from public.businesses where id = '{mine}'")
    cases = {
        "A's business": (business_a, user_a.id),
        # The same refusal, not a foreign-key or unique error: the answer does not tell
        # whether a business exists (key checks bypass RLS; rls-from-fastapi.md).
        "a random business": (uuid.uuid4(), uuid.uuid4()),
    }
    for label, (business, owner) in cases.items():
        sql, params = entry.forged_insert(business, owner, user_b.id)
        forged = await trial(factory, user_b.id, sql, **params)
        assert forged.sqlstate == "42501", label
        # By the policy, not by a missing privilege: a forge that named `id` would be
        # "permission denied for table" and pass for the wrong reason.
        assert forged.message is not None, label
        assert "row-level security" in forged.message, (label, forged.message)
    assert snapshot(target, entry, [business_a, business_b]) == before


async def test_b_cannot_name_a_business_id_so_a_s_id_and_a_fresh_one_both_get_42501(
    target: Target, factory: SessionFactory, auth_users: AuthUsers
) -> None:
    """THE ORACLE IS CLOSED (T009 security review S11, closed by T052). Before, `id` had
    no default and `authenticated` chose it: the policy `created_by = auth.uid()` passed
    for B, so the primary key decided, and B learned that an id it held named a business
    (23505) where a random id just succeeded. Now `authenticated` holds INSERT on every
    column but `id`: naming it is refused before any row or policy is looked at, so the
    answer cannot depend on whether the id exists. The control: without `id` the same
    insert works, and RETURNING hands back a new id that is not A's.
    """
    user_a, user_b = auth_users
    business_a, business_b = seed(target, Seed(user_a.id, "A"), Seed(user_b.id, "B"))
    before = state(target, [business_a, business_b])
    sql = (
        "insert into public.businesses (id, name, time_zone, category, created_by) "
        "values (:id, 'x', 'UTC', 'other', :creator)"
    )
    taken = {"id": business_a, "creator": user_b.id}
    fresh = {"id": uuid.uuid4(), "creator": user_b.id}
    messages = []
    for params in (taken, fresh):
        assert await refusal(factory, user_b.id, sql, **params) == "42501"
        messages.append(await refusal_message(factory, user_b.id, sql, **params))
    assert messages[0] == messages[1]  # the same words, whether the id exists or not
    assert messages[0] is not None
    assert "permission denied for table businesses" in messages[0]
    # The control: no `id`, `returning id`: it works, and the new id is not A's.
    made: list[uuid.UUID] = []
    try:
        async with user_session_scope(factory, UserContext(user_id=user_b.id)) as db:
            made.append(
                (
                    await db.execute(
                        text(
                            "insert into public.businesses (name, time_zone, category) "
                            "values ('x', 'UTC', 'other') returning id"
                        )
                    )
                ).scalar_one()
            )
        assert made[0] not in (business_a, business_b)
    finally:
        for business in made:
            target.sql(f"delete from public.businesses where id = '{business}'")
    assert state(target, [business_a, business_b]) == before


class Undo(Exception):
    """Raised inside the user's scope after the statement ran, so the transaction is
    rolled back (`user_session_scope` rolls back on any exception)."""

    def __init__(self, rows: int) -> None:
        super().__init__(rows)
        self.rows = rows


class Trial(NamedTuple):
    """What one attack did: the SQLSTATE and the database's message if it was refused
    (else None), and the number of rows it matched (-1 if it was refused)."""

    sqlstate: str | None
    message: str | None
    rows: int


async def trial(
    factory: SessionFactory, who: uuid.UUID | None, sql: str, /, **params: Any
) -> Trial:
    """Run `sql` as `who` (no user context at all if None) in a transaction that is
    ALWAYS rolled back, and report what it did. Every statement of an attacker goes
    through this: the matrix also runs on the shared development database, and an
    attack that a broken policy let through (an UPDATE or DELETE with no WHERE, a
    hand-over of every row to one business, a TRUNCATE) would otherwise commit damage
    to every local business's rows. The row count is the statement's own, read inside
    the transaction, so it counts rows the user could not see too. Only the controls,
    each aimed at one row of one seeded business by its id, commit (see `attempt`)."""
    scope = (
        session_scope(factory)
        if who is None
        else user_session_scope(factory, UserContext(user_id=who))
    )
    try:
        async with scope as session:
            result = await session.execute(text(sql), params)
            raise Undo(int(getattr(result, "rowcount", -1)))
    except Undo as undone:
        return Trial(None, None, undone.rows)
    except DBAPIError as exc:
        return Trial(str(getattr(exc.orig, "sqlstate", None)), str(exc.orig), -1)


async def attempt(
    factory: SessionFactory, who: uuid.UUID, sql: str, /, **params: Any
) -> tuple[str | None, int]:
    """A CONTROL, and only a control: `sql` as `who` in its own transaction, which is
    committed when it works. Aimed at one row of a seeded business by its id (or an
    insert into B's own seeded business), so it cannot reach another business's rows
    even if every policy were broken. Returns
    (the SQLSTATE it raised or None, the rows it matched; -1 if it was refused)."""
    try:
        async with user_session_scope(factory, UserContext(user_id=who)) as session:
            result = await session.execute(text(sql), params)
            return None, int(getattr(result, "rowcount", -1))
    except DBAPIError as exc:
        return str(getattr(exc.orig, "sqlstate", None)), -1


def count_rows(target: Target, entry: Entry, business: uuid.UUID) -> int:
    return int(
        target.sql(
            f"select count(*) from {entry.table} where {entry.key} = '{business}'"
        )[0]
    )


def t384_applied(target: Target, entry: Entry) -> bool:
    """False for a source's table on a database without T384's migration, where a member
    still holds UPDATE on the whole table (the merge window applies it)."""
    return entry.table != "public.knowledge_sources" or target.sql(
        "select to_regclass('private.retention_switch') is not null"
    ) == ["t"]


async def test_update_is_refused_while_not_granted_and_attacked_when_granted(
    target: Target, factory: SessionFactory, auth_users: AuthUsers, entry: Entry
) -> None:
    present_or_skip(target, entry)
    user_a, user_b = auth_users
    business_a, business_b = seed_two(target, entry, auth_users)
    before = snapshot(target, entry, [business_a, business_b])
    table, key, touch = entry.table, entry.key, entry.touch
    if "UPDATE" not in entry.grants:
        # Not granted: 42501 before any row or policy is read, for B on A's rows and for
        # A on its own.
        for who in (user_b.id, user_a.id):
            sql = f"update {table} set {touch} = {touch} where {key} = :id"
            assert (await trial(factory, who, sql, id=business_a)).sqlstate == "42501"
        assert snapshot(target, entry, [business_a, business_b]) == before
        return
    assert key == "business_id", "the granted branch moves rows by business_id"
    # T321: a table whose UPDATE policy admits one kind of change names it (`bump`).
    plain = f"{touch} = {touch} + interval '1 day'"
    bump = f"update {table} set {entry.bump or plain} where {key} = :id"
    # B on A's rows: no error, no row. The statement would change A's row if the policy
    # let it through, so an unchanged snapshot proves the 0.
    assert await trial(factory, user_b.id, bump, id=business_a) == (None, None, 0)
    # A statement with no WHERE that reads no column needs no SELECT right, so the
    # SELECT policy does not filter it and only the UPDATE policy's `using` does: it
    # reaches B's rows and not one of A's. (With a WHERE, the SELECT policy would hide
    # A's rows first, and a broken UPDATE policy would go unseen.) It runs in a
    # transaction that is always rolled back (`trial`): with a broken policy it would
    # touch every local business's rows on the shared database. The row count is read
    # inside that transaction and counts rows B cannot see, so a policy that lets A's
    # rows through shows as a count above B's own. A's rows themselves cannot be read
    # from B's transaction (hiding them is what is under test): they are read after
    # the rollback, which also shows the rollback worked.
    everyone = f"update {table} set {entry.bump or f'{touch} = now()'}"
    owned = count_rows(target, entry, business_b)
    assert await trial(factory, user_b.id, everyone) == (None, None, owned)
    assert snapshot(target, entry, [business_a])[1] == before[1][:1]
    # B handing its own rows to A's business, and to one that does not exist: the UPDATE
    # policy's `with check` refuses both, in the same words, whether the statement has a
    # WHERE or not, and it is not a key or foreign-key error.
    for label, target_business in (
        ("A's business", business_a),
        ("a random business", uuid.uuid4()),
    ):
        moves = (
            f"update {table} set {key} = :new where {key} = :own",
            f"update {table} set {key} = :new",
        )
        for move in moves:
            params = {"new": target_business, "own": business_b}
            params = {k: v for k, v in params.items() if f":{k}" in move}
            moved = await trial(factory, user_b.id, move, **params)
            assert moved.sqlstate == "42501", label
            assert moved.message is not None, label
            # A table whose UPDATE is granted on some columns only, `business_id` not
            # among them, refuses the move before any policy (T303 review S1).
            by_policy = entry.key_updatable or not t384_applied(target, entry)
            refusal = "row-level security" if by_policy else "permission denied"
            assert refusal in moved.message, (label, moved.message)
    assert snapshot(target, entry, [business_a])[1] == before[1][:1]
    # The controls: each user's own row can be updated, so the 0 and the 42501 above
    # are the policy's, not a table nobody can write.
    assert await attempt(factory, user_a.id, bump, id=business_a) == (None, 1)
    assert await attempt(factory, user_b.id, bump, id=business_b) == (None, 1)
    assert snapshot(target, entry, [business_a, business_b]) != before


async def test_delete_is_refused_while_not_granted_and_attacked_when_granted(
    target: Target, factory: SessionFactory, auth_users: AuthUsers, entry: Entry
) -> None:
    present_or_skip(target, entry)
    user_a, user_b = auth_users
    business_a, business_b = seed_two(target, entry, auth_users)
    before = snapshot(target, entry, [business_a, business_b])
    table, key = entry.table, entry.key
    sql = f"delete from {table} where {key} = :id"
    if "DELETE" not in entry.grants:
        for who in (user_b.id, user_a.id):
            assert (await trial(factory, who, sql, id=business_a)).sqlstate == "42501"
        assert snapshot(target, entry, [business_a, business_b]) == before
        return
    assert await trial(factory, user_b.id, sql, id=business_a) == (None, None, 0)
    assert snapshot(target, entry, [business_a, business_b]) == before
    # With no WHERE no SELECT right is needed, so only the DELETE policy's `using`
    # filters: B's statement reaches its own rows and not one of A's (see the update
    # case: it runs in a transaction that is always rolled back, and its row count is
    # the proof). Nothing is deleted, so B's rows are still there for the controls.
    owned = count_rows(target, entry, business_b)
    assert await trial(factory, user_b.id, f"delete from {table}") == (
        None,
        None,
        owned,
    )
    assert count_rows(target, entry, business_b) == owned
    assert snapshot(target, entry, [business_a, business_b]) == before
    # The controls: A deletes its own row, B its own, and only those rows are gone.
    assert await attempt(factory, user_a.id, sql, id=business_a) == (None, 1)
    assert count_rows(target, entry, business_a) == 0
    assert count_rows(target, entry, business_b) == 1
    assert await attempt(factory, user_b.id, sql, id=business_b) == (None, 1)
    assert count_rows(target, entry, business_b) == 0


async def test_truncate_is_refused_for_everyone(
    target: Target, factory: SessionFactory, auth_users: AuthUsers, entry: Entry
) -> None:
    # TRUNCATE skips row-level security, so no table grants it: 42501 for B and for A.
    present_or_skip(target, entry)
    user_a, user_b = auth_users
    business_a, business_b = seed_two(target, entry, auth_users)
    before = snapshot(target, entry, [business_a, business_b])
    for who in (user_b.id, user_a.id):
        truncated = await trial(factory, who, f"truncate table {entry.table}")
        assert truncated.sqlstate == "42501", who
    assert snapshot(target, entry, [business_a, business_b]) == before


def row_id(target: Target, entry: Entry, business: uuid.UUID) -> uuid.UUID:
    rows = target.sql(
        f"select id from {entry.table} where business_id = '{business}' order by id"
    )
    return uuid.UUID(rows[0])


def id_insertable_sql(table: str) -> str:
    """Does `table` have an `id` column that `authenticated` may name in an INSERT
    (the privilege held on the table or on that column)?"""
    return (
        f"select exists (select 1 from pg_attribute where attrelid = "
        f"'{table}'::regclass and attname = 'id' and attnum > 0 and not attisdropped) "
        f"and has_column_privilege('authenticated', '{table}', 'id', 'INSERT')"
    )


def id_insert_gap(table: str, insertable: bool, has_hook: bool) -> str | None:
    """A table whose `id` a user may name must have an `id_insert` in its registry
    entry: without it the "no id oracle" case would silently not run for it (review
    S1: opt-in protection). A table whose `id` the server makes (the root,
    `audit_events`, `llm_calls`) and a table with no `id` need none."""
    if insertable and not has_hook:
        return (
            f"{table}: `authenticated` may insert its `id`, but its registry entry has "
            "no `id_insert`, so the case that an id held in another business is "
            "answered like a random one does not run for it. Add `id_insert` to the "
            "entry in conftest.py."
        )
    return None


def test_the_id_insert_gap_fires_for_a_table_with_a_user_chosen_id(
    throwaway_db: str,
) -> None:
    # On the real catalog: `faqs` has an `id` a user may insert, `audit_events` has one
    # the server makes, `active_snapshots` has none. Only the first, without the hook,
    # is a finding; with the hook it is not.
    def insertable(table: str) -> bool:
        return psql(throwaway_db, id_insertable_sql(table)) == ["t"]

    assert insertable("public.faqs") and insertable("public.snapshots")
    assert not insertable("public.audit_events")
    assert not insertable("public.llm_calls")
    assert not insertable("public.businesses")
    assert not insertable("public.active_snapshots")
    found = id_insert_gap("public.faqs", insertable("public.faqs"), has_hook=False)
    assert found is not None and "public.faqs" in found and "id_insert" in found
    assert id_insert_gap("public.faqs", True, has_hook=True) is None
    for table in ("public.audit_events", "public.active_snapshots"):
        assert id_insert_gap(table, insertable(table), has_hook=False) is None


async def test_b_inserting_an_id_held_in_a_s_business_is_answered_as_a_random_id(
    target: Target, factory: SessionFactory, auth_users: AuthUsers, entry: Entry
) -> None:
    """The key of a table with an `id` is `(business_id, id)`, so an id that exists in
    another business answers nothing: B inserts a row into B's own business naming A's
    row id, and then a random id, and both are the same success of a row that is B's
    own. A table with no `id` has no such case."""
    present_or_skip(target, entry)
    # Not silent: a table with a user-chosen `id` and no hook fails here.
    insertable = target.sql(id_insertable_sql(entry.table)) == ["t"]
    assert id_insert_gap(entry.table, insertable, entry.id_insert is not None) is None
    if entry.id_insert is None:
        return
    business_a, business_b = seed_two(target, entry, auth_users)
    a_id = row_id(target, entry, business_a)
    before_a = snapshot(target, entry, [business_a])
    answers = []
    for n, taken in enumerate((a_id, uuid.uuid4())):
        sql, params = entry.id_insert(business_b, taken, n)
        answers.append(await attempt(factory, auth_users[1].id, sql, **params))
    assert answers == [(None, 1), (None, 1)], answers
    assert count_rows(target, entry, business_b) == 3
    assert snapshot(target, entry, [business_a]) == before_a


async def test_b_rekeying_to_an_id_held_in_a_s_business_is_answered_as_a_random_id(
    target: Target, factory: SessionFactory, auth_users: AuthUsers, entry: Entry
) -> None:
    """The same, for an UPDATE that moves one of B's own rows to a new `id` (only where
    UPDATE is granted): A's row id and a random one give the same success."""
    present_or_skip(target, entry)
    if entry.id_insert is None or "UPDATE" not in entry.grants:
        return
    if not entry.key_updatable:
        # UPDATE is column-level and names no key (T318: a connection's id never moves,
        # `test_only_an_owner_or_an_administrator_writes_a_whatsapp_connection`).
        return
    user_b = auth_users[1]
    business_a, business_b = seed_two(target, entry, auth_users)
    a_id = row_id(target, entry, business_a)
    before_a = snapshot(target, entry, [business_a])
    seeded_id = row_id(target, entry, business_b)
    second_id = uuid.uuid4()
    sql, params = entry.id_insert(business_b, second_id, 0)
    assert await attempt(factory, user_b.id, sql, **params) == (None, 1)
    rekey = f"update {entry.table} set id = :new where business_id = :b and id = :old"
    answers = [
        await attempt(factory, user_b.id, rekey, new=new, b=business_b, old=old)
        for old, new in ((seeded_id, a_id), (second_id, uuid.uuid4()))
    ]
    assert answers == [(None, 1), (None, 1)], answers
    assert snapshot(target, entry, [business_a]) == before_a


POINTER_TABLE = "public.active_snapshots"
UUID_TEXT = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


async def point_in_a_new_business(
    factory: SessionFactory, who: uuid.UUID, snapshot: uuid.UUID
) -> Trial:
    """As `who`, in a transaction that is always rolled back: create a business and
    its owner's membership, then insert a live pointer for it naming `snapshot` (a
    snapshot the new business does not have). The answer is the pointer insert's."""
    try:
        async with user_session_scope(factory, UserContext(user_id=who)) as session:
            business = (
                await session.execute(
                    text(
                        "insert into public.businesses (name, time_zone, category) "
                        "values ('mine', 'UTC', 'other') returning id"
                    )
                )
            ).scalar_one()
            await session.execute(
                text(
                    "insert into public.business_members (business_id, user_id, role) "
                    "values (:business, :user, 'owner')"
                ),
                {"business": business, "user": who},
            )
            await session.execute(
                text(
                    f"insert into {POINTER_TABLE} (business_id, snapshot_id) "
                    "values (:business, :snapshot)"
                ),
                {"business": business, "snapshot": snapshot},
            )
            raise Undo(1)
    except Undo as undone:
        return Trial(None, None, undone.rows)
    except DBAPIError as exc:
        return Trial(str(getattr(exc.orig, "sqlstate", None)), str(exc.orig), -1)


async def test_b_pointing_at_an_id_held_in_a_s_business_is_answered_as_a_random_id(
    target: Target,
    factory: SessionFactory,
    auth_users: AuthUsers,
    registry_names: dict[str, frozenset[str]],
) -> None:
    """Criterion 3 for the live pointer, which has no `id` of its own: B points its
    own business (by an insert, and by moving its existing pointer) at a snapshot id
    that exists in A's business, and then at a random id. The foreign key is
    `(business_id, snapshot_id)`, so B's business has neither: the same refusal, with
    the same words once the ids are masked, so A's id says nothing about A."""
    exists = target.sql(f"select to_regclass('{POINTER_TABLE}') is not null")
    if exists != ["t"]:
        if target.name in registry_names[POINTER_TABLE]:
            pytest.skip(
                f"{POINTER_TABLE} is not on the {target.name} ({DECLARED_ABSENT})"
            )
        pytest.fail(f"{POINTER_TABLE} is registered but absent from {target.name}")
    user_a, user_b = auth_users
    business_a, business_b = seed(target, Seed(user_a.id, "A"), Seed(user_b.id, "B"))
    for business, owner in ((business_a, user_a.id), (business_b, user_b.id)):
        target.sql(
            f"insert into public.snapshots (id, business_id, version, schema_version, "
            f"document, content_hash, size_chars, published_by) values "
            f"('{business}', '{business}', 1, 1, '{{}}', repeat('a', 64), 2, "
            f"'{owner}'); "
            f"insert into {POINTER_TABLE} (business_id, snapshot_id) "
            f"values ('{business}', '{business}')"
        )
    (held,) = target.sql(
        f"select snapshot_id from {POINTER_TABLE} where business_id = '{business_a}'"
    )

    def pointers() -> list[str]:
        return target.sql(
            f"select md5(t::text) from {POINTER_TABLE} t "
            f"where business_id in ('{business_a}', '{business_b}') order by 1"
        )

    before = pointers()
    move = f"update {POINTER_TABLE} set snapshot_id = :id where business_id = :b"
    answers: dict[str, list[Trial]] = {"move": [], "insert": []}
    for named in (uuid.UUID(held), uuid.uuid4()):
        answers["move"].append(
            await trial(factory, user_b.id, move, id=named, b=business_b)
        )
        answers["insert"].append(
            await point_in_a_new_business(factory, user_b.id, named)
        )
    for kind, (held_answer, random_answer) in answers.items():
        assert held_answer.sqlstate == random_answer.sqlstate == "23503", kind
        assert held_answer.message is not None and random_answer.message is not None
        assert UUID_TEXT.sub("<id>", held_answer.message) == UUID_TEXT.sub(
            "<id>", random_answer.message
        ), kind
    assert pointers() == before


async def test_without_a_context_every_operation_is_refused(
    target: Target, factory: SessionFactory, auth_users: AuthUsers, entry: Entry
) -> None:
    present_or_skip(target, entry)
    business_a, business_b = seed_two(target, entry, auth_users)
    before = snapshot(target, entry, [business_a, business_b])
    table, touch = entry.table, entry.touch
    async with session_scope(factory) as session:
        who = (
            await session.execute(
                text(
                    "select current_user, r.rolbypassrls, r.rolsuper from pg_roles r "
                    "where r.rolname = current_user"
                )
            )
        ).one()
    # the API login: `aibos_api`, or this run's stand-in on a mode-B throwaway (T043)
    api_login = API_LOGIN_OF.get(target.database, ("aibos_api",))[0]
    assert tuple(who) == (api_login, False, False)
    for statement in (
        f"select count(*) from {table}",
        f"insert into {table} default values",
        f"update {table} set {touch} = {touch}",
        f"delete from {table}",
    ):
        refused = await trial(factory, None, statement)
        assert refused.sqlstate == "42501", statement
    assert snapshot(target, entry, [business_a, business_b]) == before


# T303 (criterion 5): a viewer or an operator of A is a member, so the membership shape
# would let them read everything of A's. The connection's sealed secret and its connect
# attempts are an owner's or an administrator's alone, even the ciphertext (PostgREST
# exposes `public`), and the connection is written by them only.
CALENDAR_SECRETS = (
    "public.integration_credentials",
    "public.integration_connect_attempts",
)


@pytest.mark.parametrize("role", ["viewer", "operator"])
async def test_a_viewer_or_operator_of_a_cannot_read_its_calendar_secret_or_write_it(
    target: Target, factory: SessionFactory, auth_users: AuthUsers, role: str
) -> None:
    if target.sql("select to_regclass('public.integrations') is not null") != ["t"]:
        if target.name == "real":
            pytest.skip(f"T303's tables are not on the real ({DECLARED_ABSENT})")
        pytest.fail("T303's tables are absent from the throwaway database")
    user_a, user_b = auth_users
    (business_a,) = seed(target, Seed(user_a.id, "A"))
    nonce, sealed = "decode(repeat('00', 12), 'hex')", "decode(repeat('ab', 32), 'hex')"
    target.sql(
        "insert into public.integrations (id, business_id, provider, scopes, "
        f"connected_by) values ('{business_a}', '{business_a}', 'google_calendar', "
        f"array['openid'], '{user_a.id}'); "
        "insert into public.integration_credentials (business_id, integration_id, "
        f"purpose, key_id, nonce, ciphertext) values ('{business_a}', '{business_a}', "
        f"'google_calendar.refresh_token', 'k1', {nonce}, {sealed}); "
        "insert into public.integration_connect_attempts (business_id, provider, "
        "user_id, state_hash, verifier_key_id, verifier_nonce, verifier_ciphertext, "
        f"return_locale, expires_at) values ('{business_a}', 'google_calendar', "
        f"'{user_a.id}', decode(md5('{business_a}') || md5('{role}'), 'hex'), 'k1', "
        f"{nonce}, {sealed}, 'he', now() + interval '10 minutes'); "
        "insert into public.business_members (business_id, user_id, role) values "
        f"('{business_a}', '{user_b.id}', '{role}')"
    )
    tables = ("public.integrations", *CALENDAR_SECRETS)
    before = [
        target.sql(
            f"select md5(t::text) from {table} t where business_id = '{business_a}'"
        )
        for table in tables
    ]
    one = "select business_id from {table} where business_id = :id"
    # The control: the owner reads all three, and B, a member, reads the connection.
    for table in tables:
        assert await read_ids(
            factory, user_a.id, one.format(table=table), id=business_a
        ) == [business_a], table
    assert await read_ids(
        factory, user_b.id, one.format(table="public.integrations"), id=business_a
    ) == [business_a]
    for table in CALENDAR_SECRETS:
        assert (
            await read_ids(factory, user_b.id, one.format(table=table), id=business_a)
            == []
        ), table
        everything = f"select count(*) from {table} where business_id = :id"
        assert await read_ids(factory, user_b.id, everything, id=business_a) == [0]
    # Writing the connection, its secret or an attempt: 0 rows or the policy's refusal.
    for table in tables:
        for sql in (
            f"update {table} set business_id = business_id where business_id = :id",
            f"delete from {table} where business_id = :id",
        ):
            assert await trial(factory, user_b.id, sql, id=business_a) == (
                None,
                None,
                0,
            ), (table, sql)
    refused = await trial(
        factory,
        user_b.id,
        "insert into public.integrations (business_id, provider, scopes) "
        "values (:id, 'other', array['openid'])",
        id=business_a,
    )
    assert refused.sqlstate == "42501"
    assert refused.message is not None and "row-level security" in refused.message
    assert [
        target.sql(
            f"select md5(t::text) from {table} t where business_id = '{business_a}'"
        )
        for table in tables
    ] == before


# T303 review S1: a booking claim holds a slot for every chat of the business. A viewer
# or an operator who could write claims could release a live one (two bookings for one
# slot) or plant enough to make every booking `slot_taken`. Only an owner or an
# administrator takes or settles one (they alone book into Google from the playground),
# and even they name four columns on insert (the lease is the default's) and three on
# update.
LIVE_CLAIM = (
    "insert into public.booking_claims (business_id, booking_key, starts_at, ends_at) "
    "values (:id, 'create_booking:' || gen_random_uuid(), '2027-03-05 08:00+00', "
    "'2027-03-05 08:30+00')"
)


@pytest.mark.parametrize("role", ["viewer", "operator"])
async def test_a_viewer_or_operator_cannot_take_or_settle_a_booking_claim(
    target: Target, factory: SessionFactory, auth_users: AuthUsers, role: str
) -> None:
    if target.sql("select to_regclass('public.booking_claims') is not null") != ["t"]:
        if target.name == "real":
            pytest.skip(f"T303's tables are not on the real ({DECLARED_ABSENT})")
        pytest.fail("T303's tables are absent from the throwaway database")
    user_a, user_b = auth_users
    (business_a,) = seed(target, Seed(user_a.id, "A"))
    target.sql(
        "insert into public.booking_claims (business_id, booking_key, starts_at, "
        f"ends_at) values ('{business_a}', 'create_booking:live', "
        "'2027-03-02 08:00+00', '2027-03-02 08:30+00'); "
        "insert into public.business_members (business_id, user_id, role) values "
        f"('{business_a}', '{user_b.id}', '{role}')"
    )
    before = target.sql(
        "select md5(t::text) from public.booking_claims t "
        f"where business_id = '{business_a}'"
    )
    # The control, in a rolled-back trial: the owner takes and settles one.
    assert await trial(factory, user_a.id, LIVE_CLAIM, id=business_a) == (
        None,
        None,
        1,
    )
    settle = (
        "update public.booking_claims set outcome = 'released', settled_at = now(), "
        "lease_ends_at = created_at where business_id = :id"
    )
    assert await trial(factory, user_a.id, settle, id=business_a) == (None, None, 1)
    # B reads it (a member), and can neither take one nor settle A's live one.
    assert await read_ids(
        factory,
        user_b.id,
        "select business_id from public.booking_claims where business_id = :id",
        id=business_a,
    ) == [business_a]
    refused = await trial(factory, user_b.id, LIVE_CLAIM, id=business_a)
    assert refused.sqlstate == "42501"
    assert refused.message is not None and "row-level security" in refused.message
    assert await trial(factory, user_b.id, settle, id=business_a) == (None, None, 0)
    # Even the owner names no lease, no id and no outcome on insert, and moves no slot.
    for column, value in (
        ("lease_ends_at", "now() + interval '50 seconds'"),
        ("created_at", "now()"),
        ("id", "gen_random_uuid()"),
        ("outcome", "null"),
    ):
        sql = LIVE_CLAIM.replace("ends_at)", f"ends_at, {column})").replace(
            "'2027-03-05 08:30+00')", f"'2027-03-05 08:30+00', {value})"
        )
        assert (await trial(factory, user_a.id, sql, id=business_a)).sqlstate == (
            "42501"
        ), column
    for column in ("starts_at", "ends_at", "booking_key", "business_id", "created_at"):
        moved = f"update public.booking_claims set {column} = {column}"
        assert (await trial(factory, user_a.id, moved)).sqlstate == "42501", column
    assert (
        target.sql(
            "select md5(t::text) from public.booking_claims t "
            f"where business_id = '{business_a}'"
        )
        == before
    )


# T318 (criterion 2; ADR-033): a business's WhatsApp connection is read by every member
# and written by an owner or an administrator only, in the database too (T315 left the
# role to the service); its sealed token is theirs alone, even to read (PostgREST
# exposes `public`), and a user updates `status` and the card's columns only.
CHANNEL_TOKEN = "public.channel_credentials"
CONNECTION_TRIAL_INSERT = (
    "insert into public.channel_connections (business_id, channel, provider, "
    "provider_account_id) values (:id, 'whatsapp', 'whatsapp_cloud', "
    "'sim.x' || replace(gen_random_uuid()::text, '-', ''))"
)
CONNECTION_TRIAL_UPDATE = (
    "update public.channel_connections set status = 'disabled', "
    "last_check_code = 'ok', last_checked_at = now(), updated_at = now() "
    "where business_id = :id"
)
TOKEN_TRIAL_INSERT = (
    "insert into public.channel_credentials (business_id, connection_id, purpose, "
    "key_id, nonce, ciphertext) values (:id, :conn, 'whatsapp.other', 'k1', "
    "decode(repeat('00', 12), 'hex'), decode(repeat('ab', 32), 'hex'))"
)


@pytest.mark.parametrize("role", ["viewer", "operator", "administrator"])
async def test_only_an_owner_or_an_administrator_writes_a_whatsapp_connection(
    target: Target, factory: SessionFactory, auth_users: AuthUsers, role: str
) -> None:
    user_a, user_b = auth_users
    (business_a,) = seed(target, Seed(user_a.id, "A"))
    target.sql(
        "insert into public.channel_connections (id, business_id, channel, provider, "
        f"provider_account_id) values ('{business_a}', '{business_a}', 'whatsapp', "
        f"'whatsapp_cloud', 'seed-{business_a}'); "
        "insert into public.channel_credentials (business_id, connection_id, purpose, "
        f"key_id, nonce, ciphertext) values ('{business_a}', '{business_a}', "
        "'whatsapp.access_token', 'k1', decode(repeat('00', 12), 'hex'), "
        "decode(repeat('ab', 32), 'hex')); "
        "insert into public.business_members (business_id, user_id, role) values "
        f"('{business_a}', '{user_b.id}', '{role}')"
    )
    tables = ("public.channel_connections", CHANNEL_TOKEN)
    before = [
        target.sql(
            f"select md5(t::text) from {table} t where business_id = '{business_a}'"
        )
        for table in tables
    ]
    one = "select business_id from {table} where business_id = :id"
    admin = role == "administrator"
    # The control: the owner reads both, writes the connection and the token.
    for table in tables:
        assert await read_ids(
            factory, user_a.id, one.format(table=table), id=business_a
        ) == [business_a], table
    for sql in (CONNECTION_TRIAL_INSERT, CONNECTION_TRIAL_UPDATE, TOKEN_TRIAL_INSERT):
        owner = await trial(factory, user_a.id, sql, id=business_a, conn=business_a)
        assert owner.sqlstate is None, sql
    # Every member reads the connection; the token only an administrator reads.
    assert await read_ids(
        factory,
        user_b.id,
        one.format(table="public.channel_connections"),
        id=business_a,
    ) == [business_a]
    assert await read_ids(
        factory, user_b.id, one.format(table=CHANNEL_TOKEN), id=business_a
    ) == ([business_a] if admin else [])
    # Insert: the policy's refusal for a viewer and an operator.
    for sql in (CONNECTION_TRIAL_INSERT, TOKEN_TRIAL_INSERT):
        written = await trial(factory, user_b.id, sql, id=business_a, conn=business_a)
        if admin:
            assert written == (None, None, 1), sql
        else:
            assert written.sqlstate == "42501", sql
            assert written.message is not None and "row-level" in written.message, sql
    # Update and delete: a viewer or an operator matches 0 rows (the token is not even
    # visible to them, and the connection's UPDATE policy filters them out).
    updates = {
        CONNECTION_TRIAL_UPDATE: 1,
        "update public.channel_credentials set updated_at = now() "
        "where business_id = :id": 1,
        "delete from public.channel_credentials where business_id = :id": 1,
    }
    for sql, administrator_rows in updates.items():
        assert await trial(factory, user_b.id, sql, id=business_a) == (
            None,
            None,
            administrator_rows if admin else 0,
        ), sql
    # Nobody deletes a connection (a disconnect is a status), and the columns the
    # service does not move stay out of reach even for an owner.
    assert (
        await trial(factory, user_a.id, "delete from public.channel_connections")
    ).sqlstate == "42501"
    # `simulated` is generated: a value on insert is refused whatever the privilege
    # (428C9), and no UPDATE grant names it.
    generated = await trial(
        factory,
        user_a.id,
        CONNECTION_TRIAL_INSERT.replace(
            "provider_account_id)", "provider_account_id, simulated)"
        ).replace("replace(gen_random_uuid()::text, '-', ''))", "'y', true)"),
        id=business_a,
    )
    assert generated.sqlstate == "428C9"
    for column in (
        "business_id",
        "id",
        "channel",
        "provider",
        "provider_account_id",
        "created_at",
        "simulated",
    ):
        moved = f"update public.channel_connections set {column} = {column}"
        # The generated column is refused for what it is before the privilege is read.
        expected = "428C9" if column == "simulated" else "42501"
        assert (await trial(factory, user_a.id, moved)).sqlstate == expected, column
    assert [
        target.sql(
            f"select md5(t::text) from {table} t where business_id = '{business_a}'"
        )
        for table in tables
    ] == before


# T309 (criterion 16; the owner's Q1, 2026-12-17): a person's reply to a customer, and
# the resume that gives a chat back to the receptionist, are written by an owner or an
# administrator only. The service checks it, and the insert policies check it again, so
# an operator or a viewer who reaches the database by another way is refused by it.
# Every member still reads both tables, and nobody names another user as the writer.
INBOX_WRITES = {
    "public.staff_replies": (
        "insert into public.staff_replies (business_id, conversation_id, body, "
        "client_key) values (:id, :conv, 'hello', 'k-' || gen_random_uuid())"
    ),
    "public.conversation_resumes": (
        "insert into public.conversation_resumes (business_id, conversation_id) "
        "values (:id, :conv)"
    ),
}


@pytest.mark.parametrize("role", ["viewer", "operator", "administrator"])
async def test_only_an_owner_or_an_administrator_writes_a_staff_reply_or_a_resume(
    target: Target, factory: SessionFactory, auth_users: AuthUsers, role: str
) -> None:
    if target.sql("select to_regclass('public.staff_replies') is not null") != ["t"]:
        if target.name == "real":
            pytest.skip(f"T309's tables are not on the real ({DECLARED_ABSENT})")
        pytest.fail("T309's tables are absent from the throwaway database")
    user_a, user_b = auth_users
    (business_a,) = seed(target, Seed(user_a.id, "A"))
    target.sql(
        "insert into public.snapshots (id, business_id, schema_version, document, "
        "content_hash, size_chars, published_by) values "
        f"('{business_a}', '{business_a}', 1, '{{}}'::jsonb, repeat('a', 64), 2, "
        f"'{user_a.id}'); "
        "insert into public.conversations (id, business_id, snapshot_id, channel) "
        f"values ('{business_a}', '{business_a}', '{business_a}', 'playground'); "
        "insert into public.staff_replies (business_id, conversation_id, author_id, "
        f"body, client_key) values ('{business_a}', '{business_a}', '{user_a.id}', "
        "'seed', 'seed'); "
        "insert into public.conversation_resumes (business_id, conversation_id, "
        f"resumed_by) values ('{business_a}', '{business_a}', '{user_a.id}'); "
        "insert into public.business_members (business_id, user_id, role) values "
        f"('{business_a}', '{user_b.id}', '{role}')"
    )
    before = [
        target.sql(
            f"select md5(t::text) from {table} t where business_id = '{business_a}'"
        )
        for table in INBOX_WRITES
    ]
    other_chat = (
        "insert into public.conversations (id, business_id, snapshot_id, channel) "
        f"values (gen_random_uuid(), '{business_a}', '{business_a}', 'playground') "
        "returning id"
    )
    (chat,) = target.sql(other_chat)
    for table, sql in INBOX_WRITES.items():
        # The control, in a rolled-back trial: the owner writes one.
        assert await trial(factory, user_a.id, sql, id=business_a, conv=chat) == (
            None,
            None,
            1,
        ), table
        # Every member reads the rows.
        assert await read_ids(
            factory,
            user_b.id,
            f"select business_id from {table} where business_id = :id",
            id=business_a,
        ) == [business_a], table
        written = await trial(factory, user_b.id, sql, id=business_a, conv=chat)
        if role == "administrator":
            assert written == (None, None, 1), table
        else:
            assert written.sqlstate == "42501", table
            assert written.message is not None
            assert "row-level security" in written.message, table
    # Nobody, the owner included, writes as another user.
    forged = {
        "public.staff_replies": INBOX_WRITES["public.staff_replies"]
        .replace("client_key)", "client_key, author_id)")
        .replace("gen_random_uuid())", f"gen_random_uuid(), '{user_b.id}')"),
        "public.conversation_resumes": INBOX_WRITES["public.conversation_resumes"]
        .replace("conversation_id)", "conversation_id, resumed_by)")
        .replace(":conv)", f":conv, '{user_b.id}')"),
    }
    for table, sql in forged.items():
        refused = await trial(factory, user_a.id, sql, id=business_a, conv=chat)
        assert refused.sqlstate == "42501", table
        assert refused.message is not None
        assert "row-level security" in refused.message, table
    # No role changes or removes a row.
    for table in INBOX_WRITES:
        for sql in (
            f"update {table} set business_id = business_id where business_id = :id",
            f"delete from {table} where business_id = :id",
        ):
            assert (await trial(factory, user_a.id, sql, id=business_a)).sqlstate == (
                "42501"
            ), (table, sql)
    assert [
        target.sql(
            f"select md5(t::text) from {table} t where business_id = '{business_a}'"
        )
        for table in INBOX_WRITES
    ] == before


# T321 (criteria 3, 5 and 14; ADR-043): a contact's block periods. Every member reads;
# an owner or an administrator blocks (three named columns, the time and the author are
# the server's) and lifts an OPEN block once, as themselves and at the transaction's
# time; an operator or a viewer is refused by the database. No trigger stands behind
# it: the column grant, the UPDATE policy that sees open rows only and the checks do,
# so each of those is attacked here, as the owner too. The same test pins S3 (the
# owner's Q1): a handoff on a WhatsApp chat pauses it, so only an owner or an
# administrator writes one there; on a playground chat any member still does.
BLOCK_NAMES = ("c_open", "c_free", "c_closed", "c_race")
BLOCK_ONE = (
    "insert into public.contact_blocks (business_id, contact_id, reason) "
    "values (:id, :contact, 'spam')"
)
UNBLOCK_ONE = (
    "update public.contact_blocks set unblocked_at = now(), unblocked_by = auth.uid() "
    "where business_id = :id and contact_id = :contact"
)
HANDOFF_ONE = (
    "insert into public.handoffs (business_id, conversation_id, reason, summary) "
    "values (:id, :conv, 'asked_for_person', 'wants to talk')"
)


@pytest.mark.parametrize("role", ["viewer", "operator", "administrator"])
async def test_only_an_owner_or_an_administrator_blocks_or_unblocks_a_contact(
    target: Target, factory: SessionFactory, auth_users: AuthUsers, role: str
) -> None:
    if target.sql("select to_regclass('public.contact_blocks') is not null") != ["t"]:
        if target.name == "real":
            pytest.skip(f"T321's table is not on the real ({DECLARED_ABSENT})")
        pytest.fail("T321's table is absent from the throwaway database")
    user_a, user_b = auth_users
    (business_a,) = seed(target, Seed(user_a.id, "A"))
    contacts = {
        name: uuid.UUID(
            target.sql(
                f"insert into public.contacts (business_id) values ('{business_a}') "
                "returning id"
            )[0]
        )
        for name in BLOCK_NAMES
    }
    target.sql(
        # c_open has an open block, c_closed a lifted one, c_free none; c_race is the
        # contact the unblock attacks below are tried on (an open block of its own).
        "insert into public.contact_blocks (business_id, contact_id, reason, "
        f"blocked_by) values ('{business_a}', '{contacts['c_open']}', 'spam', "
        f"'{user_a.id}'), ('{business_a}', '{contacts['c_race']}', null, "
        f"'{user_a.id}'); "
        "insert into public.contact_blocks (business_id, contact_id, blocked_by, "
        f"blocked_at, unblocked_at, unblocked_by) values ('{business_a}', "
        f"'{contacts['c_closed']}', '{user_a.id}', now() - interval '2 days', "
        f"now() - interval '1 day', '{user_a.id}'); "
        "insert into public.snapshots (id, business_id, schema_version, document, "
        "content_hash, size_chars, published_by) values "
        f"('{business_a}', '{business_a}', 1, '{{}}'::jsonb, repeat('a', 64), 2, "
        f"'{user_a.id}'); "
        "insert into public.business_members (business_id, user_id, role) values "
        f"('{business_a}', '{user_b.id}', '{role}')"
    )
    (whatsapp_chat,) = target.sql(
        "insert into public.conversations (business_id, snapshot_id, channel, "
        f"contact_id) values ('{business_a}', '{business_a}', 'whatsapp', "
        f"'{contacts['c_open']}') returning id"
    )
    (playground_chat,) = target.sql(
        "insert into public.conversations (business_id, snapshot_id, channel) "
        f"values ('{business_a}', '{business_a}', 'playground') returning id"
    )
    rows = "select md5(t::text) from public.contact_blocks t where business_id = :id"
    before = target.sql(rows.replace(":id", f"'{business_a}'"))
    handoffs_before = target.sql(
        f"select count(*) from public.handoffs where business_id = '{business_a}'"
    )
    admin = role == "administrator"
    free, opened, race = contacts["c_free"], contacts["c_open"], contacts["c_race"]

    def refused_by_policy(result: Trial, label: str) -> None:
        assert result.sqlstate == "42501", label
        assert result.message is not None and "row-level" in result.message, label

    # The control: the owner blocks a free contact and lifts an open block (each trial
    # is rolled back).
    assert await trial(factory, user_a.id, BLOCK_ONE, id=business_a, contact=free) == (
        None,
        None,
        1,
    )
    assert await trial(
        factory, user_a.id, UNBLOCK_ONE, id=business_a, contact=opened
    ) == (None, None, 1)
    # Every member reads the blocks, a viewer included.
    assert len(
        await read_ids(
            factory,
            user_b.id,
            "select business_id from public.contact_blocks where business_id = :id",
            id=business_a,
        )
    ) == len(before)
    # The role: an administrator writes both, an operator or a viewer is refused by the
    # insert policy and matches no row of the update (the policy filters them out).
    written = await trial(factory, user_b.id, BLOCK_ONE, id=business_a, contact=free)
    lifted = await trial(factory, user_b.id, UNBLOCK_ONE, id=business_a, contact=opened)
    if admin:
        assert written == (None, None, 1)
        assert lifted == (None, None, 1)
    else:
        refused_by_policy(written, "insert")
        assert lifted == (None, None, 0)
    # Criterion 3, as the OWNER: a second open block for one contact, a block that
    # chooses its own time, author or source, and a row born lifted.
    second = await trial(factory, user_a.id, BLOCK_ONE, id=business_a, contact=opened)
    assert second.sqlstate == "23505"  # one open block per contact
    for column, value in (
        ("blocked_at", "now() - interval '1 year'"),
        ("blocked_by", f"'{user_b.id}'"),
        ("source", "'manual'"),
        ("id", "gen_random_uuid()"),
        ("unblocked_at", "now()"),
        ("unblocked_by", f"'{user_a.id}'"),
    ):
        sql = BLOCK_ONE.replace("reason)", f"reason, {column})").replace(
            "'spam')", f"'spam', {value})"
        )
        chosen = await trial(factory, user_a.id, sql, id=business_a, contact=free)
        assert chosen.sqlstate == "42501", column  # no INSERT grant on the column
        assert "permission denied" in (chosen.message or ""), column
    # The columns of an open block never change, nor does any row move or go.
    for column in (
        "id",
        "business_id",
        "contact_id",
        "reason",
        "source",
        "blocked_at",
        "blocked_by",
    ):
        sql = (
            f"update public.contact_blocks set {column} = {column} "
            f"where {column} = {column}"
        )
        moved = await trial(factory, user_a.id, sql)
        assert moved.sqlstate == "42501", column
        assert "permission denied" in (moved.message or ""), column
    deleted = await trial(factory, user_a.id, "delete from public.contact_blocks")
    assert deleted.sqlstate == "42501"
    # An unblock is the caller's own and between the transaction's start and the clock,
    # both columns together.
    for label, sets in (
        ("another user", f"unblocked_at = now(), unblocked_by = '{user_b.id}'"),
        (
            "a later time",
            "unblocked_at = now() + interval '1 second', unblocked_by = auth.uid()",
        ),
        (
            "an earlier time",
            "unblocked_at = now() - interval '1 second', unblocked_by = auth.uid()",
        ),
        ("no user", "unblocked_at = now()"),
        ("no time", "unblocked_by = auth.uid()"),
        ("nobody", "unblocked_at = null, unblocked_by = null"),
    ):
        sql = f"update public.contact_blocks set {sets} where contact_id = :contact"
        refused_by_policy(
            await trial(factory, user_a.id, sql, contact=race), f"unblock by {label}"
        )
    # A lifted block is final: the owner's own update of it matches no row, with or
    # without a WHERE (the policy's `using` sees open rows only).
    closed = contacts["c_closed"]
    assert await trial(
        factory, user_a.id, UNBLOCK_ONE, id=business_a, contact=closed
    ) == (None, None, 0)
    open_rows = int(
        target.sql(
            "select count(*) from public.contact_blocks "
            f"where business_id = '{business_a}' and unblocked_at is null"
        )[0]
    )
    everyone = (
        "update public.contact_blocks set unblocked_at = now(), "
        "unblocked_by = auth.uid()"
    )
    assert await trial(factory, user_a.id, everyone) == (None, None, open_rows)
    # S3 (the owner's Q1): a handoff on a WhatsApp chat is an owner's or an
    # administrator's; on a playground chat any member's.
    for chat, label in ((whatsapp_chat, "whatsapp"), (playground_chat, "playground")):
        assert await trial(
            factory, user_a.id, HANDOFF_ONE, id=business_a, conv=chat
        ) == (None, None, 1), label
        wrote = await trial(factory, user_b.id, HANDOFF_ONE, id=business_a, conv=chat)
        if admin or label == "playground":
            assert wrote == (None, None, 1), (role, label)
        else:
            refused_by_policy(wrote, f"handoff on {label}")
    # Nothing was kept: every attack ran in a rolled-back transaction.
    assert target.sql(rows.replace(":id", f"'{business_a}'")) == before
    assert (
        target.sql(
            f"select count(*) from public.handoffs where business_id = '{business_a}'"
        )
        == handoffs_before
    )


# T452 (criteria 1 and 2): every member reads the subscription and its items, but the
# billing details (a tax id, an address) are an owner's or an administrator's alone, and
# nobody writes a subscription or an item as a user, the owner included: no member
# sets a status or a price.
SUBSCRIPTION_TABLES = (
    "public.billing_subscriptions",
    "public.billing_subscription_items",
)
UPDATE_ACCOUNT = (
    "update public.billing_accounts set legal_name = 'changed', updated_at = now() "
    "where business_id = :id"
)


@pytest.mark.parametrize("role", ["viewer", "operator"])
async def test_a_viewer_or_operator_cannot_read_or_write_the_billing_details(
    target: Target, factory: SessionFactory, auth_users: AuthUsers, role: str
) -> None:
    if target.sql("select to_regclass('public.billing_accounts') is not null") != ["t"]:
        if target.name == "real":
            pytest.skip(f"T452's tables are not on the real ({DECLARED_ABSENT})")
        pytest.fail("T452's tables are absent from the throwaway database")
    user_a, user_b = auth_users
    (business_a,) = seed(target, Seed(user_a.id, "A"))
    target.sql(
        "insert into public.billing_accounts (business_id, legal_name, tax_number) "
        f"values ('{business_a}', 'Dana Ltd', '123456789'); "
        "insert into public.billing_subscriptions (id, business_id, status, cycle, "
        f"anchor_date, catalog_version, trial_ends_at) values ('{business_a}', "
        f"'{business_a}', 'trialing', 'monthly', '2027-01-01', 1, "
        "'2027-01-15 00:00+00'); "
        "insert into public.billing_subscription_items (business_id, subscription_id, "
        f"price_id, active_from) values ('{business_a}', '{business_a}', "
        "'plan.placeholder.monthly.ils.v1', '2027-01-01'); "
        "insert into public.business_members (business_id, user_id, role) values "
        f"('{business_a}', '{user_b.id}', '{role}')"
    )
    tables = ("public.billing_accounts", *SUBSCRIPTION_TABLES)
    before = [
        target.sql(
            f"select md5(t::text) from {table} t where business_id = '{business_a}'"
        )
        for table in tables
    ]
    one = "select business_id from {table} where business_id = :id"
    # The control: the owner reads all three and updates the details (a rolled-back
    # trial); a viewer or an operator, a member, reads the subscription and its items.
    for table in tables:
        assert await read_ids(
            factory, user_a.id, one.format(table=table), id=business_a
        ) == [business_a], table
    assert await trial(factory, user_a.id, UPDATE_ACCOUNT, id=business_a) == (
        None,
        None,
        1,
    )
    for table in SUBSCRIPTION_TABLES:
        assert await read_ids(
            factory, user_b.id, one.format(table=table), id=business_a
        ) == [business_a], table
    # ... but not the details, and cannot write them.
    assert (
        await read_ids(
            factory,
            user_b.id,
            one.format(table="public.billing_accounts"),
            id=business_a,
        )
        == []
    )
    assert await trial(factory, user_b.id, UPDATE_ACCOUNT, id=business_a) == (
        None,
        None,
        0,
    )
    refused = await trial(
        factory,
        user_b.id,
        "insert into public.billing_accounts (business_id) values (:id) "
        "on conflict (business_id) do nothing",
        id=business_a,
    )
    assert refused.sqlstate == "42501"
    # Nobody, the owner included, writes a subscription or an item, or sets the
    # currency or a timestamp of the details.
    for user in (user_a, user_b):
        for statement in (
            "update public.billing_subscriptions set status = 'active'",
            "update public.billing_subscription_items set quantity = 2",
            (
                "update public.billing_subscription_items set price_id = "
                "'plan.placeholder.yearly.ils.v1'"
            ),
            "delete from public.billing_subscriptions",
            "delete from public.billing_subscription_items",
            "delete from public.billing_accounts",
            "update public.billing_accounts set currency = 'USD'",
            "update public.billing_accounts set created_at = now()",
        ):
            assert (await trial(factory, user.id, statement)).sqlstate == "42501", (
                statement
            )
    assert (
        await trial(
            factory,
            user_a.id,
            "insert into public.billing_subscriptions (business_id, status, cycle, "
            "anchor_date, catalog_version, trial_ends_at) values (:id, 'active', "
            "'monthly', '2027-01-01', 1, null)",
            id=business_a,
        )
    ).sqlstate == "42501"
    assert [
        target.sql(
            f"select md5(t::text) from {table} t where business_id = '{business_a}'"
        )
        for table in tables
    ] == before


# T455 (criterion 3): the adjustments, the closed statements and their lines are read by
# an owner and an administrator only; an operator or a viewer reads none of them, and
# nobody writes them as a user, the owner included.
STATEMENT_TABLES = (
    "public.billing_adjustments",
    "public.billing_statements",
    "public.billing_statement_lines",
)


@pytest.mark.parametrize("role", ["viewer", "operator", "administrator"])
async def test_only_an_owner_or_an_administrator_reads_adjustments_and_statements(
    target: Target, factory: SessionFactory, auth_users: AuthUsers, role: str
) -> None:
    if target.sql("select to_regclass('public.billing_statements') is not null") != [
        "t"
    ]:
        if target.name == "real":
            pytest.skip(f"T455's tables are not on the real ({DECLARED_ABSENT})")
        pytest.fail("T455's tables are absent from the throwaway database")
    user_a, user_b = auth_users
    (business_a,) = seed(target, Seed(user_a.id, "A"))
    target.sql(
        "insert into public.billing_subscriptions (id, business_id, status, cycle, "
        f"anchor_date, catalog_version, trial_ends_at) values ('{business_a}', "
        f"'{business_a}', 'trialing', 'monthly', '2027-01-01', 1, "
        "'2027-01-15 00:00+00'); "
        "insert into public.billing_adjustments (business_id, kind, amount_minor, "
        f"currency, reason, source) values ('{business_a}', 'credit', 500, 'ILS', "
        "'seed', 'operator'); "
        "insert into public.billing_statements (id, business_id, subscription_id, "
        "period_number, period_first_day, period_end_day, period_days, period_start, "
        "period_end, catalog_version, currency, net_minor, vat_minor, gross_minor, "
        f"vat_basis_points, carry_forward_minor, usage, fingerprint) values "
        f"('{business_a}', '{business_a}', '{business_a}', 0, '2027-01-01', "
        "'2027-02-01', 31, '2026-12-31 22:00+00', '2027-01-31 22:00+00', 1, 'ILS', "
        "10000, 1800, 11800, 1800, 0, cast('{}' as jsonb), repeat('a', 64)); "
        "insert into public.billing_statement_lines (business_id, statement_id, "
        f"position, kind, price_id, quantity, amount_minor, currency) values "
        f"('{business_a}', '{business_a}', 1, 'base', "
        "'plan.placeholder.monthly.ils.v1', 1, 10000, 'ILS'); "
        "insert into public.business_members (business_id, user_id, role) values "
        f"('{business_a}', '{user_b.id}', '{role}')"
    )
    one = "select business_id from {table} where business_id = :id"
    for table in STATEMENT_TABLES:
        # The owner reads all three; an administrator too; the others read nothing.
        assert await read_ids(
            factory, user_a.id, one.format(table=table), id=business_a
        ) == [business_a], table
        seen = await read_ids(
            factory, user_b.id, one.format(table=table), id=business_a
        )
        assert seen == ([business_a] if role == "administrator" else []), (table, role)
    # Nobody writes them as a user, whatever the role.
    for user in (user_a, user_b):
        for table in STATEMENT_TABLES:
            for statement in (
                f"update {table} set business_id = business_id",
                f"delete from {table}",
            ):
                assert (await trial(factory, user.id, statement)).sqlstate == "42501", (
                    statement
                )
    assert (
        await trial(
            factory,
            user_a.id,
            "insert into public.billing_adjustments (business_id, kind, amount_minor, "
            "currency, reason, source) values "
            "(:id, 'credit', 1, 'ILS', 'x', 'operator')",
            id=business_a,
        )
    ).sqlstate == "42501"


# Cases that are not per table: the route walk's cases and the closed id oracle.
NOT_PER_TABLE = {
    "test_only_an_owner_or_an_administrator_blocks_or_unblocks_a_contact",
    "test_only_an_owner_or_an_administrator_writes_a_whatsapp_connection",
    "test_only_an_owner_or_an_administrator_writes_a_staff_reply_or_a_resume",
    "test_only_an_owner_or_an_administrator_reads_adjustments_and_statements",
    "test_a_viewer_or_operator_cannot_read_or_write_the_billing_details",
    "test_a_viewer_or_operator_cannot_take_or_settle_a_booking_claim",
    "test_a_viewer_or_operator_of_a_cannot_read_its_calendar_secret_or_write_it",
    "test_b_naming_a_s_diary_ids_is_answered_as_a_random_id",
    "test_b_naming_a_s_ids_on_the_waiting_list_is_answered_as_a_random_id",
    "test_b_naming_a_s_ids_in_a_draft_is_answered_as_a_random_id",
    "test_b_naming_a_s_ids_in_a_switch_is_answered_as_a_random_id",
    "test_b_naming_a_s_ids_in_a_connected_switch_is_answered_as_a_random_id",
    "test_b_gets_the_same_404_for_a_s_business_as_for_a_missing_one",
    "test_b_gets_the_same_404_on_the_chat_routes_as_for_a_missing_one",
    "test_b_gets_the_same_404_on_the_inbox_routes_as_for_a_missing_one",
    "test_a_customer_of_b_with_a_s_bsuid_never_appears_in_a_s_list",
    "test_b_gets_the_same_404_on_the_interview_send_as_for_a_missing_one",
    "test_b_gets_the_same_404_on_both_upload_routes_and_signs_nothing",
    "test_b_gets_the_same_404_on_the_website_as_for_a_missing_one",
    "test_b_naming_a_s_ids_in_a_link_or_a_settle_is_answered_as_a_random_id",
    "test_b_pressing_with_a_description_gets_a_random_ids_404",
    "test_b_sending_a_s_interview_key_is_answered_as_a_random_key",
    "test_the_setup_agent_prompt_of_b_holds_nothing_of_a",
    "test_one_user_in_two_businesses_never_mixes_the_window_the_open_items_or_a_confirmation",
    "test_a_viewer_of_a_still_cannot_send_to_the_v2_interview",
    "test_a_decline_in_a_leaves_the_session_of_b_unchanged",
    # T236: a scripted v2 chat of one user's two businesses, not a table's
    "test_a_day_like_another_copies_only_from_the_business_of_the_turn",
    # the two "yes" cases (T235): a scripted v2 chat of A's each, not a table's
    "test_a_viewers_yes_is_a_403_and_approves_nothing",
    "test_a_yes_to_b_with_the_after_turn_of_as_offer_approves_nothing_anywhere",
    "test_b_with_the_same_offer_at_another_turn_is_not_approved_by_as_after_turn",
    "test_b_sending_a_s_message_key_in_b_s_own_chat_is_answered_as_a_random_key",
    "test_b_cannot_name_a_business_id_so_a_s_id_and_a_fresh_one_both_get_42501",
    # The live pointer has no `id`: one case, for the one table that has a foreign key
    # to another table's `id`.
    "test_b_pointing_at_an_id_held_in_a_s_business_is_answered_as_a_random_id",
    # T318: Meta's number id is the one thing a business can name that is another's.
    "test_b_connecting_a_number_a_holds_is_refused_and_writes_nothing_of_a_s",
    # T353: two columns of one table that no member may name in an insert.
    "test_no_member_marks_an_appointment_as_hers_or_as_a_customer_s_change",
}


@pytest.mark.parametrize("role", ["owner", "administrator"])
async def test_no_member_marks_an_appointment_as_hers_or_as_a_customer_s_change(
    target: Target, factory: SessionFactory, auth_users: AuthUsers, role: str
) -> None:
    """T353. `by_receptionist` is what lets the worker's role move or cancel a row, and
    `customer_change` what tells the desk the customer did: no member names either in
    an INSERT, so a row of a member's is the desk's. The same insert without them
    works."""
    if target.sql(
        "select count(*) from pg_attribute where attrelid = "
        "to_regclass('public.diary_appointments') and attname = 'by_receptionist'"
    ) != ["1"]:
        pytest.skip(f"T353's migration is not on the {target.name} ({DECLARED_ABSENT})")
    user_a, user_b = auth_users
    business_a = seed_salon(target, user_a.id, "private")
    target.sql(SEED_DIARY.format(business=business_a))
    target.sql(
        "insert into public.business_members (business_id, user_id, role) values "
        f"('{business_a}', '{user_b.id}', '{role}')"
    )
    insert = (
        "insert into public.diary_appointments (business_id, staff_id, service_id, "
        "service_name, starts_at, ends_at, customer_name, phone, request_key{columns}) "
        "values (:id, :id, :id, 'S', now() + interval '40 days', now() + interval "
        "'40 days 30 minutes', 'N', '+972509999999', gen_random_uuid(){values})"
    )
    for user in (user_a, user_b):
        plain = await trial(
            factory, user.id, insert.format(columns="", values=""), id=business_a
        )
        assert plain == (None, None, 1)
        for column, value in (
            ("by_receptionist", "true"),
            ("by_receptionist", "false"),
            ("customer_change", "'moved'"),
            ("customer_change", "null"),
        ):
            sql = insert.format(columns=f", {column}", values=f", {value}")
            forged = await trial(factory, user.id, sql, id=business_a)
            assert forged.sqlstate == "42501", (column, value)
            assert "permission denied" in (forged.message or ""), column


def test_every_matrix_case_is_parametrized_from_the_registry() -> None:
    # A registered table cannot skip the matrix: every case in this module that runs
    # against a target takes `entry`, which `pytest_generate_tests` (conftest.py) fills
    # from REGISTRY, unless it is on the short list above. Derived, not hand-listed: a
    # new case that forgets `entry` fails here. The collected ids,
    # `test_...[throwaway-public.businesses]`, show it.
    cases = {
        name: function
        for name, function in globals().items()
        if name.startswith("test_") and inspect.isfunction(function)
    }
    per_target = {
        n for n, f in cases.items() if "target" in inspect.signature(f).parameters
    }
    assert per_target >= NOT_PER_TABLE, "a name in NOT_PER_TABLE does not exist"
    for name in sorted(per_target - NOT_PER_TABLE):
        assert "entry" in inspect.signature(cases[name]).parameters, name
    assert len(per_target - NOT_PER_TABLE) >= 5


# --- the route walk (criteria 19 and 20; T060, T102) ------------------------------


class RouteCase(NamedTuple):
    """How to call a route that names a business: a body that is valid (so the answer is
    about the business, never a 422), the table and the column whose value the path's
    second id names (or the body's, `HELD_ID`), and the status the owner gets. `first`
    is a save A makes before the attack, so that there is such a value. `suggests` is a
    fact that waits in A's salon then: its kind and fields (no route makes one, so it is
    put there). `decides` marks an approval, which says what A was shown. `writes` marks
    a route that writes the Brain or reads what was suggested, so it needs the
    `proposals` table (T201). `chat` marks the receptionist's routes (T105): they need a
    published salon and a real chat of A's, a scripted model, and tables the shared
    database does not have yet, so they run in their own test below the walk. `tables`
    are other tables the route needs, skipped with the registry's declared-absent marker
    where the registry says they are absent (T203's, before the merge window).
    `said_none` puts a none of A's there (no route writes one but a turn). `interview`
    marks the setup interview's send (T203 step 3): it needs the scripted model, so it
    runs in its own test below the walk. `upload` marks the document upload (T206) and
    the website's address (T207): the first's body is the file, not JSON, and both
    need a fake Storage and queue, so they run in their own tests below; so do the two
    routes of an upload straight to storage (T378). `google`
    marks the calendar connection's routes (T303): they run on an app with the fake
    Google and a key of the test's own, and A has a connection row (no secret).
    `simulation` (T306) gives A a finished run with one result, on a snapshot of A's
    own; the run was made by another generator, so it is read from what is stored."""

    ok: int = 200
    body: Any = None
    table: str | None = None
    chat: bool = False
    writes: bool = False
    column: str = "id"
    first: tuple[str, str, Any] | None = None
    suggests: tuple[str, dict[str, Any]] | None = None
    decides: bool = False
    tables: tuple[str, ...] = ()
    said_none: bool = False
    interview: bool = False
    upload: bool = False
    google: bool = False
    # T460: the card setup routes, on the same app with the demo gateway and a key.
    card: bool = False
    # T318: the WhatsApp number's routes run on the same app (a permissive fake Graph
    # beside the fake Google) and A has a real connection with no sealed token, so the
    # check answers `unreadable` for A without asking Meta.
    whatsapp: bool = False
    simulation: bool = False
    # T309: "שיחות". A real WhatsApp chat of A's (paused, or live for the take-over), a
    # job queue and the two tables of the inbox: its own test below the walk.
    inbox: bool = False
    # T347: A and B each have a diary in use (`SEED_DIARY`). `query` is sent as it is.
    diary: bool = False
    # T351: and an open draft, with a second employee whose id is the business's
    # (`SEED_DRAFT`), everything checked.
    draft: bool = False
    query: Mapping[str, str] = MappingProxyType({})
    # T394: and the waiting list on, with one customer on it (`SEED_WAITLIST`).
    waitlist: bool = False
    # T373: and the gift on, with the seeded appointment due (`SEED_GIFT`).
    gift: bool = False


BUSINESS = "/v1/businesses/{business_id}"
# T347: our diary, switched on; a person whose id is the business's, a time off, and an
# appointment that has started, so that A's own no-show is a 200.
SEED_DIARY = (
    "insert into public.diary_settings (business_id, mode) values ('{business}', "
    "'own'); insert into public.diary_staff (id, business_id, name) values "
    "('{business}', '{business}', 'private'); "
    "insert into public.diary_time_off (business_id, staff_id, starts_at, ends_at) "
    "values ('{business}', '{business}', now() + interval '20 days', "
    "now() + interval '21 days'); "
    "insert into public.diary_appointments (business_id, staff_id, service_id, "
    "service_name, starts_at, ends_at, customer_name, phone, request_key) values "
    "('{business}', '{business}', '{business}', 'private', "
    "now() - interval '30 minutes', now() + interval '30 minutes', 'private', "
    "'+972509999999', '{business}')"
)
DIARY_TABLES = (
    "public.diary_settings",
    "public.diary_staff",
    "public.diary_staff_services",
    "public.diary_staff_hours",
    "public.diary_time_off",
    "public.diary_appointments",
)
DIARY = f"{BUSINESS}/diary"
SOON = datetime.now(UTC).replace(microsecond=0) + timedelta(days=5)
DIARY_RANGE = {
    "from": (SOON - timedelta(days=10)).isoformat(),
    "to": (SOON + timedelta(days=30)).isoformat(),
}


def diary_case(
    ok: int = 200,
    body: Any = None,
    table: str | None = None,
    query: Mapping[str, str] = MappingProxyType({}),
) -> RouteCase:
    return RouteCase(ok, body, table, tables=DIARY_TABLES, diary=True, query=query)


# T373: the gift after 3 visits, and two past visits of the seeded appointment's phone,
# so that it is due. Their ids sort after any random one: the walk takes the first.
SEED_GIFT = (
    "update public.diary_settings set gift_visits = 3, gift_text = 'private', "
    "gift_from = current_date - 10 where business_id = '{business}'; "
    "insert into public.diary_appointments (business_id, id, staff_id, service_id, "
    "service_name, starts_at, ends_at, customer_name, phone, request_key) select "
    "'{business}', cast('ffffffff-ffff-4fff-bfff-fffffffffff' || d as uuid), "
    "'{business}', '{business}', 'private', now() - make_interval(days => d), "
    "now() - make_interval(days => d) + interval '30 minutes', 'private', "
    "'+972509999999', gen_random_uuid() from unnest(array[3, 5]) d"
)


def gift_case(body: Any = None, table: str | None = None) -> RouteCase:
    return diary_case(body=body, table=table)._replace(gift=True)


# T394: the list on, and a customer who waits for a treatment of the salon.
SEED_WAITLIST = (
    "update public.diary_settings set waitlist = true where business_id = "
    "'{business}'; "
    "insert into public.diary_waitlist (business_id, customer_name, phone, service_id, "
    "any_time, first_day, last_day) select '{business}', 'private', '+972508888888', "
    "id, true, current_date - 1, current_date + 25 from public.services "
    "where business_id = '{business}'"
)
# The seeded person works every day and does every treatment of the salon.
SEED_WORKS = (
    "insert into public.diary_staff_services (business_id, staff_id, service_id) "
    "select '{business}', '{business}', id from public.services "
    "where business_id = '{business}'; "
    "update public.services set duration_minutes = 30 where business_id = '{business}';"
    "insert into public.diary_staff_hours (business_id, staff_id, weekday, starts_at, "
    "ends_at) select '{business}', '{business}', d, '00:00', '23:59' "
    "from generate_series(0, 6) d"
)


def waitlist_case(
    ok: int = 200, body: Any = None, table: str | None = None
) -> RouteCase:
    return diary_case(ok, body, table)._replace(
        waitlist=True, tables=(*DIARY_TABLES, "public.diary_waitlist")
    )


# T351: an employee the diary does not have, whose id is the business's, and an open
# draft in which the owner has answered everything.
SEED_DRAFT = (
    "insert into public.employees (business_id, id, name) values "
    "('{business}', '{business}', 'other'); "
    "insert into public.diary_drafts (business_id, state, items) select "
    "'{business}', 'open', jsonb_build_object('people', jsonb_build_array("
    "jsonb_build_object('employee_id', '{business}', 'hours', jsonb_build_object("
    "'source', 'owner', 'to_check', false, 'value', jsonb_build_array("
    "jsonb_build_object('weekday', 1, 'starts_at', '09:00', 'ends_at', '17:00'))), "
    "'services', jsonb_build_object('source', 'owner', 'to_check', false, 'value', "
    "jsonb_agg(id)))), 'cancel', jsonb_build_object('source', 'owner', 'to_check', "
    "false, 'value', 60), 'lengths', jsonb_agg(jsonb_build_object('service_id', id, "
    "'source', 'owner', 'to_check', false, 'value', 30))) "
    "from public.services where business_id = '{business}'"
)


def draft_case(ok: int = 200, body: Any = None, named: bool = False) -> RouteCase:
    """A route of the draft. `named`: its path names the second employee."""
    return RouteCase(
        ok,
        body,
        "public.diary_drafts" if named else None,
        column="business_id",
        tables=(*DIARY_TABLES, "public.diary_drafts"),
        diary=True,
        draft=True,
    )


SIMULATION = ("public.simulation_runs", "public.simulation_results")
# The run and result of `RouteCase.simulation`: a stored draft of A's, a run on it made
# by a generator that is not this code's (so no document is read), and one result.
SEED_A_RUN = (
    "with draft as (insert into public.snapshots (business_id, schema_version, "
    "document, content_hash, size_chars, published_by) values ('{business}', 1, "
    "'{{}}'::jsonb, repeat('a', 64), 2, '{owner}') returning id), "
    "run as (insert into public.simulation_runs (id, business_id, snapshot_id, mode, "
    "scenario_count, generator_version, prompt_version, clock_at, started_by) "
    "select '{business}', '{business}', id, 'text', 1, 'old-generator', "
    "'receptionist-v7', '2027-03-01 08:00+00', '{owner}' from draft returning id) "
    "insert into public.simulation_results (business_id, run_id, scenario_key, "
    "ordinal, kind, passed, checks) select '{business}', id, 'unknown', 1, "
    "'unknown', true, cast('[]' as jsonb) from run"
)
RESULT_KEY = "unknown"
SEND_KEY = "the key of the message a case sends"  # replaced by a real uuid when called
# The hash of A's draft, which the owner's call must carry (T307): read from the view.
DRAFT_HASH = "the hash of the draft A was shown"
HELD_ID = "the id the path or the body names"  # and this one by the case's own id
HELD_ENTRY = (
    "the id of A's service"  # replaced by the id of the entry `seed_salon` made
)


def list_cases(path: str, table: str, body: dict[str, Any]) -> dict[str, RouteCase]:
    """The three routes of one list of the Brain."""
    one = f"{BUSINESS}/brain/{path}/{{entry_id}}"
    return {
        f"POST {BUSINESS}/brain/{path}": RouteCase(201, body, writes=True),
        f"PUT {one}": RouteCase(200, body, table, writes=True),
        f"DELETE {one}": RouteCase(204, None, table, writes=True),
    }


# A whole entry of each kind, sent as the edited approval of a suggestion that says it.
WHOLE: dict[str, dict[str, Any]] = {
    "location": {"city": "x"},
    "hours": {"on_date": "2031-01-01", "is_closed": True},
    "service": {"name": "x"},
    "employee": {"name": "x"},
    "policy": {"topic": "pets", "statement": "x"},
    "faq": {"question": "x", "answer": "x"},
    "preferences": {"tone": "x"},
}
PROPOSALS = f"{BUSINESS}/proposals"
SERVICE = ("service", {"name": "private too"})


def proposal_case(ok: int, body: Any = None, **more: Any) -> RouteCase:
    """A route that names a suggestion, in the path or in the body."""
    fields = {"suggests": SERVICE, **more}
    return RouteCase(ok, body, "public.proposals", writes=True, **fields)


ONBOARDING = (
    "public.proposals",
    "public.brain_nones",
    "public.onboarding_sessions",
    "public.onboarding_messages",
)
START_ONBOARDING = ("POST", "/onboarding/session", None)
SOURCES = ("public.knowledge_sources", "public.documents")


# Every route whose path has a parameter. A new one fails the walk until it is listed
# here, and then its wrong-business case runs below.
ROUTE_CASES: dict[str, RouteCase] = {
    f"GET {BUSINESS}": RouteCase(),
    f"GET {BUSINESS}/brain": RouteCase(),
    f"PUT {BUSINESS}/brain/location": RouteCase(200, {"city": "x"}, writes=True),
    f"PUT {BUSINESS}/brain/preferences": RouteCase(200, {"tone": "x"}, writes=True),
    f"PUT {BUSINESS}/brain/configuration": RouteCase(200, {"book": True}, writes=True),
    f"PUT {BUSINESS}/brain/weekly-hours": RouteCase(200, {"days": []}, writes=True),
    f"PUT {BUSINESS}/brain/policies": RouteCase(200, {"policies": []}, writes=True),
    **list_cases("services", "public.services", {"name": "x"}),
    **list_cases("employees", "public.employees", {"name": "x"}),
    **list_cases("faqs", "public.faqs", {"question": "x", "answer": "x"}),
    **list_cases(
        "hours", "public.business_hours", {"on_date": "2031-01-01", "is_closed": True}
    ),
    f"POST {BUSINESS}/brain/changes/{{change_id}}/undo": RouteCase(
        204,
        None,
        "public.proposals",
        writes=True,
        column="change_id",
        first=("PUT", "/brain/location", {"city": "private too"}),
    ),
    f"GET {PROPOSALS}": RouteCase(writes=True, suggests=SERVICE),
    f"GET {PROPOSALS}/count": RouteCase(writes=True, suggests=SERVICE),
    f"POST {PROPOSALS}/bulk-approve": proposal_case(200, {"proposal_ids": [HELD_ID]}),
    f"POST {PROPOSALS}/{{proposal_id}}/reject": proposal_case(204),
    # T209: "זה אותו שירות". The control links A's suggestion to A's own entry.
    f"POST {PROPOSALS}/{{proposal_id}}/link": proposal_case(
        204, {"entry_id": HELD_ENTRY}
    ),
    f"POST {PROPOSALS}/{{proposal_id}}/approve": proposal_case(204, decides=True),
    **{
        f"POST {PROPOSALS}/{{proposal_id}}/approve/{kind}": proposal_case(
            204, whole, suggests=(kind, whole), decides=True
        )
        for kind, whole in WHOLE.items()
    },
    # T203: the setup agent. A's session is started first, so there is one to read
    # and to move.
    f"GET {BUSINESS}/onboarding/session": RouteCase(
        tables=ONBOARDING, first=START_ONBOARDING
    ),
    f"POST {BUSINESS}/onboarding/session": RouteCase(tables=ONBOARDING),
    f"POST {BUSINESS}/onboarding/session/state": RouteCase(
        200,
        {"from_chapter": "sources", "to_chapter": "business"},
        tables=ONBOARDING,
        first=START_ONBOARDING,
    ),
    # T223: the sources step's answer, from the state a start leaves the session in.
    f"POST {BUSINESS}/onboarding/session/sources": RouteCase(
        200, {"has_sources": False}, tables=ONBOARDING, first=START_ONBOARDING
    ),
    # T203 step 4: "לא עכשיו". It starts the session itself.
    f"POST {BUSINESS}/onboarding/session/skip": RouteCase(
        200, {"requirement": "location.street"}, tables=ONBOARDING
    ),
    f"GET {BUSINESS}/onboarding-status": RouteCase(
        tables=ONBOARDING, first=START_ONBOARDING, suggests=SERVICE
    ),
    # T203 step 3: the interview, and the undo of a none.
    f"GET {BUSINESS}/onboarding/messages": RouteCase(
        tables=ONBOARDING, first=START_ONBOARDING
    ),
    f"POST {BUSINESS}/onboarding/messages": RouteCase(
        200, {"message_key": SEND_KEY, "text": "שלום"}, interview=True
    ),
    # T211: the receptionist's settings, suggested. With no interview of A's it answers
    # `no_interview` and asks no model; a stranger's 404 comes before anything else.
    f"POST {BUSINESS}/onboarding/preferences-suggestion": RouteCase(
        200, tables=ONBOARDING
    ),
    # T211 step 2: the two fixed default texts the screen marks "הצעה רגילה" by. Any
    # member reads; nothing of a business is in it, but a stranger still gets 404.
    f"GET {BUSINESS}/onboarding/preferences-suggestion": RouteCase(),
    f"POST {BUSINESS}/brain/nones/{{none_id}}/undo": RouteCase(
        204, None, "public.brain_nones", tables=ONBOARDING, said_none=True
    ),
    # T206: the uploaded documents. The upload's body is a file (its own test below).
    f"GET {BUSINESS}/sources": RouteCase(tables=SOURCES),
    # T378: the upload straight to storage. Both need a fake Storage or a queue: their
    # own test below.
    f"POST {BUSINESS}/sources/uploads": RouteCase(
        201, body={"name": "private.txt", "size": 7}, tables=SOURCES, upload=True
    ),
    f"POST {BUSINESS}/sources/uploads/{{source_id}}/finished": RouteCase(
        200, None, "public.knowledge_sources", tables=SOURCES, upload=True
    ),
    # T207: a website's address. It needs the queue too: its own test below.
    f"POST {BUSINESS}/sources/website": RouteCase(
        201, body={"address": "https://private.example"}, tables=SOURCES, upload=True
    ),
    # T306 (ADR-036): the simulation. Any member reads (the overview names A's draft;
    # a run and a scenario are A's seeded ones); the owner's start answers 503 here,
    # because this app has no model, and the refusals before that (404 for B) are the
    # point. The tables are absent from `real` until the merge window.
    f"GET {BUSINESS}/simulation": RouteCase(tables=SIMULATION),
    f"POST {BUSINESS}/simulation/runs": RouteCase(
        503, {"mode": "text"}, tables=SIMULATION
    ),
    f"GET {BUSINESS}/simulation/runs/{{run_id}}": RouteCase(
        200, None, "public.simulation_runs", tables=SIMULATION, simulation=True
    ),
    f"GET {BUSINESS}/simulation/runs/{{run_id}}/scenarios/{{key}}": RouteCase(
        200, None, "public.simulation_runs", tables=SIMULATION, simulation=True
    ),
    f"GET {BUSINESS}/snapshots": RouteCase(),
    f"GET {BUSINESS}/snapshots/live": RouteCase(),
    # T307: the publish view (any member), the publish of the draft she saw and the
    # restore of an earlier version (owner only). A has v1 live first, so the restore of
    # version 1 is a call that works for her.
    # T306: the view and the publish read the simulation's runs (the gate), so they need
    # its tables; A's publish needs a finished passing run of her draft first.
    f"GET {BUSINESS}/snapshots/publish": RouteCase(tables=SIMULATION),
    f"POST {BUSINESS}/snapshots": RouteCase(
        200, {"approved_hash": DRAFT_HASH}, tables=SIMULATION
    ),
    f"POST {BUSINESS}/snapshots/rollback": RouteCase(
        200,
        {"version": 1},
        first=("POST", "/snapshots", {"approved_hash": DRAFT_HASH}),
        tables=SIMULATION,
    ),
    # T105: the receptionist's chat. `{conversation_id}` names a row of `conversations`;
    # the message route is also attacked with A's real `message_key`.
    f"POST {BUSINESS}/conversations": RouteCase(201, {}, chat=True),
    f"GET {BUSINESS}/conversations/{{conversation_id}}": RouteCase(
        200, None, "public.conversations", chat=True
    ),
    f"POST {BUSINESS}/conversations/{{conversation_id}}/messages": RouteCase(
        200,
        {"message_key": SEND_KEY, "text": "שלום"},
        "public.conversations",
        chat=True,
    ),
    # T309 (ADR-042): "שיחות". `{conversation_id}` names a WhatsApp chat of A's; the
    # attack is `test_b_gets_the_same_404_on_the_inbox_routes_as_for_a_missing_one`.
    # T366: the dashboard's numbers. A plain read with no id of its own.
    f"GET {BUSINESS}/overview": RouteCase(),
    f"GET {BUSINESS}/conversations": RouteCase(200, inbox=True),
    # T380: how many wait, a number alone.
    f"GET {BUSINESS}/conversations/waiting/count": RouteCase(200, inbox=True),
    # T367: the search (the words in a body) and the full number of a chat's customer.
    f"POST {BUSINESS}/conversations/search": RouteCase(
        200, {"query": "private"}, inbox=True
    ),
    f"POST {BUSINESS}/conversations/{{conversation_id}}/phone": RouteCase(
        200, None, "public.conversations", inbox=True
    ),
    f"GET {BUSINESS}/conversations/{{conversation_id}}/inbox": RouteCase(
        200, None, "public.conversations", inbox=True
    ),
    f"POST {BUSINESS}/conversations/{{conversation_id}}/replies": RouteCase(
        201,
        {"text": "שלום, תשובה פרטית", "client_key": "k-1"},
        "public.conversations",
        inbox=True,
    ),
    f"POST {BUSINESS}/conversations/{{conversation_id}}/resume": RouteCase(
        200, None, "public.conversations", inbox=True
    ),
    f"POST {BUSINESS}/conversations/{{conversation_id}}/take-over": RouteCase(
        201, None, "public.conversations", inbox=True
    ),
    # T321 (ADR-043): block and unblock a contact, by the chat that names her. The
    # unblock of a contact that is not blocked is the 200 `repeat`.
    f"POST {BUSINESS}/conversations/{{conversation_id}}/block": RouteCase(
        200, {"reason": "spam"}, "public.conversations", inbox=True
    ),
    f"POST {BUSINESS}/conversations/{{conversation_id}}/unblock": RouteCase(
        200, None, "public.conversations", inbox=True
    ),
    # T303: the calendar connection. A is connected (a row with no secret, so the
    # check answers `needs_reconnect` for A without calling Google); the connect
    # answers Google's address for A.
    **{
        f"{verb} {BUSINESS}/integrations{tail}": RouteCase(
            200, body, google=True, tables=("public.integrations",)
        )
        for verb, tail, body in (
            ("GET", "", None),
            ("POST", "/google-calendar/connect", {"locale": "he"}),
            ("POST", "/google-calendar/check", None),
            ("DELETE", "/google-calendar", None),
        )
    },
    # T318: the business's own WhatsApp number. A has a connection and no sealed
    # token: the connect (the same number, proved by the fake Graph) re-seals it, the
    # check says `unreadable` and asks Meta nothing, the disconnect removes it.
    **{
        f"{verb} {BUSINESS}/channels/whatsapp{tail}": RouteCase(
            ok,
            body,
            google=True,
            whatsapp=True,
            tables=("public.channel_credentials",),
        )
        for verb, tail, body, ok in (
            ("GET", "", None, 200),
            (
                "POST",
                "/connect",
                {"phone_number_id": "104000000000001", "access_token": "fake-token"},
                200,
            ),
            ("POST", "/check", None, 200),
            ("DELETE", "", None, 204),
        )
    },
    # T452: the subscription (any member) and the billing details (owner and
    # administrator). A has neither row: the answer is the empty one, never B's.
    # T453: it also reads the period's usage.
    f"GET {BUSINESS}/billing": RouteCase(
        200, None, tables=("public.billing_subscriptions", "public.usage_events")
    ),
    f"GET {BUSINESS}/billing/account": RouteCase(
        200, None, tables=("public.billing_accounts",)
    ),
    f"PUT {BUSINESS}/billing/account": RouteCase(
        200, {"legal_name": "Dana Ltd"}, tables=("public.billing_accounts",)
    ),
    # T455: the preview of the current period and the closed statements (owner and
    # administrator). A has no subscription: the answer is the empty one, never B's.
    f"GET {BUSINESS}/billing/preview": RouteCase(
        200,
        None,
        tables=(
            "public.billing_subscriptions",
            "public.usage_events",
            "public.billing_adjustments",
        ),
    ),
    # T457: each statement carries its payment state (read from its charges), and the
    # card on file is its own route (owner and administrator; the answer never has a
    # token).
    f"GET {BUSINESS}/billing/statements": RouteCase(
        200,
        None,
        tables=(
            "public.billing_statements",
            "public.billing_statement_lines",
            "public.billing_charges",
            "public.billing_payment_methods",
        ),
    ),
    f"GET {BUSINESS}/billing/card": RouteCase(
        200, None, tables=("public.billing_payment_methods",)
    ),
    # T460: the owner's card setup (owner and administrator). The attempt sent here is
    # not a sealed one, so A is answered "invalid" and nothing is saved; B's use of a
    # real attempt of A's is in tests/integration/test_billing_card_setup.py.
    f"POST {BUSINESS}/billing/card/setup": RouteCase(
        200, {"consent_version": "2026-12-31"}, card=True
    ),
    f"POST {BUSINESS}/billing/card/finish": RouteCase(200, {"attempt": "x"}, card=True),
    f"GET {BUSINESS}/billing/card/setup/{{attempt_id}}": RouteCase(
        200, None, tables=("public.billing_payment_methods",), card=True
    ),
    f"POST {BUSINESS}/billing/card/test": RouteCase(
        200, {"attempt": "x", "outcome": "approve"}, card=True
    ),
    # T347: our own diary, in use in A's business and in B's.
    f"GET {DIARY}/settings": diary_case(),
    f"PUT {DIARY}/settings": diary_case(body={"gap_minutes": 5}),
    # T354: the switch. A is on our diary with no Google: the two routes to our diary
    # and the start answer that in a 409 or as done, and the copy needs the pause.
    **{
        f"{verb} {DIARY}/switch{tail}": diary_case(ok, body)._replace(
            tables=(*DIARY_TABLES, "public.diary_copies")
        )
        for verb, tail, ok, body in (
            ("GET", "", 409, None),
            (
                "POST",
                "",
                200,
                {"seen_at": SOON.isoformat(), "fingerprint": "0" * 64},
            ),
            ("GET", "/back", 200, None),
            ("POST", "/back/start", 409, None),
            ("POST", "/back/copy", 409, {}),
            ("POST", "/back/finish", 409, {}),
            ("POST", "/back/stay", 200, None),
            ("POST", "/back/leave", 200, {"confirmed": True}),
        )
    },
    f"GET {DIARY}/staff": diary_case(),
    f"POST {DIARY}/staff": diary_case(201, {"name": "x"}),
    f"PUT {DIARY}/staff/{{staff_id}}": diary_case(
        body={"name": "x"}, table="public.diary_staff"
    ),
    f"GET {DIARY}/time-off": diary_case(query=DIARY_RANGE),
    f"POST {DIARY}/time-off": diary_case(
        201,
        {
            "starts_at": SOON.isoformat(),
            "ends_at": (SOON + timedelta(hours=1)).isoformat(),
        },
    ),
    f"DELETE {DIARY}/time-off/{{time_off_id}}": diary_case(
        204, table="public.diary_time_off"
    ),
    f"GET {DIARY}/free-times": diary_case(
        query={
            "first_day": SOON.date().isoformat(),
            "last_day": SOON.date().isoformat(),
            "service_id": HELD_ENTRY,
        }
    ),
    f"GET {DIARY}/appointments": diary_case(query=DIARY_RANGE),
    f"POST {DIARY}/appointments": diary_case(
        201,
        {
            "request_key": SEND_KEY,
            "staff_id": HELD_ID,
            "service_id": HELD_ENTRY,
            "starts_at": SOON.isoformat(),
            "duration_minutes": 30,
            "customer_name": "x",
            "phone": "0501234567",
            "outside_rules": True,
        },
    ),
    f"GET {DIARY}/appointments/{{appointment_id}}": diary_case(
        table="public.diary_appointments"
    ),
    f"POST {DIARY}/appointments/{{appointment_id}}/move": diary_case(
        body={"starts_at": SOON.isoformat(), "outside_rules": True},
        table="public.diary_appointments",
    ),
    f"POST {DIARY}/appointments/{{appointment_id}}/cancel": diary_case(
        table="public.diary_appointments"
    ),
    f"POST {DIARY}/appointments/{{appointment_id}}/no-show": diary_case(
        body={"no_show": True}, table="public.diary_appointments"
    ),
    # T373: the gift of a regular customer.
    f"GET {DIARY}/gift": gift_case(),
    f"PUT {DIARY}/gift": gift_case({"visits": 5, "gift": "x", "on": True}),
    f"GET {DIARY}/gift/terms": gift_case(),
    f"POST {DIARY}/gift/terms/suggest": gift_case({"language": "he"}),
    f"POST {DIARY}/appointments/{{appointment_id}}/gift": gift_case(
        {"given": True}, table="public.diary_appointments"
    ),
    # T394: the waiting list.
    f"GET {DIARY}/waitlist": waitlist_case(),
    f"GET {DIARY}/waitlist/count": waitlist_case(),
    f"PUT {DIARY}/waitlist/switch": waitlist_case(body={"on": True}),
    f"POST {DIARY}/waitlist": waitlist_case(
        201,
        {
            "customer_name": "x",
            "phone": "0501234567",
            "service_id": HELD_ENTRY,
            "staff_id": HELD_ID,
            "any_time": True,
        },
    ),
    f"POST {DIARY}/waitlist/{{waitlist_id}}/called": waitlist_case(
        body={"starts_at": SOON.isoformat(), "called": True},
        table="public.diary_waitlist",
    ),
    f"DELETE {DIARY}/waitlist/{{waitlist_id}}": waitlist_case(
        204, table="public.diary_waitlist"
    ),
    # T351: the draft of our diary.
    f"GET {DIARY}/draft": draft_case(),
    f"POST {DIARY}/draft": draft_case(body={}),
    f"PUT {DIARY}/draft/items/{{item_id}}": draft_case(
        body={"hours": [{"weekday": 2, "starts_at": "09:00", "ends_at": "10:00"}]},
        named=True,
    ),
    f"PUT {DIARY}/draft/people/{{employee_id}}": draft_case(
        body={"included": False}, named=True
    ),
    f"POST {DIARY}/draft/decline": draft_case(204),
    f"POST {DIARY}/draft/discard": draft_case(204),
    f"POST {DIARY}/draft/confirm": draft_case(),
}

# Everything else that could carry a tenant's id, and the test that attacks it: a query,
# header, cookie or body field that is a UUID, is named like an id or has a type the
# walk cannot open, a WebSocket, a Mount, and a route the OpenAPI spec does not show.
# The value is the name of a test function in this module.
OTHER_CASES: dict[str, str] = {
    f"POST {BUSINESS}/conversations/{{conversation_id}}/messages "
    "body:body.message_key": (
        "test_b_sending_a_s_message_key_in_b_s_own_chat_is_answered_as_a_random_key"
    ),
    # Its case in `ROUTE_CASES` names the id in the body.
    f"POST {PROPOSALS}/bulk-approve body:data.proposal_ids": (
        "test_b_gets_the_same_404_for_a_s_business_as_for_a_missing_one"
    ),
    # T209: the other suggestions of a set, and what a link is said to be the same as:
    # ids of the business named in the path, answered as a random id is.
    **dict.fromkeys(
        (
            f"POST {PROPOSALS}/{{proposal_id}}/{route} query:also_close[]"
            for route in (
                "approve",
                "reject",
                *(f"approve/{kind}" for kind in WHOLE),
            )
        ),
        "test_b_naming_a_s_ids_in_a_link_or_a_settle_is_answered_as_a_random_id",
    ),
    **dict.fromkeys(
        (
            f"POST {PROPOSALS}/{{proposal_id}}/link body:data.{name}"
            for name in ("entry_id", "proposal_id", "also_link[]")
        ),
        "test_b_naming_a_s_ids_in_a_link_or_a_settle_is_answered_as_a_random_id",
    ),
    f"POST {BUSINESS}/onboarding/messages body:body.message_key": (
        "test_b_sending_a_s_interview_key_is_answered_as_a_random_key"
    ),
    # T318: Meta's number id and the token are not a business's ids; the number is the
    # one a business can name that is another's.
    **dict.fromkeys(
        (
            f"POST {BUSINESS}/channels/whatsapp/connect body:body.{name}"
            for name in ("phone_number_id", "access_token")
        ),
        "test_b_connecting_a_number_a_holds_is_refused_and_writes_nothing_of_a_s",
    ),
    # T347: every id the diary's queries and bodies take.
    **dict.fromkeys(
        (
            f"GET {DIARY}/free-times query:service_id",
            f"GET {DIARY}/free-times query:staff_id",
            f"GET {DIARY}/free-times query:moving",
            f"GET {DIARY}/appointments query:staff_id",
            f"POST {DIARY}/staff body:body.employee_id",
            f"POST {DIARY}/staff body:body.service_ids",
            f"PUT {DIARY}/staff/{{staff_id}} body:body.employee_id",
            f"PUT {DIARY}/staff/{{staff_id}} body:body.service_ids",
            f"POST {DIARY}/time-off body:body.staff_id",
            f"POST {DIARY}/appointments body:body.request_key",
            f"POST {DIARY}/appointments body:body.staff_id",
            f"POST {DIARY}/appointments body:body.service_id",
            f"POST {DIARY}/appointments/{{appointment_id}}/move body:body.staff_id",
        ),
        "test_b_naming_a_s_diary_ids_is_answered_as_a_random_id",
    ),
    # T394: the person and the treatment of a request.
    **dict.fromkeys(
        (
            f"POST {DIARY}/waitlist body:body.service_id",
            f"POST {DIARY}/waitlist body:body.staff_id",
            f"POST {DIARY}/appointments body:body.waitlist_id",
            f"POST {DIARY}/appointments/{{appointment_id}}/move body:body.waitlist_id",
        ),
        "test_b_naming_a_s_ids_on_the_waiting_list_is_answered_as_a_random_id",
    ),
    # T351: the ids the draft's bodies take.
    **dict.fromkeys(
        (
            f"POST {DIARY}/draft body:body.lengths[].service_id",
            f"PUT {DIARY}/draft/items/{{item_id}} body:body.service_ids",
        ),
        "test_b_naming_a_s_ids_in_a_draft_is_answered_as_a_random_id",
    ),
    # T354: the ids the bodies of a switch take, each asked with B's Google connected
    # and something of B's own on the list, so that the id itself is what is looked up.
    **dict.fromkeys(
        (
            *(
                f"POST {DIARY}/switch body:body.{name}"
                for name in (
                    "appointments[].id",
                    "appointments[].staff_id",
                    "come_back[].id",
                    "come_back[].staff_id",
                    "events[].staff_id",
                )
            ),
            f"POST {DIARY}/switch/back/copy body:body.after",
            f"POST {DIARY}/switch/back/copy body:body.choices[].event_id",
            f"POST {DIARY}/switch/back/finish body:body.choices[].event_id",
        ),
        "test_b_naming_a_s_ids_in_a_connected_switch_is_answered_as_a_random_id",
    ),
    # T381: the outside monitor's address takes no id; any method but a read is as if
    # there were no address.
    **dict.fromkeys(
        (
            f"{method} /health/service"
            for method in ("CONNECT", "DELETE", "PATCH", "POST", "PUT", "TRACE")
        ),
        "test_b_finds_no_monitor_s_address_by_another_method",
    ),
}


# `id`, `service_id`, `x-business-id` (a header's name has a dash), `businessId`.
NAMED_ID = re.compile(r"(?i:(?:^|[_-])ids?)$|[a-z0-9]I[dD]s?$")
# The types that hold one plain value. A type that is neither here nor opened below is a
# finding of its own: the walk cannot say what is in it.
PLAIN = (str, bytes, int, float, Decimal, date, time, Enum, type(None))
CARRIES_ID = "a field that can carry an id"
OPAQUE = "a type the walk cannot open"


def sent_names(name: str, info: FieldInfo) -> list[str]:
    """The field's own name and every name a caller may send it under."""
    names = [name]
    for alias in (info.alias, info.validation_alias):
        choices = alias.choices if isinstance(alias, AliasChoices) else [alias]
        for choice in choices:
            path = choice.path if isinstance(choice, AliasPath) else [choice]
            names += [part for part in path if isinstance(part, str)]
    return names


def id_fields(
    annotation: Any, name: str, sent: Collection[str], seen: tuple[Any, ...] = ()
) -> dict[str, str]:
    """`name`, or the fields inside it (`items[].service_id`), each with what it is: a
    UUID or a field with an id's name among its `sent` names, or a type that cannot be
    opened. `seen` stops at a model that contains itself."""
    if isinstance(annotation, TypeAliasType):
        return id_fields(annotation.__value__, name, sent, seen)
    if annotation is uuid.UUID or any(NAMED_ID.search(n) for n in sent):
        return {name: CARRIES_ID}
    found: dict[str, str] = {}
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        if annotation not in seen:
            for field, info in annotation.model_fields.items():
                path = f"{name}.{info.alias or field}"
                names = sent_names(field, info)
                found |= id_fields(info.annotation, path, names, (*seen, annotation))
        return found
    if isinstance(annotation, type) and issubclass(annotation, PLAIN):
        return found
    origin, inner = get_origin(annotation), get_args(annotation)
    if origin is Literal:
        return found
    if origin is Annotated:
        inner = inner[:1]  # the rest is metadata, not a type
    elif origin not in (Union, UnionType, list, set):
        return {name: OPAQUE}
    many = "[]" if origin in (list, set) else ""
    for part in inner:
        found |= id_fields(part, f"{name}{many}", (), seen)
    return found


def parameters(dependant: Dependant) -> Iterator[tuple[str, Any]]:
    """Every query, header, cookie and body parameter, those of sub-dependencies too."""
    yield from (("query", p) for p in dependant.query_params)
    yield from (("header", p) for p in dependant.header_params)
    yield from (("cookie", p) for p in dependant.cookie_params)
    yield from (("body", p) for p in dependant.body_params)
    for sub in dependant.dependencies:
        yield from parameters(sub)


def surfaces(app: FastAPI) -> tuple[set[str], dict[str, str]]:
    """The routes with a path parameter, and every other place an id could come in, each
    with what it is. What it cannot see is a handler that reads `Request` itself."""
    paths: set[str] = set()
    others: dict[str, str] = {}
    # FastAPI keeps an included router lazy; `iter_route_contexts` resolves each route
    # with the prefix of the routers it was included through (as the T007 route walk).
    for route in iter_route_contexts(app.routes):
        original = route.original_route
        if isinstance(original, WebSocketRoute):
            others[f"WEBSOCKET {route.path}"] = "a WebSocket"
            continue
        if not isinstance(original, APIRoute):  # a Mount, or a plain Starlette route
            others[f"{type(original).__name__.upper()} {route.path}"] = (
                "not an API route"
            )
            continue
        for method in sorted((route.methods or set()) - {"HEAD", "OPTIONS"}):
            where = f"{method} {route.path}"
            if "{" in (route.path or ""):
                paths.add(where)
            elif not route.include_in_schema:
                others[where] = "a route hidden from the schema"
            for source, field in parameters(route.dependant):
                # One body model is sent bare: its fields are at the top of the body.
                info = field.field_info
                names = sent_names(field.name, info)
                found = id_fields(info.annotation, field.alias, names)
                for name, what in found.items():
                    others[f"{where} {source}:{name}"] = what
    return paths, others


def route_walk_failures(
    app: FastAPI, cases: Collection[str], other_cases: Collection[str]
) -> list[str]:
    paths, others = surfaces(app)
    return [
        *[
            f"{route}: a route with a path parameter has no wrong-business case in "
            "ROUTE_CASES"
            for route in sorted(paths - set(cases))
        ],
        *[
            f"{place}: {what} has no case in OTHER_CASES"
            for place, what in sorted(others.items())
            if place not in other_cases
        ],
        *[
            f"{place}: stale case, no such route or field"
            for place in sorted(
                (set(cases) - paths) | (set(other_cases) - others.keys())
            )
        ],
    ]


def test_b_finds_no_monitor_s_address_by_another_method(settings: Settings) -> None:
    # It answers as a path that is not there: it reads nothing, so nothing of A's.
    places = [p for p in OTHER_CASES if p.endswith(" /health/service")]
    assert len(places) == 6
    with TestClient(create_app(settings)) as client:
        for place in places:
            method, path = place.split()
            answer = client.request(method, path)
            absent = client.request(method, "/health/nothing-here")
            assert answer.status_code == absent.status_code == 404, place
            for said in (one := answer.json(), other := absent.json()):
                said.get("error", said).pop("request_id", None)
            assert one == other, place


def test_every_place_an_id_can_come_in_has_a_case(settings: Settings) -> None:
    app = create_app(settings)
    paths, _ = surfaces(app)
    assert f"DELETE {BUSINESS}/brain/faqs/{{entry_id}}" in paths  # it sees routers
    assert route_walk_failures(app, ROUTE_CASES, OTHER_CASES) == []
    assert set(OTHER_CASES.values()) <= set(globals())
    stale = {**ROUTE_CASES, "GET /v1/gone/{business_id}": RouteCase()}
    stale_others = [*OTHER_CASES, "GET /v1/me query:business_id"]
    assert route_walk_failures(app, stale, stale_others) == [
        "GET /v1/gone/{business_id}: stale case, no such route or field",
        "GET /v1/me query:business_id: stale case, no such route or field",
    ]


class PlantedItem(BaseModel):
    service: uuid.UUID | None = None


class PlantedBody(BaseModel):
    name: str
    items: list[PlantedItem] = []


class PlantedId(BaseModel):
    id: str


class PlantedAlias(BaseModel):
    place: Annotated[str, Field(validation_alias="businessId")]


async def in_path(business_id: str) -> None: ...
async def in_query(business: uuid.UUID | None = None) -> None: ...
async def in_header(x_business_id: Annotated[str, Header()]) -> None: ...
async def in_cookie(business_id: Annotated[str, Cookie()]) -> None: ...
async def in_body(body: PlantedBody) -> None: ...
async def in_plain_id(body: PlantedId) -> None: ...
async def in_alias(body: PlantedAlias) -> None: ...
async def in_opaque_body(body: dict[str, str]) -> None: ...
async def in_dependency(found: Annotated[None, Depends(in_query)]) -> None: ...
async def nothing() -> None: ...
async def socket(websocket: WebSocket) -> None: ...


NO_PATH_CASE = "a route with a path parameter has no wrong-business case in ROUTE_CASES"
NO_FIELD_CASE = f"{CARRIES_ID} has no case in OTHER_CASES"
PLANTS: dict[str, tuple[Callable[[FastAPI], Any], str]] = {
    "path": (
        lambda app: app.delete("/p/{business_id}")(in_path),
        f"DELETE /p/{{business_id}}: {NO_PATH_CASE}",
    ),
    "hidden-path": (
        lambda app: app.get("/p/{business_id}", include_in_schema=False)(in_path),
        f"GET /p/{{business_id}}: {NO_PATH_CASE}",
    ),
    "query": (
        lambda app: app.get("/p")(in_query),
        f"GET /p query:business: {NO_FIELD_CASE}",
    ),
    "query-of-a-dependency": (
        lambda app: app.get("/p")(in_dependency),
        f"GET /p query:business: {NO_FIELD_CASE}",
    ),
    "header": (
        lambda app: app.get("/p")(in_header),
        f"GET /p header:x-business-id: {NO_FIELD_CASE}",
    ),
    "cookie": (
        lambda app: app.get("/p")(in_cookie),
        f"GET /p cookie:business_id: {NO_FIELD_CASE}",
    ),
    "nested-body": (
        lambda app: app.post("/p")(in_body),
        f"POST /p body:body.items[].service: {NO_FIELD_CASE}",
    ),
    "plain-id": (
        lambda app: app.post("/p")(in_plain_id),
        f"POST /p body:body.id: {NO_FIELD_CASE}",
    ),
    "alias": (
        lambda app: app.post("/p")(in_alias),
        f"POST /p body:body.place: {NO_FIELD_CASE}",
    ),
    "opaque-body": (
        lambda app: app.post("/p")(in_opaque_body),
        f"POST /p body:body: {OPAQUE} has no case in OTHER_CASES",
    ),
    "hidden": (
        lambda app: app.get("/p", include_in_schema=False)(nothing),
        "GET /p: a route hidden from the schema has no case in OTHER_CASES",
    ),
    "websocket": (
        lambda app: app.websocket("/p")(socket),
        "WEBSOCKET /p: a WebSocket has no case in OTHER_CASES",
    ),
    "mount": (
        lambda app: app.mount("/p", FastAPI()),
        "MOUNT /p: not an API route has no case in OTHER_CASES",
    ),
}


@pytest.mark.parametrize("plant", PLANTS)
def test_the_walk_gives_exactly_one_finding_for_a_planted_route(
    settings: Settings, plant: str
) -> None:
    add, finding = PLANTS[plant]
    app = create_app(settings)
    add(app)
    assert route_walk_failures(app, ROUTE_CASES, OTHER_CASES) == [finding]


def seed_salon(target: Target, owner: uuid.UUID, name: str) -> uuid.UUID:
    """A business with one row in every table of the Brain, so it can be published."""
    (business,) = seed(target, Seed(owner, name))
    target.sql(
        "".join(
            f"insert into public.{table} (business_id, {columns}) "
            f"values ('{business}', {values}); "
            for table, columns, values in (
                ("business_locations", "city", "'private'"),
                ("business_hours", "weekday, is_closed", "1, true"),
                ("services", "name, price_kind", "'private', 'on_consultation'"),
                ("employees", "name", "'private'"),
                ("policies", "topic, statement", "'deposit', 'private'"),
                ("faqs", "question, answer", "'private', 'private'"),
                ("preferences", "tone", "'private'"),
                ("receptionist_configuration", "book", "true"),
            )
        )
    )
    complete_critical_facts(target, business)  # the gates (T307)
    return business


@pytest.fixture
def scripted() -> ScriptedLLM:
    """The model of the chat cases: it answers only what a test queued, and records
    every request, so "the model was not called" is a count."""
    return ScriptedLLM()


@pytest.fixture
async def http_with_google(target: Target) -> AsyncIterator[httpx.AsyncClient]:
    """`http` on an app whose Google is the fake (local only) with a key of the
    test's own: the calendar routes answer as on a machine that is set up."""
    key = "k1:" + base64.urlsafe_b64encode(os.urandom(32)).decode()
    settings = target.settings.model_copy(
        update={
            "app_env": "local",
            "google_calendar_fake": True,
            "whatsapp_graph_fake": True,  # T318: the permissive fake Graph
            "payments_demo": True,  # T460: the demo gateway
            "connection_credentials_key": SecretStr(key),
        }
    )
    app = create_app(settings)
    engine = create_engine(settings)
    app.state.session_factory = create_session_factory(engine)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    try:
        async with httpx.AsyncClient(
            transport=transport, base_url="http://t"
        ) as client:
            yield client
    finally:
        await app.state.google_http.aclose()
        await app.state.graph_http.aclose()
        await engine.dispose()


@pytest.fixture
async def http_with_model(
    target: Target, scripted: ScriptedLLM
) -> AsyncIterator[httpx.AsyncClient]:
    """`http`, with the scripted model wired in: a send reaches its 404, not a 503."""
    app = create_app(target.settings, llm=scripted)
    engine = create_engine(target.settings)
    app.state.session_factory = create_session_factory(engine)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    try:
        async with httpx.AsyncClient(
            transport=transport, base_url="http://t"
        ) as client:
            yield client
    finally:
        await app.state.turn_runner.shutdown(0.1)
        await engine.dispose()


def everything_of(
    target: Target, registry_names: dict[str, frozenset[str]], business: uuid.UUID
) -> list[str]:
    """Every row of the business in every tenant table, the audit events and the model's
    cost rows included. Only a table the registry declares absent from this target may
    be missing."""
    tables = sorted(
        table
        for table, absent_on in registry_names.items()
        if table != "public.businesses"
        and (
            target.name not in absent_on
            or target.sql(f"select to_regclass('{table}') is not null") == ["t"]
        )
    )
    rows = " union all ".join(
        f"select '{table}:' || md5(t::text) from {table} t "
        f"where business_id = '{business}'"
        for table in tables
    )
    return target.sql(f"{rows} order by 1")


def the_not_found_answer(response: httpx.Response) -> dict[str, Any]:
    """The one answer for "not yours or not there": 404, code `not_found`, no word
    of A's, and the body without its request id."""
    error = dict(response.json()["error"])
    error.pop("request_id")
    assert (response.status_code, error["code"]) == (404, "not_found")
    assert "private" not in response.text
    return error


@pytest.mark.parametrize(
    "route",
    sorted(
        route
        for route, case in ROUTE_CASES.items()
        if not case.chat and not case.interview and not case.upload and not case.inbox
    ),
)
async def test_b_gets_the_same_404_for_a_s_business_as_for_a_missing_one(
    route: str,
    target: Target,
    http: httpx.AsyncClient,
    http_with_google: httpx.AsyncClient,
    auth_users: AuthUsers,
    registry_names: dict[str, frozenset[str]],
) -> None:
    """Every route that names a business, whatever its method. Where it also names an
    entry: B, on B's own business, gets for A's entry what a random id gets."""
    method, path = route.split(" ", 1)
    case = ROUTE_CASES[route]
    if case.google or case.card:
        http = http_with_google
    if case.writes:
        tables_or_skip(target, registry_names, ("public.proposals",))
    if case.tables:
        tables_or_skip(target, registry_names, case.tables)
    user_a, user_b = auth_users
    business_a = seed_salon(target, user_a.id, "private")
    business_b = seed_salon(target, user_b.id, "mine")
    if case.first is not None:
        verb, where, body = case.first
        url = f"/v1/businesses/{business_a}{where}"
        if body == {"approved_hash": DRAFT_HASH}:
            await simulate(target, business_a)
            body = {"approved_hash": await draft_hash(http, user_a, business_a)}
        made = await http.request(verb, url, json=body, headers=bearer(user_a))
        assert made.status_code == 200, made.text
    seen = {}
    if case.google:
        target.sql(
            "insert into public.integrations (business_id, provider, scopes, "
            f"connected_by) values ('{business_a}', 'google_calendar', "
            f"array['openid'], '{user_a.id}')"
        )
    if case.whatsapp:
        target.sql(
            "insert into public.channel_connections (business_id, channel, provider, "
            f"provider_account_id) values ('{business_a}', 'whatsapp', "
            "'whatsapp_cloud', '104000000000001')"
        )
    if case.simulation:
        target.sql(SEED_A_RUN.format(business=business_a, owner=user_a.id))
    if case.diary:
        seen = dict(case.query)
        for business in (business_a, business_b):
            target.sql(SEED_DIARY.format(business=business))
            if case.gift:
                target.sql(SEED_GIFT.format(business=business))
            if case.waitlist:
                target.sql(SEED_WORKS.format(business=business))
                target.sql(SEED_WAITLIST.format(business=business))
            if case.draft:
                target.sql(SEED_DRAFT.format(business=business))
    if case.said_none:
        target.sql(
            "insert into public.brain_nones (business_id, kind, field, quote) "
            f"values ('{business_a}', 'location', 'website', 'private')"
        )
    if case.suggests is not None:
        kind, fields = case.suggests
        key = match_key(EntryKind(kind), fields)
        target.sql(
            "insert into public.proposals (business_id, kind, source, suggested, "
            f"match_key, quote) values ('{business_a}', '{kind}', 'website', "
            f"'{json.dumps(fields)}', '{key}', 'private')"
        )
    if case.decides:
        url = f"/v1/businesses/{business_a}/proposals"
        shown = (await http.get(url, headers=bearer(user_a))).json()
        before = shown["waiting"][0]["before"]
        seen = {"seen_updated_at": before["updated_at"] if before else "none"}
    (a_service,) = target.sql(
        f"select id from public.services where business_id = '{business_a}'"
    )
    entry_a = uuid.uuid4()
    seen = {k: a_service if v == HELD_ENTRY else v for k, v in seen.items()}
    if case.table is not None:
        (held,) = target.sql(
            f"select {case.column} from {case.table} "
            f"where business_id = '{business_a}' order by 1 limit 1"  # T307: the
            # gates' helper adds the other weekdays, so a table can hold several rows
        )
        entry_a = uuid.UUID(held)

    def everything_of_a() -> list[str]:
        return everything_of(target, registry_names, business_a)

    a_hash = ""
    if case.body == {"approved_hash": DRAFT_HASH}:
        await simulate(target, business_a)
        a_hash = await draft_hash(http, user_a, business_a)

    async def call(
        who: AuthUser, business: uuid.UUID, entry: uuid.UUID
    ) -> httpx.Response:
        url = path.format(
            business_id=business,
            entry_id=entry,
            change_id=entry,
            proposal_id=entry,
            none_id=entry,
            run_id=entry,
            staff_id=entry,
            time_off_id=entry,
            appointment_id=entry,
            waitlist_id=entry,
            employee_id=entry,
            attempt_id=entry,
            item_id=f"hours:{entry}",
            key=RESULT_KEY,
        )
        body = case.body
        if case.diary and isinstance(body, dict):
            ids = {
                SEND_KEY: str(uuid.uuid4()),
                HELD_ID: str(business_a),
                HELD_ENTRY: a_service,
            }
            body = {
                k: ids.get(v, v) if isinstance(v, str) else v for k, v in body.items()
            }
        if body == {"proposal_ids": [HELD_ID]}:
            body = {"proposal_ids": [str(entry)]}
        if body == {"entry_id": HELD_ENTRY}:
            body = {"entry_id": a_service}
        if body == {"approved_hash": DRAFT_HASH}:
            body = {"approved_hash": a_hash}
        return await http.request(
            method, url, params=seen, json=body, headers=bearer(who)
        )

    answer = the_not_found_answer

    before = everything_of_a()
    foreign = await call(user_b, business_a, entry_a)
    assert answer(foreign) == answer(await call(user_b, uuid.uuid4(), entry_a))
    if case.table is not None:
        through_b = await call(user_b, business_b, entry_a)
        assert answer(through_b) == answer(await call(user_b, business_b, uuid.uuid4()))
    assert everything_of_a() == before
    # The control, last because it may change A's rows: the same call works for A.
    own = await call(user_a, business_a, entry_a)
    assert own.status_code == case.ok, own.text


async def test_b_naming_a_s_ids_on_the_waiting_list_is_answered_as_a_random_id(
    target: Target,
    http: httpx.AsyncClient,
    auth_users: AuthUsers,
    registry_names: dict[str, frozenset[str]],
) -> None:
    """T394. B, on B's own list, names A's treatment or person: what a random id gets,
    and nothing of A's or B's is written. A's customer's number waits in B too: A's
    request is not the one replaced."""
    tables_or_skip(target, registry_names, (*DIARY_TABLES, "public.diary_waitlist"))
    held: list[tuple[uuid.UUID, str]] = []
    for user, word in zip(auth_users, ("private", "mine"), strict=True):
        business = seed_salon(target, user.id, word)
        for sql in (SEED_DIARY, SEED_WORKS, SEED_WAITLIST):
            target.sql(sql.format(business=business))
        (service,) = target.sql(
            f"select id from public.services where business_id = '{business}'"
        )
        held.append((business, service))
    (a, service_a), (b, service_b) = held

    async def add(**ids: str) -> httpx.Response:
        body = {
            "customer_name": "x",
            "phone": "+972508888888",
            "service_id": service_b,
            "any_time": True,
            **ids,
        }
        url = f"/v1/businesses/{b}/diary/waitlist"
        return await http.post(url, json=body, headers=bearer(auth_users[1]))

    before = [everything_of(target, registry_names, x) for x in (a, b)]
    for name, theirs in (("service_id", service_a), ("staff_id", str(a))):
        answers = []
        for named in (theirs, str(uuid.uuid4())):
            answer = await add(**{name: named})
            assert answer.status_code == 422, answer.text
            error = answer.json()["error"]
            error.pop("request_id")
            answers.append(error)
        assert answers[0] == answers[1] and "private" not in str(answers)
    # A booking and a move in B's diary, saved from A's request.
    (request_a,) = target.sql(
        f"select id from public.diary_waitlist where business_id = '{a}'"
    )
    (appointment,) = target.sql(
        f"select id from public.diary_appointments where business_id = '{b}'"
    )
    at = {"starts_at": SOON.isoformat(), "outside_rules": True}
    booking = {
        **at,
        "request_key": str(uuid.uuid4()),
        "staff_id": str(b),
        "service_id": service_b,
        "customer_name": "x",
        "phone": "+972508888888",
    }
    for path, body in (("", booking), (f"/{appointment}/move", at)):
        url = f"/v1/businesses/{b}/diary/appointments{path}"
        for named in (request_a, str(uuid.uuid4())):
            answer = await http.post(
                url,
                json={**body, "waitlist_id": named},
                headers=bearer(auth_users[1]),
            )
            assert answer.status_code == 409, answer.text
            assert answer.json()["error"]["code"] == "waitlist_gone"
    assert [everything_of(target, registry_names, x) for x in (a, b)] == before
    own = await add(staff_id=str(b))
    assert own.status_code == 201 and own.json()["replaced"] is True, own.text
    assert everything_of(target, registry_names, a) == before[0]


async def test_b_naming_a_s_diary_ids_is_answered_as_a_random_id(
    target: Target,
    http: httpx.AsyncClient,
    auth_users: AuthUsers,
    registry_names: dict[str, frozenset[str]],
) -> None:
    """T347. B, on B's own business and with B's own diary in use, names A's person,
    treatment, employee or request key in a query or a body: B gets what a random id
    gets, and nothing of A's or B's is written. A's key alone is no secret and no lock:
    it makes B's own appointment, as a fresh key does."""
    tables_or_skip(target, registry_names, DIARY_TABLES)
    user_a, user_b = auth_users
    business_a = seed_salon(target, user_a.id, "private")
    business_b = seed_salon(target, user_b.id, "mine")
    held: dict[uuid.UUID, dict[str, str]] = {}
    for business in (business_a, business_b):
        target.sql(SEED_DIARY.format(business=business))
        held[business] = {"staff": str(business), "key": str(business)}
        for kind in ("services", "employees"):
            (held[business][kind],) = target.sql(
                f"select id from public.{kind} where business_id = '{business}'"
            )
    a, b = held[business_a], held[business_b]
    (visit,) = target.sql(
        f"select id from public.diary_appointments where business_id = '{business_b}'"
    )
    (their_visit,) = target.sql(
        f"select id from public.diary_appointments where business_id = '{business_a}'"
    )

    async def call(
        method: str, path: str, body: Any = None, **query: str
    ) -> tuple[int, Any]:
        answer = await http.request(
            method,
            f"/v1/businesses/{business_b}/diary{path}",
            json=body,
            params=query,
            headers=bearer(user_b),
        )
        found = answer.json()
        if "error" in found:
            found["error"].pop("request_id")
        return answer.status_code, found

    def booking(**ids: str) -> dict[str, Any]:
        return {
            "request_key": str(uuid.uuid4()),
            "staff_id": b["staff"],
            "service_id": b["services"],
            "starts_at": SOON.isoformat(),
            "duration_minutes": 30,
            "customer_name": "x",
            "phone": "0501234567",
            "outside_rules": True,
            **ids,
        }

    later = {
        "starts_at": SOON.isoformat(),
        "ends_at": (SOON + timedelta(hours=1)).isoformat(),
    }
    day = {"first_day": SOON.date().isoformat(), "last_day": SOON.date().isoformat()}
    person = f"/staff/{b['staff']}"

    async def free(service: str, staff: str) -> tuple[int, Any]:
        return await call(
            "GET", "/free-times", service_id=service, staff_id=staff, **day
        )

    async def book(**ids: str) -> tuple[int, Any]:
        return await call("POST", "/appointments", booking(**ids))

    before = [everything_of(target, registry_names, x) for x in held]
    cases: list[tuple[int, str, Callable[[str], Awaitable[tuple[int, Any]]]]] = [
        (404, a["services"], lambda i: free(i, b["staff"])),
        (200, a["staff"], lambda i: free(b["services"], i)),
        (
            404,
            their_visit,
            lambda i: call(
                "GET", "/free-times", service_id=b["services"], moving=i, **day
            ),
        ),
        (
            200,
            a["staff"],
            lambda i: call("GET", "/appointments", staff_id=i, **DIARY_RANGE),
        ),
        (
            422,
            a["employees"],
            lambda i: call("POST", "/staff", {"name": "x", "employee_id": i}),
        ),
        (
            422,
            a["services"],
            lambda i: call("POST", "/staff", {"name": "x", "service_ids": [i]}),
        ),
        (
            422,
            a["employees"],
            lambda i: call("PUT", person, {"name": "x", "employee_id": i}),
        ),
        (
            422,
            a["services"],
            lambda i: call("PUT", person, {"name": "x", "service_ids": [i]}),
        ),
        (
            422,
            a["staff"],
            lambda i: call("POST", "/time-off", {**later, "staff_id": i}),
        ),
        (422, a["staff"], lambda i: book(staff_id=i)),
        (422, a["services"], lambda i: book(service_id=i)),
        (
            422,
            a["staff"],
            lambda i: call(
                "POST",
                f"/appointments/{visit}/move",
                {"starts_at": SOON.isoformat(), "staff_id": i, "outside_rules": True},
            ),
        ),
    ]
    for status, id_of_a, send_id in cases:
        named = await send_id(id_of_a)
        assert named == await send_id(str(uuid.uuid4()))
        assert named[0] == status, named
        if status == 200:  # an empty list: neither A's rows nor B's
            assert list(named[1].values())[-1] == [], named
    assert [everything_of(target, registry_names, x) for x in held] == before

    made = await book(request_key=a["key"])
    assert made[0] == 201, made
    assert made[1]["staff_id"] == b["staff"]
    assert everything_of(target, registry_names, business_a) == before[0]


async def test_b_naming_a_s_ids_in_a_switch_is_answered_as_a_random_id(
    target: Target,
    http: httpx.AsyncClient,
    auth_users: AuthUsers,
    registry_names: dict[str, frozenset[str]],
) -> None:
    """T354. B moves B's own salon, and names A's appointment, person or event: B gets
    what a random id gets, and nothing of A's or B's is written."""
    tables_or_skip(target, registry_names, (*DIARY_TABLES, "public.diary_copies"))
    user_a, user_b = auth_users
    business_a = seed_salon(target, user_a.id, "private")
    business_b = seed_salon(target, user_b.id, "mine")
    for business in (business_a, business_b):
        target.sql(SEED_DIARY.format(business=business))
    (visit,) = target.sql(
        f"select id from public.diary_appointments where business_id = '{business_a}'"
    )
    target.sql(
        "insert into public.diary_copies (business_id, event_id, appointment_id, "
        f"account) values ('{business_a}', 'privateevent', '{visit}', "
        "repeat('a', 64)); update public.services set duration_minutes = 30 where "
        f"business_id = '{business_b}'; insert into public.diary_staff_services "
        f"(business_id, staff_id, service_id) select '{business_b}', "
        f"'{business_b}', id from public.services where business_id = '{business_b}'; "
        "insert into public.diary_staff_hours (business_id, staff_id, weekday, "
        f"starts_at, ends_at) values ('{business_b}', '{business_b}', 1, '09:00', "
        "'17:00')"
    )
    url = f"/v1/businesses/{business_b}/diary/switch"

    async def call(method: str, path: str, body: Any = None) -> tuple[int, Any]:
        answer = await http.request(
            method, f"{url}{path}", json=body, headers=bearer(user_b)
        )
        found = answer.json()
        assert "private" not in answer.text
        if "error" in found:
            found["error"].pop("request_id")
        return answer.status_code, found

    async def same(path: str, bodies: list[Any], reason: str) -> None:
        answers = [await call("POST", path, body) for body in bodies]
        assert answers[0] == answers[1]
        status, found = answers[0]
        assert status == 409 and found["error"]["details"][0]["type"] == reason

    def everything() -> list[list[str]]:
        both = (business_a, business_b)
        return [everything_of(target, registry_names, x) for x in both]

    before = everything()
    for path in ("/back/copy", "/back/finish"):
        choices = [
            {"choices": [{"event_id": one, "version": "1", "keep": "ours"}]}
            for one in ("privateevent", "randomevent")
        ]
        await same(path, choices, "not_paused")
    afters = [{"after": visit}, {"after": str(uuid.uuid4())}]
    await same("/back/copy", afters, "not_paused")
    assert everything() == before

    target.sql(
        "update public.diary_settings set mode = 'google' "
        f"where business_id = '{business_b}'"
    )
    before = everything()
    _, seen = await call("GET", "")
    press = {name: seen[name] for name in ("seen_at", "fingerprint")}
    mine, theirs, random = str(business_b), str(business_a), str(uuid.uuid4())
    for kind, field, held in (
        ("appointments", "id", visit),
        ("appointments", "staff_id", theirs),
        ("come_back", "id", visit),
        ("come_back", "staff_id", theirs),
        ("events", "staff_id", theirs),
    ):
        whole = (
            {"key": "x", "block": "person"}
            if kind == "events"
            else {"id": random, "staff_id": mine}
        )
        bodies = [
            {**press, kind: [{**whole, field: one}]}
            for one in (held, str(uuid.uuid4()))
        ]
        await same("", bodies, "unknown_choice")
    assert everything() == before


async def test_b_naming_a_s_ids_in_a_connected_switch_is_answered_as_a_random_id(
    target: Target,
    auth_users: AuthUsers,
    registry_names: dict[str, frozenset[str]],
) -> None:
    """T354, panel Q3. As above with Google connected: B has an appointment to move, one
    to bring back, an event, and on the way back a pause and a conflict, so that no
    press is refused before A's id is looked up. The same presses with B's own ids go
    through."""
    tables_or_skip(target, registry_names, (*DIARY_TABLES, "public.diary_copies"))
    user_a, user_b = auth_users
    business_a = seed_salon(target, user_a.id, "private")
    business_b = seed_salon(target, user_b.id, "mine")
    for business in (business_a, business_b):
        target.sql(SEED_DIARY.format(business=business))
    target.sql(
        f"update public.diary_staff set name = 'mine' where id = '{business_b}'; "
        f"delete from public.diary_appointments where business_id = '{business_b}'"
    )
    (visit,) = target.sql(
        "update public.diary_appointments set starts_at = "
        f"'{SOON.isoformat()}', ends_at = '{SOON.isoformat()}'::timestamptz + "
        f"interval '1 hour' where business_id = '{business_a}' returning id"
    )[:1]
    target.sql(
        "insert into public.diary_copies (business_id, event_id, appointment_id, "
        f"account) values ('{business_a}', 'privateevent', '{visit}', "
        "repeat('a', 64)); update public.services set duration_minutes = 30 where "
        f"business_id = '{business_b}'; insert into public.diary_staff_services "
        f"(business_id, staff_id, service_id) select '{business_b}', "
        f"'{business_b}', id from public.services where business_id = '{business_b}'; "
        "insert into public.diary_staff_hours (business_id, staff_id, weekday, "
        f"starts_at, ends_at) values ('{business_b}', '{business_b}', 1, '09:00', "
        "'17:00'); update public.diary_settings set mode = 'google' where "
        f"business_id = '{business_b}'"
    )
    redirect = "http://t/callback"
    fake = FakeGoogle(redirect_uri=redirect)
    settings = target.settings.model_copy(update={"app_env": "local"})
    app = create_app(settings)
    # More presses than an owner makes in a minute; the limit has tests of its own, and
    # the next test's user is this one.
    app.dependency_overrides[diary_write_limit] = lambda: None
    engine = create_engine(settings)
    sessions = app.state.session_factory = create_session_factory(engine)
    google = app.state.google = GoogleCalendars(
        http=fake.client(),
        oauth_client=OAuthClient("client-id", SecretStr("not-a-secret"), redirect),
        keyring=CredentialKeyring((("k1", os.urandom(32)),)),
        clock=app.state.clock,
    )

    def scope() -> AbstractAsyncContextManager[AsyncSession]:
        return user_session_scope(sessions, UserContext(user_id=user_b.id))

    def event(event_id: str, hours: int) -> None:
        start = SOON + timedelta(hours=hours)
        fake.events[event_id] = FakeEvent(
            event_id, start, start + timedelta(minutes=30), "mine", "Asia/Jerusalem"
        )

    def booking(event_id: str, hours: int) -> str:
        """One of B's bookings, and its event in B's Google."""
        event(event_id, hours)
        start = fake.events[event_id].start.isoformat()
        (made, *_) = target.sql(
            "insert into public.bookings (business_id, booking_key, event_id, "
            "calendar_provider, service_id, service_name, starts_at, ends_at, "
            "customer_name, phone, simulated) select business_id, gen_random_uuid(), "
            f"'{event_id}', 'google', id, 'mine', '{start}', "
            f"'{start}'::timestamptz + interval '30 minutes', 'mine', "
            "'+972509999999', false from public.services where business_id = "
            f"'{business_b}' limit 1 returning id"
        )
        return made

    def everything() -> list[list[str]]:
        both = (business_a, business_b)
        return [everything_of(target, registry_names, x) for x in both]

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as http:

        async def call(method: str, path: str, body: Any = None) -> tuple[int, Any]:
            answer = await http.request(
                method,
                f"/v1/businesses/{business_b}/diary/switch{path}",
                json=body,
                headers=bearer(user_b),
            )
            found = answer.json()
            assert "private" not in answer.text
            if "error" in found:
                found["error"].pop("request_id")
            return answer.status_code, found

        async def press(**choices: Any) -> tuple[int, Any]:
            _, seen = await call("GET", "")
            same = {name: seen[name] for name in ("seen_at", "fingerprint")}
            return await call("POST", "", {**same, **choices})

        async def alike(calls: Callable[[str], Awaitable[Any]], theirs: str) -> Any:
            """B's answer to A's id, which is the one to an id nobody has."""
            before = everything()
            random = "randomevent" if theirs == "privateevent" else str(uuid.uuid4())
            named = await calls(theirs)
            assert named == await calls(random)
            assert everything() == before
            return named

        mine, theirs = str(business_b), str(business_a)
        address = await google.start_connect(scope, business_b, locale="he")
        back = parse_qs(urlsplit(fake.authorize(address)).query)
        await google.finish_connect(scope, state=back["state"][0], code=back["code"][0])
        first, second = booking("bfirst", 0), booking("bsecond", 2)
        status, done = await press(
            appointments=[{"id": one, "staff_id": mine} for one in (first, second)]
        )
        assert (status, done["outcome"]) == (200, "switched"), done
        target.sql(
            "update public.diary_appointments set status = 'cancelled' where id = "
            "(select appointment_id from public.diary_copies where business_id = "
            f"'{business_b}' and event_id = 'bsecond'); update public.diary_settings "
            f"set mode = 'google' where business_id = '{business_b}'"
        )
        moving = {"id": booking("bthird", 4), "staff_id": mine}
        event("lunch", 24)
        _, seen = await call("GET", "")
        assert [a["id"] for a in seen["appointments"]] == [moving["id"]]
        assert [e["key"] for e in seen["events"]] == ["lunch"]
        (cancelled,) = [a["id"] for a in seen["cancelled_here"]]
        for reason, held, calls in (
            (
                "unknown_choice",
                visit,
                lambda i: press(appointments=[{**moving, "id": i}]),
            ),
            (
                "person_not_active",
                theirs,
                lambda i: press(appointments=[{**moving, "staff_id": i}]),
            ),
            (
                "unknown_choice",
                visit,
                lambda i: press(
                    appointments=[moving], come_back=[{"id": i, "staff_id": mine}]
                ),
            ),
            (
                "person_not_active",
                theirs,
                lambda i: press(
                    appointments=[moving], come_back=[{"id": cancelled, "staff_id": i}]
                ),
            ),
            (
                "person_not_active",
                theirs,
                lambda i: press(
                    appointments=[moving],
                    events=[{"key": "lunch", "block": "person", "staff_id": i}],
                ),
            ),
        ):
            status, found = await alike(calls, held)
            assert status == 409, found
            assert found["error"]["details"][0]["type"] == reason
        status, done = await press(
            appointments=[moving],
            events=[{"key": "lunch", "block": "person", "staff_id": mine}],
        )
        assert (status, done["outcome"]) == (200, "switched"), done

        # The way back: the owner moved one event, and B's Google holds events by the
        # very names that are asked about, which are nobody's appointments here.
        hour = SOON + timedelta(hours=7)
        fake.events["bfirst"].edit(start=hour, end=hour + timedelta(minutes=30))
        for name in ("privateevent", "randomevent"):
            event(name, 30)
        status, _ = await call("POST", "/back/start")
        assert status == 200
        status, step = await call("POST", "/back/copy", {})
        assert (status, step["copied"], len(step["conflicts"])) == (200, 1, 1), step
        status, again = await alike(
            lambda i: call("POST", "/back/copy", {"after": i}), visit
        )
        assert (status, again) == (200, step)

        def said(event_id: str) -> dict[str, str]:
            return {
                "event_id": event_id,
                "version": fake.events[event_id].etag,
                "keep": "ours",
            }

        for path in ("/back/copy", "/back/finish"):
            status, found = await alike(
                lambda i, path=path: call(  # type: ignore[misc]
                    "POST", path, {"choices": [said(i)]}
                ),
                "privateevent",
            )
            found = found.get("view", found)
            assert status == 200 and len(found["conflicts"]) == 1
        keep = {**said("bfirst"), "keep": "google"}
        status, found = await alike(
            lambda i: call(
                "POST", "/back/finish", {"choices": [keep], "removals": [i]}
            ),
            "privateevent",
        )
        assert (status, found["outcome"]) == (200, "incomplete")
        assert [r["event_id"] for r in found["view"]["removals"]] == ["bsecond"]
        before = everything_of(target, registry_names, business_a)
        status, found = await call(
            "POST", "/back/finish", {"choices": [keep], "removals": ["bsecond"]}
        )
        assert (status, found["outcome"]) == (200, "switched"), found
        gone = [name for name, one in fake.events.items() if one.cancelled]
        assert gone == ["bsecond"]
        assert everything_of(target, registry_names, business_a) == before
    await engine.dispose()


async def test_b_naming_a_s_ids_in_a_draft_is_answered_as_a_random_id(
    target: Target,
    http: httpx.AsyncClient,
    auth_users: AuthUsers,
    registry_names: dict[str, frozenset[str]],
) -> None:
    """T351. B, with B's own open draft, names A's treatment in a body: B gets what a
    random id gets, and nothing of A's or B's is written."""
    tables_or_skip(target, registry_names, (*DIARY_TABLES, "public.diary_drafts"))
    user_a, user_b = auth_users
    business_a = seed_salon(target, user_a.id, "private")
    business_b = seed_salon(target, user_b.id, "mine")
    for business in (business_a, business_b):
        target.sql(SEED_DRAFT.format(business=business))
    (a_service,) = target.sql(
        f"select id from public.services where business_id = '{business_a}'"
    )

    async def call(method: str, path: str, body: Any) -> tuple[int, Any]:
        answer = await http.request(
            method,
            f"/v1/businesses/{business_b}/diary{path}",
            json=body,
            headers=bearer(user_b),
        )
        found = answer.json()
        found["error"].pop("request_id")
        return answer.status_code, found

    def both() -> list[str]:
        return [
            *everything_of(target, registry_names, business_a),
            *everything_of(target, registry_names, business_b),
        ]

    before = both()
    services = f"/draft/items/services:{business_b}"
    for theirs, random in (
        (a_service, str(uuid.uuid4())),
        (str(business_a), str(uuid.uuid4())),
    ):
        answered = await call("PUT", services, {"service_ids": [theirs]})
        assert answered[0] == 422
        assert answered == await call("PUT", services, {"service_ids": [random]})
    assert both() == before
    # A new draft of B's, so the lengths are looked at.
    target.sql(f"delete from public.diary_drafts where business_id = '{business_b}'")
    before = both()

    def lengths(service: str) -> dict[str, Any]:
        one = {"service_id": service, "minutes": 30}
        return {"template": "hair_salon", "lengths": [one]}

    named = await call("POST", "/draft", lengths(a_service))
    assert named[0] == 422
    assert named == await call("POST", "/draft", lengths(str(uuid.uuid4())))
    assert both() == before


async def test_b_naming_a_s_ids_in_a_link_or_a_settle_is_answered_as_a_random_id(
    target: Target,
    http: httpx.AsyncClient,
    auth_users: AuthUsers,
    registry_names: dict[str, frozenset[str]],
) -> None:
    """T209. B, on B's own business, names A's suggestion or A's entry as the other
    suggestions of a set (`also_close`, on the three kinds of approval and on the
    rejection) or as what a link is the same as, or as the rest of a line: B gets what
    a random id gets, 404 `not_found`, and nothing of A's or B's is written."""
    tables_or_skip(target, registry_names, ("public.proposals",))
    user_a, user_b = auth_users
    business_a = seed_salon(target, user_a.id, "private")
    business_b = seed_salon(target, user_b.id, "mine")
    ids: dict[str, str] = {}
    for who, business in (("a", business_a), ("b", business_b)):
        for number in (1, 2):
            name = f"{who}{number}"
            target.sql(
                "insert into public.proposals (business_id, kind, source, suggested, "
                f"match_key, quote) values ('{business}', 'service', 'website', "
                f"'{json.dumps({'name': name})}', '{name}', 'private')"
            )
            (ids[name],) = target.sql(
                f"select id from public.proposals where business_id = '{business}' "
                f"and match_key = '{name}'"
            )
        (ids[f"{who}_entry"],) = target.sql(
            f"select id from public.services where business_id = '{business}'"
        )
    url = f"/v1/businesses/{business_b}/proposals/{ids['b1']}"
    seen = {"seen_updated_at": "none"}
    calls = [
        ("approve", seen, None),
        ("approve/service", seen, {"name": "mine"}),
        ("reject", {}, None),
    ]
    before = (
        everything_of(target, registry_names, business_a),
        everything_of(target, registry_names, business_b),
    )

    async def answer(path: str, params: Any, body: Any) -> dict[str, Any]:
        response = await http.post(
            f"{url}/{path}", params=params, json=body, headers=bearer(user_b)
        )
        return the_not_found_answer(response)

    for path, params, body in calls:
        random = await answer(path, {**params, "also_close": [str(uuid.uuid4())]}, body)
        # A's suggestion, and A's entry, which is no suggestion of anybody's.
        for name in ("a1", "a_entry"):
            named = {**params, "also_close": [ids["b2"], ids[name]]}
            assert await answer(path, named, body) == random
    for body in (
        {"entry_id": ids["a_entry"]},
        {"proposal_id": ids["a1"]},
    ):
        random = {name: str(uuid.uuid4()) for name in body}
        got = await http.post(f"{url}/link", json=body, headers=bearer(user_b))
        miss = await http.post(f"{url}/link", json=random, headers=bearer(user_b))
        assert the_not_found_answer(got) == the_not_found_answer(miss)
    # The rest of a line is named the same way: A's suggestion, or A's entry.
    for name in ("a1", "a_entry"):
        rest: dict[str, Any] = {"proposal_id": ids["b2"], "also_link": [ids[name]]}
        random = {**rest, "also_link": [str(uuid.uuid4())]}
        got = await http.post(f"{url}/link", json=rest, headers=bearer(user_b))
        miss = await http.post(f"{url}/link", json=random, headers=bearer(user_b))
        assert the_not_found_answer(got) == the_not_found_answer(miss)
    assert (
        everything_of(target, registry_names, business_a),
        everything_of(target, registry_names, business_b),
    ) == before


async def test_b_pressing_with_a_description_gets_a_random_ids_404(
    target: Target,
    http_with_model: httpx.AsyncClient,
    scripted: ScriptedLLM,
    auth_users: AuthUsers,
    registry_names: dict[str, frozenset[str]],
) -> None:
    """T227. The press takes a body (a description of the receptionist). B, with a
    valid body, gets for A's business what a random id gets (404, no model asked,
    nothing of A's written), and on B's own business the same body works. (The declined
    read of one owner's two salons is `tests/integration/test_preferences.py`'s: RLS
    alone already hides A's rows from B.)"""
    tables_or_skip(target, registry_names, ("public.proposals",))
    http = http_with_model
    user_a, user_b = auth_users
    business_a = seed_salon(target, user_a.id, "private")
    business_b = seed_salon(target, user_b.id, "mine")
    route = "onboarding/preferences-suggestion"
    body = {"description": "אני רוצה מזכירה נעימה ומקצועית, שעונה בקצרה"}
    before = everything_of(target, registry_names, business_a)
    foreign = await http.post(
        f"/v1/businesses/{business_a}/{route}", json=body, headers=bearer(user_b)
    )
    missing = await http.post(
        f"/v1/businesses/{uuid.uuid4()}/{route}", json=body, headers=bearer(user_b)
    )
    assert the_not_found_answer(foreign) == the_not_found_answer(missing)
    assert scripted.requests == []
    assert everything_of(target, registry_names, business_a) == before
    scripted.add(
        scripted_reply(
            json.dumps(
                dict.fromkeys(PreferencesOut.model_fields) | {"reply_length": "short"},
                ensure_ascii=False,
            )
        )
    )
    own = await http.post(
        f"/v1/businesses/{business_b}/{route}", json=body, headers=bearer(user_b)
    )
    assert own.status_code == 200, own.text
    assert "reply_length" in own.json()["fields"]
    assert len(scripted.requests) == 1


# --- the chat routes (T105) -------------------------------------------------------
#
# These use REAL chats of A's, started and answered through the API with a scripted
# model, so "A's own value" is a value that exists and works for A, and the test can
# tell it from a random one. Each attack must get exactly what a random value gets
# (status and body), write nothing of A's (every tenant table, the model's cost rows
# included) and never reach the model. They need the T105 tables, which the shared
# database does not have until the orchestrator's window: there they are skipped with
# the registry's own declared-absent marker, and that is the only way they skip.

CHAT_TABLES = ("public.conversations", "public.conversation_events")
REPLY = json.dumps(
    {
        "outcome": "answered",
        "text": "שלום, איך אפשר לעזור?",
        "choices": [],
        "facts": [],
    },
    ensure_ascii=False,
)


def tables_or_skip(
    target: Target,
    registry_names: dict[str, frozenset[str]],
    tables: tuple[str, ...] = CHAT_TABLES,
) -> None:
    for table in tables:
        if target.sql(f"select to_regclass('{table}') is not null") == ["t"]:
            continue
        if target.name in registry_names[table]:
            pytest.skip(f"{table} is not on the {target.name} ({DECLARED_ABSENT})")
        pytest.fail(f"{table} is registered but absent from {target.name}")
    # The sources routes read T207's columns: not on `real` until its merge window
    # (`t207_applied` fails the test instead where the migration is required).
    if "public.knowledge_sources" in tables and not t207_applied(target.database):
        pytest.skip(f"T207's migration is not applied here yet ({DECLARED_ABSENT})")


class Chat(NamedTuple):
    conversation: uuid.UUID
    key: uuid.UUID


async def simulate(target: Target, business: uuid.UUID) -> None:
    """A finished run of the draft that passed: what the publish gate asks (T306 D7)."""
    await run_on_draft_of(target.settings, target.database, business)


async def draft_hash(
    http: httpx.AsyncClient, owner: AuthUser, business: uuid.UUID
) -> str:
    shown = await http.get(
        f"/v1/businesses/{business}/snapshots/publish", headers=bearer(owner)
    )
    assert shown.status_code == 200, shown.text
    return str(shown.json()["draft_hash"])


async def publish(
    target: Target, http: httpx.AsyncClient, owner: AuthUser, business: uuid.UUID
) -> None:
    await simulate(target, business)
    done = await http.post(
        f"/v1/businesses/{business}/snapshots",
        json={"approved_hash": await draft_hash(http, owner, business)},
        headers=bearer(owner),
    )
    assert done.status_code == 200, done.text


async def start_chat(
    http: httpx.AsyncClient, who: AuthUser, business: uuid.UUID
) -> uuid.UUID:
    made = await http.post(
        f"/v1/businesses/{business}/conversations", json={}, headers=bearer(who)
    )
    assert made.status_code == 201, made.text
    return uuid.UUID(made.json()["conversation_id"])


async def send(
    http: httpx.AsyncClient,
    who: AuthUser,
    business: uuid.UUID,
    conversation: uuid.UUID,
    key: uuid.UUID,
) -> httpx.Response:
    return await http.post(
        f"/v1/businesses/{business}/conversations/{conversation}/messages",
        json={"message_key": str(key), "text": "שלום"},
        headers=bearer(who),
    )


async def real_chat(
    http: httpx.AsyncClient,
    scripted: ScriptedLLM,
    who: AuthUser,
    business: uuid.UUID,
) -> Chat:
    """A chat on the published salon with one turn the model answered: a conversation, a
    customer message with its key, a reply and a cost row, all stored."""
    scripted.add(scripted_reply(REPLY))
    conversation = await start_chat(http, who, business)
    key = uuid.uuid4()
    sent = await send(http, who, business, conversation, key)
    assert sent.status_code == 200 and "event: done" in sent.text, sent.text
    return Chat(conversation, key)


@pytest.mark.parametrize(
    "route", sorted(route for route, case in ROUTE_CASES.items() if case.chat)
)
async def test_b_gets_the_same_404_on_the_chat_routes_as_for_a_missing_one(
    route: str,
    target: Target,
    http_with_model: httpx.AsyncClient,
    scripted: ScriptedLLM,
    auth_users: AuthUsers,
    registry_names: dict[str, frozenset[str]],
) -> None:
    """B names A's business, or B's own business with A's chat: the answer is the one a
    random business or chat gets. A's chat is real, so a leak would show."""
    tables_or_skip(target, registry_names, (*CHAT_TABLES, *SIMULATION))
    http = http_with_model
    method, path = route.split(" ", 1)
    case = ROUTE_CASES[route]
    user_a, user_b = auth_users
    business_a = seed_salon(target, user_a.id, "private")
    business_b = seed_salon(target, user_b.id, "mine")
    await publish(target, http, user_a, business_a)
    await publish(target, http, user_b, business_b)
    chat_a = await real_chat(http, scripted, user_a, business_a)
    assert len(scripted.requests) == 1

    def body(key: uuid.UUID) -> Any:
        if case.body is None:
            return None
        return {k: str(key) if v == SEND_KEY else v for k, v in case.body.items()}

    async def call(
        who: AuthUser, business: uuid.UUID, conversation: uuid.UUID, key: uuid.UUID
    ) -> httpx.Response:
        url = path.format(business_id=business, conversation_id=conversation)
        return await http.request(method, url, json=body(key), headers=bearer(who))

    before = everything_of(target, registry_names, business_a)
    # A's business, with A's real chat and A's real key.
    foreign = await call(user_b, business_a, chat_a.conversation, chat_a.key)
    random_business = await call(user_b, uuid.uuid4(), chat_a.conversation, chat_a.key)
    assert the_not_found_answer(foreign) == the_not_found_answer(random_business)
    if "{conversation_id}" in path:
        # B's own business, A's chat id: what a random chat id gets there.
        through_b = await call(user_b, business_b, chat_a.conversation, chat_a.key)
        random_chat = await call(user_b, business_b, uuid.uuid4(), chat_a.key)
        assert the_not_found_answer(through_b) == the_not_found_answer(random_chat)
    assert everything_of(target, registry_names, business_a) == before
    assert len(scripted.requests) == 1  # no refused request reached the model
    # The control, last because it writes: the same call works for A, so the 404s above
    # are about B and not about a broken route.
    scripted.add(scripted_reply(REPLY))
    own = await call(user_a, business_a, chat_a.conversation, uuid.uuid4())
    assert own.status_code == case.ok, own.text


async def test_b_sending_a_s_message_key_in_b_s_own_chat_is_answered_as_a_random_key(
    target: Target,
    http_with_model: httpx.AsyncClient,
    scripted: ScriptedLLM,
    auth_users: AuthUsers,
    registry_names: dict[str, frozenset[str]],
) -> None:
    """A message key is only unique inside its chat: B using the key A really sent gets,
    in B's own chat, what a fresh key gets (a normal turn), writes nothing of A's, and
    cannot learn that the key exists."""
    tables_or_skip(target, registry_names, (*CHAT_TABLES, *SIMULATION))
    http = http_with_model
    user_a, user_b = auth_users
    business_a = seed_salon(target, user_a.id, "private")
    business_b = seed_salon(target, user_b.id, "mine")
    await publish(target, http, user_a, business_a)
    await publish(target, http, user_b, business_b)
    chat_a = await real_chat(http, scripted, user_a, business_a)
    mine = await start_chat(http, user_b, business_b)
    other = await start_chat(http, user_b, business_b)
    scripted.add(scripted_reply(REPLY))
    scripted.add(scripted_reply(REPLY))

    before = everything_of(target, registry_names, business_a)
    with_a_key = await send(http, user_b, business_b, mine, chat_a.key)
    with_random = await send(http, user_b, business_b, other, uuid.uuid4())
    assert with_a_key.status_code == with_random.status_code == 200
    assert "event: done" in with_a_key.text, with_a_key.text
    assert (
        with_a_key.text.split("event: done")[1]
        == with_random.text.split("event: done")[1]
    )
    assert everything_of(target, registry_names, business_a) == before
    # Both were real turns, and the key now sits in A's chat and in B's: nothing merged.
    assert len(scripted.requests) == 3
    assert target.sql(
        f"select business_id || ':' || conversation_id from public.conversation_events "
        f"where message_key = '{chat_a.key}' order by 1"
    ) == sorted([f"{business_a}:{chat_a.conversation}", f"{business_b}:{mine}"])


# --- the setup interview's send (T203 step 3) ----------------------------------------
#
# A real turn of A's, answered through the API with the scripted model (an extraction,
# then a question), so A's key exists. An attack gets what a random business or key
# gets, writes nothing of A's and never reaches the model.

INTERVIEW = "/onboarding/messages"
NOTHING_SAID = json.dumps({"facts": [], "nones": [], "dates": [], "extras": []})
QUESTION = json.dumps(
    {"asks": "none", "text": "באיזו עיר נמצא הסלון?", "panel": None},
    ensure_ascii=False,
)


async def interview_send(
    http: httpx.AsyncClient, who: AuthUser, business: uuid.UUID, key: uuid.UUID
) -> httpx.Response:
    return await http.post(
        f"/v1/businesses/{business}{INTERVIEW}",
        json={"message_key": str(key), "text": "שלום"},
        headers=bearer(who),
    )


async def begin_interview(
    http: httpx.AsyncClient, who: AuthUser, business: uuid.UUID
) -> None:
    """T224: a question is asked only in a chapter that asks; the sources step answered
    puts the session in `business` (a 409 on a repeat: already there)."""
    base = f"/v1/businesses/{business}/onboarding/session"
    await http.post(base, headers=bearer(who))
    await http.post(f"{base}/sources", json={"has_sources": False}, headers=bearer(who))


async def real_turn(
    http: httpx.AsyncClient,
    scripted: ScriptedLLM,
    who: AuthUser,
    business: uuid.UUID,
) -> uuid.UUID:
    await begin_interview(http, who, business)
    scripted.add(scripted_reply(NOTHING_SAID))
    scripted.add(scripted_reply(QUESTION))
    key = uuid.uuid4()
    sent = await interview_send(http, who, business, key)
    assert sent.status_code == 200 and "event: done" in sent.text, sent.text
    return key


async def test_b_gets_the_same_404_on_the_interview_send_as_for_a_missing_one(
    target: Target,
    http_with_model: httpx.AsyncClient,
    scripted: ScriptedLLM,
    auth_users: AuthUsers,
    registry_names: dict[str, frozenset[str]],
) -> None:
    tables_or_skip(target, registry_names, ONBOARDING)
    http = http_with_model
    user_a, user_b = auth_users
    business_a = seed_salon(target, user_a.id, "private")
    key_a = await real_turn(http, scripted, user_a, business_a)
    calls = len(scripted.requests)
    before = everything_of(target, registry_names, business_a)
    foreign = await interview_send(http, user_b, business_a, key_a)
    random_business = await interview_send(http, user_b, uuid.uuid4(), key_a)
    assert the_not_found_answer(foreign) == the_not_found_answer(random_business)
    assert everything_of(target, registry_names, business_a) == before
    assert len(scripted.requests) == calls
    # The control: the same call works for A.
    await real_turn(http, scripted, user_a, business_a)


# --- "שיחות" (T309) -----------------------------------------------------------------
#
# A's WhatsApp chats are real rows, so a leak would show. B, on A's business, and B, on
# B's own business with A's chat id, get what a random business or chat id gets; nothing
# of A's moves; and the same call works for A (the control, last, because it writes).

INBOX_TABLES = (
    "public.conversations",
    "public.channel_messages",
    "public.staff_replies",
    "public.conversation_resumes",
    "public.contact_blocks",
)
BSUID = "IL.shared-by-two-businesses"


@pytest.fixture
async def http_with_inbox(target: Target) -> AsyncIterator[httpx.AsyncClient]:
    """`http`, with an in-memory queue for the channel's job: a reply reaches its 404 or
    its 201, not a 503."""
    app = create_app(target.settings, jobs=InMemoryJobQueue([WHATSAPP_TURN]))
    engine = create_engine(target.settings)
    app.state.session_factory = create_session_factory(engine)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    try:
        async with httpx.AsyncClient(
            transport=transport, base_url="http://t"
        ) as client:
            yield client
    finally:
        await engine.dispose()


def whatsapp_chat(
    target: Target, business: uuid.UUID, owner: uuid.UUID, *, paused: bool
) -> uuid.UUID:
    """A customer of the business (the BSUID every business shares in these tests), a
    WhatsApp chat of hers, a message she sent a minute ago (the window is open) and,
    when `paused`, a handoff."""
    (snapshot,) = target.sql(
        "insert into public.snapshots (business_id, schema_version, document, "
        "content_hash, size_chars, published_by) values "
        f"('{business}', 1, '{{}}'::jsonb, repeat('a', 64), 2, '{owner}') returning id"
    )
    (connection,) = target.sql(
        "insert into public.channel_connections (business_id, channel, provider, "
        f"provider_account_id) values ('{business}', 'whatsapp', 'whatsapp_cloud', "
        f"'acc-{business}') returning id"
    )
    (contact,) = target.sql(
        "insert into public.contacts (business_id, phone, phone_verified) values "
        f"('{business}', '+972501234567', true) returning id"
    )
    (chat,) = target.sql(
        "insert into public.contact_identities (business_id, channel, "
        f"provider_user_id, contact_id) values ('{business}', 'whatsapp', '{BSUID}', "
        f"'{contact}'); "
        "insert into public.conversations (business_id, snapshot_id, channel, "
        f"contact_id) values ('{business}', '{snapshot}', 'whatsapp', '{contact}') "
        "returning id"
    )
    target.sql(
        "insert into public.channel_messages (business_id, connection_id, "
        "contact_id, direction, provider_message_id, kind, handled_as, body, "
        f"provider_timestamp) values ('{business}', '{connection}', '{contact}', "
        f"'inbound', 'wamid.{uuid.uuid4().hex}', 'text', 'turn', 'private words', "
        "now() - interval '1 minute')"
    )
    if paused:
        target.sql(
            "insert into public.handoffs (business_id, conversation_id, reason, "
            f"summary) values ('{business}', '{chat}', 'customer_requested', 'private')"
        )
    return uuid.UUID(chat)


@pytest.mark.parametrize(
    "route", sorted(route for route, case in ROUTE_CASES.items() if case.inbox)
)
async def test_b_gets_the_same_404_on_the_inbox_routes_as_for_a_missing_one(
    route: str,
    target: Target,
    http_with_inbox: httpx.AsyncClient,
    auth_users: AuthUsers,
    registry_names: dict[str, frozenset[str]],
) -> None:
    tables_or_skip(target, registry_names, INBOX_TABLES)
    http = http_with_inbox
    method, path = route.split(" ", 1)
    case = ROUTE_CASES[route]
    user_a, user_b = auth_users
    business_a = seed_salon(target, user_a.id, "private")
    business_b = seed_salon(target, user_b.id, "mine")
    # The take-over needs a chat that is not paused; the others a paused one.
    chat_a = whatsapp_chat(
        target, business_a, user_a.id, paused=not path.endswith("/take-over")
    )
    whatsapp_chat(target, business_b, user_b.id, paused=True)

    async def call(
        who: AuthUser, business: uuid.UUID, conversation: uuid.UUID
    ) -> httpx.Response:
        url = path.format(business_id=business, conversation_id=conversation)
        return await http.request(method, url, json=case.body, headers=bearer(who))

    before = everything_of(target, registry_names, business_a)
    foreign = await call(user_b, business_a, chat_a)
    random_business = await call(user_b, uuid.uuid4(), chat_a)
    assert the_not_found_answer(foreign) == the_not_found_answer(random_business)
    if "{conversation_id}" in path:
        # B's own business, A's chat id: what a random chat id gets there.
        through_b = await call(user_b, business_b, chat_a)
        random_chat = await call(user_b, business_b, uuid.uuid4())
        assert the_not_found_answer(through_b) == the_not_found_answer(random_chat)
    assert everything_of(target, registry_names, business_a) == before
    own = await call(user_a, business_a, chat_a)
    assert own.status_code == case.ok, own.text


async def test_a_customer_of_b_with_a_s_bsuid_never_appears_in_a_s_list(
    target: Target,
    http_with_inbox: httpx.AsyncClient,
    auth_users: AuthUsers,
    registry_names: dict[str, frozenset[str]],
) -> None:
    """The same provider user id in two businesses is two customers: each business lists
    its own, and the detail of one never holds the other's chat."""
    tables_or_skip(target, registry_names, INBOX_TABLES)
    user_a, user_b = auth_users
    business_a = seed_salon(target, user_a.id, "private")
    business_b = seed_salon(target, user_b.id, "mine")
    chat_a = whatsapp_chat(target, business_a, user_a.id, paused=True)
    chat_b = whatsapp_chat(target, business_b, user_b.id, paused=False)

    async def listed(who: AuthUser, business: uuid.UUID) -> list[str]:
        answer = await http_with_inbox.get(
            f"/v1/businesses/{business}/conversations", headers=bearer(who)
        )
        assert answer.status_code == 200, answer.text
        return [row["conversation_id"] for row in answer.json()["rows"]]

    assert await listed(user_a, business_a) == [str(chat_a)]
    assert await listed(user_b, business_b) == [str(chat_b)]
    seen = await http_with_inbox.get(
        f"/v1/businesses/{business_a}/conversations/{chat_a}/inbox",
        headers=bearer(user_a),
    )
    assert [c["conversation_id"] for c in seen.json()["other_chats"]] == [str(chat_a)]


@pytest.fixture
async def http_with_sources(
    target: Target,
) -> AsyncIterator[tuple[httpx.AsyncClient, FakeStorage]]:
    """`http`, with a fake Storage and an in-memory queue wired in: an upload reaches
    its 404, not a 503."""
    storage = FakeStorage()
    queue = InMemoryJobQueue([EXTRACT, READ_WEBSITE])
    app = create_app(target.settings, storage=storage, jobs=queue)
    engine = create_engine(target.settings)
    app.state.session_factory = create_session_factory(engine)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    try:
        async with httpx.AsyncClient(
            transport=transport, base_url="http://t"
        ) as client:
            yield client, storage
    finally:
        await engine.dispose()


async def test_b_gets_the_same_404_on_both_upload_routes_and_signs_nothing(
    target: Target,
    http_with_sources: tuple[httpx.AsyncClient, FakeStorage],
    auth_users: AuthUsers,
    registry_names: dict[str, frozenset[str]],
) -> None:
    """T378: a stranger's start and "finished" answer like a missing business: no row,
    no address, no job. And B, on B's own business, gets for A's source id what a random
    id gets."""
    tables_or_skip(target, registry_names, SOURCES)
    if not t378_applied(target.database):
        pytest.skip(f"T378's migration is not on the {target.name} ({DECLARED_ABSENT})")
    http, storage = http_with_sources
    user_a, user_b = auth_users
    business_a = seed_salon(target, user_a.id, "private")
    business_b = seed_salon(target, user_b.id, "mine")

    async def start(who: AuthUser, business: uuid.UUID) -> httpx.Response:
        return await http.post(
            f"/v1/businesses/{business}/sources/uploads",
            json={"name": "private.txt", "size": 7},
            headers=bearer(who),
        )

    async def finished(
        who: AuthUser, business: uuid.UUID, source: str
    ) -> httpx.Response:
        return await http.post(
            f"/v1/businesses/{business}/sources/uploads/{source}/finished",
            headers=bearer(who),
        )

    before = everything_of(target, registry_names, business_a)
    foreign = await start(user_b, business_a)
    assert the_not_found_answer(foreign) == the_not_found_answer(
        await start(user_b, uuid.uuid4())
    )
    assert everything_of(target, registry_names, business_a) == before
    assert storage.operations == []
    # The control, and the source the attacks below name.
    own = await start(user_a, business_a)
    assert own.status_code == 201, own.text
    source = own.json()["source"]["id"]
    before = everything_of(target, registry_names, business_a)
    missing = str(uuid.uuid4())
    assert the_not_found_answer(
        await finished(user_b, business_a, source)
    ) == the_not_found_answer(await finished(user_b, uuid.uuid4(), source))
    assert the_not_found_answer(
        await finished(user_b, business_b, source)
    ) == the_not_found_answer(await finished(user_b, business_b, missing))
    assert everything_of(target, registry_names, business_a) == before
    assert (await finished(user_a, business_a, source)).status_code == 200


async def test_b_gets_the_same_404_on_the_website_as_for_a_missing_one(
    target: Target,
    http_with_sources: tuple[httpx.AsyncClient, FakeStorage],
    auth_users: AuthUsers,
    registry_names: dict[str, frozenset[str]],
) -> None:
    """A stranger's address, whatever it is, is the answer a missing business gets:
    nothing is stored and no job is queued."""
    tables_or_skip(target, registry_names, SOURCES)
    http, _ = http_with_sources
    user_a, user_b = auth_users
    business_a = seed_salon(target, user_a.id, "private")
    before = everything_of(target, registry_names, business_a)

    async def read(who: AuthUser, business: uuid.UUID) -> httpx.Response:
        return await http.post(
            f"/v1/businesses/{business}/sources/website",
            json={"address": "https://private.example"},
            headers=bearer(who),
        )

    foreign = await read(user_b, business_a)
    assert the_not_found_answer(foreign) == the_not_found_answer(
        await read(user_b, uuid.uuid4())
    )
    assert everything_of(target, registry_names, business_a) == before
    # The control: the same call works for A.
    assert (await read(user_a, business_a)).status_code == 201


async def test_b_sending_a_s_interview_key_is_answered_as_a_random_key(
    target: Target,
    http_with_model: httpx.AsyncClient,
    scripted: ScriptedLLM,
    auth_users: AuthUsers,
    registry_names: dict[str, frozenset[str]],
) -> None:
    """A message key is unique only inside its business: B using A's real key gets, in
    B's own interview, a normal turn, and nothing of A's changes."""
    tables_or_skip(target, registry_names, ONBOARDING)
    http = http_with_model
    user_a, user_b = auth_users
    business_a = seed_salon(target, user_a.id, "private")
    business_b = seed_salon(target, user_b.id, "mine")
    key_a = await real_turn(http, scripted, user_a, business_a)
    await begin_interview(http, user_b, business_b)
    before = everything_of(target, registry_names, business_a)
    for item in (NOTHING_SAID, QUESTION):
        scripted.add(scripted_reply(item))
    with_a_key = await interview_send(http, user_b, business_b, key_a)
    assert with_a_key.status_code == 200 and "event: done" in with_a_key.text
    assert everything_of(target, registry_names, business_a) == before
    assert len(scripted.requests) == 4  # both were real turns
    assert target.sql(
        "select business_id::text from public.onboarding_messages "
        f"where message_key = '{key_a}' order by 1"
    ) == sorted([str(business_a), str(business_b)])


# --- the setup agent v2 (T233 step 7, design 8.5) -------------------------------------
#
# The same interview route with `SETUP_AGENT_V2` on: a turn reads the recent turns, the
# waiting suggestions and the Brain of ITS business, and the scripted model records
# every request, so "nothing of A's reached B's prompt" is a search of the requests.

V2_EXTRACT = json.dumps({"facts": [], "nones": [], "set_aside": [], "like_days": []})
V2_REPLY = json.dumps(
    {
        "asks": "none",
        "acknowledges": [],
        "confirms": None,
        "panel": None,
        "text": "בסדר גמור, ממשיכים.",
    },
    ensure_ascii=False,
)


@pytest.fixture
async def http_with_v2_model(
    target: Target, scripted: ScriptedLLM
) -> AsyncIterator[httpx.AsyncClient]:
    """`http_with_model`, with the setup agent's v2 path on."""
    settings = target.settings.model_copy(update={"setup_agent_v2": True})
    app = create_app(settings, llm=scripted)
    engine = create_engine(settings)
    app.state.session_factory = create_session_factory(engine)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    try:
        async with httpx.AsyncClient(
            transport=transport, base_url="http://t"
        ) as client:
            yield client
    finally:
        await app.state.turn_runner.shutdown(0.1)
        await engine.dispose()


async def real_turn_v2(
    http: httpx.AsyncClient,
    scripted: ScriptedLLM,
    who: AuthUser,
    business: uuid.UUID,
    text: str = "שלום",
    extract: str = V2_EXTRACT,
) -> list[str]:
    """One v2 turn through the API (an extraction, then a reply that asks nothing):
    everything the model was sent, system and user text of each request, in order."""
    await begin_interview(http, who, business)
    seen = len(scripted.requests)
    scripted.add(scripted_reply(extract))
    scripted.add(scripted_reply(V2_REPLY))
    sent = await http.post(
        f"/v1/businesses/{business}{INTERVIEW}",
        json={"message_key": str(uuid.uuid4()), "text": text},
        headers=bearer(who),
    )
    assert sent.status_code == 200 and "event: done" in sent.text, sent.text
    assert "event: failed" not in sent.text, sent.text
    prompts = [
        "\n".join([*(b.text for b in r.system), *(str(m.content) for m in r.messages)])
        for r in scripted.requests[seen:]
    ]
    assert len(prompts) == 2, "a v2 turn is an extraction and a reply"
    return prompts


def mark_a_business(
    target: Target, business: uuid.UUID, mark: str, *, with_a_page: bool = False
) -> None:
    """Words of the business's own in a Brain value, a waiting suggestion's quote and
    (when asked) a source page: each holds `mark`, so a prompt that holds it read this
    business's rows."""
    fields = {"name": f"{mark}-suggested"}
    key = match_key(EntryKind("service"), fields)
    target.sql(
        f"update public.services set name = '{mark}-brain' "
        f"where business_id = '{business}'; "
        "insert into public.proposals (business_id, kind, source, suggested, "
        f"match_key, quote) values ('{business}', 'service', 'website', "
        f"'{json.dumps(fields)}', '{key}', '{mark}-quote')"
    )
    if with_a_page:
        source = uuid.uuid4()
        target.sql(
            "insert into public.knowledge_sources (business_id, id, kind, name, "
            "file_type, size_bytes, sha256, pages, characters, status) values "
            f"('{business}', '{source}', 'file', '{mark}-source.txt', 'txt', 1, "
            "repeat('a', 64), 1, 20, 'done'); "
            "insert into public.documents (business_id, source_id, position, "
            f"page_number, text) values ('{business}', '{source}', 1, 1, "
            f"'{mark}-page')"
        )


def marks_of(mark: str, *, with_a_page: bool = False) -> tuple[str, ...]:
    """What `mark_a_business` and a turn's text put in a business's words."""
    page = (f"{mark}-page",) if with_a_page else ()
    own = (f"{mark}-brain", f"{mark}-quote", f"{mark}-suggested")
    return (*own, *page, f"{mark}-turn")


def holds(prompts: list[str], *marks: str) -> list[str]:
    """The marks that any of the prompts holds."""
    return [m for m in marks if any(m in p for p in prompts)]


async def test_the_setup_agent_prompt_of_b_holds_nothing_of_a(
    target: Target,
    http_with_v2_model: httpx.AsyncClient,
    scripted: ScriptedLLM,
    auth_users: AuthUsers,
    registry_names: dict[str, frozenset[str]],
) -> None:
    """A's words are in a Brain value, a waiting suggestion's quote, a source page and
    an earlier turn. Every request B's turn sends (the extraction and the reply) holds
    none of them: the window, the open items and the Brain render are B's own. The
    control: A's next turn holds the Brain value, the quote and its own earlier turn."""
    tables_or_skip(target, registry_names, ONBOARDING + SOURCES)
    http = http_with_v2_model
    user_a, user_b = auth_users
    business_a = seed_salon(target, user_a.id, "private")
    business_b = seed_salon(target, user_b.id, "mine")
    mark_a_business(target, business_a, "ZQXa", with_a_page=True)
    mark_a_business(target, business_b, "ZQXb")
    marks_of_a = marks_of("ZQXa", with_a_page=True)
    await real_turn_v2(http, scripted, user_a, business_a, "ZQXa-turn שלום")
    before = everything_of(target, registry_names, business_a)

    in_b = await real_turn_v2(http, scripted, user_b, business_b, "ZQXb-turn שלום")
    assert holds(in_b, *marks_of_a) == []
    assert holds(in_b, *marks_of("ZQXb")) == list(marks_of("ZQXb"))
    assert everything_of(target, registry_names, business_a) == before
    # The control: A's own turn is told its own words (not the page: V1 reads none).
    in_a = await real_turn_v2(http, scripted, user_a, business_a, "עוד משהו")
    assert holds(in_a, *marks_of_a) == [m for m in marks_of_a if m != "ZQXa-page"]
    assert holds(in_a, *marks_of("ZQXb")) == []


async def test_a_decline_in_a_leaves_the_session_of_b_unchanged(
    target: Target,
    http_with_v2_model: httpx.AsyncClient,
    scripted: ScriptedLLM,
    auth_users: AuthUsers,
    registry_names: dict[str, frozenset[str]],
) -> None:
    """T234: A's owner declines a question and puts one off; the turn writes A's
    `passed` and `skipped`. B's session row, and every other row of B, is as it was,
    and B's own next turn reads none of it."""
    tables_or_skip(target, registry_names, ONBOARDING)
    http = http_with_v2_model
    user_a, user_b = auth_users
    business_a = seed_salon(target, user_a.id, "decliner")
    business_b = seed_salon(target, user_b.id, "bystander")
    await begin_interview(http, user_b, business_b)
    before_b = everything_of(target, registry_names, business_b)
    text = "את המייל לא רוצה לתת, ואת האתר עוד לא החלטנו"
    declined = json.dumps(
        {
            "facts": [],
            "nones": [],
            "set_aside": [
                {
                    "requirement": "location.email",
                    "quote": "את המייל לא רוצה לתת",
                    "why": "declined",
                },
                {
                    "requirement": "location.website",
                    "quote": "ואת האתר עוד לא החלטנו",
                    "why": "later",
                },
            ],
            "like_days": [],
        },
        ensure_ascii=False,
    )
    await real_turn_v2(http, scripted, user_a, business_a, text, extract=declined)
    (row,) = target.sql(
        "select array_to_string(passed, ',') || '|' || array_to_string(skipped, ',') "
        f"from public.onboarding_sessions where business_id = '{business_a}'"
    )
    assert row == "location.email|location.website"
    assert everything_of(target, registry_names, business_b) == before_b
    (row_b,) = target.sql(
        "select coalesce(array_to_string(passed, ','), '') || '|' || "
        "coalesce(array_to_string(skipped, ','), '') "
        f"from public.onboarding_sessions where business_id = '{business_b}'"
    )
    assert row_b == "|"
    # B's own next turn reads none of it: A's words are in none of B's prompts
    seen_by_b = await real_turn_v2(http, scripted, user_b, business_b, "שלום")
    assert not any(text in prompt for prompt in seen_by_b)


async def test_a_day_like_another_copies_only_from_the_business_of_the_turn(
    target: Target,
    http_with_v2_model: httpx.AsyncClient,
    scripted: ScriptedLLM,
    auth_users: AuthUsers,
    registry_names: dict[str, frozenset[str]],
) -> None:
    """T236: one user owns A and B (RLS passes for both). B holds a Thursday, A does
    not: "Friday like Thursday" in A writes nothing. Once A holds its own Thursday, the
    suggestion holds A's hours. B's rows are as they were."""
    tables_or_skip(target, registry_names, ONBOARDING)
    http = http_with_v2_model
    user, _ = auth_users
    business_a = seed_salon(target, user.id, "copier")
    business_b = seed_salon(target, user.id, "neighbour")
    await begin_interview(http, user, business_b)

    def open_day(business: uuid.UUID, weekday: int, opens: str, closes: str) -> None:
        no_day(business, weekday)
        target.sql(
            "insert into public.business_hours "
            "(business_id, weekday, is_closed, opens_at, closes_at) values "
            f"('{business}', {weekday}, false, '{opens}', '{closes}')"
        )

    def no_day(business: uuid.UUID, weekday: int) -> None:
        target.sql(
            "delete from public.business_hours "
            f"where business_id = '{business}' and weekday = {weekday}"
        )

    thursday, friday = 4, 5
    no_day(business_a, thursday)
    open_day(business_a, friday, "09:00", "13:00")
    open_day(business_b, friday, "09:00", "13:00")
    open_day(business_b, thursday, "07:15", "22:45")
    before_b = everything_of(target, registry_names, business_b)
    text = "שישי כמו חמישי"
    like = {"day": "friday", "like": "thursday", "quote": text, "hedged": False}
    body = {"facts": [], "nones": [], "set_aside": [], "like_days": [like]}
    extract = json.dumps(body, ensure_ascii=False)

    def suggested(business: uuid.UUID) -> list[str]:
        return target.sql(
            "select (suggested->>'opens_at') || '-' || (suggested->>'closes_at') "
            "from public.proposals "
            f"where business_id = '{business}' and source = 'interview'"
        )

    await real_turn_v2(http, scripted, user, business_a, text, extract=extract)
    assert suggested(business_a) == []
    open_day(business_a, thursday, "10:00", "18:00")
    await real_turn_v2(http, scripted, user, business_a, text, extract=extract)
    assert suggested(business_a) == ["10:00-18:00"]
    assert suggested(business_b) == []
    assert everything_of(target, registry_names, business_b) == before_b


async def test_one_user_in_two_businesses_never_mixes_the_window_the_open_items_or_a_confirmation(  # noqa: E501
    target: Target,
    http_with_v2_model: httpx.AsyncClient,
    scripted: ScriptedLLM,
    auth_users: AuthUsers,
    registry_names: dict[str, frozenset[str]],
) -> None:
    """One user owns A and B (every row of one passes RLS for both): the window, the
    open items and the Brain of a turn are the business named in its path, never the
    user's. The user talks to A, then B, then A. V1's half: the window and the open
    items (and the Brain render). The confirmation half (a "yes" sent to B with the
    `after_turn` of A's reply is no confirmation) is the test below (T235)."""
    tables_or_skip(target, registry_names, ONBOARDING)
    http = http_with_v2_model
    user, _ = auth_users
    business_a = seed_salon(target, user.id, "first")
    business_b = seed_salon(target, user.id, "second")
    mark_a_business(target, business_a, "ZQXa")
    mark_a_business(target, business_b, "ZQXb")
    ours, theirs = marks_of("ZQXa"), marks_of("ZQXb")
    first = await real_turn_v2(http, scripted, user, business_a, "ZQXa-turn שלום")
    a_after_first = everything_of(target, registry_names, business_a)
    second = await real_turn_v2(http, scripted, user, business_b, "ZQXb-turn שלום")
    b_after_first = everything_of(target, registry_names, business_b)
    assert holds(first, *theirs) == []
    assert holds(second, *ours) == [] and holds(second, *theirs) == list(theirs)
    # The user's own session rows of A are untouched by B's turn.
    assert everything_of(target, registry_names, business_a) == a_after_first
    third = await real_turn_v2(http, scripted, user, business_a, "ושוב")
    assert holds(third, *theirs) == [] and holds(third, *ours) == list(ours)
    assert everything_of(target, registry_names, business_b) == b_after_first
    # Each business's turns are its own: the window of the third holds the first turn
    # of A only (B's "second" turn is turn 1 of B).
    turns = target.sql(
        "select business_id::text || ':' || turn from public.onboarding_messages "
        f"where kind = 'owner_message' and business_id in ('{business_a}', "
        f"'{business_b}') order by 1"
    )
    assert f"{business_a}:2" in turns and f"{business_b}:2" not in turns


async def test_a_viewer_of_a_still_cannot_send_to_the_v2_interview(
    target: Target,
    http_with_v2_model: httpx.AsyncClient,
    scripted: ScriptedLLM,
    auth_users: AuthUsers,
    registry_names: dict[str, frozenset[str]],
) -> None:
    """A reader of the business is a member, so the membership shape alone would let
    them in: the send is a 403 before a turn is claimed or a model is asked, with the
    flag on as it is with it off."""
    tables_or_skip(target, registry_names, ONBOARDING)
    http = http_with_v2_model
    user_a, user_b = auth_users
    business_a = seed_salon(target, user_a.id, "private")
    await real_turn_v2(http, scripted, user_a, business_a)
    target.sql(
        "insert into public.business_members (business_id, user_id, role) values "
        f"('{business_a}', '{user_b.id}', 'viewer')"
    )
    calls, before = (
        len(scripted.requests),
        everything_of(target, registry_names, business_a),
    )
    refused = await interview_send(http, user_b, business_a, uuid.uuid4())
    assert (refused.status_code, refused.json()["error"]["code"]) == (403, "forbidden")
    assert len(scripted.requests) == calls
    assert everything_of(target, registry_names, business_a) == before


# --- the setup agent v2: rule C, a "yes" and its business (T235, design 6.3, 8.5) -----

OFFER_LEAD = "אם הבנתי נכון:"
V2_OFFER = json.dumps(
    {
        "asks": "none",
        "acknowledges": [],
        "confirms": "p1",
        "panel": None,
        "text": OFFER_LEAD,
    },
    ensure_ascii=False,
)


def wait_a_price(target: Target, business: uuid.UUID, name: str, price: str) -> None:
    """A website's suggestion of a new service with its price, waiting for review."""
    fields = {"name": name, "price_kind": "fixed", "price_amount": price}
    key = match_key(EntryKind("service"), fields)
    target.sql(
        "insert into public.proposals (business_id, kind, source, suggested, "
        f"match_key, quote) values ('{business}', 'service', 'website', "
        f"'{json.dumps(fields, ensure_ascii=False)}', '{key}', '{name} {price}')"
    )


async def send_v2(
    http: httpx.AsyncClient,
    scripted: ScriptedLLM,
    who: AuthUser,
    business: uuid.UUID,
    text: str,
    *script: str,
    after_turn: int | None = None,
) -> httpx.Response:
    for item in script:
        scripted.add(scripted_reply(item))
    body: dict[str, object] = {"message_key": str(uuid.uuid4()), "text": text}
    if after_turn is not None:
        body["after_turn"] = after_turn
    return await http.post(
        f"/v1/businesses/{business}{INTERVIEW}", json=body, headers=bearer(who)
    )


def approved_anywhere(target: Target, *businesses: uuid.UUID) -> list[str]:
    """What a confirmation leaves: approved suggestions, their services and events."""
    ids = ", ".join(f"'{b}'" for b in businesses)
    return target.sql(
        "select 'approved:' || business_id::text from public.proposals "
        f"where status = 'approved' and business_id in ({ids}) "
        "union all select 'event:' || business_id::text from public.audit_events "
        f"where action = 'onboarding.confirmed' and business_id in ({ids}) "
        "union all select 'service:' || business_id::text from public.services "
        f"where name = 'פן' and business_id in ({ids}) order by 1"
    )


async def test_a_yes_to_b_with_the_after_turn_of_as_offer_approves_nothing_anywhere(
    target: Target,
    http_with_v2_model: httpx.AsyncClient,
    scripted: ScriptedLLM,
    auth_users: AuthUsers,
    registry_names: dict[str, frozenset[str]],
) -> None:
    """One user owns A and B; both have the same waiting suggestion, and A's reply
    OFFERS it (turn 1). A "yes" sent to B with turn 1, A's offer's turn, approves
    nothing in either business: B's newest reply offers nothing. A's own "yes" then
    approves A's suggestion and leaves B exactly as it was."""
    tables_or_skip(target, registry_names, ONBOARDING)
    http = http_with_v2_model
    user, _ = auth_users
    business_a = seed_salon(target, user.id, "first")
    business_b = seed_salon(target, user.id, "second")
    for business in (business_a, business_b):
        wait_a_price(target, business, "פן", "130")
    await begin_interview(http, user, business_a)
    await begin_interview(http, user, business_b)
    offered = await send_v2(
        http, scripted, user, business_a, "שלום", V2_EXTRACT, V2_OFFER
    )
    assert "event: done" in offered.text and "לאשר?" in offered.text, offered.text
    plain = await send_v2(
        http, scripted, user, business_b, "שלום", V2_EXTRACT, V2_REPLY
    )
    assert "event: done" in plain.text, plain.text
    before_a = everything_of(target, registry_names, business_a)
    before_b = everything_of(target, registry_names, business_b)

    # B's "yes", carrying A's offer's turn number (1, which is also B's newest turn)
    wrong = await send_v2(
        http, scripted, user, business_b, "כן", V2_REPLY, after_turn=1
    )
    assert "event: done" in wrong.text, wrong.text
    assert approved_anywhere(target, business_a, business_b) == []
    assert everything_of(target, registry_names, business_a) == before_a

    # A's own "yes" approves A's suggestion; B is as it was after its own turns
    before_b = everything_of(target, registry_names, business_b)
    right = await send_v2(
        http, scripted, user, business_a, "כן", V2_REPLY, after_turn=1
    )
    assert "event: done" in right.text, right.text
    assert approved_anywhere(target, business_a, business_b) == [
        f"approved:{business_a}",
        f"event:{business_a}",
        f"service:{business_a}",
    ]
    assert everything_of(target, registry_names, business_b) == before_b


async def test_b_with_the_same_offer_at_another_turn_is_not_approved_by_as_after_turn(
    target: Target,
    http_with_v2_model: httpx.AsyncClient,
    scripted: ScriptedLLM,
    auth_users: AuthUsers,
    registry_names: dict[str, frozenset[str]],
) -> None:
    """B's newest reply IS the identical offer, at turn 1; A's offer is at turn 2. A
    "yes" to B that carries A's `after_turn` (2) approves nothing anywhere: the number
    is compared with B's own newest reply. A control business C, with the right
    number, approves."""
    tables_or_skip(target, registry_names, ONBOARDING)
    http = http_with_v2_model
    user, _ = auth_users
    business_a = seed_salon(target, user.id, "first")
    business_b = seed_salon(target, user.id, "second")
    for business in (business_a, business_b):
        wait_a_price(target, business, "פן", "130")
    await begin_interview(http, user, business_a)
    await begin_interview(http, user, business_b)
    plain = await send_v2(
        http, scripted, user, business_a, "שלום", V2_EXTRACT, V2_REPLY
    )
    assert "event: done" in plain.text, plain.text
    offer_a = await send_v2(
        http, scripted, user, business_a, "עוד", V2_EXTRACT, V2_OFFER
    )
    assert "לאשר?" in offer_a.text, offer_a.text  # A's offer: turn 2
    offer_b = await send_v2(
        http, scripted, user, business_b, "שלום", V2_EXTRACT, V2_OFFER
    )
    assert "לאשר?" in offer_b.text, offer_b.text  # B's, identical: turn 1
    before_a = everything_of(target, registry_names, business_a)
    before_b = everything_of(target, registry_names, business_b)

    wrong = await send_v2(
        http, scripted, user, business_b, "כן", V2_REPLY, after_turn=2
    )
    assert "event: done" in wrong.text, wrong.text
    assert approved_anywhere(target, business_a, business_b) == []
    assert everything_of(target, registry_names, business_a) == before_a
    assert everything_of(target, registry_names, business_b) != before_b  # its turn

    # the control: the same setup with the right number approves (here, in C)
    business_c = seed_salon(target, user.id, "third")
    wait_a_price(target, business_c, "פן", "130")
    await begin_interview(http, user, business_c)
    offer_c = await send_v2(
        http, scripted, user, business_c, "שלום", V2_EXTRACT, V2_OFFER
    )
    assert "לאשר?" in offer_c.text, offer_c.text
    right = await send_v2(
        http, scripted, user, business_c, "כן", V2_REPLY, after_turn=1
    )
    assert "event: done" in right.text, right.text
    assert approved_anywhere(target, business_a, business_b, business_c) == [
        f"approved:{business_c}",
        f"event:{business_c}",
        f"service:{business_c}",
    ]
    assert everything_of(target, registry_names, business_a) == before_a


async def test_a_viewers_yes_is_a_403_and_approves_nothing(
    target: Target,
    http_with_v2_model: httpx.AsyncClient,
    scripted: ScriptedLLM,
    auth_users: AuthUsers,
    registry_names: dict[str, frozenset[str]],
) -> None:
    """A reader is a member, so membership alone would let them answer: the send is a
    403 before a turn is claimed, and no model is asked, whatever the body says."""
    tables_or_skip(target, registry_names, ONBOARDING)
    http = http_with_v2_model
    user_a, user_b = auth_users
    business_a = seed_salon(target, user_a.id, "private")
    wait_a_price(target, business_a, "פן", "130")
    await begin_interview(http, user_a, business_a)
    offered = await send_v2(
        http, scripted, user_a, business_a, "שלום", V2_EXTRACT, V2_OFFER
    )
    assert "event: done" in offered.text, offered.text
    target.sql(
        "insert into public.business_members (business_id, user_id, role) values "
        f"('{business_a}', '{user_b.id}', 'viewer')"
    )
    calls, before = (
        len(scripted.requests),
        everything_of(target, registry_names, business_a),
    )
    refused = await send_v2(http, scripted, user_b, business_a, "כן", after_turn=1)
    assert (refused.status_code, refused.json()["error"]["code"]) == (403, "forbidden")
    assert len(scripted.requests) == calls
    assert everything_of(target, registry_names, business_a) == before
    assert approved_anywhere(target, business_a) == []


async def test_b_connecting_a_number_a_holds_is_refused_and_writes_nothing_of_a_s(
    target: Target,
    http_with_google: httpx.AsyncClient,
    auth_users: AuthUsers,
    registry_names: dict[str, frozenset[str]],
) -> None:
    """T318. B, on B's own business, connects the number A holds (Meta, here the fake,
    accepts the token): `number_taken`, nothing is written for B, and nothing of A's
    (the connection, its sealed token, its card) changes or is read back to B."""
    tables_or_skip(target, registry_names, ("public.channel_credentials",))
    http = http_with_google
    user_a, user_b = auth_users
    business_a = seed_salon(target, user_a.id, "private")
    business_b = seed_salon(target, user_b.id, "mine")
    body = {"phone_number_id": "104000000000001", "access_token": "fake-token"}
    mine = await http.post(
        f"/v1/businesses/{business_a}/channels/whatsapp/connect",
        json=body,
        headers=bearer(user_a),
    )
    assert mine.json()["outcome"] == "connected"
    before = (
        everything_of(target, registry_names, business_a),
        everything_of(target, registry_names, business_b),
    )

    taken = await http.post(
        f"/v1/businesses/{business_b}/channels/whatsapp/connect",
        json=body,
        headers=bearer(user_b),
    )

    assert taken.status_code == 200
    assert taken.json() == {"outcome": "number_taken", "whatsapp": None}
    assert (
        everything_of(target, registry_names, business_a),
        everything_of(target, registry_names, business_b),
    ) == before
    card = await http.get(
        f"/v1/businesses/{business_b}/channels/whatsapp", headers=bearer(user_b)
    )
    assert card.json()["whatsapp"] is None
