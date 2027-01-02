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

What a job may do is `JOB_GRANTS` and `JOB_COLUMN_GRANTS` in `test_schema_self_check.py`
(T4, T4r), and `JOB_HOLDS` below says the same by table: T047 gave SELECT on its own
`businesses` row; T206 added what the owner said yes to on 2026-12-06 (question 1):
SELECT
on the sources, their pages, the Brain and the suggestions, a few columns to UPDATE and
INSERT. Everything else is refused with 42501 (a missing privilege) before any policy
runs. A table that gives the job role INSERT, UPDATE or DELETE fails
`test_a_table_that_grants_the_job_role_a_write_needs_its_granted_case` until its task
writes the granted-branch case (`GRANTED_CASES`, `test_the_job_roles_writes_...`), as
the
user matrix does.
"""

import re
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Protocol

import psycopg
import pytest
from aibos_api.core.db import SessionFactory, create_engine
from aibos_api.core.jobs.business import apply_job_business, business_scope
from aibos_api.core.settings import load_settings
from aibos_api.modules.identity.service import UserContext, user_session_scope
from aibos_api.modules.tools import contact_bookings
from sqlalchemy import text

from tests.integration.test_businesses import (
    AuthUsers,
    Seed,
    Target,
    seed,
    state,
    worker_settings,
)
from tests.support.booking_sql import booking_sql
from tests.support.migration_window import (
    T324_ABSENT,
    t207_applied,
    t324_applied,
    t378_applied,
)
from tests.support.throwaway_db import JobPrincipal, login_connection

pytestmark = pytest.mark.anyio

SqlAndParams = tuple[str, dict[str, Any]]
DECLARED_ABSENT = "declared absent in the registry"  # the marker conftest.py allows
FOREIGN_KEY = "23503"
TABLES = (
    "public.businesses",
    "public.business_members",
    "public.audit_events",
    "public.llm_calls",
)
PRIVILEGES = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES")
WRITE_PRIVILEGES = ("INSERT", "UPDATE", "DELETE")
# What the job role holds on each table (whole or in part), written out a second time on
# purpose: a grant is a reviewed edit here, in `JOB_GRANTS` and `JOB_COLUMN_GRANTS`.
JOB_HOLDS: dict[str, set[str]] = {
    "public.businesses": {"SELECT"},
    "public.knowledge_sources": {"SELECT", "UPDATE"},
    "public.documents": {"SELECT", "INSERT"},
    "public.business_locations": {"SELECT"},
    "public.business_hours": {"SELECT"},
    "public.services": {"SELECT"},
    "public.employees": {"SELECT"},
    "public.policies": {"SELECT"},
    "public.faqs": {"SELECT"},
    "public.preferences": {"SELECT"},
    "public.proposals": {"SELECT", "INSERT", "UPDATE"},
    "public.llm_calls": {"SELECT", "INSERT"},
    "public.audit_events": {"INSERT"},
    # T315 (owner, 2026-12-11, question 1 and two follow-ups; ADR-032 decision 3): the
    # webhook and the worker write a chat.
    "public.channel_messages": {"SELECT", "INSERT", "UPDATE"},
    "public.contacts": {"SELECT", "INSERT", "UPDATE"},
    "public.contact_identities": {"SELECT", "INSERT"},
    "public.conversations": {"SELECT", "INSERT"},
    "public.conversation_events": {"SELECT", "INSERT"},
    "public.tool_invocations": {"SELECT", "INSERT"},
    "public.messages_taken": {"SELECT", "INSERT"},
    "public.handoffs": {"SELECT", "INSERT"},
    "public.bookings": {"SELECT", "INSERT"},
    "public.leads": {"SELECT", "INSERT"},
    "public.snapshots": {"SELECT"},
    "public.active_snapshots": {"SELECT"},
    "public.channel_connections": {"SELECT"},
    # T303 (owner, 2026-12-11, question 4; ADR-034 decision 9): the worker books in
    # Google: it reads the connection and its sealed token, marks the connection, and
    # takes and settles a booking claim. Nothing on the connect attempts.
    "public.integrations": {"SELECT", "UPDATE"},
    "public.integration_credentials": {"SELECT"},
    # T331 adds DELETE: the claims sweep and the calendar reconciler remove the
    # reconciler's own claims and the old ones, as the job, in the business's scope.
    "public.booking_claims": {"SELECT", "INSERT", "UPDATE", "DELETE"},
    # T306 (owner, 2026-12-14, question 4; ADR-036): the worker plays a run's scenarios:
    # it reads the run and writes one result per scenario, never changes or deletes one.
    "public.simulation_runs": {"SELECT"},
    "public.simulation_results": {"SELECT", "INSERT"},
    # T452 (the brief of 2026-12-16; ADR-038): the billing service starts a trial and
    # moves the status as the job principal; nothing on the owner's billing details.
    "public.billing_subscriptions": {"SELECT", "INSERT", "UPDATE"},
    "public.billing_subscription_items": {"SELECT", "INSERT", "UPDATE"},
    # T453 (the same go; ADR-038): the usage ledger. The job appends a row for its own
    # business, five named columns; it changes none. T455 (ADR-040) adds the read: the
    # close sums a period's ledger.
    "public.usage_events": {"SELECT", "INSERT"},
    # T455 (the owner's go of 2026-12-16; ADR-040): the period close reads and appends
    # the operator's adjustments, the statements and their lines, never changes one.
    "public.billing_adjustments": {"SELECT", "INSERT"},
    "public.billing_statements": {"SELECT", "INSERT"},
    "public.billing_statement_lines": {"SELECT", "INSERT"},
    # T457 (the owner's go of 2026-12-16; ADR-041): the collection reads the buyer's
    # details
    # (nothing else of them), keeps the card (sealed token) and the charges, and
    # settles a
    # charge once.
    "public.billing_accounts": {"SELECT"},
    "public.billing_payment_methods": {"SELECT", "INSERT", "UPDATE"},
    "public.billing_charges": {"SELECT", "INSERT", "UPDATE"},
    # T309 (ADR-042): the worker sends a person's reply and the turn reads the resumes;
    # it writes neither table.
    "public.staff_replies": {"SELECT"},
    "public.conversation_resumes": {"SELECT"},
    # T318 (the owner's Q1, 2026-12-17; ADR-033) gave the worker a SELECT on the
    # WhatsApp token table. T043 (the owner's D7, 2026-12-18) took it away: the worker
    # opens the token through `private.job_channel_token`, which answers the business of
    # its own scope only (`test_the_job_role_reads_only_its_business_s_whatsapp...`).
    # T321 (ADR-043): the webhook and the worker read whether a contact is blocked; a
    # block is the owner's act, so the job role writes none.
    "public.contact_blocks": {"SELECT"},
    # T352 (the owner's "yes" of 2026-12-30; ADR-046): the worker reads the diary and
    # adds appointments (named columns). T353: it moves or cancels one the receptionist
    # booked (named columns, one narrowed policy); it removes none.
    "public.diary_settings": {"SELECT"},
    "public.diary_staff": {"SELECT"},
    "public.diary_staff_services": {"SELECT"},
    "public.diary_staff_hours": {"SELECT"},
    "public.diary_time_off": {"SELECT"},
    "public.diary_appointments": {"SELECT", "INSERT", "UPDATE"},
}
# T381 (the owner's yes of 2027-01-01; ADR-051): what a refused send found out, the two
# "last check" columns and `updated_at` of the job's own business's connection.
JOB_HOLDS["public.channel_connections"] |= {"UPDATE"}
# What T381's migration added, by table.
T381_ADDS: dict[str, set[str]] = {"public.channel_connections": {"UPDATE"}}
# What T353's migration added, by table.
T353_ADDS: dict[str, set[str]] = {"public.diary_appointments": {"UPDATE"}}
# What T352's migration added, by table: a database without it holds JOB_HOLDS minus
# these.
T352_ADDS: dict[str, set[str]] = {
    "public.diary_settings": {"SELECT"},
    "public.diary_staff": {"SELECT"},
    "public.diary_staff_services": {"SELECT"},
    "public.diary_staff_hours": {"SELECT"},
    "public.diary_time_off": {"SELECT"},
    "public.diary_appointments": {"SELECT", "INSERT"},
}
# What T331's migration added, by table: a database without it holds JOB_HOLDS minus
# this.
T331_ADDS: dict[str, set[str]] = {"public.booking_claims": {"DELETE"}}
# What T457's migration added, by table.
T457_ADDS: dict[str, set[str]] = {
    "public.billing_accounts": {"SELECT"},
    "public.billing_payment_methods": {"SELECT", "INSERT", "UPDATE"},
    "public.billing_charges": {"SELECT", "INSERT", "UPDATE"},
}
# What T455's migration added, by table: a database without it holds JOB_HOLDS minus
# these.
T455_ADDS: dict[str, set[str]] = {
    "public.usage_events": {"SELECT"},
    "public.billing_adjustments": {"SELECT", "INSERT"},
    "public.billing_statements": {"SELECT", "INSERT"},
    "public.billing_statement_lines": {"SELECT", "INSERT"},
}
# What T315's migration added, by table: a database without it (`real`, until the merge
# window) holds JOB_HOLDS minus these.
T315_ADDS: dict[str, set[str]] = {
    "public.llm_calls": {"SELECT"},
    "public.channel_messages": {"SELECT", "INSERT", "UPDATE"},
    "public.contacts": {"SELECT", "INSERT", "UPDATE"},
    "public.contact_identities": {"SELECT", "INSERT"},
    "public.conversations": {"SELECT", "INSERT"},
    "public.conversation_events": {"SELECT", "INSERT"},
    "public.tool_invocations": {"SELECT", "INSERT"},
    "public.messages_taken": {"SELECT", "INSERT"},
    "public.handoffs": {"SELECT", "INSERT"},
    "public.bookings": {"SELECT", "INSERT"},
    "public.leads": {"SELECT", "INSERT"},
    "public.snapshots": {"SELECT"},
    "public.active_snapshots": {"SELECT"},
    "public.channel_connections": {"SELECT"},
}
# The write privileges that have a granted-branch case in
# `test_the_job_roles_writes_stay_inside_its_business_and_its_columns`.
GRANTED_CASES: dict[str, set[str]] = {
    "public.knowledge_sources": {"UPDATE"},
    "public.documents": {"INSERT"},
    "public.proposals": {"INSERT", "UPDATE"},
    "public.llm_calls": {"INSERT"},
    "public.audit_events": {"INSERT"},
    # T315: `test_the_job_roles_chat_writes_stay_inside_its_business`.
    "public.channel_messages": {"INSERT", "UPDATE"},
    "public.contacts": {"INSERT", "UPDATE"},
    "public.contact_identities": {"INSERT"},
    "public.conversations": {"INSERT"},
    "public.conversation_events": {"INSERT"},
    "public.tool_invocations": {"INSERT"},
    "public.messages_taken": {"INSERT"},
    "public.handoffs": {"INSERT"},
    "public.bookings": {"INSERT"},
    "public.leads": {"INSERT"},
    # T303: `test_the_job_roles_calendar_writes_stay_inside_its_business`; T331's
    # DELETE: `test_the_job_roles_claim_deletes_stay_inside_its_business`.
    "public.integrations": {"UPDATE"},
    "public.booking_claims": {"INSERT", "UPDATE", "DELETE"},
    # T381: `test_the_job_roles_connection_mark_stays_inside_its_business`.
    "public.channel_connections": {"UPDATE"},
    # T306: `test_the_job_roles_simulation_writes_stay_inside_its_business`.
    "public.simulation_results": {"INSERT"},
    # T452: `test_the_job_roles_billing_writes_stay_inside_its_business`.
    "public.billing_subscriptions": {"INSERT", "UPDATE"},
    "public.billing_subscription_items": {"INSERT", "UPDATE"},
    # T453: `test_the_job_roles_usage_writes_stay_inside_its_business`.
    "public.usage_events": {"INSERT"},
    # T455: `test_the_job_roles_statement_writes_stay_inside_its_business`.
    "public.billing_adjustments": {"INSERT"},
    "public.billing_statements": {"INSERT"},
    "public.billing_statement_lines": {"INSERT"},
    # T457: `test_the_job_roles_payment_writes_stay_inside_its_business`.
    "public.billing_payment_methods": {"INSERT", "UPDATE"},
    "public.billing_charges": {"INSERT", "UPDATE"},
    # T352: `test_the_job_roles_diary_writes_stay_inside_its_business`. T353's
    # UPDATE: `test_the_job_changes_only_its_receptionist_s_future_appointments`.
    "public.diary_appointments": {"INSERT", "UPDATE"},
}
# What T306's migration added: a database without it (`real`, until the merge window)
# holds JOB_HOLDS minus these.
T306_ADDS: dict[str, set[str]] = {
    "public.simulation_runs": {"SELECT"},
    "public.simulation_results": {"SELECT", "INSERT"},
}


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
    if held_by_job(target, job_principal, entry.table, WRITE_PRIVILEGES):
        return  # a table with a write grant is attacked in its granted branch, below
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


def granted_write_failures(
    held: dict[str, set[str]], cases: dict[str, set[str]] | None = None
) -> list[str]:
    """`held` maps a table to the privileges the job role holds on it; `cases` the write
    privileges that have a granted-branch case (`GRANTED_CASES`)."""
    cases = GRANTED_CASES if cases is None else cases
    return [
        f"{table}: the job role holds {privilege}. The job matrix has no "
        "granted-branch case yet. Add it first, in the same change as the grant: a "
        f"job for A's {privilege.lower()} of B's rows matches 0 rows, and a hand-over "
        "of a row to B's business is refused by `with check`."
        for table, privileges in sorted(held.items())
        for privilege in WRITE_PRIVILEGES
        if privilege in privileges and privilege not in cases.get(table, set())
    ]


def test_the_granted_branch_guard_names_the_table_and_the_missing_case() -> None:
    (message,) = granted_write_failures({"public.x": {"UPDATE", "SELECT"}}, {})
    assert "public.x" in message and "UPDATE" in message
    assert "granted-branch case" in message
    assert len(granted_write_failures({"public.x": {"INSERT", "DELETE"}}, {})) == 2
    assert granted_write_failures({"public.x": {"SELECT"}}, {}) == []
    # A privilege that has its case is not a finding; the next one still is.
    held = {"public.x": {"INSERT", "UPDATE"}}
    (rest,) = granted_write_failures(held, {"public.x": {"INSERT"}})
    assert "UPDATE" in rest


def test_a_table_that_grants_the_job_role_a_write_needs_its_granted_case(
    target: Target, entry: Entry, job_principal: JobPrincipal
) -> None:
    present_or_skip(target, entry)
    held = held_by_job(target, job_principal, entry.table, WRITE_PRIVILEGES)
    assert granted_write_failures({entry.table: held}) == []


def sources_applied(target: Target) -> bool:
    """T206's tables and grants are on this database (not yet on `real` before the
    merge window)."""
    return target.sql("select to_regclass('public.knowledge_sources') is not null") == [
        "t"
    ]


def channels_applied(target: Target) -> bool:
    """T315's tables and grants are on this database (not yet on `real` before the merge
    window)."""
    return target.sql(
        "select to_regclass('public.channel_connections') is not null"
    ) == ["t"]


def simulation_applied(target: Target) -> bool:
    """T306's tables and grants are on this database (not yet on `real` before the merge
    window)."""
    return target.sql("select to_regclass('public.simulation_runs') is not null") == [
        "t"
    ]


def statements_applied(target: Target) -> bool:
    """T455's tables and grants are on this database (not yet on `real` before the merge
    window)."""
    return target.sql(
        "select to_regclass('public.billing_statements') is not null"
    ) == ["t"]


def payments_applied(target: Target) -> bool:
    """T457's tables and grants are on this database (not yet on `real` before the merge
    window)."""
    return target.sql("select to_regclass('public.billing_charges') is not null") == [
        "t"
    ]


def claims_sweep_applied(target: Target) -> bool:
    """T331's policy, grant and lookup are on this database (not yet on `real` before
    the merge window)."""
    return target.sql(
        "select to_regprocedure('private.calendar_claims_due(integer, integer, "
        "integer)') is not null"
    ) == ["t"]


def diary_job_applied(target: Target) -> bool:
    """T352's column, policies and grants are on this database (not yet on `real` before
    the merge window)."""
    return target.sql(
        "select count(*) from pg_attribute where attrelid = "
        "to_regclass('public.diary_appointments') and attname = 'answers'"
    ) == ["1"]


def diary_changes_applied(target: Target) -> bool:
    """T353's columns, policy and grants are on this database (not yet on `real` before
    the merge window)."""
    return target.sql(
        "select count(*) from pg_attribute where attrelid = "
        "to_regclass('public.diary_appointments') and attname = 'by_receptionist'"
    ) == ["1"]


def watch_applied(target: Target) -> bool:
    """T381's tables, policy and grant are on this database (not yet on `real` before
    the merge window)."""
    return target.sql("select to_regclass('private.watch_incidents') is not null") == [
        "t"
    ]


def test_the_catalog_read_behind_the_job_guard_sees_real_grants(
    target: Target, entry: Entry, job_principal: JobPrincipal
) -> None:
    """The guard is not blind: the job role holds exactly `JOB_HOLDS` on each table
    (T047:
    SELECT on the tenant root; T206: question 1) and nothing else."""
    present_or_skip(target, entry)
    held = held_by_job(target, job_principal, entry.table, PRIVILEGES)
    expected = JOB_HOLDS.get(entry.table, set())
    if not watch_applied(target):
        expected = expected - T381_ADDS.get(entry.table, set())
    if not channels_applied(target):
        expected = expected - T315_ADDS.get(entry.table, set())
    if not simulation_applied(target):
        expected = expected - T306_ADDS.get(entry.table, set())
    if not statements_applied(target):
        expected = expected - T455_ADDS.get(entry.table, set())
    if not payments_applied(target):
        expected = expected - T457_ADDS.get(entry.table, set())
    if not claims_sweep_applied(target):
        expected = expected - T331_ADDS.get(entry.table, set())
    if not diary_job_applied(target):
        expected = expected - T352_ADDS.get(entry.table, set())
    if not diary_changes_applied(target):
        expected = expected - T353_ADDS.get(entry.table, set())
    if not sources_applied(target):
        expected = expected if entry.table == "public.businesses" else set()
    elif entry.table == "public.documents" and not t207_applied(target.database):
        expected = {"SELECT"}  # T207's page insert is not on `real` until its window
    assert held == expected, (
        f"{entry.table}: the job role holds {sorted(held)}. A task that grants it "
        "more edits JOB_HOLDS here and JOB_GRANTS and JOB_COLUMN_GRANTS in "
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
    settings = worker_settings(load_settings(), target.database, job_principal)
    engine = create_engine(settings, login="worker")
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


# --- T206: the job role's writes (question 1, owner, 2026-12-06) ----------------------

PROPOSAL_INSERT = (
    "insert into public.proposals (business_id, kind, source, suggested, match_key) "
    "values (%(business)s, 'service', %(source)s, cast('{\"name\": \"n\"}' as jsonb), "
    "'n')"
)
LLM_CALL_INSERT = (
    "insert into public.llm_calls (business_id, provider, requested_model, "
    "prompt_version, purpose, input_tokens, output_tokens, cache_read_tokens, "
    "cache_creation_tokens, cost_usd, latency_ms, outcome) values (%(business)s, "
    "'scripted', 'm', 'v1', 'documents', 1, 1, 0, 0, 0.000001, 1, 'ok')"
)
AUDIT_INSERT = (
    "insert into public.audit_events (business_id, action, target_type, target_id, "
    "payload) values (%(business)s, 'knowledge_source.read', 'knowledge_source', "
    "gen_random_uuid(), cast('{}' as jsonb))"
)


def seed_job_rows(target: Target, business: uuid.UUID, owner: uuid.UUID) -> None:
    """One source and, in `proposals`: an open suggestion from a file, an open one from
    the interview, one a person rejected, one a job closed, and an applied owner's."""
    target.sql(
        "insert into public.knowledge_sources (business_id, id, kind, name, file_type, "
        "size_bytes, sha256, pages, characters, pages_without_text) values "
        f"('{business}', '{business}', 'file', 'n', 'txt', 1, repeat('a', 64), 1, 1, "
        "0); "
        "insert into public.proposals (business_id, kind, source, suggested, "
        "match_key) "
        f"values ('{business}', 'service', 'file', "
        "cast('{\"name\": \"x\"}' as jsonb), 'x'); "
        "insert into public.proposals (business_id, kind, entry_id, status, source, "
        "change_id, decided_by, decided_at, after) values "
        f"('{business}', 'service', gen_random_uuid(), 'approved', 'owner', "
        "gen_random_uuid(), "
        f"'{owner}', now(), cast('{{\"name\": \"o\"}}' as jsonb)); "
        "insert into public.proposals (business_id, kind, source, suggested, "
        "match_key) "
        f"values ('{business}', 'service', 'interview', "
        "cast('{\"name\": \"i\"}' as jsonb), 'i'); "
        "insert into public.proposals (business_id, kind, source, status, suggested, "
        "match_key, decided_by, decided_at) values "
        f"('{business}', 'service', 'file', 'rejected', "
        f"cast('{{\"name\": \"r\"}}' as jsonb), 'r', '{owner}', now()); "
        "insert into public.proposals (business_id, kind, source, status, suggested, "
        "match_key, decided_at) values "
        f"('{business}', 'service', 'website', 'superseded', "
        "cast('{\"name\": \"s\"}' as jsonb), 's', now())"
    )


