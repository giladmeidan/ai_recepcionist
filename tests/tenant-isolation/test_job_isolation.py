"""The job isolation matrix (T047): a job of business A against business B's rows.

A background job reads tenant data as its own principal, the NOLOGIN role `aibos_job`
(a throwaway name in the fixture's mode B, see `tests/support/throwaway_db.py`): the
worker's login switches to it for one transaction (`set local role`) after the scope has
set the job's business and its marker. This file attacks that principal the way
`test_isolation_matrix.py` attacks a user, for every registered tenant table, current
and future (the `entry` hook of `conftest.py`), on both targets. `real` waits for the
T047 migrations: before the window its cases skip with the T047 text (`job_principal`
in `conftest.py`), and under CI or `REQUIRE_JOB_ROLE` they fail.

Each case runs as the job principal through `login_connection`: a connection as the
login (`aibos_api`, or the throwaway login), where one transaction sets the business and
the marker exactly as `apply_job_business` does, then `set local role <job role>`, then
the probe, and is rolled back. After every attack, the rows are read back as `postgres`
and compared with what was seeded.

What a job may do is `JOB_GRANTS` in `test_schema_self_check.py` (T4): SELECT on its own
`businesses` row. Everything else is refused with 42501 (a missing privilege) before any
policy runs. A table that gives the job role INSERT, UPDATE or DELETE fails
`test_a_table_that_grants_the_job_role_a_write_needs_its_granted_case` until its task
writes the granted-branch case, as the user matrix does.
"""

import re
import uuid
from collections.abc import Callable
from typing import Any, Protocol

import psycopg
import pytest
from aibos_api.core.db import SessionFactory, create_engine
from aibos_api.core.jobs.business import apply_job_business, business_scope
from aibos_api.core.settings import load_settings
from aibos_api.modules.identity.service import UserContext, user_session_scope
from pydantic import SecretStr
from sqlalchemy import text

from tests.integration.test_businesses import AuthUsers, Seed, Target, seed, state
from tests.support.throwaway_db import JobPrincipal, login_connection

pytestmark = pytest.mark.anyio

SqlAndParams = tuple[str, dict[str, Any]]
DECLARED_ABSENT = "declared absent in the registry"  # the marker conftest.py allows
TABLES = (
    "public.businesses",
    "public.business_members",
    "public.audit_events",
    "public.llm_calls",
)
PRIVILEGES = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES")
WRITE_PRIVILEGES = ("INSERT", "UPDATE", "DELETE")


class Entry(Protocol):
    """What this file uses of a registry entry (`IsolationEntry` in conftest.py)."""

    @property
    def table(self) -> str: ...
    @property
    def key(self) -> str: ...
    @property
    def touch(self) -> str: ...
    @property
    def absent_on(self) -> frozenset[str]: ...
    @property
    def forged_insert(
        self,
    ) -> Callable[[uuid.UUID, uuid.UUID, uuid.UUID], SqlAndParams]: ...
    @property
    def seed_row(
        self,
    ) -> Callable[[Target, uuid.UUID, uuid.UUID], None] | None: ...


def present_or_skip(target: Target, entry: Entry) -> None:
    if target.sql(f"select to_regclass('{entry.table}') is not null") == ["t"]:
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
    rows = [
        target.sql(
            f"select md5(t::text) from {entry.table} t "
            f"where {entry.key} = '{business}' order by 1"
        )
        for business in businesses
    ]
    return state(target, businesses), rows


def psycopg_style(sql: str) -> str:
    """`:name` parameters (the registry's SQLAlchemy style) as `%(name)s`."""
    return re.sub(r"(?<!:):([a-z_]\w*)", r"%(\1)s", sql)


OWN_MARKER_SQL = (
    "select set_config('aibos.job_business_id', %s, true), "
    "set_config('aibos.job_xact', pg_current_xact_id()::text, true)"
)
ANY_MARKER_SQL = (
    "select set_config('aibos.job_business_id', %s, true), "
    "set_config('aibos.job_xact', %s, true)"
)


