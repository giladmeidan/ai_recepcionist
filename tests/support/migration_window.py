"""The window gates for T052's migration (it drops `rls_probe` and closes
`businesses.id`) and T047's (the job role, its helper and policy, and the enqueue prefix
refusal).

The migration is applied to the shared database only by the orchestrator, in a window
right before the merge. Until then a `real` case that needs it SKIPS, and a skip is not
a pass: with `CI` or `REQUIRE_RLS_PROBE_DROPPED` set it FAILS instead, so a migration
that did not apply cannot hide behind a skip. One flag gates the whole migration, both
parts, because they apply in one file: a database that has one half and not the other is
itself a failure (`t052_state` fails the test, it never skips).

T047's gate (the job role, its helper and policy, the enqueue prefix refusal) asks four
questions of one database and fails on a partly applied one (`t047_state`). The same
rule: until the window a `real` case that needs it SKIPS, and with `CI` or
`REQUIRE_JOB_ROLE` set it FAILS. T010's gate (`audit_events`) was removed by T047: the
table has been on the shared database since 2026-11-29.

T043's gate (the worker login, its grants and the sealed-token function, the `kind`
limit of the job's proposal insert) is `t043_state`, the same rule once more: four
questions of one database, a partly applied one fails, an absent one skips before the
window and fails with `CI` or `REQUIRE_WORKER_LOGIN`."""

import os

import pytest
from aibos_api.core.settings import load_settings

from tests.support.throwaway_db import RoleNames, psql

T052_ABSENT = (
    "the T052 migration is not applied to this database (a skip is not a pass)"
)


def flag_is_on(name: str) -> bool:
    """T008's rule, moved here unchanged: only an empty value, `0` and `false` (any
    case) turn a flag off. Every other word turns it on, `no` and `off` included, so
    `REQUIRE_RLS_PROBE_DROPPED=no` is the strict setting. Pinned by a test."""
    return os.environ.get(name, "").strip().lower() not in ("", "0", "false")


def real_database() -> str:
    """The shared database the gated tests run on: the one the API's `DATABASE_URL`
    names."""
    return load_settings().engine_url.database or "postgres"


def t052_required() -> bool:
    """True where an unapplied T052 migration is a failure, not a skip: CI, and the
    merge window (`REQUIRE_RLS_PROBE_DROPPED=1`)."""
    return flag_is_on("CI") or flag_is_on("REQUIRE_RLS_PROBE_DROPPED")


def t052_state(database: str) -> str:
    """`applied` (`rls_probe` is gone and `authenticated` cannot insert
    `businesses.id`), `absent` (neither), read as `postgres`. Only one of the two fails
    the test."""
    gone, closed = psql(
        database,
        "select to_regnamespace('rls_probe') is null, "
        "case when to_regclass('public.businesses') is null then false "
        "else not has_column_privilege("
        "'authenticated', 'public.businesses', 'id', 'INSERT') end",
    )[0].split("|")
    if gone == closed == "t":
        return "applied"
    if gone == closed == "f":
        return "absent"
    pytest.fail(
        "the T052 migration is partly applied to this database: rls_probe gone="
        f"{gone}, businesses.id closed to authenticated={closed}. It applies in one "
        "transaction, so something else changed this database."
    )


def require_t052(database: str) -> None:
    """Return when T052's migration is applied to `database`; otherwise skip, or fail
    where `t052_required()`."""
    if t052_state(database) == "applied":
        return
    if t052_required():
        pytest.fail(T052_ABSENT + " (CI or REQUIRE_RLS_PROBE_DROPPED is set)")
    pytest.skip(T052_ABSENT)


# --- T047: the job role, the helper, the policy and the prefix refusal -------------

T047_ABSENT = (
    "the T047 migrations are not applied to this database (a skip is not a pass)"
)

# The four things T047's three migrations add to a database (the role file, the
# principal file, the T045 file), by what each makes. `t047_state` asks for all four.
_T047_PARTS = (
    ("the role", "exists (select from pg_roles where rolname = {role})"),
    ("the helper", "to_regprocedure('private.job_business_id()') is not null"),
    (
        "the policy",
        (
            "exists (select from pg_policies where schemaname = 'public' and "
            "tablename = 'businesses' and policyname = 'businesses_select_job')"
        ),
    ),
    (
        "the prefix refusal",
        (
            "coalesce((select pg_get_functiondef(p.oid) like '%procrastinat[e]%' "
            "from pg_proc p join pg_namespace n on n.oid = p.pronamespace "
            "where n.nspname = 'procrastinate' "
            "and p.proname = 'aibos_enqueue_v1'), false)"
        ),
    ),
)


