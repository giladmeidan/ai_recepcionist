"""The window gates for T052's migration (it drops `rls_probe` and closes
`businesses.id`) and T010's (it creates `audit_events`).

The migration is applied to the shared database only by the orchestrator, in a window
right before the merge. Until then a `real` case that needs it SKIPS, and a skip is not
a pass: with `CI` or `REQUIRE_RLS_PROBE_DROPPED` set it FAILS instead, so a migration
that did not apply cannot hide behind a skip. One flag gates the whole migration, both
parts, because they apply in one file: a database that has one half and not the other is
itself a failure (`t052_state` fails the test, it never skips).

T010's gate is simpler: one new table, so one question: is `public.audit_events` there.
The same rule: until the window a `real` case that needs it SKIPS, and with `CI` or
`REQUIRE_AUDIT_SCHEMA` set it FAILS. Remove both once every database has the table (the
Outcome of T010 proposes T047 or T049)."""

import os

import pytest
from aibos_api.core.settings import load_settings

from tests.support.throwaway_db import psql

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


def job_role_required() -> bool:
    """True where an absent `aibos_job` is a failure, not a skip (and where the fixture
    refuses to stand in throwaway roles): CI, and the merge window
    (`REQUIRE_JOB_ROLE=1`)."""
    return flag_is_on("CI") or flag_is_on("REQUIRE_JOB_ROLE")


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


AUDIT_ABSENT = (
    "the T010 migration is not applied to this database (a skip is not a pass)"
)


def audit_schema_required() -> bool:
    """True where a missing `audit_events` is a failure, not a skip: CI, and the merge
    window (`REQUIRE_AUDIT_SCHEMA=1`)."""
    return flag_is_on("CI") or flag_is_on("REQUIRE_AUDIT_SCHEMA")


def require_audit_events(database: str) -> None:
    """Return when `public.audit_events` exists on `database`; otherwise skip, or fail
    where `audit_schema_required()`."""
    if psql(database, "select to_regclass('public.audit_events') is not null") == ["t"]:
        return
    if audit_schema_required():
        pytest.fail(AUDIT_ABSENT + " (CI or REQUIRE_AUDIT_SCHEMA is set)")
    pytest.skip(AUDIT_ABSENT)