def run_as_job(
    connection: Any,
    principal: JobPrincipal,
    business: Any,
    sql: str,
    params: dict[str, Any] | None = None,
    *,
    marker: str | None = None,
    role: str | None = None,
    xid_first: bool = True,
) -> tuple[list[tuple[Any, ...]], str | None]:
    """One transaction as the scope runs it: the business (`None` sets nothing) with
    this transaction's own marker (or `marker`, a literal), then the role switch, then
    `sql`. Rolled back. Returns the rows and the SQLSTATE of the refusal (None when it
    worked). `xid_first` assigns the transaction's id before anything else, as a real
    job's transaction has one (`apply_job_business` takes it): without it the helper
    says NULL for any marker and a copied or made-up one tests nothing (review R1)."""
    try:
        if xid_first:
            connection.execute("select pg_current_xact_id()")
        if business is not None:
            if marker is None:
                connection.execute(OWN_MARKER_SQL, (str(business),))
            else:
                connection.execute(ANY_MARKER_SQL, (str(business), marker))
        connection.execute(f"set local role {role or principal.role}")
        cursor = connection.execute(psycopg_style(sql), params or {})
        return (cursor.fetchall() if cursor.description else []), None
    except psycopg.Error as error:
        return [], error.sqlstate
    finally:
        connection.rollback()


def run_as_login(
    connection: Any, sql: str, params: dict[str, Any] | None = None
) -> str | None:
    """`sql` as the login itself, with no role switch: its SQLSTATE, or None."""
    try:
        connection.execute(psycopg_style(sql), params or {})
        return None
    except psycopg.Error as error:
        return error.sqlstate
    finally:
        connection.rollback()


def held_by_job(
    target: Target, principal: JobPrincipal, table: str, privileges: tuple[str, ...]
) -> set[str]:
    """The privileges the job role holds on `table` (whole or in part), from the
    catalog, as `postgres` sees them."""
    held: set[str] = set()
    for privilege in privileges:
        function = (
            "has_any_column_privilege"
            if privilege in ("SELECT", "INSERT", "UPDATE", "REFERENCES")
            else "has_table_privilege"
        )
        query = f"select {function}('{principal.role}', '{table}', '{privilege}')"
        if target.sql(query) == ["t"]:
            held.add(privilege)
    return held


# --- criterion 10: the matrix, per table --------------------------------------------


def test_a_job_for_a_sees_only_a_s_rows_or_gets_42501(
    target: Target,
    entry: Entry,
    auth_users: AuthUsers,
    job_principal: JobPrincipal,
) -> None:
    present_or_skip(target, entry)
    business_a, business_b = seed_two(target, entry, auth_users)
    before = snapshot(target, entry, [business_a, business_b])
    table, key = entry.table, entry.key
    may_select = "SELECT" in held_by_job(target, job_principal, table, ("SELECT",))
    with login_connection(target.database, job_principal) as connection:
        everything, refused_all = run_as_job(
            connection, job_principal, business_a, f"select {key} from {table}"
        )
        by_b, refused_b = run_as_job(
            connection,
            job_principal,
            business_a,
            f"select {key} from {table} where {key} = %(id)s",
            {"id": business_b},
        )
        by_a, refused_a = run_as_job(
            connection,
            job_principal,
            business_a,
            f"select {key} from {table} where {key} = %(id)s",
            {"id": business_a},
        )
    if may_select:
        # The positive control: the job sees its own business's row, so "no row of B"
        # is not a broken query.
        assert refused_all is refused_b is refused_a is None
        assert {row[0] for row in everything} == {business_a}
        assert by_b == []
        assert by_a == [(business_a,)]
    else:
        # No SELECT: refused for the privilege, whether it names B's key or not.
        assert (refused_all, refused_b, refused_a) == ("42501", "42501", "42501")
        assert everything == by_b == by_a == []
    assert snapshot(target, entry, [business_a, business_b]) == before


def test_a_job_for_a_cannot_insert_update_or_delete_b_s_rows(
    target: Target,
    entry: Entry,
    auth_users: AuthUsers,
    job_principal: JobPrincipal,
) -> None:
    present_or_skip(target, entry)
    user_a, user_b = auth_users
    business_a, business_b = seed_two(target, entry, auth_users)
    before = snapshot(target, entry, [business_a, business_b])
    table, key, touch = entry.table, entry.key, entry.touch
    forged, forged_params = entry.forged_insert(business_b, user_b.id, user_a.id)
    attacks = {
        "insert naming B": (forged, forged_params),
        "update of B's row": (
            f"update {table} set {touch} = {touch} where {key} = :id",
            {"id": business_b},
        ),
        "delete of B's row": (
            f"delete from {table} where {key} = :id",
            {"id": business_b},
        ),
        "update of every row": (f"update {table} set {touch} = {touch}", {}),
        "delete of every row": (f"delete from {table}", {}),
    }
    with login_connection(target.database, job_principal) as connection:
        for label, (sql, params) in attacks.items():
            rows, refused = run_as_job(
                connection, job_principal, business_a, sql, params
            )
            assert refused == "42501", (label, refused)
            assert rows == []
    assert snapshot(target, entry, [business_a, business_b]) == before