def check_website_writes(
    job: Callable[..., tuple[list[tuple[Any, ...]], str | None]],
    target: Target,
    ids: dict[str, uuid.UUID],
) -> None:
    """T207 (owner, 2026-12-07, question 2): a job writes a website's pages and the new
    counts of its own business, in the columns it was given, and nothing else of the
    two tables."""
    sites = {name: uuid.uuid4() for name in ids}
    for name, business in ids.items():
        target.sql(
            "insert into public.knowledge_sources (business_id, id, kind, name, "
            f"address) values ('{business}', '{sites[name]}', 'website', 'h.example', "
            "'https://h.example/')"
        )
    page = (
        "insert into public.documents (business_id, source_id, position, page_url, "
        "text) values (%(business)s, %(source)s, 1, 'https://h.example/', 'text')"
    )
    a, b = (
        {"business": ids["a"], "source": sites["a"]},
        {
            "business": ids["b"],
            "source": sites["b"],
        },
    )
    assert job(page, **a) == ([], None)
    # B's business is refused by `with check`; A's job naming B's source is refused by
    # the foreign key (a source of A with that id does not exist).
    assert job(page, **b) == ([], "42501")
    assert job(page, business=ids["a"], source=sites["b"]) == ([], "23503")
    # Only those columns: never an id or a time. A file's page number is T378's.
    assert job("update public.knowledge_sources set address = address") == (
        [],
        "42501",
    )
    withheld = [("id", "gen_random_uuid()"), ("created_at", "now()")]
    if not t378_applied(target.database):  # `real` before the window
        withheld.append(("page_number", "1"))
    for column, value in withheld:
        sql = (
            "insert into public.documents (business_id, source_id, position, page_url, "
            f"text, {column}) values (%(business)s, %(source)s, 1, "
            f"'https://h.example/', 'text', {value})"
        )
        assert job(sql, **a) == ([], "42501"), column
    # A page is never changed or removed by a job, and a business's own insert with no
    # source is a plain constraint error, not a way round the policy.
    for sql in (
        "update public.documents set text = text",
        "delete from public.documents",
    ):
        assert job(sql) == ([], "42501"), sql
    assert job(
        "insert into public.documents (business_id) values (%(business)s)", **a
    ) == ([], "23502")
    counts = (
        "update public.knowledge_sources set pages = 3, characters = 10, "
        "pages_without_text = 1, pages_not_read = 2, "
        "suggested_kinds = cast('{\"service\": 2}' as jsonb)"
    )
    assert (
        job(f"{counts} where business_id = %(business)s returning business_id", **a)[0]
        == [(ids["a"],)] * 2
    )  # A's two sources: the file and the website
    assert job(
        f"{counts} where business_id = %(business)s returning business_id", **b
    ) == ([], None)
    assert job(
        "update public.knowledge_sources set suggested_kinds = '[]'::jsonb "
        "where business_id = %(business)s",
        **a,
    ) == ([], "23514")


def check_upload_writes(
    job: Callable[..., tuple[list[tuple[Any, ...]], str | None]],
    ids: dict[str, uuid.UUID],
) -> None:
    """T378 (owner, 2027-01-01): a job writes what it measured of its own business's
    file, and that file's pages with their numbers; nothing of B's."""
    measured = (
        "update public.knowledge_sources set file_type = 'pdf', size_bytes = 2, "
        "sha256 = repeat('e', 64) where business_id = %(business)s and kind = 'file' "
        "returning business_id"
    )
    assert job(measured, business=ids["a"]) == ([(ids["a"],)], None)
    assert job(measured, business=ids["b"]) == ([], None)
    page = (
        "insert into public.documents (business_id, source_id, position, page_number, "
        "text) values (%(business)s, %(source)s, 7, 7, 'text')"
    )
    # `seed_job_rows` gives each business a file whose id is the business's own.
    assert job(page, business=ids["a"], source=ids["a"]) == ([], None)
    assert job(page, business=ids["b"], source=ids["b"]) == ([], "42501")
    assert job(page, business=ids["a"], source=ids["b"]) == ([], "23503")
    # The status `uploading` is the API's; a job's row moves only through its columns.
    assert job("update public.knowledge_sources set created_at = now()") == (
        [],
        "42501",
    )