def job_role_required() -> bool:
    """True where an absent `aibos_job` is a failure, not a skip (and where the fixture
    refuses to stand in throwaway roles): CI, and the merge window
    (`REQUIRE_JOB_ROLE=1`)."""
    return flag_is_on("CI") or flag_is_on("REQUIRE_JOB_ROLE")


def t047_state(database: str, job_role: str = "aibos_job") -> str:
    """`applied` (the job role, the helper, the policy and the prefix refusal are all
    there) or `absent` (none is), read as `postgres`. Anything else fails the test: the
    three files apply in order, so a database with only some of the four has been
    changed by something else, and it never skips."""
    query = ", ".join(
        sql.replace("{role}", "'" + job_role + "'") for _name, sql in _T047_PARTS
    )
    found = psql(database, f"select {query}")[0].split("|")
    if all(value == "t" for value in found):
        return "applied"
    if all(value == "f" for value in found):
        return "absent"
    shown = ", ".join(
        f"{name}={value}"
        for (name, _sql), value in zip(_T047_PARTS, found, strict=True)
    )
    pytest.fail(
        f"the T047 migrations are partly applied to this database: {shown}. Something "
        "else changed this database."
    )


def require_t047(database: str, job_role: str = "aibos_job") -> None:
    """Return when T047's migrations are applied to `database`; otherwise skip, or fail
    where `job_role_required()`. `job_role` is the role's name there (a throwaway
    database built in mode B has a throwaway name)."""
    if t047_state(database, job_role) == "applied":
        return
    if job_role_required():
        pytest.fail(T047_ABSENT + " (CI or REQUIRE_JOB_ROLE is set)")
    pytest.skip(T047_ABSENT)


# --- T206: the document tables, the job role's writes, a nullable audit actor -------

T206_ABSENT = (
    "the T206 migration is not applied to this database (a skip is not a pass)"
)


def t206_required() -> bool:
    """True where an unapplied T206 migration is a failure, not a pass or a skip: CI,
    and the merge window (`REQUIRE_T206=1`). Review Q4: without it a stack that lacks
    the migration would take every older shape, skip every matrix entry of the two
    tables and still be green."""
    return flag_is_on("CI") or flag_is_on("REQUIRE_T206")


def t206_applied(database: str) -> bool:
    """T206's migration (`knowledge_sources`, `documents`, the job role's first writes,
    the nullable audit actor, `proposals.note`) is on `database`. It applies in one
    transaction, so one table says it. Tests that pin a shape it changed (an audit
    column, a policy list) accept the older one where it is not applied: `real` until
    the merge window. Where `t206_required()`, an unapplied database FAILS the test."""
    applied = psql(
        database, "select to_regclass('public.knowledge_sources') is not null"
    ) == ["t"]
    if not applied and t206_required():
        pytest.fail(T206_ABSENT + " (CI or REQUIRE_T206 is set)")
    return applied


# --- T207: a website as a source, the job role's page and count writes --------------

T207_ABSENT = (
    "the T207 migration is not applied to this database (a skip is not a pass)"
)


def t207_required() -> bool:
    """True where an unapplied T207 migration is a failure, not a pass or a skip: CI,
    and the merge window (`REQUIRE_T207=1`), as T206's gate is (its review Q4)."""
    return flag_is_on("CI") or flag_is_on("REQUIRE_T207")


def t207_applied(database: str) -> bool:
    """T207's migration (`knowledge_sources.address`, `pages_not_read`,
    `suggested_kinds`, the job role's page inserts and count updates) is on `database`.
    It applies in one transaction, so one column says it. Tests that pin a shape it
    changed accept the older one where it is not applied: `real` until the merge window.
    Where `t207_required()`, an unapplied database FAILS the test."""
    applied = psql(
        database,
        "select exists (select from pg_attribute where "
        "attrelid = to_regclass('public.knowledge_sources') and attname = 'address' "
        "and not attisdropped)",
    ) == ["t"]
    if not applied and t207_required():
        pytest.fail(T207_ABSENT + " (CI or REQUIRE_T207 is set)")
    return applied


# --- T378: uploads straight to storage; the worker writes what it measured ----------

T378_ABSENT = (
    "the T378 migration is not applied to this database (a skip is not a pass)"
)


