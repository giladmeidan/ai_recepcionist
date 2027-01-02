"""The queue's schema, roles, grants and enqueue function (T019).

SHARED-DATABASE RULE. Roles are cluster-wide, and other branches run their tests on
this database while this file runs. So nothing here creates the real `aibos_queue`
role or the real `procrastinate` schema, or grants anything to the real `aibos_api`.
The cases run on throwaway objects: a queue role `t019q_<hex>`, a login `t019l_<hex>`
that plays `aibos_api`, and a schema `aibos_jobs_test_<run tag><24 hex>`, all installed
from the migrations' own SQL text with the names switched (`switch_names` in
`test_job_queue.py`) and dropped when the module ends, even on failure.

WINDOW TESTS. Cases parametrized `real` run the same checks against the real objects
(the migrations as applied by `supabase migration up`). They skip, with a reason,
while the real `procrastinate` schema is absent, unless `CI` or
`REQUIRE_QUEUE_SCHEMA=1` is set: then they FAIL, so a migration that did not apply
cannot hide behind a skip. A skip is not a pass: they are cleared in the window the
orchestrator grants right before merge, run with `REQUIRE_QUEUE_SCHEMA=1`. Those are
AC 7 (the real membership), AC 22 (the migrations are recorded once) and the real
halves of ACs 3, 4, 6, 8 and 10-12.

The queue tables hold every business's jobs, with no `business_id` column and no RLS.
They are protected by having no grants: `test_the_acl_allowlist` is the isolation proof.
"""

import ast
import hashlib
import importlib.metadata
import json
import os
import re
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import pytest
from aibos_api.core import db
from aibos_api.core.db import create_engine, create_session_factory, session_scope
from aibos_api.core.jobs.business import apply_job_business
from aibos_api.core.settings import Settings, load_settings
from aibos_api.modules.identity.service import UserContext, user_session_scope
from procrastinate.schema import SchemaManager
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine

from tests.integration.test_job_queue import (
    REPO_ROOT,
    VERBATIM_BEGIN,
    VERBATIM_END,
    QueueRoles,
    QueueSchema,
    between,
    create_queue_roles,
    drop_queue_roles,
    drop_queue_schema,
    install_queue_schema,
    login_settings,
    queue_migration_text,
    role_migration_text,
    switch_names,
)
from tests.support.migration_window import real_database, t379_applied
from tests.support.throwaway_db import is_lone_concurrent_index, normalize_sql

pytestmark = pytest.mark.anyio

AdminSql = Callable[[str], list[str]]
REAL = "procrastinate"
BUSINESS = uuid.UUID("44444444-4444-4444-8444-444444444444")
MIGRATIONS = REPO_ROOT / "supabase/migrations"
API_SRC = REPO_ROOT / "apps/api/src/aibos_api"
FORBIDDEN_GRANTEES = ("anon", "authenticated", "service_role", "authenticator")


REAL_ABSENT = (
    "the real `procrastinate` schema is not installed on this database: a window test, "
    "cleared when the orchestrator applies the migrations before merge (a skip is not "
    "a pass)"
)


def real_schema_is_required() -> bool:
    """True where a missing real queue schema is a failure, not a skip: CI (GitHub sets
    `CI=true`; its `make up` is a fresh `supabase start`, so the migrations were applied
    there) and the merge window (`REQUIRE_QUEUE_SCHEMA=1`). Otherwise the `real` cases
    skip with an explicit reason, so a skip can never hide a migration that did not
    apply where it must have (Q1)."""
    ci = os.environ.get("CI", "").strip().lower() not in ("", "0", "false")
    return ci or os.environ.get("REQUIRE_QUEUE_SCHEMA") == "1"


def skip_or_fail_for_missing_real_schema() -> None:
    if real_schema_is_required():
        pytest.fail(REAL_ABSENT.split(":")[0] + " (CI or REQUIRE_QUEUE_SCHEMA is set)")
    pytest.skip(REAL_ABSENT)