def test_the_job_roles_writes_stay_inside_its_business_and_its_columns(
    target: Target, auth_users: AuthUsers, job_principal: JobPrincipal
) -> None:
    """Each grant of T206 in its granted branch: the job for A writes A's rows and only
    the columns it was given; B's rows match nothing; a row handed to B is refused by
    `with check`; what keeps a suggestion from taking the owner's path holds."""
    if not sources_applied(target):
        pytest.skip(f"T206's tables are not on the {target.name} ({DECLARED_ABSENT})")
    user_a, user_b = auth_users
    a, b = seed(target, Seed(user_a.id, "A"), Seed(user_b.id, "B"))
    seed_job_rows(target, a, user_a.id)
    seed_job_rows(target, b, user_b.id)
    ids = {"a": a, "b": b}
    sources = (
        "update public.knowledge_sources set status = 'reading', updated_at = now()"
    )
    open_one = "where status = 'proposed' and kind = 'service' returning business_id"

    def job(sql: str, **params: Any) -> tuple[list[tuple[Any, ...]], str | None]:
        return run_as_job(connection, job_principal, a, sql, {**ids, **params})

    with login_connection(target.database, job_principal) as connection:
        # knowledge_sources: the job's own row, nothing of B's, only its columns.
        assert job(f"{sources} where business_id = %(a)s returning business_id") == (
            [(a,)],
            None,
        )
        assert job(f"{sources} where business_id = %(b)s returning business_id") == (
            [],
            None,
        )
        rows, refused = job(f"{sources} returning business_id")
        assert (rows, refused) == ([(a,)], None)  # "every row" is A's row alone
        if t378_applied(target.database):
            check_upload_writes(job, ids)
        else:  # `real` before the window: what a file is was the API's to write
            for column in ("file_type", "sha256", "size_bytes"):
                sql = f"update public.knowledge_sources set {column} = {column}"
                assert job(sql) == ([], "42501"), column
        for sql in (
            "update public.knowledge_sources set name = name",
            (
                "update public.knowledge_sources set business_id = %(b)s "
                "where business_id = %(a)s"
            ),
            "update public.knowledge_sources set kind = kind",
            "delete from public.knowledge_sources",
            "insert into public.knowledge_sources (business_id) values (%(a)s)",
            "update public.documents set text = text",
            "delete from public.documents",
        ):
            assert job(sql) == ([], "42501"), sql
        if t207_applied(target.database):
            check_website_writes(job, target, ids)
        else:  # `real` before the window: T206's shape, a job inserts no page at all
            assert job("insert into public.documents (business_id) values (%(a)s)") == (
                [],
                "42501",
            )
        # proposals: an open suggestion of A's, with no person and `proposed`.
        assert job(PROPOSAL_INSERT, business=a, source="file") == ([], None)
        assert job(PROPOSAL_INSERT, business=a, source="website") == ([], None)
        # B's business is refused by `with check`, and so is a hand-over to B.
        assert job(PROPOSAL_INSERT, business=b, source="file") == ([], "42501")
        # The owner's path and the interview's are shut by the policy itself (R2):
        # a job's suggestion is from a file or a website, nothing else.
        for source in ("owner", "interview"):
            assert job(PROPOSAL_INSERT, business=a, source=source) == ([], "42501")
        # T301: the receptionist's configuration is never suggested: the kind is shut
        # to a job whatever the source (the policy, and the table's own check).
        for source in ("file", "website"):
            sql = (
                "insert into public.proposals (business_id, kind, source, suggested, "
                f"match_key) values (%(a)s, 'configuration', '{source}', "
                "cast('{\"book\": true}' as jsonb), 'configuration')"
            )
            assert job(sql) == ([], "42501"), source
        # T043 (Phase 2 security pass, item 3): a job suggests only the five kinds a
        # source can name (`sources/verify.py` KINDS), by a list: the two one-row kinds
        # are shut by the policy too, whatever the source; the five are accepted. Not
        # conditional: this test is the throwaway (every file applied) or `real` after
        # `require_t043` (before the window it skips, under CI it fails).
        for kind in ("location", "preferences"):
            for source in ("file", "website"):
                sql = (
                    "insert into public.proposals (business_id, kind, source, "
                    f"suggested, match_key) values (%(a)s, '{kind}', '{source}', "
                    "cast('{\"name\": \"n\"}' as jsonb), 'n')"
                )
                assert job(sql) == ([], "42501"), (kind, source)
        for kind in ("service", "hours", "policy", "employee", "faq"):
            for source in ("file", "website"):
                sql = (
                    "insert into public.proposals (business_id, kind, source, "
                    f"suggested, match_key) values (%(a)s, '{kind}', '{source}', "
                    "cast('{\"name\": \"n\"}' as jsonb), 'n')"
                )
                assert job(sql) == ([], None), (kind, source)
        for column in ("status", "decided_by", "decided_at", "before", "after"):
            sql = (
                f"insert into public.proposals (business_id, kind, source, suggested, "
                f"match_key, {column}) values (%(a)s, 'service', 'file', "
                "cast('{\"name\": \"n\"}' as jsonb), 'n', null)"
            )
            assert job(sql) == ([], "42501"), column
        # Closing a suggestion: `superseded` with no person, A's open ones only.
        close = "update public.proposals set status = 'superseded', decided_at = now()"
        rows, refused = job(f"{close} {open_one}")
        assert (rows, refused) == ([(a,)], None)
        assert job(f"{close} where business_id = %(b)s returning business_id") == (
            [],
            None,
        )
        # No other decision: the `with check` allows `superseded` alone, and the table
        # would want a person for the rest.
        for status in ("approved", "rejected", "undone", "proposed"):
            sql = f"update public.proposals set status = '{status}', decided_at = now()"
            assert job(f"{sql} {open_one}") == ([], "42501"), status
        # Only an OPEN suggestion from a file or a website is reachable: an owner's row,
        # a person's rejection, a closed one and the interview's are not (0 rows, no
        # error), so nothing a person decided can be rewritten, and a closed one cannot
        # be reopened or get a new `decided_at`.
        for where in (
            "status = 'approved'",
            "status = 'rejected'",
            "status = 'superseded'",
            "source = 'interview'",
            "source = 'owner'",
        ):
            for sql in (
                f"{close} where {where} returning business_id",
                (
                    "update public.proposals set status = 'proposed', "
                    f"decided_at = null where {where} returning business_id"
                ),
                (
                    "update public.proposals set decided_at = now() "
                    f"where {where} returning business_id"
                ),
            ):
                assert job(sql) == ([], None), sql
        for sql in (
            "update public.proposals set suggested = suggested",
            "update public.proposals set decided_by = decided_by",
            "update public.proposals set source = source",
            "update public.proposals set business_id = %(b)s where business_id = %(a)s",
            "delete from public.proposals",
        ):
            assert job(sql) == ([], "42501"), sql
        # llm_calls and audit_events: insert for A only, never read, change or delete.
        for insert in (LLM_CALL_INSERT, AUDIT_INSERT):
            assert job(insert, business=a) == ([], None)
            assert job(insert, business=b) == ([], "42501")
        for sql in (
            "select business_id from public.audit_events",
            "update public.audit_events set created_at = created_at",
            "delete from public.audit_events",
            "update public.llm_calls set created_at = created_at",
            "delete from public.llm_calls",
        ):
            assert job(sql) == ([], "42501"), sql
        if channels_applied(
            target
        ):  # T315: the daily spend sums it (the matrix reads it)
            assert job("select business_id from public.llm_calls")[1] is None
        # No person: what the job writes and commits carries no actor and no creator
        # (the defaults are `auth.uid()`, which a job has none of), read back as
        # postgres.
        connection.execute("select pg_current_xact_id()")
        connection.execute(OWN_MARKER_SQL, (str(a),))
        connection.execute(f"set local role {job_principal.role}")
        connection.execute(psycopg_style(AUDIT_INSERT), {"business": a})
        connection.execute(
            psycopg_style(PROPOSAL_INSERT), {"business": a, "source": "file"}
        )
        connection.commit()
    assert target.sql(
        f"select actor_user_id is null from public.audit_events where business_id = "
        f"'{a}' and action = 'knowledge_source.read'"
    ) == ["t"]
    assert target.sql(
        f"select count(*), count(created_by), count(decided_by) from public.proposals "
        f"where business_id = '{a}' and source = 'file' and status = 'proposed'"
    ) == ["2|0|0"]


# --- T315: the job role's chat writes (owner, 2026-12-11, question 1) -----------------

# One insert per table the job role may write, for `%(business)s`. A's seeded
# conversation, contact and connection all have the business's own id (`seed_chat`), so
# every row names a parent that exists for A and, for B, one that exists for B.
CHAT_INSERTS: dict[str, str] = {
    "public.contacts": (
        "insert into public.contacts (business_id) values (%(business)s)"
    ),
    "public.contact_identities": (
        "insert into public.contact_identities (business_id, channel, "
        "provider_user_id, contact_id) values (%(business)s, 'whatsapp', "
        "'u' || gen_random_uuid(), "
        "%(business)s)"
    ),
    "public.conversations": (
        "insert into public.conversations (business_id, snapshot_id, channel, "
        "contact_id) values (%(business)s, %(business)s, 'whatsapp', %(business)s)"
    ),
    "public.channel_messages": (
        "insert into public.channel_messages (business_id, connection_id, contact_id, "
        "direction, provider_message_id, kind, provider_timestamp) values "
        "(%(business)s, %(business)s, %(business)s, 'inbound', "
        "'wamid.' || gen_random_uuid(), 'text', now())"
    ),
    "public.conversation_events": (
        "insert into public.conversation_events (business_id, conversation_id, seq, "
        "turn, kind, payload, message_key) values (%(business)s, %(business)s, 2, 2, "
        "'customer_message', cast('{}' as jsonb), gen_random_uuid())"
    ),
    "public.tool_invocations": (
        "insert into public.tool_invocations (business_id, conversation_id, turn, "
        "status, error_code) values (%(business)s, %(business)s, 1, 'refused', 'x')"
    ),
    "public.messages_taken": (
        "insert into public.messages_taken (business_id, conversation_id, "
        "customer_name, phone, message) values (%(business)s, %(business)s, 'Dana', "
        "'+972501234567', 'call me')"
    ),
    "public.handoffs": (
        "insert into public.handoffs (business_id, conversation_id, reason, summary) "
        "values (%(business)s, %(business)s, 'asked_for_person', 'wants a person')"
    ),
    # T324: the seeded chat's own contact (ADR-037); ignored where the column is not
    # on the database yet (`real`, until the merge window).
    "public.bookings": booking_sql(
        "%(business)s::uuid", "%(business)s::uuid", contact="%(business)s::uuid"
    ),
    "public.leads": (
        "insert into public.leads (business_id, conversation_id, customer_name, "
        "phone, note) values (%(business)s, %(business)s, 'Dana', '+972501234567', "
        "'wants a colour')"
    ),
}


def seed_chat(target: Target, business: uuid.UUID, owner: uuid.UUID) -> None:
    """A snapshot, a conversation, a contact, a connection, one inbound and one outbound
    message, all with the business's own id (or fixed ones)."""
    target.sql(
        "insert into public.snapshots (id, business_id, version, schema_version, "
        "document, content_hash, size_chars, published_by) values "
        f"('{business}', '{business}', 1, 1, cast('{{}}' as jsonb), repeat('a', 64), "
        f"2, '{owner}'); "
        "insert into public.contacts (id, business_id) values "
        f"('{business}', '{business}'); "
        "insert into public.conversations (id, business_id, snapshot_id, channel, "
        f"contact_id) values ('{business}', '{business}', '{business}', 'whatsapp', "
        f"'{business}'); "
        "insert into public.channel_connections (id, business_id, channel, provider, "
        f"provider_account_id) values ('{business}', '{business}', 'whatsapp', "
        f"'whatsapp_cloud', 'job-{business}'); "
        "insert into public.channel_messages (business_id, connection_id, contact_id, "
        "conversation_id, direction, kind, turn, part, delivery_status) values "
        f"('{business}', '{business}', '{business}', '{business}', 'outbound', 'text', "
        "1, 1, 'pending')"
    )