def t378_required() -> bool:
    """True where an unapplied T378 migration is a failure, not a pass or a skip: CI,
    and the merge window (`REQUIRE_T378=1`), as T207's gate is."""
    return flag_is_on("CI") or flag_is_on("REQUIRE_T378")


def t378_applied(database: str) -> bool:
    """T378's migration (the status `uploading`, the hash unique among live sources
    only, the job role's three more columns and `documents.page_number`, no upload
    policy on `storage.objects`) is on `database`. It applies in one transaction, so the
    index's predicate says it. Where `t378_required()`, an unapplied database FAILS the
    test."""
    applied = psql(
        database,
        "select exists (select from pg_index where indpred is not null and "
        "indexrelid = to_regclass('public.knowledge_sources_sha256_key'))",
    ) == ["t"]
    if not applied and t378_required():
        pytest.fail(T378_ABSENT + " (CI or REQUIRE_T378 is set)")
    return applied


# --- T315: the WhatsApp channel's tables, the job role's chat writes, the lookup -----

T315_ABSENT = (
    "the T315 migration is not applied to this database (a skip is not a pass)"
)


def t315_required() -> bool:
    """True where an unapplied T315 migration is a failure, not a pass or a skip: CI,
    and the merge window (`REQUIRE_T315=1`), as T206's and T207's gates are."""
    return flag_is_on("CI") or flag_is_on("REQUIRE_T315")


def t315_applied(database: str) -> bool:
    """T315's migration (`channel_connections` and the three tables with it, the job
    role's chat writes, `conversations.contact_id`, the lookup and its schema grant) is
    on `database`. It applies in one transaction, so one table says it. Tests that pin
    a shape it changed accept the older one where it is not applied: `real` until the
    merge window. Where `t315_required()`, an unapplied database FAILS the test."""
    applied = psql(
        database, "select to_regclass('public.channel_connections') is not null"
    ) == ["t"]
    if not applied and t315_required():
        pytest.fail(T315_ABSENT + " (CI or REQUIRE_T315 is set)")
    return applied


# --- T324: a booking's contact (`bookings.contact_id`), its keys and its index -------

T324_ABSENT = (
    "the T324 migration is not applied to this database (a skip is not a pass)"
)


def t324_required() -> bool:
    """True where an unapplied T324 migration is a failure, not a pass or a skip: CI,
    and the merge window (`REQUIRE_T324=1`), as T315's gate is."""
    return flag_is_on("CI") or flag_is_on("REQUIRE_T324")


def t324_applied(database: str) -> bool:
    """T324's migration (`bookings.contact_id`, its two foreign keys, the backfill and
    the index) is on `database`. It applies in one transaction, so one column says it.
    Tests that use the column skip where it is not applied: `real` until the merge
    window. Where `t324_required()`, an unapplied database FAILS the test."""
    applied = psql(
        database,
        "select exists (select from pg_attribute where "
        "attrelid = to_regclass('public.bookings') and attname = 'contact_id' "
        "and not attisdropped)",
    ) == ["t"]
    if not applied and t324_required():
        pytest.fail(T324_ABSENT + " (CI or REQUIRE_T324 is set)")
    return applied


# --- T379: the lane-aware enqueue functions and the job role's two EXECUTE ------------


def t379_applied(database: str) -> bool:
    """T379's two migrations are on `database`: the lane-aware enqueue functions exist.
    A test that pins the functions or a role's ACL accepts the older shape where they
    are not: `real` until the merge window. Under CI, or `REQUIRE_T379=1`, an unapplied
    database FAILS the test, as T206's gate does."""
    applied = psql(
        database,
        "select to_regprocedure('procrastinate.aibos_enqueue_v4(text, jsonb, text, "
        "integer, integer, text, double precision)') is not null",
    ) == ["t"]
    if not applied and (flag_is_on("CI") or flag_is_on("REQUIRE_T379")):
        pytest.fail(
            "the T379 migrations are not applied to this database (CI or REQUIRE_T379 "
            "is set)"
        )
    return applied


# --- T383: the table and the three functions of the shared limits ---------------------


def t383_applied(database: str) -> bool:
    """T383's migration (`private.limit_uses` and its three functions) is on
    `database`. It applies in one transaction, so the table says it. The self-check
    expects neither where it is not applied: `real` until the merge window. Under CI, or
    `REQUIRE_T383=1`, an unapplied database FAILS the test, as T379's gate does."""
    applied = psql(
        database, "select to_regclass('private.limit_uses') is not null"
    ) == ["t"]
    if not applied and (flag_is_on("CI") or flag_is_on("REQUIRE_T383")):
        pytest.fail(
            "the T383 migration is not applied to this database (CI or REQUIRE_T383 "
            "is set)"
        )
    return applied