def granted_write_failures(held: dict[str, set[str]]) -> list[str]:
    """`held` maps a table to the privileges the job role holds on it."""
    return [
        f"{table}: the job role holds {privilege}. The job matrix has no "
        "granted-branch case yet. Add it first, in the same change as the grant: a "
        f"job for A's {privilege.lower()} of B's rows matches 0 rows, and a hand-over "
        "of a row to B's business is refused by `with check`."
        for table, privileges in sorted(held.items())
        for privilege in WRITE_PRIVILEGES
        if privilege in privileges
    ]


def test_the_granted_branch_guard_names_the_table_and_the_missing_case() -> None:
    (message,) = granted_write_failures({"public.x": {"UPDATE", "SELECT"}})
    assert "public.x" in message and "UPDATE" in message
    assert "granted-branch case" in message
    assert len(granted_write_failures({"public.x": {"INSERT", "DELETE"}})) == 2
    assert granted_write_failures({"public.x": {"SELECT"}}) == []


def test_a_table_that_grants_the_job_role_a_write_needs_its_granted_case(
    target: Target, entry: Entry, job_principal: JobPrincipal
) -> None:
    present_or_skip(target, entry)
    held = held_by_job(target, job_principal, entry.table, WRITE_PRIVILEGES)
    assert granted_write_failures({entry.table: held}) == []


def test_the_catalog_read_behind_the_job_guard_sees_real_grants(
    target: Target, entry: Entry, job_principal: JobPrincipal
) -> None:
    """The guard is silent today, so show its query is not blind: the job role holds
    SELECT on the tenant root and nothing else (Q3)."""
    present_or_skip(target, entry)
    held = held_by_job(target, job_principal, entry.table, PRIVILEGES)
    assert held == ({"SELECT"} if entry.table == "public.businesses" else set()), (
        f"{entry.table}: the job role holds {sorted(held)}. A task that grants it more "
        "(T101, T207) edits this expectation and JOB_GRANTS in "
        "test_schema_self_check.py in the same change, and adds its matrix case"
    )


def test_the_guard_sees_a_planted_write_grant(
    throwaway_db: str, throwaway_principal: JobPrincipal
) -> None:
    """Planted in one transaction and rolled back: the guard's own SQL says yes."""
    from tests.support.throwaway_db import run_psql

    role = throwaway_principal.role
    query = f"select has_any_column_privilege('{role}', 'public.businesses', 'UPDATE')"
    plant = f"grant update (name) on public.businesses to {role};"
    planted = run_psql(throwaway_db, f"begin;\n{plant}\n{query};\nrollback;\n")
    assert planted.returncode == 0, planted.stderr
    assert planted.stdout.splitlines() == ["t"]
    nothing = run_psql(throwaway_db, f"{query};\n")
    assert nothing.stdout.splitlines() == ["f"]


async def test_the_scope_itself_shows_a_job_exactly_its_own_business_row(
    target: Target, auth_users: AuthUsers, job_principal: JobPrincipal
) -> None:
    """The positive path of criterion 10 goes through `business_scope(engine,
    job_role=...)` itself, on the target's database, as the principal's login: a job for
    A reads `[A]` from `businesses`, a job for B reads `[B]`, and neither sees the
    other, though both rows are there."""
    user_a, user_b = auth_users
    business_a, business_b = seed(target, Seed(user_a.id, "A"), Seed(user_b.id, "B"))
    base = load_settings()
    password = (
        job_principal.password
        if job_principal.password is not None
        else base.engine_url.password
    )
    url = base.engine_url.set(
        database=target.database, username=job_principal.login, password=password
    )
    settings = base.model_copy(
        update={"database_url": SecretStr(url.render_as_string(hide_password=False))}
    )
    engine = create_engine(settings)
    try:
        scope = business_scope(engine, job_role=job_principal.role)
        for business in (business_a, business_b):
            async with scope(business) as session:
                who = (
                    await session.execute(text("select current_user::text"))
                ).scalar_one()
                rows = (
                    await session.execute(
                        text(
                            "select id from public.businesses "
                            "where id in (:a, :b) order by id"
                        ),
                        {"a": business_a, "b": business_b},
                    )
                ).all()
            assert who == job_principal.role
            assert [row[0] for row in rows] == [business]
    finally:
        await engine.dispose()


# --- criteria 11 and 12: the marker, the context, users and the login ---------------