def test_the_job_roles_chat_writes_stay_inside_its_business(
    target: Target, auth_users: AuthUsers, job_principal: JobPrincipal
) -> None:
    """Each grant of T315 in its granted branch: the job for A inserts A's rows, B's
    business is refused by `with check`, nothing is changed or removed but the columns
    the owner named, and no one else's row is reachable."""
    if not channels_applied(target):
        pytest.skip(f"T315's tables are not on the {target.name} ({DECLARED_ABSENT})")
    user_a, user_b = auth_users
    a, b = seed(target, Seed(user_a.id, "A"), Seed(user_b.id, "B"))
    seed_chat(target, a, user_a.id)
    seed_chat(target, b, user_b.id)

    def job(sql: str, **params: Any) -> tuple[list[tuple[Any, ...]], str | None]:
        return run_as_job(connection, job_principal, a, sql, params)

    with login_connection(target.database, job_principal) as connection:
        for table, insert in CHAT_INSERTS.items():
            assert job(insert, business=a) == ([], None), table
            assert job(insert, business=b) == ([], "42501"), table
            assert job(f"delete from {table}") == ([], "42501"), table
            # Reading: A's rows only (the matrix has the positive control per table).
            rows, refused = job(f"select business_id from {table}")
            assert refused is None and {r[0] for r in rows} <= {a}, table
        for table in (
            "public.channel_connections",
            "public.snapshots",
            "public.active_snapshots",
        ):
            rows, refused = job(f"select business_id from {table}")
            assert refused is None and {r[0] for r in rows} <= {a}, table
            assert job(f"delete from {table}") == ([], "42501"), table
            assert job(f"update {table} set business_id = business_id") == (
                [],
                "42501",
            ), table
        assert job("select business_id from public.channel_connections")[0] == [(a,)]
        # A connection is never made by a job (T381 lets it mark one, below).
        assert job(
            "insert into public.channel_connections (business_id, channel, provider, "
            "provider_account_id) values (%(business)s, 'whatsapp', 'p', 'x1')",
            business=a,
        ) == ([], "42501")
        # The four columns of a sent message, and the two of a contact; no others.
        sent = (
            "update public.channel_messages set provider_message_id = 'wamid.sent', "
            "delivery_status = 'sent', delivery_status_at = now(), "
            "delivery_error_code = null where direction = 'outbound'"
        )
        assert job(f"{sent} and business_id = %(a)s returning business_id", a=a) == (
            [(a,)],
            None,
        )
        assert job(f"{sent} and business_id = %(b)s returning business_id", b=b) == (
            [],
            None,
        )  # B's row matches nothing under A's policy
        for column in (
            "kind",
            "direction",
            "turn",
            "part",
            "business_id",
            "contact_id",
            "conversation_id",
            "received_at",
        ):
            assert job(f"update public.channel_messages set {column} = {column}") == (
                [],
                "42501",
            ), column
        phone = (
            "update public.contacts set phone = '+972501234567', phone_verified = true"
        )
        assert job(f"{phone} where business_id = %(a)s returning business_id", a=a) == (
            [(a,)],
            None,
        )
        assert job(f"{phone} where business_id = %(b)s returning business_id", b=b) == (
            [],
            None,
        )
        for column in ("business_id", "created_at", "id"):
            assert job(f"update public.contacts set {column} = {column}") == (
                [],
                "42501",
            ), column
        # A row cannot be handed to B by an UPDATE either.
        assert job(
            "update public.contacts set phone = '+972501234568' "
            "where business_id = %(a)s",
            a=a,
        ) == ([], None)
    # What the job wrote and committed carries no person: it commits nothing here, and
    # the conversation's `started_by` default is spelled with `pg_catalog` names.
    assert target.sql(
        "select pg_get_expr(d.adbin, d.adrelid) not like '%auth.uid%' "
        "from pg_attrdef d join pg_attribute a on a.attrelid = d.adrelid "
        "and a.attnum = d.adnum where d.adrelid = 'public.conversations'::regclass "
        "and a.attname = 'started_by'"
    ) == ["t"]


# --- T324: a booking's contact is its chat's own (ADR-037 decision 1) ---------------


def test_a_job_of_a_books_only_for_its_chats_own_contact(
    target: Target, auth_users: AuthUsers, job_principal: JobPrincipal
) -> None:
    """Criterion 1, attacked from A's job transaction (where `create_booking` runs for a
    WhatsApp chat): a booking in A's chat naming B's contact, another contact of A or a
    contact nobody has is refused by the foreign keys, though the row is A's and passes
    A's policy; the chat's own contact is taken. Nothing of B moves."""
    if not channels_applied(target) or not t324_applied(target.database):
        pytest.skip(f"{T324_ABSENT} on the {target.name} ({DECLARED_ABSENT})")
    user_a, user_b = auth_users
    a, b = seed(target, Seed(user_a.id, "A"), Seed(user_b.id, "B"))
    seed_chat(target, a, user_a.id)
    seed_chat(target, b, user_b.id)
    (sibling,) = target.sql(
        f"insert into public.contacts (business_id) values ('{a}') returning id"
    )
    target.sql(booking_sql(f"'{b}'::uuid", f"'{b}'::uuid", contact=f"'{b}'::uuid"))
    of_b = f"select md5(t::text) from public.bookings t where business_id = '{b}'"
    before = target.sql(of_b)
    assert len(before) == 1

    def book(contact: str) -> tuple[list[tuple[Any, ...]], str | None]:
        return run_as_job(
            connection,
            job_principal,
            a,
            booking_sql("%(a)s::uuid", "%(a)s::uuid", contact=contact)
            + " returning contact_id",
            {"a": a, "b": b, "sibling": sibling},
        )

    with login_connection(target.database, job_principal) as connection:
        assert book("%(a)s::uuid") == ([(a,)], None)
        for contact in ("%(b)s::uuid", "%(sibling)s::uuid", "gen_random_uuid()"):
            assert book(contact) == ([], FOREIGN_KEY), contact
    assert target.sql(of_b) == before


def test_a_job_of_a_reads_only_its_chats_own_contacts_earlier_bookings(
    target: Target, auth_users: AuthUsers, job_principal: JobPrincipal
) -> None:
    """Criterion 6 (ADR-037 decision 2), attacked from A's job transaction, where the
    turn reads: the statement the core runs (`UPCOMING_SQL`; `HERE_SQL` for a turn in
    our own diary, T354, which adds the chat's own ones) finds A's contact's booking
    from its other chat, and nothing with B's contact, B's chat, or another contact of
    A that is not the chat's own; it writes nothing, and nothing of B moves."""
    if not channels_applied(target) or not t324_applied(target.database):
        pytest.skip(f"{T324_ABSENT} on the {target.name} ({DECLARED_ABSENT})")
    user_a, user_b = auth_users
    a, b = seed(target, Seed(user_a.id, "A"), Seed(user_b.id, "B"))
    seed_chat(target, a, user_a.id)
    seed_chat(target, b, user_b.id)

    def earlier_chat(business: uuid.UUID, contact: str) -> str:
        """Another WhatsApp chat of `contact`, with one booking of it in that chat."""
        (chat,) = target.sql(
            "insert into public.conversations (business_id, snapshot_id, channel, "
            f"contact_id) values ('{business}', '{business}', 'whatsapp', "
            f"'{contact}') returning id"
        )
        target.sql(
            booking_sql(
                f"'{business}'::uuid", f"'{chat}'::uuid", contact=f"'{contact}'"
            )
        )
        return chat

    (sibling,) = target.sql(
        f"insert into public.contacts (business_id) values ('{a}') returning id"
    )
    earlier_chat(a, str(a))
    earlier_chat(a, sibling)
    earlier_chat(b, str(b))
    of_b = f"select md5(t::text) from public.bookings t where business_id = '{b}'"
    before = target.sql(of_b)

    def read(
        conversation: Any, contact: Any, sql: str = contact_bookings.UPCOMING_SQL
    ) -> tuple[list[tuple[Any, ...]], str | None]:
        return run_as_job(
            connection,
            job_principal,
            a,
            sql,
            {
                "business": a,
                "conversation": conversation,
                "contact": contact,
                "now": datetime(2027, 1, 1, tzinfo=UTC),
                "limit": 6,
            },
        )

    with login_connection(target.database, job_principal) as connection:
        found, refused = read(a, a)  # the chat's own contact: its other chat's booking
        assert refused is None and [r[4] for r in found] == ["Dana"]
        here, refused = read(a, a, contact_bookings.HERE_SQL)
        assert refused is None and {r[4] for r in here} == {"Dana"}
        for conversation, contact in ((a, b), (b, b), (a, sibling)):
            for sql in (contact_bookings.UPCOMING_SQL, contact_bookings.HERE_SQL):
                assert read(conversation, contact, sql) == ([], None), (
                    conversation,
                    contact,
                )
    assert target.sql(of_b) == before
    # The read moved nothing of A's either: its two bookings, as seeded.
    assert target.sql(
        f"select count(*) from public.bookings where business_id = '{a}'"
    ) == ["2"]


# --- T303: the job role and the calendar connection (owner, 2026-12-11, question 4) ---


def integrations_applied(target: Target) -> bool:
    """T303's tables and grants are on this database (not yet on `real` before the merge
    window)."""
    return target.sql("select to_regclass('public.integrations') is not null") == ["t"]


def seed_calendar(target: Target, business: uuid.UUID, owner: uuid.UUID) -> None:
    """A connection, its sealed secret (made-up bytes), a connect attempt and a settled
    claim, all with the business's own id where an id is needed."""
    target.sql(
        "insert into public.integrations (id, business_id, provider, scopes, "
        f"connected_by) values ('{business}', '{business}', 'google_calendar', "
        f"array['openid'], '{owner}'); "
        "insert into public.integration_credentials (business_id, integration_id, "
        f"purpose, key_id, nonce, ciphertext) values ('{business}', '{business}', "
        "'google_calendar.refresh_token', 'k1', decode(repeat('00', 12), 'hex'), "
        "decode(repeat('ab', 32), 'hex')); "
        "insert into public.integration_connect_attempts (business_id, provider, "
        "user_id, state_hash, verifier_key_id, verifier_nonce, verifier_ciphertext, "
        f"return_locale, expires_at) values ('{business}', 'google_calendar', "
        f"'{owner}', decode(md5('{business}') || md5('{owner}'), 'hex'), 'k1', "
        "decode(repeat('00', 12), 'hex'), decode(repeat('ab', 32), 'hex'), 'he', "
        "now() + interval '10 minutes'); "
        "insert into public.booking_claims (id, business_id, booking_key, starts_at, "
        f"ends_at) values ('{business}', '{business}', 'create_booking:seed', "
        "'2027-03-02 08:00+00', '2027-03-02 08:30+00')"
    )


CLAIM_FOR = (
    "insert into public.booking_claims (business_id, booking_key, starts_at, ends_at) "
    "values (%(business)s, 'create_booking:' || gen_random_uuid(), "
    "'2027-03-04 08:00+00', '2027-03-04 08:30+00')"
)


def test_the_job_roles_calendar_writes_stay_inside_its_business(
    target: Target, auth_users: AuthUsers, job_principal: JobPrincipal
) -> None:
    """Each grant of T303 in its granted branch: the job for A reads A's connection and
    secret, marks A's connection (two columns only), takes A's claims (four columns)
    and settles them (three columns only); B's rows match nothing, B's business is
    refused by `with check`, nothing is deleted, and a connect attempt is never
    reachable."""
    if not integrations_applied(target):
        pytest.skip(f"T303's tables are not on the {target.name} ({DECLARED_ABSENT})")
    user_a, user_b = auth_users
    a, b = seed(target, Seed(user_a.id, "A"), Seed(user_b.id, "B"))
    seed_calendar(target, a, user_a.id)
    seed_calendar(target, b, user_b.id)
    tables = (
        "public.integrations",
        "public.integration_credentials",
        "public.integration_connect_attempts",
        "public.booking_claims",
    )
    before = [
        target.sql(
            f"select md5(t::text) from {table} t where business_id in ('{a}', '{b}') "
            "order by 1"
        )
        for table in tables
    ]

    def job(sql: str, **params: Any) -> tuple[list[tuple[Any, ...]], str | None]:
        return run_as_job(connection, job_principal, a, sql, params)

    with login_connection(target.database, job_principal) as connection:
        for table in ("public.integrations", "public.integration_credentials"):
            assert job(f"select business_id from {table}") == ([(a,)], None), table
            assert job(f"delete from {table}") == ([], "42501"), table
        assert job(
            "insert into public.integrations (business_id, provider, scopes, "
            "connected_by) values (%(business)s, 'other', array['x'], %(user)s)",
            business=a,
            user=user_a.id,
        ) == ([], "42501")
        assert job("update public.integration_credentials set key_id = key_id") == (
            [],
            "42501",
        )
        # The attempts hold a sealed verifier and are a person's act: nothing at all.
        assert job("select business_id from public.integration_connect_attempts") == (
            [],
            "42501",
        )
        # Marking the connection: its two columns, A's row only.
        mark = (
            "update public.integrations set status = 'needs_reconnect', "
            "updated_at = now() where business_id = %(id)s returning business_id"
        )
        assert job(mark, id=a) == ([(a,)], None)
        assert job(mark, id=b) == ([], None)  # B's row matches nothing under A's policy
        for column in (
            "business_id",
            "id",
            "provider",
            "scopes",
            "capabilities",
            "account_email",
            "connected_by",
            "connected_at",
            "created_at",
            # Review S3: the last check is the owner's "בדיקת חיבור", never the job's.
            "last_checked_at",
            "last_check_code",
        ):
            assert job(f"update public.integrations set {column} = {column}") == (
                [],
                "42501",
            ), column
        # The claims: A takes one; one naming B is refused by `with check`.
        assert job(CLAIM_FOR, business=a) == ([], None)
        assert job(CLAIM_FOR, business=b) == ([], "42501")
        # Four columns only: a job names no lease, no id and no outcome (review S1).
        for column, value in (
            ("lease_ends_at", "now() + interval '50 seconds'"),
            ("created_at", "now()"),
            ("id", "gen_random_uuid()"),
            ("outcome", "null"),
        ):
            named = CLAIM_FOR.replace("ends_at)", f"ends_at, {column})").replace(
                "'2027-03-04 08:30+00')", f"'2027-03-04 08:30+00', {value})"
            )
            assert job(named, business=a) == ([], "42501"), column
        if not claims_sweep_applied(target):
            assert job("delete from public.booking_claims") == ([], "42501")
        settle = (
            "update public.booking_claims set outcome = 'released', "
            "settled_at = now(), lease_ends_at = created_at where id = %(id)s "
            "returning business_id"
        )
        assert job(settle, id=a) == ([(a,)], None)
        assert job(settle, id=b) == ([], None)
        for column in (
            "business_id",
            "id",
            "booking_key",
            "starts_at",
            "ends_at",
            "created_at",
        ):
            assert job(f"update public.booking_claims set {column} = {column}") == (
                [],
                "42501",
            ), column
    # Every probe was rolled back: nothing of A's or B's changed.
    assert [
        target.sql(
            f"select md5(t::text) from {table} t where business_id in ('{a}', '{b}') "
            "order by 1"
        )
        for table in tables
    ] == before