@pytest.mark.parametrize(
    ("env", "required"),
    [
        ({}, False),
        ({"CI": "true"}, True),
        ({"CI": "1"}, True),
        ({"CI": "false"}, False),
        ({"CI": ""}, False),
        ({"REQUIRE_QUEUE_SCHEMA": "1"}, True),
        ({"REQUIRE_QUEUE_SCHEMA": "0"}, False),
    ],
)
def test_a_missing_real_schema_fails_in_ci_and_in_the_window_only(
    monkeypatch: pytest.MonkeyPatch, env: dict[str, str], required: bool
) -> None:
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("REQUIRE_QUEUE_SCHEMA", raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    assert real_schema_is_required() is required
    outcome = pytest.fail.Exception if required else pytest.skip.Exception
    with pytest.raises(outcome):
        skip_or_fail_for_missing_real_schema()


@pytest.fixture(scope="module")
def queue_roles(admin_sql: AdminSql) -> Iterator[QueueRoles]:
    """The module's throwaway queue role and API login, dropped when it ends."""
    roles = create_queue_roles(admin_sql)
    try:
        yield roles
    finally:
        drop_queue_roles(admin_sql, roles)


@pytest.fixture(scope="module")
def seam_schema(
    admin_sql: AdminSql, queue_roles: QueueRoles, queue_run_tag: str
) -> Iterator[QueueSchema]:
    """One throwaway schema for the whole module, made from the migrations' own text.

    The cases that use it only read it or roll back, so they can share it. It is dropped
    when the module ends, even if a case failed.
    """
    name = install_queue_schema(admin_sql, queue_roles, queue_run_tag)
    try:
        yield name
    finally:
        drop_queue_schema(admin_sql, name)


@dataclass(frozen=True)
class Target:
    """Where a case runs: a throwaway queue, or the real one (window tests)."""

    kind: str
    schema: str
    queue_role: str
    api_role: str
    settings: Settings
    # T043 (ADR-044): where the real `aibos_worker` exists the API login cannot become
    # the queue role, so a case that reads the queue's tables does it on the worker's
    # login: these are its settings. None for the throwaway seam (its one login plays
    # both) and for `real` before the window.
    worker_settings: Settings | None = None


@pytest.fixture
def real_target(admin_sql: AdminSql) -> Target:
    """The real queue, as the real `aibos_api` reaches it. Skips while it is absent."""
    if admin_sql(
        "select count(*) from pg_namespace where nspname = 'procrastinate'"
    ) == ["0"]:
        skip_or_fail_for_missing_real_schema()
    settings = load_settings()
    worker = None
    if admin_sql("select count(*) from pg_roles where rolname = 'aibos_worker'") == [
        "1"
    ]:
        # Mode A: a missing worker URL is a broken stack, not a declared absence.
        assert settings.worker_database_url.get_secret_value(), (
            "aibos_worker exists on this cluster and WORKER_DATABASE_URL is not set"
        )
        worker = settings
    return Target("real", REAL, "aibos_queue", "aibos_api", settings, worker)


@pytest.fixture(params=["throwaway", "real"])
def target(
    request: pytest.FixtureRequest,
    queue_roles: QueueRoles,
    seam_schema: QueueSchema,
) -> Target:
    if request.param == "real":
        return cast(Target, request.getfixturevalue("real_target"))
    return Target(
        "throwaway",
        seam_schema,
        queue_roles.queue_role,
        queue_roles.login,
        login_settings(load_settings(), queue_roles),
    )


def seam_login(target: Target) -> db.Login:
    """The throwaway seam's one login plays the worker's (T043); `real` is the API's."""
    return "worker" if target.kind == "throwaway" else "api"


@pytest.fixture
async def engine(target: Target) -> AsyncIterator[AsyncEngine]:
    """An engine that logs in as the target's API login; the throwaway seam's login
    plays the worker's (T043: it holds the queue role), so its engine is a worker's."""
    created = create_engine(target.settings, login=seam_login(target))
    try:
        yield created
    finally:
        await created.dispose()


@pytest.fixture
def schema(target: Target) -> str:
    return target.schema


def as_queue_role(target: Target) -> Any:
    return text("select set_config('role', :role, true)").bindparams(
        role=target.queue_role
    )


@asynccontextmanager
async def queue_reader(target: Target) -> AsyncIterator[AsyncSession]:
    """A transaction that may read the queue's tables, on the login that may become
    the queue role: the worker's where the real `aibos_worker` exists (T043), else
    the target's own login (the throwaway seam's, the pre-window `aibos_api`)."""
    settings = target.worker_settings or target.settings
    created = create_engine(
        settings, login="worker" if target.worker_settings else seam_login(target)
    )
    try:
        async with session_scope(create_session_factory(created)) as session:
            await session.execute(as_queue_role(target))
            yield session
    finally:
        await created.dispose()


async def count_queued(target: Target, marker: str) -> int:
    """How many jobs carry `marker`, as the login that may read the queue. A refused
    enqueue rolled back, so a job that exists was committed by somebody."""
    async with queue_reader(target) as session:
        found = await rows(
            session,
            f'select count(*) from "{target.schema}".procrastinate_jobs'
            " where args::text like :marker",
            marker=f"%{marker}%",
        )
    return int(found[0][0])


async def rows(session: AsyncSession, sql: str, **params: Any) -> list[Any]:
    return list((await session.execute(text(sql), params)).all())


# AC 2: verbatim and pinned to 3.12 --------------------------------------------------


# The first queue migration holds Procrastinate 3.12.0's schema.sql for good: a merged
# migration is never edited. This is its SHA-256 (C7). After a library upgrade the
# new version's scripts go into a NEW migration (`docs/runbooks/job-queue.md`) and
# this pin stays.
VERBATIM_3_12_0_SHA256 = (
    "224a8d0fcaf5ff862aa7d9149169a1733687cf90a3b2494c630ae6d7a500e98b"
)


def test_the_migration_holds_the_pinned_3_12_0_library_schema_byte_for_byte() -> None:
    copied = between(queue_migration_text(), VERBATIM_BEGIN, VERBATIM_END)
    assert hashlib.sha256(copied.encode()).hexdigest() == VERBATIM_3_12_0_SHA256
    installed = importlib.metadata.version("procrastinate")
    if installed.startswith("3.12."):
        # While the installed library is 3.12, the pin is also its own file.
        assert copied == SchemaManager.get_schema()


def test_the_library_is_pinned_to_3_12_and_the_migration_names_it() -> None:
    version = importlib.metadata.version("procrastinate")
    assert version.startswith("3.12."), (
        f"procrastinate is {version}: a minor upgrade is a schema task "
        "(docs/runbooks/job-queue.md), not a version bump. The upgrade adds a new "
        "migration, keeps the 3.12.0 pin above, and changes this test to the new minor."
    )
    header = queue_migration_text().split(VERBATIM_BEGIN)[0]
    assert "3.12.0" in header


# AC 1: two new migrations, in the order the SQL needs -------------------------------


def test_the_two_queue_migrations_are_new_and_in_order() -> None:
    names = sorted(path.name for path in MIGRATIONS.glob("*.sql"))
    role = [n for n in names if n.endswith("_queue_role.sql")]
    schema_ = [n for n in names if n.endswith("_procrastinate_schema.sql")]
    assert len(role) == 1 and len(schema_) == 1
    for name in role + schema_:
        assert re.fullmatch(r"\d{14}_[a-z_]+\.sql", name), name  # CLI-style names
        assert name.split("_", 1)[0] > "20261128115733"  # after the T006 migrations
    assert role[0] < schema_[0]  # the grants in the schema file need the role


# AC 5, narrowed by T384: CONCURRENTLY only as a migration of its own ---------------


def test_concurrently_is_only_ever_a_migration_of_its_own() -> None:
    sqls = {
        path.name: path.read_text(encoding="utf-8")
        for path in sorted(MIGRATIONS.glob("*.sql"))
    }
    offenders = [
        name
        for name, sql in sqls.items()
        if "concurrently" in normalize_sql(sql) and not is_lone_concurrent_index(sql)
    ]
    assert offenders == [], (
        f"{offenders}: `concurrently` is allowed only when the whole file is one "
        "create or drop index statement. Beside other statements the CLI applies the "
        "file without a transaction, so a failure leaves it half applied "
        "(docs/runbooks/large-tables.md). Otherwise write the plain form."
    )


# AC 3: placement --------------------------------------------------------------------


async def test_the_queue_is_in_its_own_schema_and_nothing_of_it_is_in_public(
    engine: AsyncEngine, schema: str
) -> None:
    async with session_scope(create_session_factory(engine)) as session:
        tables = await rows(
            session,
            "select c.relname from pg_class c join pg_namespace n"
            " on n.oid = c.relnamespace where n.nspname = :s and c.relkind = 'r'"
            " order by 1",
            s=schema,
        )
        types = await rows(
            session,
            "select t.typname, t.typtype from pg_type t join pg_namespace n"
            " on n.oid = t.typnamespace where n.nspname = :s"
            " and t.typtype in ('e', 'c')"
            " and not exists (select 1 from pg_class c where c.reltype = t.oid"
            " and c.relkind <> 'c')"
            " order by 1",
            s=schema,
        )
        triggers = await rows(
            session,
            "select count(*) from pg_trigger g join pg_class c on c.oid = g.tgrelid"
            " join pg_namespace n on n.oid = c.relnamespace"
            " where n.nspname = :s and c.relname = 'procrastinate_jobs'"
            " and not g.tgisinternal",
            s=schema,
        )
        functions = await rows(
            session,
            "select p.proname from pg_proc p join pg_namespace n"
            " on n.oid = p.pronamespace where n.nspname = :s order by 1",
            s=schema,
        )
        in_public = await rows(
            session,
            "select 'class', c.relname from pg_class c join pg_namespace n"
            " on n.oid = c.relnamespace where n.nspname = 'public'"
            " and c.relname like 'procrastinate%'"
            " union all select 'type', t.typname from pg_type t join pg_namespace n"
            " on n.oid = t.typnamespace where n.nspname = 'public'"
            " and t.typname like 'procrastinate%'"
            " union all select 'proc', p.proname from pg_proc p join pg_namespace n"
            " on n.oid = p.pronamespace where n.nspname = 'public'"
            " and p.proname like 'procrastinate%'",
        )
    assert [t[0] for t in tables] == [
        "procrastinate_events",
        "procrastinate_jobs",
        "procrastinate_periodic_defers",
        "procrastinate_workers",
    ]
    assert [t[0] for t in types] == [
        "procrastinate_job_event_type",
        "procrastinate_job_status",
        "procrastinate_job_to_defer_v2",
        "procrastinate_lock_mode",
    ]
    assert triggers[0][0] == 7
    names = {f[0] for f in functions}
    assert "aibos_enqueue_v1" in names
    assert {"procrastinate_defer_jobs_v2", "procrastinate_fetch_job_v2"} <= names
    assert [n for n in names if not n.startswith(("procrastinate_", "aibos_"))] == []
    assert in_public == []


# AC 4: the library functions are pinned ---------------------------------------------


async def test_every_library_function_pins_its_search_path(
    engine: AsyncEngine, schema: str
) -> None:
    async with session_scope(create_session_factory(engine)) as session:
        functions = await rows(
            session,
            "select p.proname, p.proconfig from pg_proc p join pg_namespace n"
            " on n.oid = p.pronamespace where n.nspname = :s order by 1",
            s=schema,
        )
    pinned = [f"search_path={schema}, pg_temp"]
    ours = {f"aibos_enqueue_v{version}" for version in (1, 2, 3, 4)}
    library = {name: config for name, config in functions if name not in ours}
    assert len(library) == 18  # what the 3.12.0 schema installs
    unpinned = sorted(name for name, config in library.items() if config != pinned)
    assert unpinned == [], (
        f"{unpinned} do not pin search_path (a library upgrade's CREATE OR REPLACE "
        "resets it): re-run the setup block's pin loop"
    )
    assert dict(functions)["aibos_enqueue_v1"] == ['search_path=""']
    for name in ours & set(dict(functions)):  # each where its migration is applied
        assert dict(functions)[name] == ['search_path=""'], name


# AC 6 and 7: the queue role and the API's membership --------------------------------


async def test_the_queue_role_is_narrow(engine: AsyncEngine, target: Target) -> None:
    async with session_scope(create_session_factory(engine)) as session:
        (role,) = await rows(
            session,
            "select rolcanlogin, rolsuper, rolbypassrls, rolcreatedb, rolcreaterole,"
            " rolreplication, rolinherit from pg_roles where rolname = :q",
            q=target.queue_role,
        )
        member_of = await rows(
            session,
            "select 1 from pg_auth_members m join pg_roles r on r.oid = m.member"
            " where r.rolname = :q",
            q=target.queue_role,
        )
        owned = await rows(
            session,
            "select 'class', count(*) from pg_class c join pg_roles r"
            " on r.oid = c.relowner where r.rolname = :q"
            " union all select 'proc', count(*) from pg_proc p join pg_roles r"
            " on r.oid = p.proowner where r.rolname = :q"
            " union all select 'namespace', count(*) from pg_namespace n join"
            " pg_roles r on r.oid = n.nspowner where r.rolname = :q"
            " union all select 'type', count(*) from pg_type t join pg_roles r"
            " on r.oid = t.typowner where r.rolname = :q",
            q=target.queue_role,
        )
        elsewhere = await rows(
            session,
            "select distinct n.nspname from pg_class c join pg_namespace n"
            " on n.oid = c.relnamespace cross join lateral aclexplode(c.relacl) a"
            " join pg_roles r on r.oid = a.grantee where r.rolname = :q",
            q=target.queue_role,
        )
    assert tuple(role) == (False,) * 7
    assert member_of == []
    assert [tuple(o) for o in owned] == [
        ("class", 0),
        ("proc", 0),
        ("namespace", 0),
        ("type", 0),
    ]
    stray = [
        n[0] for n in elsewhere if n[0] != REAL and not n[0].startswith("aibos_jobs_")
    ]
    assert stray == [], (
        "the queue role holds a table privilege outside the queue schema"
    )


async def test_the_api_login_may_set_role_to_the_queue_role_and_nothing_more(
    engine: AsyncEngine, target: Target
) -> None:
    """AC 7. For `real` this is the real `aibos_api` membership: a window test. T043
    (ADR-044) ends it: where `aibos_worker` exists the API login holds `authenticated`
    only, and the queue role's members are the worker login and the migration role (the
    throwaway seam's login still plays the old API login of its own seam)."""
    from tests.support.migration_window import job_role_required, worker_login_required

    async with session_scope(create_session_factory(engine)) as session:
        grants = await rows(
            session,
            "select g.rolname, m.set_option, m.inherit_option, m.admin_option"
            " from pg_auth_members m join pg_roles g on g.oid = m.roleid"
            " join pg_roles r on r.oid = m.member where r.rolname = :r",
            r=target.api_role,
        )
        members = await rows(
            session,
            "select r.rolname from pg_auth_members m join pg_roles r on r.oid ="
            " m.member join pg_roles g on g.oid = m.roleid where g.rolname = :q",
            q=target.queue_role,
        )
        job_role = (
            await rows(session, "select 1 from pg_roles where rolname = 'aibos_job'")
            if target.kind == "real"
            else []
        )
        worker_role = (
            await rows(session, "select 1 from pg_roles where rolname = 'aibos_worker'")
            if target.kind == "real"
            else []
        )
    # T047: the real login has a third membership, `aibos_job` (SET only), once that
    # migration is applied. The throwaway login plays the login of the queue seam only.
    if target.kind == "real" and not job_role and job_role_required():
        pytest.fail("the aibos_job role is missing: apply T047's migrations")
    if target.kind == "real" and not worker_role and worker_login_required():
        pytest.fail("the aibos_worker role is missing: apply T043's migrations")
    if worker_role:
        assert sorted(tuple(g) for g in grants) == [
            ("authenticated", True, False, False)
        ]
        assert {m[0] for m in members} - {"postgres"} == {"aibos_worker"}
        return
    # The throwaway login plays the worker's login (T043: `create_queue_roles` gives it
    # the queue role only); the real pre-window `aibos_api` also holds `authenticated`.
    expected = [(target.queue_role, True, False, False)]
    if target.kind == "real":
        expected.append(("authenticated", True, False, False))
    if job_role:
        expected.append(("aibos_job", True, False, False))
    assert sorted(tuple(g) for g in grants) == sorted(expected)
    # Exactly the API login (S3), plus the migration role that Postgres makes a member
    # of a role it creates; nobody else can become the queue role.
    assert {m[0] for m in members} - {"postgres"} == {target.api_role}


async def test_the_role_migration_can_run_twice(
    admin_sql: AdminSql, queue_roles: QueueRoles
) -> None:
    """The migration's text, aimed at the throwaway pair (it ran once already)."""
    sql = switch_names(
        role_migration_text(),
        queue_role=queue_roles.queue_role,
        api_role=queue_roles.login,
    )
    admin_sql(sql)
    admin_sql(sql)


def test_the_role_migration_refuses_a_pre_existing_role_that_can_bypass_rls(
    admin_sql: AdminSql, queue_roles: QueueRoles
) -> None:
    # The same text, aimed at a throwaway role that already exists with BYPASSRLS.
    throwaway = f"t019q_{uuid.uuid4().hex[:8]}"
    aimed = switch_names(
        role_migration_text(), queue_role=throwaway, api_role=queue_roles.login
    )
    admin_sql(f"create role {throwaway} nologin bypassrls")
    try:
        with pytest.raises(AssertionError, match="must not be superuser"):
            admin_sql(aimed)
    finally:
        admin_sql(f"drop role if exists {throwaway}")


def aimed_role_migration(queue_role: str, api_role: str) -> str:
    return switch_names(role_migration_text(), queue_role=queue_role, api_role=api_role)


def test_the_role_migration_enforces_the_attributes_on_a_pre_existing_role(
    admin_sql: AdminSql, queue_roles: QueueRoles
) -> None:
    """Roles outlive a reset: a role that exists with the wrong attributes is fixed."""
    throwaway = f"t019q_{uuid.uuid4().hex[:8]}"
    admin_sql(f"create role {throwaway} login createdb createrole inherit")
    try:
        admin_sql(aimed_role_migration(throwaway, queue_roles.login))
        flags = admin_sql(
            "select rolcanlogin, rolcreatedb, rolcreaterole, rolinherit, rolsuper, "
            f"rolbypassrls, rolreplication from pg_roles where rolname = '{throwaway}'"
        )
    finally:
        admin_sql(f"drop role if exists {throwaway}")
    assert flags == ["f|f|f|f|f|f|f"]


def test_the_role_migration_refuses_a_pre_existing_role_with_replication(
    admin_sql: AdminSql, queue_roles: QueueRoles
) -> None:
    throwaway = f"t019q_{uuid.uuid4().hex[:8]}"
    admin_sql(f"create role {throwaway} nologin replication")
    try:
        with pytest.raises(AssertionError, match="must not be superuser"):
            admin_sql(aimed_role_migration(throwaway, queue_roles.login))
    finally:
        admin_sql(f"drop role if exists {throwaway}")


def test_the_role_migration_refuses_a_queue_role_with_another_member(
    admin_sql: AdminSql, queue_roles: QueueRoles
) -> None:
    """A leftover SET-only member passes every ACL check yet can read every job (S3)."""
    stranger = f"t019q_{uuid.uuid4().hex[:8]}"
    admin_sql(f"create role {stranger} nologin")
    try:
        admin_sql(
            f"grant {queue_roles.queue_role} to {stranger} with inherit false, set true"
        )
        with pytest.raises(AssertionError, match="has a member other than"):
            admin_sql(aimed_role_migration(queue_roles.queue_role, queue_roles.login))
    finally:
        admin_sql(f"drop role if exists {stranger}")
    # And with the stranger gone the migration runs again.
    admin_sql(aimed_role_migration(queue_roles.queue_role, queue_roles.login))


def test_the_migrations_are_recorded_once_in_the_real_database(
    admin_sql: AdminSql, real_target: Target
) -> None:
    """AC 22, window: after `supabase migration up` each file is recorded once."""
    versions = [
        path.name.split("_", 1)[0]
        for glob in ("*_queue_role.sql", "*_procrastinate_schema.sql")
        for path in MIGRATIONS.glob(glob)
    ]
    assert len(versions) == 2
    recorded = admin_sql(
        "select version from supabase_migrations.schema_migrations where version in "
        f"({', '.join(repr(v) for v in versions)}) order by 1"
    )
    assert recorded == sorted(versions)


# AC 8: the ACL allowlist, the queue's isolation proof ----------------------------

# Every ACL in the schema, with the defaults of a NULL ACL spelled out (`acldefault`),
# so an object nobody has granted anything is read as what Postgres really allows
# (PUBLIC EXECUTE on a function, PUBLIC USAGE on a type); column grants (`attacl`);
# and the schema's own default privileges (`pg_default_acl`).
ACL_SQL = """
select 'schema' as kind, n.nspname as object,
  case when a.grantee = 0 then 'PUBLIC' else a.grantee::regrole::text end as grantee,
  a.privilege_type
from pg_namespace n
  cross join lateral aclexplode(
    coalesce(n.nspacl, acldefault('n'::"char", n.nspowner))) a
where n.nspname = :s
union all
select case c.relkind when 'S' then 'sequence' else 'table' end, c.relname,
  case when a.grantee = 0 then 'PUBLIC' else a.grantee::regrole::text end,
  a.privilege_type
from pg_class c join pg_namespace n on n.oid = c.relnamespace
  cross join lateral aclexplode(coalesce(c.relacl, acldefault(
    (case c.relkind when 'S' then 's' else 'r' end)::"char", c.relowner))) a
where n.nspname = :s and c.relkind in ('r', 'S', 'v', 'm', 'p', 'f')
union all
select 'column', c.relname || '.' || t.attname,
  case when a.grantee = 0 then 'PUBLIC' else a.grantee::regrole::text end,
  a.privilege_type
from pg_attribute t join pg_class c on c.oid = t.attrelid
  join pg_namespace n on n.oid = c.relnamespace
  cross join lateral aclexplode(t.attacl) a
where n.nspname = :s
union all
select 'function', p.proname,
  case when a.grantee = 0 then 'PUBLIC' else a.grantee::regrole::text end,
  a.privilege_type
from pg_proc p join pg_namespace n on n.oid = p.pronamespace
  cross join lateral aclexplode(
    coalesce(p.proacl, acldefault('f'::"char", p.proowner))) a
where n.nspname = :s
union all
select 'type', t.typname,
  case when a.grantee = 0 then 'PUBLIC' else a.grantee::regrole::text end,
  a.privilege_type
from pg_type t join pg_namespace n on n.oid = t.typnamespace
  cross join lateral aclexplode(
    coalesce(t.typacl, acldefault('T'::"char", t.typowner))) a
where n.nspname = :s and t.typtype in ('e', 'c', 'b', 'd', 'r', 'm')
union all
select 'default acl ' || d.defaclobjtype::text, n.nspname,
  case when a.grantee = 0 then 'PUBLIC' else a.grantee::regrole::text end,
  a.privilege_type
from pg_default_acl d join pg_namespace n on n.oid = d.defaclnamespace
  cross join lateral aclexplode(d.defaclacl) a
where n.nspname = :s
"""
TABLE_PRIVILEGES = {"SELECT", "INSERT", "UPDATE", "DELETE"}
SEQUENCE_PRIVILEGES = {"USAGE", "SELECT"}
# Ours in the queue's schema: the first versions, and T379's with a lane.
PLAIN_ENQUEUES = {"aibos_enqueue_v1", "aibos_enqueue_v3"}
ONCE_ENQUEUES = {"aibos_enqueue_v2", "aibos_enqueue_v4"}


def acl_violation(
    target: Target,
    kind: str,
    name: str,
    grantee: str,
    privilege: str,
    *,
    job_role: str = "aibos_job",
) -> str | None:
    """Why this ACL entry is not allowed, or None. `job_role` is the job role's name
    (T047): it may hold USAGE on the schema and EXECUTE on the enqueue functions, and
    nothing else here. The API's login may hold the plain ones only."""
    if grantee == "postgres":
        return None
    if grantee == "PUBLIC" and kind == "type" and privilege == "USAGE":
        # The library's enums and its composite type keep Postgres's implicit USAGE for
        # PUBLIC (a NULL ACL; `grant ... on all types` does not exist). It names nothing
        # without USAGE on the schema, which only the two roles below hold.
        return None
    if grantee == target.queue_role:
        allowed = (
            (kind == "schema" and privilege == "USAGE")
            or (kind == "table" and privilege in TABLE_PRIVILEGES)
            or (kind == "sequence" and privilege in SEQUENCE_PRIVILEGES)
            or (
                kind == "function"
                and privilege == "EXECUTE"
                and name.startswith("procrastinate_")
            )
        )
    elif grantee in (target.api_role, job_role):
        allowed = (kind == "schema" and privilege == "USAGE") or (
            kind == "function"
            and privilege == "EXECUTE"
            and (
                name in PLAIN_ENQUEUES
                # T315, T379: the delayed, deduplicated ones are the JOB role's alone
                or (name in ONCE_ENQUEUES and grantee == job_role)
            )
        )
    else:
        allowed = False
    return None if allowed else f"{grantee} holds {privilege} on {kind} {name}"


async def test_the_acl_allowlist(engine: AsyncEngine, target: Target) -> None:
    schema = target.schema
    async with session_scope(create_session_factory(engine)) as session:
        entries = [tuple(r) for r in await rows(session, ACL_SQL, s=schema)]
        library = [
            r[0]
            for r in await rows(
                session,
                "select p.proname from pg_proc p join pg_namespace n"
                " on n.oid = p.pronamespace where n.nspname = :s"
                " and p.proname like 'procrastinate\\_%'",
                s=schema,
            )
        ]
        usage = await rows(
            session,
            "select r, has_schema_privilege(r, :s, 'USAGE') from"
            " unnest(array['anon', 'authenticated', 'service_role',"
            " 'authenticator']) as r",
            s=schema,
        )
    violations = [v for e in entries if (v := acl_violation(target, *e)) is not None]
    assert violations == []
    assert not [
        e
        for e in entries
        if e[2] in FORBIDDEN_GRANTEES or (e[2] == "PUBLIC" and e[0] != "type")
    ]
    assert [tuple(u) for u in usage] == [(r, False) for r in FORBIDDEN_GRANTEES]
    # The queue role can run every library function.
    executable = {
        e[1] for e in entries if e[2] == target.queue_role and e[0] == "function"
    }
    assert executable == set(library)
    # The API login can run the two plain enqueues and nothing else.
    api = {(e[0], e[1]) for e in entries if e[2] == target.api_role}
    plain = {("function", name) for name in PLAIN_ENQUEUES}
    if target.kind == "real" and not t379_applied(real_database()):
        plain = {("function", "aibos_enqueue_v1")}
    assert api == {("schema", schema)} | plain


@pytest.mark.parametrize(
    "statement",
    [
        'select count(*) from "{s}".procrastinate_jobs',
        (
            'insert into "{s}".procrastinate_jobs (queue_name, task_name, args)'
            " values ('default', 'a.b', '{{}}')"
        ),
        (
            'select "{s}".procrastinate_defer_jobs_v2(array[]::'
            '"{s}".procrastinate_job_to_defer_v2[])'
        ),
    ],
    ids=["select from jobs", "insert into jobs", "call the library's defer"],
)
async def test_the_api_login_cannot_reach_the_queue_tables_or_functions(
    engine: AsyncEngine, schema: str, statement: str
) -> None:
    with pytest.raises(DBAPIError, match="permission denied"):
        async with session_scope(create_session_factory(engine)) as session:
            await session.execute(text(statement.format(s=schema)))


# AC 10 to 12: the enqueue function --------------------------------------------------

ENQUEUE = 'select "{s}".aibos_enqueue_v1(:task, cast(:payload as jsonb))'
FIXED_ERROR = "job rejected"


async def test_the_enqueue_function_has_the_shape_the_design_says(
    engine: AsyncEngine, schema: str
) -> None:
    async with session_scope(create_session_factory(engine)) as session:
        (fn,) = await rows(
            session,
            "select p.prosecdef, pg_get_userbyid(p.proowner),"
            " pg_get_function_identity_arguments(p.oid), p.proconfig, p.prosrc,"
            " p.prorettype::regtype::text from pg_proc p join pg_namespace n"
            " on n.oid = p.pronamespace where n.nspname = :s"
            " and p.proname = 'aibos_enqueue_v1'",
            s=schema,
        )
    secdef, owner, arguments, config, source, returns = fn
    assert secdef is True
    assert owner == "postgres"
    assert arguments == "task_name text, payload jsonb"  # no business_id argument
    assert config == ['search_path=""']
    assert returns == "bigint"
    body = source.lower()
    assert "execute" not in body and "format(" not in body  # no dynamic SQL
    # Every cast and declared type in the body is schema-qualified (C1): the temporary
    # schema is searched first for type names under `search_path = ''`.
    assert re.findall(r"::(?!pg_catalog\.|[a-z0-9_]+\.)\w+", body) == []
    declared = r"^\s*\w+ (?!pg_catalog\.)(uuid|text|jsonb|bigint)\s*;"
    assert re.search(declared, body, re.MULTILINE) is None
    # The job's own settings, not a request.jwt one (owner decision 2026-11-28).
    assert "aibos.job_business_id" in body and "aibos.job_xact" in body
    assert "pg_current_xact_id()" in body
    assert "request.jwt" not in body


@asynccontextmanager
async def business_scope(
    engine: AsyncEngine, business_id: uuid.UUID = BUSINESS
) -> AsyncIterator[AsyncSession]:
    """One transaction as the API login with the job's business set; always rolled
    back."""
    async with create_session_factory(engine)() as session:
        try:
            await apply_job_business(session, business_id)
            yield session
        finally:
            await session.rollback()


# C1 (review): under `search_path = ''` Postgres searches the session's temporary schema
# FIRST for type names. A caller with EXECUTE and TEMP could plant `pg_temp.uuid` and a
# cast whose function then runs inside the definer function, as its owner. Every type in
# the body is qualified (`pg_catalog.uuid`, `::pg_catalog.text`); this plants the types
# and the casts the body could name, and expects none of them to run.
PLANTED = "t019.planted"
PLANT_SQL = [
    "create type pg_temp.uuid as enum ('x')",
    "create type pg_temp.text as enum ('x')",
    *[
        f"create function pg_temp.t019_{name}({source}) returns pg_temp.{target}"
        " language plpgsql as $$ begin"
        f" perform pg_catalog.set_config('{PLANTED}',"
        " current_user::pg_catalog.text, true);"
        f" return 'x'::pg_temp.{target}; end $$"
        for name, source, target in [
            ("a", "pg_catalog.text", "uuid"),
            ("b", "pg_catalog.jsonb", "text"),
            ("c", "pg_catalog.uuid", "text"),
            ("d", "pg_catalog.xid8", "text"),
        ]
    ],
    *[
        f"create cast ({source} as pg_temp.{target}) with function pg_temp.t019_{name}"
        f"({source})"
        for name, source, target in [
            ("a", "pg_catalog.text", "uuid"),
            ("b", "pg_catalog.jsonb", "text"),
            ("c", "pg_catalog.uuid", "text"),
            ("d", "pg_catalog.xid8", "text"),
        ]
    ],
]


async def test_a_type_or_cast_planted_in_pg_temp_never_runs_inside_the_function(
    engine: AsyncEngine, target: Target
) -> None:
    async with create_session_factory(engine)() as session:
        try:
            await apply_job_business(session, BUSINESS)  # before the types are planted
            for statement in PLANT_SQL:
                await session.execute(text(statement))
            # Control: the plant works. A cast that runs in this session runs as us.
            await session.execute(text("select 'x'::pg_catalog.text::pg_temp.uuid"))
            read = text(f"select pg_catalog.current_setting('{PLANTED}', true)")
            assert (await session.execute(read)).scalar_one() == target.api_role
            await session.execute(
                text(f"select pg_catalog.set_config('{PLANTED}', '', true)")
            )
            job_id = (
                await session.execute(
                    text(ENQUEUE.format(s=target.schema)),
                    {"task": GOOD_TASK, "payload": GOOD_PAYLOAD},
                )
            ).scalar_one()
            assert isinstance(job_id, int)  # it worked, with the real types
            # None of the planted casts ran in the function (as `postgres`, or at all).
            assert (await session.execute(read)).scalar_one() in (None, "")
        finally:
            await session.rollback()


ENVELOPE_SQL = (
    "select status::text, queue_name, task_name, args, priority, lock,"
    " queueing_lock, scheduled_at is null, lock_mode::text, attempts"
    ' from "{s}".procrastinate_jobs where id = :id'
)


async def remove_jobs(target: Target, ids: list[int]) -> None:
    """Delete the jobs a case committed on the real queue (the worker's login only)."""
    async with queue_reader(target) as session:
        await session.execute(
            text(
                f'delete from "{target.schema}".procrastinate_jobs where id = any(:ids)'
            ),
            {"ids": ids},
        )


async def test_the_function_queues_one_job_with_the_envelope_the_worker_checks(
    engine: AsyncEngine, target: Target
) -> None:
    schema = target.schema
    payload = {"note": f"t019-{uuid.uuid4().hex}"}
    async with business_scope(engine) as session:
        job_id = (
            await session.execute(
                text(ENQUEUE.format(s=schema)),
                {"task": "sample.ping", "payload": json.dumps(payload)},
            )
        ).scalar_one()
        assert (await session.execute(text("select current_user"))).scalar_one() == (
            target.api_role
        )
        if target.worker_settings is None:
            await session.execute(as_queue_role(target))
            (row,) = await rows(session, ENVELOPE_SQL.format(s=schema), id=job_id)
        else:
            # The API login cannot become the queue role (T043): commit the one job,
            # read it as the worker's login, and remove it.
            await session.commit()
    if target.worker_settings is not None:
        try:
            async with queue_reader(target) as reader:
                (row,) = await rows(reader, ENVELOPE_SQL.format(s=schema), id=job_id)
        finally:
            await remove_jobs(target, [job_id])
    # Nothing but the envelope is set: no priority, no lock, no queueing lock, no
    # schedule (Q6).
    assert tuple(row) == (
        "todo",
        "default",
        "sample.ping",
        {"business_id": str(BUSINESS), "payload": payload},
        0,
        None,
        None,
        True,
        "ordered",
        0,
    )


async def test_the_same_job_enqueued_twice_is_two_jobs(
    engine: AsyncEngine, target: Target
) -> None:
    """No queueing lock and no de-duplication: a retried request is a second job, so a
    handler must be idempotent (delivery is at-least-once anyway)."""
    schema = target.schema
    payload = json.dumps({"note": f"t019-{uuid.uuid4().hex}"})
    async with business_scope(engine) as session:
        ids = [
            (
                await session.execute(
                    text(ENQUEUE.format(s=schema)),
                    {"task": "sample.ping", "payload": payload},
                )
            ).scalar_one()
            for _ in range(2)
        ]
        count_sql = (
            f'select count(*) from "{schema}".procrastinate_jobs where id = any(:ids)'
        )
        if target.worker_settings is None:
            await session.execute(as_queue_role(target))
            count = await rows(session, count_sql, ids=ids)
        else:
            await session.commit()  # the API login cannot read the queue (T043)
    if target.worker_settings is not None:
        try:
            async with queue_reader(target) as reader:
                count = await rows(reader, count_sql, ids=ids)
        finally:
            await remove_jobs(target, ids)
    assert len(set(ids)) == 2 and count[0][0] == 2


def exact_size_payload(size: int, tag: str = "") -> str:
    """JSON whose jsonb text form is exactly `size` bytes: `{"k": "<tag>xxx"}`."""
    filler = tag + "x" * (size - len('{"k": ""}') - len(tag))
    text_ = json.dumps({"k": filler})
    assert len(text_.encode()) == size
    return text_


@pytest.mark.parametrize(
    ("task", "payload"),
    [
        ("a." + "b" * 126, '{"k": 1}'),  # a 128 character name
        ("a.b", exact_size_payload(8192)),
        ("sample.ping", "{}"),
        ("one_two.three_4.five", '{"nested": {"a": [1, 2]}}'),
    ],
    ids=["name at the limit", "payload at the limit", "empty payload", "dotted name"],
)
async def test_the_function_accepts_what_it_should_at_the_limits(
    engine: AsyncEngine, schema: str, task: str, payload: str
) -> None:
    assert len(task) <= 128
    async with business_scope(engine) as session:
        job_id = (
            await session.execute(
                text(ENQUEUE.format(s=schema)), {"task": task, "payload": payload}
            )
        ).scalar_one()
    assert isinstance(job_id, int)


GOOD_TASK = "sample.ping"
# Every refused payload carries this, so a test can look for a job that slipped in and
# for the payload echoed in an error.
MARKER = f"t019-{uuid.uuid4().hex}"
GOOD_PAYLOAD = json.dumps({"note": MARKER})
# How a refused case sets the job's business and its marker, in the transaction. The
# marker is the transaction's own id when it is right, and anything else when it is not.
NOW = "pg_current_xact_id()::text"
VALID = (str(BUSINESS), NOW)
REFUSALS = [
    # (a) the setting is not there at all (or is the empty value a finished transaction
    # leaves on a pooled connection)
    ("no setting at all", None, GOOD_TASK, GOOD_PAYLOAD),
    # (b) the business without the marker, or with a marker of another transaction: the
    # shape of a value that was set earlier, at session level (threat 2)
    ("business without its marker", (str(BUSINESS), None), GOOD_TASK, GOOD_PAYLOAD),
    ("business with an old marker", (str(BUSINESS), "'1'"), GOOD_TASK, GOOD_PAYLOAD),
    ("business with an empty marker", (str(BUSINESS), "''"), GOOD_TASK, GOOD_PAYLOAD),
    (
        "business with a marker of the next id",
        (str(BUSINESS), "(pg_current_xact_id()::text::bigint + 1)::text"),
        GOOD_TASK,
        GOOD_PAYLOAD,
    ),
    ("marker without a business", (None, NOW), GOOD_TASK, GOOD_PAYLOAD),
    ("empty business", ("", NOW), GOOD_TASK, GOOD_PAYLOAD),
    # (c) business_id not a UUID
    ("business text", ("nope", NOW), GOOD_TASK, GOOD_PAYLOAD),
    ("business number", ("5", NOW), GOOD_TASK, GOOD_PAYLOAD),
    ("business json", ('{"business_id": "x"}', NOW), GOOD_TASK, GOOD_PAYLOAD),
    # (d) the task name
    ("name in capitals", VALID, "SAMPLE.PING", GOOD_PAYLOAD),
    ("name without a dot", VALID, "sample", GOOD_PAYLOAD),
    ("name with a dash", VALID, "sample.ping-it", GOOD_PAYLOAD),
    ("name with an empty part", VALID, "sample..ping", GOOD_PAYLOAD),
    ("name starting with a digit", VALID, "1sample.ping", GOOD_PAYLOAD),
    ("name with a trailing newline", VALID, "sample.ping\n", GOOD_PAYLOAD),
    ("name too long", VALID, "a." + "b" * 127, GOOD_PAYLOAD),
    ("name empty", VALID, "", GOOD_PAYLOAD),
    ("name null", VALID, None, GOOD_PAYLOAD),
    # (e) the payload is not a JSON object
    ("payload an array", VALID, GOOD_TASK, json.dumps([MARKER])),
    ("payload a string", VALID, GOOD_TASK, json.dumps(MARKER)),
    ("payload JSON null", VALID, GOOD_TASK, "null"),
    ("payload SQL null", VALID, GOOD_TASK, None),
    # (f) the payload is over 8,192 bytes as text
    ("payload too large", VALID, GOOD_TASK, exact_size_payload(8193, MARKER)),
]


def set_job_business_sql(business: str | None, marker: str | None) -> str:
    """The SQL that sets the job's business and marker for this transaction only."""
    parts = []
    if business is not None:
        quoted = business.replace("'", "''")
        parts.append(f"set_config('aibos.job_business_id', '{quoted}', true)")
    if marker is not None:
        parts.append(f"set_config('aibos.job_xact', {marker}, true)")
    return "select " + ", ".join(parts) if parts else ""


@pytest.mark.parametrize(
    ("setting", "task", "payload"),
    [pytest.param(c, t, p, id=name) for name, c, t, p in REFUSALS],
)
async def test_the_function_refuses_with_one_fixed_error_and_queues_nothing(
    engine: AsyncEngine,
    target: Target,
    setting: tuple[str | None, str | None] | None,
    task: str | None,
    payload: str | None,
) -> None:
    schema = target.schema
    with pytest.raises(DBAPIError) as raised:
        async with create_session_factory(engine)() as session, session.begin():
            if setting is not None and (statement := set_job_business_sql(*setting)):
                await session.execute(text(statement))
            await session.execute(
                text(ENQUEUE.format(s=schema)), {"task": task, "payload": payload}
            )
    error = raised.value.orig
    assert getattr(error, "sqlstate", None) == "22023"
    diag = getattr(error, "diag", None)
    assert diag is not None and diag.message_primary == FIXED_ERROR
    assert diag.message_detail is None and diag.message_hint is None
    # Neither the payload nor the setting are echoed, even in the context line.
    for secret in (MARKER, str(BUSINESS), "nope"):
        assert secret not in str(error)
    assert await count_queued(target, MARKER) == 0


async def test_the_function_refuses_a_user_inside_a_user_session(
    engine: AsyncEngine, schema: str
) -> None:
    context = UserContext(user_id=uuid.uuid4())
    with pytest.raises(DBAPIError) as raised:
        async with user_session_scope(create_session_factory(engine), context) as s:
            assert (await s.execute(text("select current_user"))).scalar_one() == (
                "authenticated"
            )
            # Threat 1 (owner decision 2026-11-28): any role can set a custom setting,
            # so set the job's business and its right marker as that user. The function
            # still refuses: `authenticated` has no EXECUTE on it.
            await apply_job_business(s, BUSINESS)
            await s.execute(
                text(ENQUEUE.format(s=schema)), {"task": GOOD_TASK, "payload": "{}"}
            )
    assert getattr(raised.value.orig, "sqlstate", None) == "42501"
    assert "permission denied" in str(raised.value.orig)


@pytest.mark.parametrize("with_schema_usage", [False, True], ids=["bare", "usage"])
@pytest.mark.parametrize(
    "role", ["anon", "authenticated", "service_role", "authenticator"]
)
async def test_the_function_is_closed_to_the_data_api_roles(
    admin_sql: AdminSql, schema: str, role: str, with_schema_usage: bool
) -> None:
    """Each role is refused at the schema, and, with USAGE granted on it (in a
    transaction that is rolled back), at the function itself: the second case is the
    one that goes red if EXECUTE is ever granted to the role (Q5)."""
    setting = (
        "select set_config('aibos.job_business_id', '%s', true),"
        " set_config('aibos.job_xact', pg_current_xact_id()::text, true);"
    )
    grant = (
        f'grant usage on schema "{schema}" to {role};\n' if with_schema_usage else ""
    )
    expected = (
        "permission denied for function" if with_schema_usage else "permission denied"
    )
    with pytest.raises(AssertionError, match=expected) as raised:
        admin_sql(
            "begin;\n"
            + grant
            + setting % BUSINESS
            + f"\nset local role {role};\n"
            + f"select \"{schema}\".aibos_enqueue_v1('sample.ping', '{{}}');\n"
            "rollback;\n"
        )
    if with_schema_usage:
        assert "aibos_enqueue_v1" in str(raised.value)


# AC 13: the job-business helper ------------------------------------------------------


@contextmanager
def one_connection_engine(
    settings: Settings, login: db.Login = "api"
) -> Iterator[AsyncEngine]:
    """An engine with a pool of one, so the next transaction reuses the connection.
    `login="worker"` for the throwaway seam's login (T043: it plays the worker's)."""
    engine = create_async_engine(
        settings.worker_engine_url if login == "worker" else settings.engine_url,
        hide_parameters=True,
        pool_size=1,
        max_overflow=0,
    )
    db.guard_against_bypass_role(engine, login)
    yield engine


BUSINESS_SETTINGS = text(
    "select current_setting('aibos.job_business_id', true),"
    " current_setting('aibos.job_xact', true),"
    " current_setting('aibos.job_xact', true) = pg_current_xact_id()::text,"
    " current_setting('request.jwt.claims', true), current_user"
)


@pytest.mark.parametrize("outcome", ["commit", "rollback"])
async def test_the_job_business_ends_with_the_transaction_that_set_it(
    queue_roles: QueueRoles, outcome: str
) -> None:
    settings = login_settings(load_settings(), queue_roles)
    stale = "select set_config('aibos.job_business_id', :v, false)"
    with one_connection_engine(settings, "worker") as engine:
        factory = create_session_factory(engine)
        try:
            async with factory() as session:
                # A stale session-level value, which the helper overrides in its own
                # transaction and which is back, as it was, afterwards.
                await session.execute(text(stale), {"v": "stale"})
                await apply_job_business(session, BUSINESS)
                inside = tuple((await session.execute(BUSINESS_SETTINGS)).one())
                if outcome == "commit":
                    await session.commit()
                else:
                    await session.rollback()
            async with factory() as session:
                after = tuple((await session.execute(BUSINESS_SETTINGS)).one())
                await session.execute(text(stale), {"v": ""})
                await session.commit()
        finally:
            await engine.dispose()
    assert inside[0] == str(BUSINESS)
    assert inside[2] is True  # the marker is this transaction's own id
    assert inside[3] in (None, "")  # no request.jwt setting is touched
    assert inside[4] == queue_roles.login  # the role is not changed
    # The next transaction on the same connection has no business and no marker.
    assert after[0] in (None, "", "stale")  # our own session-level value
    assert after[1] in (None, "")
    assert after[2] is not True and after[3] in (None, "")
    assert after[4] == queue_roles.login


# Threat 2 (owner decision 2026-11-28): a stale SESSION-LEVEL value on a pooled
# connection. Someone sets the setting at session level; a later transaction forgets the
# helper and enqueues. The function must refuse it by itself, not by convention.
STALE_SETS = {
    "the business only": "",
    "the business and a copy of an old transaction's marker": (
        ", set_config('aibos.job_xact', pg_current_xact_id()::text, false)"
    ),
    "the business and a made-up marker": ", set_config('aibos.job_xact', '1', false)",
}


@pytest.mark.parametrize("variant", STALE_SETS)
async def test_a_stale_session_level_value_is_refused_by_the_function(
    target: Target, variant: str
) -> None:
    schema = target.schema
    payload = json.dumps({"note": MARKER})
    reset = (
        "select set_config('aibos.job_business_id', '', false),"
        " set_config('aibos.job_xact', '', false)"
    )
    with one_connection_engine(target.settings, seam_login(target)) as engine:
        factory = create_session_factory(engine)
        try:
            async with factory() as session:  # someone sets it at session level
                await session.execute(
                    text(
                        "select set_config('aibos.job_business_id', :b, false)"
                        + STALE_SETS[variant]
                    ),
                    {"b": str(BUSINESS)},
                )
                await session.commit()
            with pytest.raises(DBAPIError) as raised:
                async with factory() as session, session.begin():  # forgets the helper
                    assert (
                        await session.execute(
                            text("select current_setting('aibos.job_business_id')")
                        )
                    ).scalar_one() == str(BUSINESS)  # the stale value is really there
                    await session.execute(
                        text(ENQUEUE.format(s=schema)),
                        {"task": GOOD_TASK, "payload": payload},
                    )
            assert getattr(raised.value.orig, "sqlstate", None) == "22023"
            async with factory() as session:  # control: with the helper it works
                await apply_job_business(session, BUSINESS)
                job_id = (
                    await session.execute(
                        text(ENQUEUE.format(s=schema)),
                        {"task": GOOD_TASK, "payload": payload},
                    )
                ).scalar_one()
                assert isinstance(job_id, int)
                await session.rollback()
            # and nothing was queued
            assert await count_queued(target, MARKER) == 0
        finally:
            async with factory() as session:
                await session.execute(text(reset))
                await session.commit()
            await engine.dispose()


# AC 19: the adapter, and job_status, stay out of the API ----------------------------

ADAPTER = "aibos_api.core.jobs.procrastinate_adapter"


def adapter_users(root: Path) -> list[str]:
    """Modules under `root` (a copy of the `aibos_api` tree) outside
    `aibos_api.core.jobs` that import the adapter or name `job_status`. Since T206
    (ADR-026 decision 1) `aibos_api.app` builds the adapter for a user route's enqueue,
    which uses the caller's session and opens no pool: it may import it, never name
    `job_status`."""
    found: list[str] = []
    for path in sorted(root.rglob("*.py")):
        module = ".".join(path.relative_to(root.parent).with_suffix("").parts)
        if module.startswith("aibos_api.core.jobs"):
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                names = [base, *(f"{base}.{alias.name}" for alias in node.names)]
            elif (isinstance(node, ast.Attribute) and node.attr == "job_status") or (
                isinstance(node, ast.Name) and node.id == "job_status"
            ):
                names = [ADAPTER]
            names_status = isinstance(node, ast.Attribute | ast.Name) and (
                getattr(node, "attr", None) == "job_status"
                or getattr(node, "id", None) == "job_status"
            )
            if module == "aibos_api.app" and not names_status:
                continue
            if any(n == ADAPTER or n.startswith(ADAPTER + ".") for n in names):
                found.append(module)
                break
    return found


def test_no_api_module_outside_core_jobs_uses_the_adapter_or_job_status() -> None:
    assert adapter_users(API_SRC) == [], (
        "the API process never opens the queue, and job_status is operations-only "
        "(ADR-016, ADR-018)"
    )


@pytest.mark.parametrize(
    "source",
    [
        f"from {ADAPTER} import ProcrastinateJobQueue\n",
        f"import {ADAPTER}\n",
        "from aibos_api.core.jobs import procrastinate_adapter\n",
        "def f(queue):\n    return queue.job_status(1)\n",
    ],
    ids=["from-import", "import", "module import", "job_status"],
)
def test_the_walk_finds_a_module_that_does(tmp_path: Path, source: str) -> None:
    """The guard above would pass by finding nothing: prove it can find something."""
    package = tmp_path / "aibos_api" / "modules"
    package.mkdir(parents=True)
    (package / "leaky.py").write_text(source, encoding="utf-8")
    (tmp_path / "aibos_api" / "core" / "jobs").mkdir(parents=True)
    (tmp_path / "aibos_api" / "core" / "jobs" / "fine.py").write_text(
        source, encoding="utf-8"
    )
    assert adapter_users(tmp_path / "aibos_api") == ["aibos_api.modules.leaky"]