def test_the_marker_and_context_cases_each_see_no_row(
    target: Target, auth_users: AuthUsers, job_principal: JobPrincipal
) -> None:
    """On `businesses`, as the job role. The control reads A's row; each case after it
    names a business A or B and still sees nothing."""
    user_a, user_b = auth_users
    business_a, business_b = seed(target, Seed(user_a.id, "A"), Seed(user_b.id, "B"))
    probe = "select id from public.businesses where id in (%(a)s, %(b)s)"
    params = {"a": business_a, "b": business_b}
    role = job_principal.role
    with login_connection(target.database, job_principal) as connection:
        # The control: the scope's own business and marker.
        assert run_as_job(connection, job_principal, business_a, probe, params) == (
            [(business_a,)],
            None,
        )
        # A business set at session level in an earlier transaction, then only the role
        # switched: the marker is an old id.
        connection.execute(
            "select set_config('aibos.job_business_id', %s, false), "
            "set_config('aibos.job_xact', pg_current_xact_id()::text, false)",
            (str(business_a),),
        )
        connection.commit()
        try:
            assert run_as_job(connection, job_principal, None, probe, params) == (
                [],
                None,
            )
        finally:
            connection.execute(
                "select set_config('aibos.job_business_id', '', false), "
                "set_config('aibos.job_xact', '', false)"
            )
            connection.commit()
        # The marker copied from an earlier transaction, for A and for B.
        old = connection.execute("select pg_current_xact_id()::text").fetchone()[0]
        connection.rollback()
        for business in (business_a, business_b):
            assert run_as_job(
                connection, job_principal, business, probe, params, marker=old
            ) == ([], None)
        # A made-up marker; no business at all; B's business with A's finished marker.
        assert run_as_job(
            connection, job_principal, business_a, probe, params, marker="999999999999"
        ) == ([], None)
        # The same with no transaction id assigned at all: still no row.
        assert run_as_job(
            connection,
            job_principal,
            business_a,
            probe,
            params,
            marker="999999999999",
            xid_first=False,
        ) == ([], None)
        assert run_as_job(connection, job_principal, None, probe, params) == ([], None)
        assert run_as_job(
            connection, job_principal, business_b, probe, params, marker=old
        ) == ([], None)
        # A value that is not a UUID raises an error and returns no row.
        rows, refused = run_as_job(
            connection, job_principal, "not-a-uuid", probe, params
        )
        assert (rows, refused) == ([], "22P02")
        # And the control still works on the same connection afterwards.
        assert run_as_job(connection, job_principal, business_a, probe, params) == (
            [(business_a,)],
            None,
        )
    assert role  # (the role name is the principal's: no case above names another)


async def test_a_user_transaction_ignores_the_job_settings(
    target: Target,
    factory: SessionFactory,
    auth_users: AuthUsers,
    job_principal: JobPrincipal,
) -> None:
    """User B's transaction (`authenticated`, through `user_session_scope`) that also
    sets both job settings for A still sees only B's businesses: user policies ignore
    the job settings, which any role can set."""
    user_a, user_b = auth_users
    business_a, business_b = seed(target, Seed(user_a.id, "A"), Seed(user_b.id, "B"))
    async with user_session_scope(factory, UserContext(user_id=user_b.id)) as session:
        await apply_job_business(session, business_a)
        seen = (
            await session.execute(
                text("select id from public.businesses where id in (:a, :b)"),
                {"a": business_a, "b": business_b},
            )
        ).all()
        who = (await session.execute(text("select current_user"))).scalar_one()
    assert who == "authenticated"
    assert [row[0] for row in seen] == [business_b]


def test_the_job_login_without_the_switch_gets_42501_on_every_tenant_table(
    target: Target, entry: Entry, job_principal: JobPrincipal
) -> None:
    """T053 S2: the login never gets a tenant right; the role is reached per
    transaction. Select, insert, update and delete, as the login itself."""
    present_or_skip(target, entry)
    table, key, touch = entry.table, entry.key, entry.touch
    statements = {
        "select": f"select {key} from {table}",
        "update": f"update {table} set {touch} = {touch}",
        "delete": f"delete from {table}",
        "insert": f"insert into {table} default values",
    }
    with login_connection(target.database, job_principal) as connection:
        for label, sql in statements.items():
            assert run_as_login(connection, sql) == "42501", label


def test_the_job_login_holds_no_privilege_on_any_tenant_table(
    target: Target, entry: Entry, job_principal: JobPrincipal
) -> None:
    present_or_skip(target, entry)
    for privilege in ("SELECT", "INSERT", "UPDATE", "REFERENCES"):
        assert target.sql(
            f"select has_any_column_privilege('{job_principal.login}', "
            f"'{entry.table}', '{privilege}')"
        ) == ["f"], privilege
    for privilege in ("DELETE", "TRUNCATE", "TRIGGER"):
        assert target.sql(
            f"select has_table_privilege('{job_principal.login}', "
            f"'{entry.table}', '{privilege}')"
        ) == ["f"], privilege