def test_the_job_roles_claim_deletes_stay_inside_its_business(
    target: Target, auth_users: AuthUsers, job_principal: JobPrincipal
) -> None:
    """T331: the job for A deletes A's claims and no one else's (B's match nothing under
    A's policy, the same statement with no `where`), the owners and members of A and an
    anonymous caller still cannot delete a claim at all, and the lookup that names the
    businesses with claims to sweep is executable by the worker's login alone."""
    if not integrations_applied(target):
        pytest.skip(f"T303's tables are not on the {target.name} ({DECLARED_ABSENT})")
    if not claims_sweep_applied(target):
        pytest.skip(f"T331's migration is not on the {target.name} ({DECLARED_ABSENT})")
    user_a, user_b = auth_users
    a, b = seed(target, Seed(user_a.id, "A"), Seed(user_b.id, "B"))
    seed_calendar(target, a, user_a.id)
    seed_calendar(target, b, user_b.id)
    before = target.sql(
        "select md5(t::text) from public.booking_claims t "
        f"where business_id in ('{a}', '{b}') order by 1"
    )
    assert len(before) == 2
    # Nobody else holds DELETE on the claims; the lookup is the worker login's alone.
    names = job_principal.names
    for role in ("authenticated", "anon", names.api):
        assert target.sql(
            f"select has_table_privilege('{role}', 'public.booking_claims', 'DELETE')"
        ) == ["f"], role
    signature = "private.calendar_claims_due(integer, integer, integer)"
    held = {
        role: target.sql(
            f"select has_function_privilege('{role}', '{signature}', 'EXECUTE')"
        )
        for role in (names.worker, names.api, names.job, "authenticated", "anon")
    }
    assert held == {
        names.worker: ["t"],
        names.api: ["f"],
        names.job: ["f"],
        "authenticated": ["f"],
        "anon": ["f"],
    }

    def job(sql: str, **params: Any) -> tuple[list[tuple[Any, ...]], str | None]:
        return run_as_job(connection, job_principal, a, sql, params)

    with login_connection(target.database, job_principal) as connection:
        # A's delete of B's claim matches nothing; with no `where` only A's goes.
        gone = "delete from public.booking_claims where business_id = %(id)s "
        assert job(gone + "returning business_id", id=b) == ([], None)
        assert job(gone + "returning business_id", id=a) == ([(a,)], None)
        assert job("delete from public.booking_claims returning business_id") == (
            [(a,)],
            None,
        )
        # The lookup is refused to the job role itself (the worker's login runs it
        # before it becomes the job).
        assert job("select * from private.calendar_claims_due(600, 2592000, 10)") == (
            [],
            "42501",
        )
    # Every probe was rolled back.
    assert (
        target.sql(
            "select md5(t::text) from public.booking_claims t "
            f"where business_id in ('{a}', '{b}') order by 1"
        )
        == before
    )


# --- T318: the job role and a WhatsApp connection's sealed token (2026-12-17) ---


TOKEN_CALL = (
    "select key_id, nonce, ciphertext from private.job_channel_token("
    "%(business)s, %(connection)s, 'whatsapp.access_token')"
)


def test_the_job_role_reads_only_its_business_s_whatsapp_token_and_writes_nothing(
    target: Target, auth_users: AuthUsers, job_principal: JobPrincipal
) -> None:
    """The worker opens the token to send (ADR-033) through `private.job_channel_token`
    (T043, the owner's D7 of 2026-12-18): a job for A gets A's sealed row (key id,
    nonce, ciphertext and nothing else) and nothing for B's business or B's connection,
    for no business, or for a marker that is not this transaction's; the token table
    itself is closed to the job role for every verb (42501), and the function to every
    other role, the worker login and the API login included."""
    user_a, user_b = auth_users
    a, b = seed(target, Seed(user_a.id, "A"), Seed(user_b.id, "B"))
    for business in (a, b):
        target.sql(
            "insert into public.channel_connections (id, business_id, channel, "
            f"provider, provider_account_id) values ('{business}', '{business}', "
            f"'whatsapp', 'whatsapp_cloud', 'seed-{business}'); "
            "insert into public.channel_credentials (business_id, connection_id, "
            f"purpose, key_id, nonce, ciphertext) values ('{business}', '{business}', "
            "'whatsapp.access_token', 'k1', decode(repeat('00', 12), 'hex'), "
            "decode(repeat('ab', 32), 'hex'))"
        )
    before = target.sql(
        "select md5(t::text) from public.channel_credentials t "
        f"where business_id in ('{a}', '{b}') order by 1"
    )

    def job(sql: str, **params: Any) -> tuple[list[tuple[Any, ...]], str | None]:
        return run_as_job(connection, job_principal, a, sql, params)

    with login_connection(target.database, job_principal) as connection:
        # the function: the scope's own business, and exactly the ciphertext columns
        rows, error = job(TOKEN_CALL, business=a, connection=a)
        assert error is None
        assert [(k, bytes(n), bytes(c)) for k, n, c in rows] == [
            ("k1", bytes(12), bytes.fromhex("ab" * 32))
        ]
        assert job(TOKEN_CALL, business=b, connection=b) == ([], None)  # B's, A's scope
        assert job(TOKEN_CALL, business=a, connection=b) == ([], None)  # B's connection
        assert job(TOKEN_CALL, business=b, connection=a) == ([], None)
        # no business in the scope, and a marker that is not this transaction's
        assert run_as_job(
            connection,
            job_principal,
            None,
            TOKEN_CALL,
            {"business": a, "connection": a},
        ) == ([], None)
        assert run_as_job(
            connection,
            job_principal,
            a,
            TOKEN_CALL,
            {"business": a, "connection": a},
            marker="0",
        ) == ([], None)
        # the table itself: closed to the job role, every verb
        for statement in (
            "select business_id from public.channel_credentials",
            (
                "select business_id from public.channel_credentials "
                "where business_id = %(b)s"
            ),
            "select key_id from public.channel_credentials",
            (
                "insert into public.channel_credentials (business_id, connection_id, "
                "purpose, key_id, nonce, ciphertext) values (%(a)s, %(a)s, "
                "'whatsapp.other', 'k1', decode(repeat('00', 12), 'hex'), "
                "decode(repeat('ab', 32), 'hex'))"
            ),
            "update public.channel_credentials set key_id = key_id",
            "delete from public.channel_credentials",
            "update public.channel_connections set status = 'disabled'",
            "update public.channel_connections set verified_name = 'x'",
            "delete from public.channel_connections",
        ):
            assert job(statement, a=a, b=b) == ([], "42501"), statement
        # the function is the job role's alone: the login itself is refused
        assert (
            run_as_login(connection, TOKEN_CALL, {"business": a, "connection": a})
            == "42501"
        )
    with login_connection(target.database, job_principal, api=True) as connection:
        assert (
            run_as_login(connection, TOKEN_CALL, {"business": a, "connection": a})
            == "42501"
        )
    assert (
        target.sql(
            "select md5(t::text) from public.channel_credentials t "
            f"where business_id in ('{a}', '{b}') order by 1"
        )
        == before
    )


# --- T381: the job role marks its own business's connection ---------------------------


def test_the_job_roles_connection_mark_stays_inside_its_business(
    target: Target, auth_users: AuthUsers, job_principal: JobPrincipal
) -> None:
    """As the job for A: the two "last check" columns and `updated_at` of A's connection
    are written; B's matches no row; no other column of either, and a hand-over to B is
    refused (no privilege on the column)."""
    if not watch_applied(target):
        pytest.skip(f"T381's grant is not on the {target.name} ({DECLARED_ABSENT})")
    user_a, user_b = auth_users
    a, b = seed(target, Seed(user_a.id, "A"), Seed(user_b.id, "B"))
    seed_chat(target, a, user_a.id)
    seed_chat(target, b, user_b.id)

    def stored() -> list[str]:
        return target.sql(
            "select md5(t::text) from public.channel_connections t "
            f"where business_id in ('{a}', '{b}') order by 1"
        )

    before = stored()
    mark = (
        "update public.channel_connections set last_checked_at = now(), "
        "last_check_code = 'token_refused', updated_at = now() "
        "where business_id = %(id)s returning business_id"
    )
    with login_connection(target.database, job_principal) as connection:

        def job(sql: str, **params: Any) -> tuple[list[tuple[Any, ...]], str | None]:
            return run_as_job(connection, job_principal, a, sql, params)

        assert job(mark, id=a) == ([(a,)], None)
        assert job(mark, id=b) == ([], None)
        for column in (
            "status",
            "business_id",
            "provider",
            "provider_account_id",
            "verified_name",
            "display_phone_number",
        ):
            assert job(
                f"update public.channel_connections set {column} = {column}"
            ) == ([], "42501"), column
    assert stored() == before  # every probe is rolled back


# --- T306: the job role and a simulation's results (owner, 2026-12-14, question 4) ---


def seed_simulation(target: Target, business: uuid.UUID, owner: uuid.UUID) -> None:
    """A snapshot, a run on it and one result, with the business's own id where an id is
    needed."""
    target.sql(
        "insert into public.snapshots (id, business_id, schema_version, document, "
        f"content_hash, size_chars, published_by) values ('{business}', '{business}', "
        f"1, '{{}}'::jsonb, repeat('a', 64), 2, '{owner}'); "
        "insert into public.simulation_runs (id, business_id, snapshot_id, mode, "
        "scenario_count, generator_version, prompt_version, clock_at, started_by) "
        f"values ('{business}', '{business}', '{business}', 'text', 3, 'scenarios-v1', "
        f"'receptionist-v7', '2027-03-01 08:00+00', '{owner}'); "
        "insert into public.simulation_results (business_id, run_id, scenario_key, "
        f"ordinal, kind, passed, checks) values ('{business}', '{business}', 'seed', "
        "1, 'unknown', true, '[]'::jsonb)"
    )


RESULT_FOR = (
    "insert into public.simulation_results (business_id, run_id, scenario_key, "
    "ordinal, kind, passed, checks) values (%(business)s, %(run)s, %(key)s, 2, "
    "'unknown', true, '[]'::jsonb)"
)