# --- T043: the worker login, its grants, the sealed-token function, the kind limit ----

T043_ABSENT = (
    "the T043 migrations are not applied to this database (a skip is not a pass)"
)


def worker_login_required() -> bool:
    """True where an absent `aibos_worker` is a failure, not a skip (and where the
    fixture refuses to stand in throwaway roles): CI, and the merge window
    (`REQUIRE_WORKER_LOGIN=1`)."""
    return flag_is_on("CI") or flag_is_on("REQUIRE_WORKER_LOGIN")


def _t043_parts(names: RoleNames) -> tuple[tuple[str, str], ...]:
    def role(name: str) -> str:
        return f"(select oid from pg_roles where rolname = '{name}')"

    def member(group: str, who: str) -> str:
        return (
            "exists (select from pg_auth_members where "
            f"roleid = {role(group)} and member = {role(who)})"
        )

    return (
        ("the role", f"exists (select from pg_roles where rolname = '{names.worker}')"),
        (
            "the memberships",
            (
                f"({member(names.job, names.worker)} "
                f"and {member(names.queue, names.worker)} "
                f"and not {member(names.job, names.api)} "
                f"and not {member(names.queue, names.api)})"
            ),
        ),
        (
            "the sealed-token function",
            (
                "to_regprocedure('private.job_channel_token(uuid, uuid, text)') "
                "is not null"
            ),
        ),
        (
            "the kind limit",
            (
                "exists (select from pg_policies where schemaname = 'public' and "
                "tablename = 'proposals' and policyname = 'proposals_insert_job' and "
                "with_check like '%faq%')"
            ),
        ),
    )


def t043_state(database: str, names: RoleNames | None = None) -> str:
    """`applied` (the worker login with exactly its two memberships and the API login
    holding neither, the sealed-token function and the kind limit are all there) or
    `absent` (none is), read as `postgres`. Anything else fails the test: the three
    files apply in order, and the role and its memberships are cluster-wide, so a
    database with only some of the four has been changed by something else (a role made
    by another database's run, a partial application), and it never skips. `names` are
    the four roles' names on that database (a stand-in set in mode B)."""
    parts = _t043_parts(names or RoleNames())
    found = psql(database, "select " + ", ".join(sql for _name, sql in parts))[0]
    values = found.split("|")
    if all(value == "t" for value in values):
        return "applied"
    if all(value == "f" for value in values):
        return "absent"
    shown = ", ".join(
        f"{name}={value}" for (name, _sql), value in zip(parts, values, strict=True)
    )
    pytest.fail(
        f"the T043 migrations are partly applied to this database: {shown}. Something "
        "else changed this database or the cluster's roles."
    )


def require_t043(database: str, names: RoleNames | None = None) -> None:
    """Return when T043's migrations are applied to `database`; otherwise skip, or fail
    where `worker_login_required()`."""
    if t043_state(database, names) == "applied":
        return
    if worker_login_required():
        pytest.fail(T043_ABSENT + " (CI or REQUIRE_WORKER_LOGIN is set)")
    pytest.skip(T043_ABSENT)


def require_real_worker_role() -> None:
    """For a test that runs a script or a process which names the real roles
    (`aibos_job`, `WORKER_DATABASE_URL`): it runs only where `aibos_worker` exists on
    the cluster. Before the window it skips with the T043 text; under `CI` or
    `REQUIRE_WORKER_LOGIN` it fails. (A database built from stand-ins has no real role
    to name.)"""
    from tests.support.throwaway_db import roles_on_cluster  # cycle: lazy

    if roles_on_cluster(("aibos_worker",)):
        return
    if worker_login_required():
        pytest.fail(T043_ABSENT + " (CI or REQUIRE_WORKER_LOGIN is set)")
    pytest.skip(T043_ABSENT)


def t043_applied(database: str) -> bool:
    """T043's grants file is on `database` (the sealed-token function exists): the job
    role then reads no token table and holds one EXECUTE more. For the tests that pin
    the job role's ACL on a database that may be either side of the window; the whole
    gate (`t043_state`) fails a partly applied one."""
    return psql(
        database,
        "select to_regprocedure('private.job_channel_token(uuid, uuid, text)') "
        "is not null",
    ) == ["t"]