def test_the_job_roles_simulation_writes_stay_inside_its_business(
    target: Target, auth_users: AuthUsers, job_principal: JobPrincipal
) -> None:
    """The job for A reads A's runs and results and writes a result for A's run; a
    result naming B's business (or B's run under A's business) is refused, a second
    result under the same key writes nothing twice, a run can be neither written nor
    changed, and nothing is updated or deleted."""
    if not simulation_applied(target):
        pytest.skip(f"T306's tables are not on the {target.name} ({DECLARED_ABSENT})")
    user_a, user_b = auth_users
    a, b = seed(target, Seed(user_a.id, "A"), Seed(user_b.id, "B"))
    seed_simulation(target, a, user_a.id)
    seed_simulation(target, b, user_b.id)
    tables = ("public.simulation_runs", "public.simulation_results")
    before = [
        target.sql(
            f"select md5(t::text) from {table} t where business_id in ('{a}', '{b}') "
            "order by 1"
        )
        for table in tables
    ]

    def job(sql: str, **params: Any) -> tuple[list[tuple[Any, ...]], str | None]:
        return run_as_job(connection, job_principal, a, sql, params)

    with login_connection(target.database, job_principal) as connection:
        for table in tables:
            assert job(f"select business_id from {table}") == ([(a,)], None), table
            assert job(f"delete from {table}") == ([], "42501"), table
            assert job(f"update {table} set created_at = created_at") == (
                [],
                "42501",
            ), table
        assert job(
            "insert into public.simulation_runs (business_id, snapshot_id, mode, "
            "scenario_count, generator_version, prompt_version, clock_at, started_by) "
            "values (%(business)s, %(business)s, 'text', 1, 'v', 'p', now(), %(user)s)",
            business=a,
            user=user_a.id,
        ) == ([], "42501")
        # A result for A's run in A's business; the seeded key again is refused by the
        # key, so a retried job writes nothing twice.
        assert job(RESULT_FOR, business=a, run=a, key="second") == ([], None)
        assert job(RESULT_FOR, business=a, run=a, key="seed") == ([], "23505")
        # B's business is refused by `with check`; B's run under A's business has no
        # such run (the run's foreign key sees only the real rows, and `a`'s run ids
        # differ from `b`'s).
        assert job(RESULT_FOR, business=b, run=b, key="third") == ([], "42501")
        assert job(RESULT_FOR, business=a, run=b, key="third") == ([], "23503")
    # Every probe was rolled back: nothing of A's or B's changed.
    assert [
        target.sql(
            f"select md5(t::text) from {table} t where business_id in ('{a}', '{b}') "
            "order by 1"
        )
        for table in tables
    ] == before


# --- T452: the job role and a business's subscription (the brief of 2026-12-16) -------

SEED_BILLING = (
    "insert into public.billing_subscriptions (id, business_id, status, cycle, "
    "anchor_date, catalog_version, trial_ends_at) values ('{b}', '{b}', 'trialing', "
    "'monthly', '2027-01-01', 1, '2027-01-15 00:00+00'); "
    "insert into public.billing_subscription_items (business_id, subscription_id, "
    "price_id, active_from) values ('{b}', '{b}', 'plan.placeholder.monthly.ils.v1', "
    "'2027-01-01'); insert into public.billing_accounts (business_id, legal_name) "
    "values ('{b}', 'Seed Ltd')"
)
BILLING_TABLES = (
    "public.billing_subscriptions",
    "public.billing_subscription_items",
)


def test_the_job_roles_billing_writes_stay_inside_its_business(
    target: Target, auth_users: AuthUsers, job_principal: JobPrincipal
) -> None:
    """The job for A reads A's subscription and items, starts and moves A's, only A's:
    a row naming B's business is refused, B's rows match 0 rows, only the status, the
    cancel time and `updated_at` of a subscription and `active_to` of an item move, a
    second live subscription is refused by the key, nothing is deleted and the owner's
    billing details are out of reach."""
    if target.sql("select to_regclass('public.billing_subscriptions') is not null") != [
        "t"
    ]:
        pytest.skip(f"T452's tables are not on the {target.name} ({DECLARED_ABSENT})")
    user_a, user_b = auth_users
    a, b = seed(target, Seed(user_a.id, "A"), Seed(user_b.id, "B"))
    for business in (a, b):
        target.sql(SEED_BILLING.format(b=business))
    all_tables = (*BILLING_TABLES, "public.billing_accounts")
    before = [
        target.sql(
            f"select md5(t::text) from {table} t where business_id in ('{a}', '{b}') "
            "order by 1"
        )
        for table in all_tables
    ]

    def job(sql: str, **params: Any) -> tuple[list[tuple[Any, ...]], str | None]:
        return run_as_job(connection, job_principal, a, sql, params)

    new_subscription = (
        "insert into public.billing_subscriptions (business_id, status, cycle, "
        "anchor_date, catalog_version, trial_ends_at) values (%(business)s, "
        "'trialing', 'monthly', '2027-02-01', 1, '2027-02-15 00:00+00')"
    )
    with login_connection(target.database, job_principal) as connection:
        for table in BILLING_TABLES:
            assert job(f"select business_id from {table}") == ([(a,)], None), table
            assert job(f"delete from {table}") == ([], "42501"), table
        # T457 lets the collection READ the buyer's details (the tax document); it still
        # writes none of them.
        assert job("select business_id from public.billing_accounts") == (
            [(a,)] if payments_applied(target) else [],
            None if payments_applied(target) else "42501",
        )
        assert job("update public.billing_accounts set legal_name = 'x'")[1] == "42501"
        assert job("delete from public.billing_accounts")[1] == "42501"
        # The granted branch: A's own status moves; B's row is not seen; the columns
        # that bound the price and the schedule never move.
        move = (
            "update public.billing_subscriptions set status = 'active', "
            "updated_at = now() where business_id = %(business)s returning id"
        )
        assert job(move, business=a) == ([(a,)], None)
        assert job(move, business=b) == ([], None)
        assert job(
            "update public.billing_subscriptions set business_id = %(b)s", b=b
        ) == ([], "42501")
        # T455: `next_close_at` is the one column the close adds to the three it moves.
        close_at = (
            "update public.billing_subscriptions "
            "set next_close_at = '2027-02-01 00:00+00' "
            "where business_id = %(business)s returning id"
        )
        assert job(close_at, business=a) == ([(a,)], None)
        assert job(close_at, business=b) == ([], None)
        # T457: `next_collect_at`, the same.
        if payments_applied(target):
            collect_at = close_at.replace("next_close_at", "next_collect_at")
            assert job(collect_at, business=a) == ([(a,)], None)
            assert job(collect_at, business=b) == ([], None)
        for column, value in (
            ("cycle", "'yearly'"),
            ("anchor_date", "'2028-01-01'"),
            ("catalog_version", "2"),
            ("trial_ends_at", "now()"),
            ("id", "gen_random_uuid()"),
        ):
            sql = f"update public.billing_subscriptions set {column} = {value}"
            assert job(sql) == ([], "42501"), column
        close = (
            "update public.billing_subscription_items set active_to = '2027-03-01', "
            "updated_at = now() where business_id = %(business)s "
            "returning subscription_id"
        )
        assert job(close, business=a) == ([(a,)], None)
        assert job(close, business=b) == ([], None)
        for column, value in (
            ("price_id", "'plan.placeholder.yearly.ils.v1'"),
            ("quantity", "5"),
            ("active_from", "'2027-01-02'"),
        ):
            sql = f"update public.billing_subscription_items set {column} = {value}"
            assert job(sql) == ([], "42501"), column
        # Inserts: B's business is refused by `with check`; A's second live
        # subscription by the unique key (the seed is live); a canceled one is not live.
        assert job(new_subscription, business=b) == ([], "42501")
        assert job(new_subscription, business=a) == ([], "23505")
        # T452 fix pass: a job inserts only a `trialing` subscription, and only through
        # the six named columns (no id, no timestamp), items through five.
        for status in ("active", "past_due", "suspended"):
            started = new_subscription.replace("'trialing'", f"'{status}'")
            assert job(started, business=a) == ([], "42501"), status
        canceled = (
            new_subscription.replace("'trialing'", "'canceled'")
            .replace("trial_ends_at)", "trial_ends_at, canceled_at)")
            .replace("00:00+00')", "00:00+00', now())")
        )
        assert job(canceled, business=a) == ([], "42501")
        for extra, value in (
            ("id", "gen_random_uuid()"),
            ("created_at", "now()"),
            ("updated_at", "now()"),
            ("canceled_at", "null"),
        ):
            sql = new_subscription.replace(
                "trial_ends_at)", f"trial_ends_at, {extra})"
            ).replace("00:00+00')", f"00:00+00', {value})")
            assert job(sql, business=a) == ([], "42501"), extra
        for extra, value in (
            ("id", "gen_random_uuid()"),
            ("created_at", "now()"),
            ("active_to", "null"),
        ):
            assert job(
                "insert into public.billing_subscription_items (business_id, "
                f"subscription_id, price_id, active_from, {extra}) values "
                "(%(business)s, %(business)s, "
                f"'addon.placeholder-booking.monthly.ils.v1', '2027-01-01', {value})",
                business=a,
            ) == ([], "42501"), extra
        assert job(
            "insert into public.billing_subscription_items (business_id, "
            "subscription_id, price_id, active_from) values (%(business)s, "
            "%(business)s, 'addon.placeholder-booking.monthly.ils.v1', '2027-01-01')",
            business=a,
        ) == ([], None)
        assert job(
            "insert into public.billing_subscription_items (business_id, "
            "subscription_id, price_id, active_from) values (%(b)s, %(b)s, "
            "'addon.placeholder-booking.monthly.ils.v1', '2027-01-01')",
            b=b,
        ) == ([], "42501")
    # Every probe was rolled back: nothing of A's or B's changed.
    assert [
        target.sql(
            f"select md5(t::text) from {table} t where business_id in ('{a}', '{b}') "
            "order by 1"
        )
        for table in all_tables
    ] == before


def test_the_job_role_cannot_reopen_or_change_a_canceled_subscription(
    target: Target, auth_users: AuthUsers, job_principal: JobPrincipal
) -> None:
    """`canceled` is final in the database too, not only in the edge table: the job's
    UPDATE policy sees no canceled row (T452 security review; no trigger, T6)."""
    if target.sql("select to_regclass('public.billing_subscriptions') is not null") != [
        "t"
    ]:
        pytest.skip(f"T452's tables are not on the {target.name} ({DECLARED_ABSENT})")
    (a,) = seed(target, Seed(auth_users[0].id, "A"))
    target.sql(SEED_BILLING.format(b=a))
    target.sql(
        "update public.billing_subscriptions set status = 'canceled', "
        f"canceled_at = now() where business_id = '{a}'"
    )
    before = target.sql("select md5(t::text) from public.billing_subscriptions t")
    with login_connection(target.database, job_principal) as connection:

        def job(sql: str) -> tuple[list[tuple[Any, ...]], str | None]:
            return run_as_job(connection, job_principal, a, sql, {})

        for status in ("active", "trialing", "past_due"):
            assert job(
                f"update public.billing_subscriptions set status = '{status}', "
                f"canceled_at = null where business_id = '{a}' returning id"
            ) == ([], None), status
        # Still readable, and a live one still moves (the other branch).
        assert job("select status from public.billing_subscriptions") == (
            [("canceled",)],
            None,
        )
    assert (
        target.sql("select md5(t::text) from public.billing_subscriptions t") == before
    )


# --- T453: the job role and the usage ledger (the brief of 2026-12-16) ----------------

USAGE_TABLE = "public.usage_events"
USAGE_ROW = (
    "insert into public.usage_events (business_id, metric, quantity, source_kind, "
    "source_id) values (%(business)s, 'receptionist.turn', 1, 'conversation_turn', "
    "%(source)s)"
)


def test_the_job_roles_usage_writes_stay_inside_its_business(
    target: Target, auth_users: AuthUsers, job_principal: JobPrincipal
) -> None:
    """The job for A appends A's usage rows through five named columns and nothing
    more: B's row is refused by `with check`, `recorded_at` is the database's clock, a
    repeated source is the key's, the job reads its own business's rows (T455) and
    updates or deletes none."""
    if target.sql(f"select to_regclass('{USAGE_TABLE}') is not null") != ["t"]:
        pytest.skip(f"T453's table is not on the {target.name} ({DECLARED_ABSENT})")
    user_a, user_b = auth_users
    a, b = seed(target, Seed(user_a.id, "A"), Seed(user_b.id, "B"))
    for business in (a, b):
        target.sql(
            "insert into public.usage_events (business_id, metric, quantity, "
            f"source_kind, source_id) values ('{business}', 'booking.confirmed', 1, "
            "'booking', 'seed')"
        )
    before = target.sql(f"select md5(t::text) from {USAGE_TABLE} t order by 1")

    def job(sql: str, **params: Any) -> tuple[list[tuple[Any, ...]], str | None]:
        return run_as_job(connection, job_principal, a, sql, params)

    with login_connection(target.database, job_principal) as connection:
        assert job(USAGE_ROW, business=a, source="x:1") == ([], None)
        # A's own business only: B's row is refused by `with check`.
        assert job(USAGE_ROW, business=b, source="x:1") == ([], "42501")
        # T455: the close reads the ledger, its own business's rows only (A's seed; each
        # probe is rolled back, so the row written above is gone).
        assert job(f"select business_id from {USAGE_TABLE}") == ([(a,)], None)
        # Nothing changes and nothing is removed, whatever the column.
        for sql in (
            f"update {USAGE_TABLE} set quantity = 5",
            f"update {USAGE_TABLE} set recorded_at = now()",
            f"delete from {USAGE_TABLE}",
            f"truncate {USAGE_TABLE}",
        ):
            assert job(sql)[1] == "42501", sql
        # The columns are named: the clock is the database's, not the job's.
        assert job(
            "insert into public.usage_events (business_id, metric, quantity, "
            "source_kind, source_id, recorded_at) values (%(business)s, "
            "'receptionist.turn', 1, 'conversation_turn', 'x:2', "
            "'2020-01-01 00:00+00')",
            business=a,
        ) == ([], "42501")
        # The key is the source: A's seeded row again is `23505`, or nothing with
        # `on conflict do nothing` (which needs no SELECT).
        again = (
            "insert into public.usage_events (business_id, metric, quantity, "
            "source_kind, source_id) values (%(business)s, 'booking.confirmed', 1, "
            "'booking', 'seed')"
        )
        assert job(again, business=a) == ([], "23505")
        assert job(again + " on conflict do nothing", business=a) == ([], None)
        # A bad shape is the table's check, whoever writes.
        for metric, quantity in (("Not A Code", 1), ("receptionist.turn", 0)):
            assert job(
                "insert into public.usage_events (business_id, metric, quantity, "
                "source_kind, source_id) values (%(business)s, %(metric)s, "
                "%(quantity)s, 'conversation_turn', 'x:3')",
                business=a,
                metric=metric,
                quantity=quantity,
            ) == ([], "23514"), (metric, quantity)
    # Every probe was rolled back: nothing of A's or B's changed.
    assert target.sql(f"select md5(t::text) from {USAGE_TABLE} t order by 1") == before


# --- T455: the job role, adjustments, statements and their lines (the go of 2026-12-16)
# ---

STATEMENT_TABLES = (
    "public.billing_adjustments",
    "public.billing_statements",
    "public.billing_statement_lines",
)
SEED_STATEMENT = (
    "insert into public.billing_adjustments (business_id, kind, amount_minor, "
    "currency, reason, source) values "
    "('{b}', 'credit', 500, 'ILS', 'seed', 'operator'); "
    "insert into public.billing_statements (id, business_id, subscription_id, "
    "period_number, period_first_day, period_end_day, period_days, period_start, "
    "period_end, catalog_version, currency, net_minor, vat_minor, gross_minor, "
    "vat_basis_points, carry_forward_minor, usage, fingerprint) values ('{b}', '{b}', "
    "'{b}', 0, '2027-01-01', '2027-02-01', 31, '2026-12-31 22:00+00', "
    "'2027-01-31 22:00+00', 1, 'ILS', 10000, 1800, 11800, 1800, 0, '{{}}', "
    "repeat('a', 64)); "
    "insert into public.billing_statement_lines (business_id, statement_id, position, "
    "kind, price_id, quantity, amount_minor, currency) values "
    "('{b}', '{b}', 1, 'base', "
    "'plan.placeholder.monthly.ils.v1', 1, 10000, 'ILS')"
)
NEW_ADJUSTMENT = (
    "insert into public.billing_adjustments (business_id, kind, amount_minor, "
    "currency, reason, source) values (%(business)s, 'credit', 100, 'ILS', 'x', "
    "'operator')"
)
NEW_STATEMENT = (
    "insert into public.billing_statements (business_id, subscription_id, "
    "period_number, period_first_day, period_end_day, period_days, period_start, "
    "period_end, catalog_version, currency, net_minor, vat_minor, gross_minor, "
    "vat_basis_points, carry_forward_minor, usage, fingerprint) values "
    "(%(business)s, %(business)s, 1, '2027-02-01', '2027-03-01', 28, "
    "'2027-01-31 22:00+00', '2027-02-28 22:00+00', 1, 'ILS', 0, 0, 0, 1800, 0, '{}', "
    "repeat('b', 64))"
)
NEW_LINE = (
    "insert into public.billing_statement_lines (business_id, statement_id, position, "
    "kind, price_id, quantity, amount_minor, currency) values (%(business)s, "
    "%(business)s, 2, 'base', 'plan.placeholder.monthly.ils.v1', 1, 100, 'ILS')"
)


def test_the_job_roles_statement_writes_stay_inside_its_business(
    target: Target, auth_users: AuthUsers, job_principal: JobPrincipal
) -> None:
    """The job for A reads A's adjustments, statements and lines and appends A's,
    through named columns, and nothing more: B's rows are not seen, a row naming B is
    refused by `with check`, nothing is updated or deleted, an id or a timestamp is not
    the job's to name, and the shapes the tables hold are their checks'."""
    if target.sql("select to_regclass('public.billing_statements') is not null") != [
        "t"
    ]:
        pytest.skip(f"T455's tables are not on the {target.name} ({DECLARED_ABSENT})")
    user_a, user_b = auth_users
    a, b = seed(target, Seed(user_a.id, "A"), Seed(user_b.id, "B"))
    for business in (a, b):
        target.sql(SEED_BILLING.format(b=business))
        target.sql(SEED_STATEMENT.format(b=business))
    before = [
        target.sql(
            f"select md5(t::text) from {table} t where business_id in ('{a}', '{b}') "
            "order by 1"
        )
        for table in STATEMENT_TABLES
    ]

    def job(sql: str, **params: Any) -> tuple[list[tuple[Any, ...]], str | None]:
        return run_as_job(connection, job_principal, a, sql, params)

    with login_connection(target.database, job_principal) as connection:
        for table in STATEMENT_TABLES:
            assert job(f"select business_id from {table}") == ([(a,)], None), table
            assert job(f"update {table} set business_id = business_id")[1] == "42501"
            assert job(f"delete from {table}")[1] == "42501", table
            assert job(f"truncate {table}")[1] == "42501", table
        # The granted branch: A's own rows are appended; B's business is refused by
        # `with check`, and an insert is not a read of B's rows.
        assert job(NEW_ADJUSTMENT, business=a) == ([], None)
        assert job(NEW_ADJUSTMENT, business=b) == ([], "42501")
        assert job(NEW_STATEMENT, business=a) == ([], None)
        assert job(NEW_STATEMENT, business=b) == ([], "42501")
        assert job(NEW_LINE, business=a) == ([], None)
        assert job(NEW_LINE, business=b) == ([], "42501")
        # The key of a period: the seeded one again is refused (a second run of a
        # close).
        assert (
            job(
                NEW_STATEMENT.replace("1, '2027-02-01'", "0, '2027-02-01'"), business=a
            )[1]
            == "23505"
        )
        # An id and a timestamp are not the job's to name.
        for insert in (NEW_ADJUSTMENT, NEW_STATEMENT):
            for extra, value in (("id", "gen_random_uuid()"), ("created_at", "now()")):
                named = insert.replace(") values", f", {extra}) values", 1)
                named = named[: named.rindex(")")] + f", {value})"
                assert job(named, business=a) == ([], "42501"), (extra, insert[:50])
        # The checks of the tables, whoever writes: a percent with an amount, a credit
        # with no currency, a reason with a control character, a total that is not the
        # sum, a line of the wrong shape.
        assert job(
            "insert into public.billing_adjustments (business_id, kind, "
            "amount_minor, basis_points, reason, source) values (%(business)s, "
            "'percent', 5, 100, 'x', 'operator')",
            business=a,
        ) == ([], "23514")
        assert job(
            "insert into public.billing_adjustments (business_id, kind, "
            "amount_minor, reason, source) values (%(business)s, 'credit', 5, 'x', "
            "'operator')",
            business=a,
        ) == ([], "23514")
        assert job(NEW_ADJUSTMENT.replace("'x'", "E'a\\nb'"), business=a) == (
            [],
            "23514",
        )
        assert (
            job(NEW_STATEMENT.replace("0, 0, 0, 1800", "0, 5, 0, 1800"), business=a)[1]
            == "23514"
        )
        assert job(NEW_LINE.replace("'base'", "'adjustment'"), business=a) == (
            [],
            "23514",
        )
    # Every probe was rolled back: nothing of A's or B's changed.
    assert [
        target.sql(
            f"select md5(t::text) from {table} t where business_id in ('{a}', '{b}') "
            "order by 1"
        )
        for table in STATEMENT_TABLES
    ] == before


# --- T457: the job role, the card on file and the charges (the go of 2026-12-16)
# ---------

PAYMENT_TABLES = ("public.billing_payment_methods", "public.billing_charges")
SEED_PAYMENTS = (
    "insert into public.billing_payment_methods (id, business_id, provider, key_id, "
    "nonce, ciphertext, last_four, expiry_month, expiry_year) values ('{b}', '{b}', "
    "'fake', 'k1', decode('000000000000000000000000', 'hex'), "
    "decode('00000000000000000000000000000000000000', 'hex'), '4242', 12, 2030); "
    # attempt 1 is settled (declined): final. Attempt 2 is pending: it can be settled.
    "insert into public.billing_charges (business_id, statement_id, attempt, "
    "idempotency_key, payment_method_id, amount_minor, currency, status, reason, "
    "settled_at) values ('{b}', '{b}', 1, '{b}:1', '{b}', 11800, 'ILS', 'failed', "
    "'declined', now()); "
    "insert into public.billing_charges (business_id, statement_id, attempt, "
    "idempotency_key, payment_method_id, amount_minor, currency, status) values "
    "('{b}', '{b}', 2, '{b}:2', '{b}', 11800, 'ILS', 'pending')"
)
NEW_METHOD = (
    "insert into public.billing_payment_methods (business_id, provider, key_id, nonce, "
    "ciphertext, last_four, expiry_month, expiry_year) values (%(business)s, 'fake', "
    "'k2', decode('000000000000000000000000', 'hex'), "
    "decode('00000000000000000000000000000000000000', 'hex'), '1111', 1, 2031)"
)
NEW_CHARGE = (
    "insert into public.billing_charges (business_id, statement_id, attempt, "
    "idempotency_key, amount_minor, currency) values (%(business)s, %(business)s, 3, "
    "concat(cast(%(business)s as text), chr(58), '3'), 11800, 'ILS')"
)


def test_the_job_roles_payment_writes_stay_inside_its_business(
    target: Target, auth_users: AuthUsers, job_principal: JobPrincipal
) -> None:
    """The job for A reads A's card and charges, keeps A's card (one active, a replaced
    one
    never revived) and A's charges (written `pending` or `failed`, a `pending` or
    `unknown`
    one settled, a settled one never changed), through named columns, and nothing more:
    B's rows are not seen, a row naming B is refused by `with check`, the key of a
    charge
    can only be the statement and the attempt, nothing is deleted."""
    if not payments_applied(target):
        pytest.skip(f"T457's tables are not on the {target.name} ({DECLARED_ABSENT})")
    user_a, user_b = auth_users
    a, b = seed(target, Seed(user_a.id, "A"), Seed(user_b.id, "B"))
    for business in (a, b):
        target.sql(SEED_BILLING.format(b=business))
        target.sql(SEED_STATEMENT.format(b=business))
        target.sql(SEED_PAYMENTS.format(b=business))
    before = [
        target.sql(
            f"select md5(t::text) from {table} t where business_id in ('{a}', '{b}') "
            "order by 1"
        )
        for table in PAYMENT_TABLES
    ]

    def job(sql: str, **params: Any) -> tuple[list[tuple[Any, ...]], str | None]:
        return run_as_job(connection, job_principal, a, sql, params)

    with login_connection(target.database, job_principal) as connection:
        for table in PAYMENT_TABLES:
            rows = job(f"select business_id from {table}")
            assert rows[1] is None and {r[0] for r in rows[0]} == {a}, table
            assert job(f"delete from {table}")[1] == "42501", table
            assert job(f"truncate {table}")[1] == "42501", table
        # The card. A second ACTIVE card is the unique key's refusal; B's business is
        # refused by `with check`; a `replaced` card cannot be inserted.
        assert job(NEW_METHOD, business=a) == ([], "23505")
        assert job(NEW_METHOD, business=b) == ([], "42501")
        replaced_insert = NEW_METHOD.replace(
            "expiry_year) values", "expiry_year, status) values"
        ).replace("2031)", "2031, 'replaced')")
        assert job(replaced_insert, business=a)[1] == "42501"
        # Replace it: the active one of A becomes `replaced`, B's is not seen, and it
        # never
        # goes back (the policy's check), nor changes in any other column.
        replace = (
            "update public.billing_payment_methods set status = 'replaced', "
            "replaced_at = now() where business_id = %(business)s returning id"
        )
        assert job(
            replace.replace("= now()", "= now() - interval '1 second'"), business=a
        ) == ([(a,)], None)
        assert job(replace, business=b) == ([], None)
        for sql in (
            (
                "update public.billing_payment_methods set status = 'active', "
                "replaced_at = null"
            ),
            "update public.billing_payment_methods set ciphertext = ciphertext",
            "update public.billing_payment_methods set last_four = '0000'",
            "update public.billing_payment_methods set business_id = business_id",
        ):
            assert job(sql)[1] == "42501", sql
        # An id may be named (the sealing binds to it: the privilege passes, the one
        # active
        # card is what refuses), a timestamp may not.
        named_id = NEW_METHOD.replace("(business_id,", "(id, business_id,").replace(
            "values (%(business)s", "values (gen_random_uuid(), %(business)s"
        )
        assert job(named_id, business=a) == ([], "23505")
        stamped = NEW_METHOD.replace(
            "expiry_year) values", "expiry_year, created_at) values"
        ).replace("2031)", "2031, now())")
        assert job(stamped, business=a)[1] == "42501"
        # The charges. A pending row is written for A's statement; B's business is
        # refused; a settled one cannot be inserted; the key is the statement and the
        # attempt and nothing else (a check, whoever writes).
        assert job(NEW_CHARGE, business=a) == ([], None)
        assert job(NEW_CHARGE, business=b) == ([], "42501")
        assert job(
            NEW_CHARGE.replace(", 3,", ", 2,").replace("'3'", "'2'"), business=a
        ) == ([], "23505")  # the attempt is taken
        for status in ("succeeded", "unknown"):
            settled = (
                NEW_CHARGE.replace("currency) values", "currency, status) values")
                .replace("'ILS')", f"'ILS', '{status}')")
                .replace(", 3,", ", 4,")
            )
            assert job(settled, business=a)[1] == "42501", status
        wrong_key = NEW_CHARGE.replace(", 3,", ", 4,")  # attempt 4 with the key of 3
        assert job(wrong_key, business=a) == ([], "23514")
        failed = (
            "insert into public.billing_charges (business_id, statement_id, attempt, "
            "idempotency_key, amount_minor, currency, status, reason) values "
            "(%(business)s, %(business)s, 5, concat(cast(%(business)s as text), "
            "chr(58), '5'), 11800, 'ILS', 'failed', 'no_payment_method')"
        )
        assert job(failed, business=a) == ([], None)
        assert (
            job(failed.replace(", 5,", ", 11,").replace("'5'", "'11'"), business=a)[1]
            == "23514"
        )
        # An id and a timestamp are not the job's to name.
        for extra, value in (("id", "gen_random_uuid()"), ("created_at", "now()")):
            named = NEW_CHARGE.replace(") values", f", {extra}) values", 1)
            named = named[: named.rindex(")")] + f", {value})"
            assert job(named, business=a)[1] == "42501", extra
        # Settling. A's pending attempt 2 is settled once: the answer, the document, the
        # time. B's is not seen. The settled one never changes again, and the columns
        # that
        # bound the charge never move.
        settle = (
            "update public.billing_charges set status = 'succeeded', "
            "provider_reference = 'p', document_number = 'd', settled_at = now() "
            "where business_id = %(business)s and attempt = 2 returning attempt"
        )
        assert job(settle, business=b) == ([], None)
        assert job(settle, business=a) == ([(2,)], None)
        assert job(
            "update public.billing_charges set status = 'succeeded' "
            "where business_id = %(business)s and attempt = 1",
            business=a,
        ) == ([], None)  # declined is final too
        for column, value in (
            ("amount_minor", "1"),
            ("attempt", "9"),
            ("statement_id", "gen_random_uuid()"),
            ("idempotency_key", "'x'"),
            ("payment_method_id", "null"),
            ("currency", "'USD'"),
            ("business_id", "business_id"),
        ):
            sql = f"update public.billing_charges set {column} = {value}"
            assert job(sql)[1] == "42501", column
        # A pending row's lookups: the columns the job may move.
        assert job(
            "update public.billing_charges set status = 'unknown', lookups = 1, "
            "next_lookup_at = now() where business_id = %(business)s and attempt = 2 "
            "returning attempt",
            business=a,
        ) == ([(2,)], None)
        # The shape of a status, whoever writes: a paid row with no document.
        assert (
            job(
                "update public.billing_charges set status = 'succeeded', "
                "provider_reference = 'p', settled_at = now() "
                "where business_id = %(business)s and attempt = 2",
                business=a,
            )[1]
            == "23514"
        )
    # Every probe was rolled back: nothing of A's or B's changed.
    assert [
        target.sql(
            f"select md5(t::text) from {table} t where business_id in ('{a}', '{b}') "
            "order by 1"
        )
        for table in PAYMENT_TABLES
    ] == before


# --- T352: the job role and our diary (the owner's "yes" of 2026-12-30) -------------

DIARY_TABLES = (
    "public.diary_settings",
    "public.diary_staff",
    "public.diary_staff_services",
    "public.diary_staff_hours",
    "public.diary_time_off",
    "public.diary_appointments",
)
# A person whose id is the business's own, with one row in every table around her.
SEED_DIARY = (
    "insert into public.diary_settings (business_id, mode) values ('{b}', 'own'); "
    "insert into public.diary_staff (id, business_id, name) "
    "values ('{b}', '{b}', 'Noa'); "
    "insert into public.diary_staff_services (business_id, staff_id, service_id) "
    "values ('{b}', '{b}', '{b}'); "
    "insert into public.diary_staff_hours (business_id, staff_id, weekday, starts_at, "
    "ends_at) values ('{b}', '{b}', 1, '09:00', '17:00'); "
    "insert into public.diary_time_off (business_id, starts_at, ends_at) values "
    "('{b}', '2027-01-20 08:00+00', '2027-01-20 09:00+00'); "
    "insert into public.diary_appointments (business_id, staff_id, service_id, "
    "service_name, starts_at, ends_at, customer_name, phone, request_key) values "
    "('{b}', '{b}', '{b}', 'S', '2027-01-12 08:00+00', '2027-01-12 09:00+00', 'N', "
    "'+972509999999', gen_random_uuid())"
)
JOB_APPOINTMENT_COLUMNS = (
    "business_id, staff_id, service_id, service_name, starts_at, ends_at, "
    "customer_name, phone, request_key, answers"
)
JOB_APPOINTMENT_VALUES = (
    "%(business)s, %(business)s, %(business)s, 'S', '2027-01-13 08:00+00', "
    "'2027-01-13 09:00+00', 'N', '+972509999999', gen_random_uuid(), "
    """'[{{"question": "q", "answer": null}}]'"""
)


DIARY_SETTINGS_ROW = (
    "insert into public.diary_settings (business_id) values (%(business)s)"
)
DIARY_STAFF_ROW = (
    "insert into public.diary_staff (business_id, name) values (%(business)s, 'x')"
)
DIARY_TIME_OFF_ROW = (
    "insert into public.diary_time_off (business_id, starts_at, ends_at) "
    "values (%(business)s, '2027-02-01 08:00+00', '2027-02-01 09:00+00')"
)


def job_appointment(column: str = "", value: str = "") -> str:
    """The job's insert, naming one more column when given."""
    columns = (
        f"{JOB_APPOINTMENT_COLUMNS}, {column}" if column else (JOB_APPOINTMENT_COLUMNS)
    )
    values = JOB_APPOINTMENT_VALUES.format()
    return (
        f"insert into public.diary_appointments ({columns}) values "
        f"({values}{', ' + value if column else ''})"
    )


def test_the_job_roles_diary_writes_stay_inside_its_business(
    target: Target, auth_users: AuthUsers, job_principal: JobPrincipal
) -> None:
    """The job for A reads A's diary and nothing of B's, adds A's appointments through
    named columns, and removes nothing. What it may change is the next test's."""
    if not diary_job_applied(target):
        pytest.skip(f"T352's grants are not on the {target.name} ({DECLARED_ABSENT})")
    user_a, user_b = auth_users
    a, b = seed(target, Seed(user_a.id, "A"), Seed(user_b.id, "B"))
    for business in (a, b):
        target.sql(SEED_DIARY.format(b=business))

    def stored() -> list[list[str]]:
        return [
            target.sql(f"select md5(t::text) from {table} t order by 1")
            for table in DIARY_TABLES
        ]

    before = stored()

    def job(sql: str, **params: Any) -> tuple[list[tuple[Any, ...]], str | None]:
        return run_as_job(connection, job_principal, a, sql, params)

    with login_connection(target.database, job_principal) as connection:
        for table in DIARY_TABLES:
            assert job(f"select distinct business_id from {table}") == (
                [(a,)],
                None,
            ), table
            assert job(f"delete from {table}") == ([], "42501"), table
            assert job(f"update {table} set business_id = business_id") == (
                [],
                "42501",
            ), table
        # The read-back of the insert, its own row only.
        assert job(job_appointment() + " returning business_id", business=a) == (
            [(a,)],
            None,
        )
        assert job(job_appointment(), business=b) == ([], "42501")
        for column, value in (
            ("status", "'booked'"),
            ("id", "gen_random_uuid()"),
            ("created_at", "now()"),
            ("updated_at", "now()"),
        ):
            assert job(job_appointment(column, value), business=a) == ([], "42501"), (
                column
            )
        for sql in (
            DIARY_SETTINGS_ROW,
            DIARY_STAFF_ROW,
            DIARY_TIME_OFF_ROW,
        ):
            assert job(sql, business=a) == ([], "42501"), sql
    # Every probe was rolled back: nothing of A's or B's changed.
    assert stored() == before


def test_the_job_changes_only_its_receptionist_s_future_appointments(
    target: Target, auth_users: AuthUsers, job_principal: JobPrincipal
) -> None:
    """T353, criterion 12. As the worker's role: the UPDATE works for its own business's
    future row the receptionist booked; it touches none that is the desk's, past,
    cancelled or another business's; another column, an unmarked change and DELETE are
    refused. A row's id is the business's own here, so each probe names one row."""
    if not diary_changes_applied(target):
        pytest.skip(f"T353's grants are not on the {target.name} ({DECLARED_ABSENT})")
    user_a, user_b = auth_users
    a, b = seed(target, Seed(user_a.id, "A"), Seed(user_b.id, "B"))
    rows: dict[str, uuid.UUID] = {}

    def add(business: Any, name: str, starts: str, ours: bool, status: str) -> None:
        rows[name] = uuid.uuid4()
        target.sql(
            "insert into public.diary_appointments (id, business_id, staff_id, "
            "service_id, service_name, starts_at, ends_at, customer_name, phone, "
            f"request_key, by_receptionist, status) values ('{rows[name]}', "
            f"'{business}', '{business}', '{business}', 'S', {starts}, "
            f"{starts} + interval '30 minutes', 'N', '+972509999999', "
            f"gen_random_uuid(), {str(ours).lower()}, '{status}')"
        )

    for business in (a, b):
        target.sql(SEED_DIARY.format(b=business))
    add(a, "mine", "now() + interval '400 days'", True, "booked")
    add(a, "desk", "now() + interval '401 days'", False, "booked")
    add(a, "past", "now() - interval '1 day'", True, "booked")
    add(a, "cancelled", "now() + interval '402 days'", True, "cancelled")
    add(b, "theirs", "now() + interval '400 days'", True, "booked")

    def stored() -> list[str]:
        return target.sql(
            "select md5(t::text) from public.diary_appointments t order by 1"
        )

    before = stored()
    move = (
        "update public.diary_appointments set staff_id = staff_id, "
        "starts_at = starts_at + interval '1 hour', "
        "ends_at = ends_at + interval '1 hour', "
        "customer_change = 'moved', updated_at = now() where id = %(id)s returning id"
    )
    cancel = (
        "update public.diary_appointments set status = 'cancelled', "
        "customer_change = 'cancelled', updated_at = now() "
        "where id = %(id)s returning id"
    )
    # Each of these leaves its own future row in a state the policy refuses.
    refused = {
        "unmarked": "starts_at = starts_at + interval '1 hour'",
        "cancelled unmarked": "status = 'cancelled'",
        "cancelled as moved": "status = 'cancelled', customer_change = 'moved'",
        "booked as cancelled": "customer_change = 'cancelled'",
        "not come": "status = 'no_show', customer_change = 'cancelled'",
        "into the past": "starts_at = now() - interval '2 hours', "
        "ends_at = now() - interval '1 hour', customer_change = 'moved'",
    }
    ungranted = (
        "business_id = business_id",
        "id = id",
        "by_receptionist = true",
        "customer_name = 'x'",
        "phone = '+972500000000'",
        "service_id = service_id",
        "service_name = 'x'",
        "answers = null",
        "request_key = request_key",
        "created_at = now()",
    )
    with login_connection(target.database, job_principal) as connection:

        def job(sql: str, name: str) -> tuple[list[tuple[Any, ...]], str | None]:
            return run_as_job(connection, job_principal, a, sql, {"id": rows[name]})

        for sql in (move, cancel):
            assert job(sql, "mine") == ([(rows["mine"],)], None), sql
            for name in ("desk", "past", "cancelled", "theirs"):
                assert job(sql, name) == ([], None), (name, sql)
        for why, assignments in refused.items():
            sql = (
                f"update public.diary_appointments set {assignments} "
                "where id = %(id)s returning id"
            )
            assert job(sql, "mine") == ([], "42501"), why
        for assignment in ungranted:
            sql = f"update public.diary_appointments set {assignment} where id = %(id)s"
            assert job(sql, "mine") == ([], "42501"), assignment
        assert job(
            "delete from public.diary_appointments where id = %(id)s", "mine"
        ) == ([], "42501")
    assert stored() == before
