"""Business workspaces (T008): the migration, its policies, and the API on top of them.

THE THROWAWAY DATABASE. The T008 migration is not applied to the shared local database
before it is merged (workflow.md, "An unmerged migration never stays on the shared
database"). So `throwaway_db` below makes a database `t008_<unix seconds>_<8 hex>` on
the same Postgres cluster with the shared fixture (`tests/support/throwaway_db.py`,
T052): it refuses cluster-wide statements in the migrations before it creates anything,
stubs the part of Supabase's `auth` schema the migrations and the API use, applies every
file in `supabase/migrations` in name order, each in one transaction, asserts that the
cluster's roles, memberships and role settings are the same before and after, and drops
the database at the end. The API's own engine connects to it as `aibos_api`, with real
tokens from local Auth.

TWO TARGETS. Most tests run on `throwaway` and on `real` (the shared database). Until
the orchestrator applies the migrations (the merge window), `real` cases SKIP, and a
skip is not a pass. With `CI` set (GitHub sets it; its `make up` is a fresh `supabase
start`) or `REQUIRE_BUSINESS_SCHEMA=1` they FAIL instead, so a migration that did not
apply cannot hide behind a skip. T052's migration has its own flag,
`REQUIRE_RLS_PROBE_DROPPED` (`tests/support/migration_window.py`): every `real` case
waits for it too, because the API and these tests no longer name `businesses.id`. `real`
cases delete what they made (by the throwaway users, as `postgres`) before the users go.

Setup and checks that need the owner go through `psql` of
`tests/support/throwaway_db.py`, as `postgres` over a kept connection (T239); the
SQLSTATE checks (`sqlstates`) through `docker exec ... psql -U postgres`. Users are the
two real users of `auth_users`.

`businesses.id` is made by the server (T052): `authenticated` holds INSERT on the other
six columns and not on `id`, so a statement run as a user never names it. Statements
that `postgres` runs (`seed`, `sqlstates`, the bulk insert) still do."""

import re
import statistics
import time
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

import httpx
import pytest
from aibos_api.app import create_app
from aibos_api.core import db
from aibos_api.core.db import (
    SessionFactory,
    create_engine,
    create_session_factory,
    session_scope,
)
from aibos_api.core.errors import AppError
from aibos_api.core.settings import Settings
from aibos_api.modules.identity import businesses
from aibos_api.modules.identity._auth_context import apply_user_context
from aibos_api.modules.identity.businesses import Role, require_role
from aibos_api.modules.identity.service import UserContext, user_session_scope
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from tests.support.migration_window import flag_is_on, require_t052, t315_applied
from tests.support.throwaway_db import (
    API_LOGIN_OF,
    MIGRATIONS,
    STALE_SECONDS,
    WORKER_LOGIN_OF,
    JobPrincipal,
    name_pattern,
    psql,
    sql_literal,
    sqlstates,
    sweep_stale_databases,
    throwaway_database,
    worker_password_from_environment,
)

pytestmark = pytest.mark.anyio

DB_PREFIX = "t008_"
DB_NAME = name_pattern(DB_PREFIX)
ABSENT = "the T008 migration is not applied to this database"

CATEGORIES = ("hair_salon", "barbershop", "nail_studio", "beauty_salon", "other")


class AuthUser(Protocol):
    @property
    def id(self) -> uuid.UUID: ...
    @property
    def token(self) -> str: ...


AuthUsers = tuple[AuthUser, AuthUser]
AdminSql = Callable[[str], list[str]]


def bearer(user: AuthUser) -> dict[str, str]:
    return {"Authorization": f"Bearer {user.token}"}


# --- the throwaway database ------------------------------------------------------
# The admin path, the cluster snapshot, the scanner and the build live in
# `tests/support/throwaway_db.py` (T052), shared with the tenant-isolation harness.


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    """A fresh database with every migration applied; dropped at the end."""
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


# --- the two targets --------------------------------------------------------------


def schema_is_required() -> bool:
    """True where an unapplied real schema is a failure, not a skip: CI, and the merge
    window (`REQUIRE_BUSINESS_SCHEMA=1`)."""
    return flag_is_on("CI") or flag_is_on("REQUIRE_BUSINESS_SCHEMA")


@dataclass(frozen=True)
class Target:
    """One database the tests run against, and how to reach it."""

    name: str
    database: str
    settings: Settings

    def sql(self, sql: str) -> list[str]:
        return psql(self.database, sql)

    def sqlstates(self, cases: dict[str, str]) -> dict[str, str | None]:
        return sqlstates(self.database, cases)


def settings_for(settings: Settings, database: str) -> Settings:
    url = settings.engine_url.set(database=database)
    if database in API_LOGIN_OF:  # T043 mode B: the stand-in API login of this database
        login, password = API_LOGIN_OF[database]
        url = url.set(username=login, password=password)
    value = SecretStr(url.render_as_string(hide_password=False))
    update: dict[str, Any] = {"database_url": value}
    # The worker's login on this database too (T043): the stand-in in mode B, the real
    # `aibos_worker` (from `WORKER_DATABASE_URL`) where it exists. A test that opens a
    # job scope builds its engine with `login="worker"` from these settings.
    worker_url = None
    if database in WORKER_LOGIN_OF:
        login, password = WORKER_LOGIN_OF[database]
        worker_url = url.set(username=login, password=password)
    elif settings.worker_database_url.get_secret_value():
        worker_url = settings.worker_engine_url.set(database=database)
    if worker_url is not None:
        update["worker_database_url"] = SecretStr(
            worker_url.render_as_string(hide_password=False)
        )
    return settings.model_copy(update=update)


def worker_settings(
    settings: Settings, database: str, principal: JobPrincipal
) -> Settings:
    """`settings` on the WORKER login (T043): the engine a test builds when it opens a
    job scope, which the API login can no longer do. Mode B: the stand-in worker and its
    random password; mode A (the real `aibos_worker` exists): the password of
    `WORKER_DATABASE_URL`, from the environment or the root `.env` that `make up`
    writes. A missing one FAILS the test (a broken stack, not a skip: CI could not
    tell); the only declared skip is the pre-window `T043_ABSENT` one, from
    `require_t043`. Both URL settings carry the worker login: `database_url` for the
    engines the tests still build the old way, `worker_database_url` for
    `create_engine(login="worker")`."""
    password = principal.password or worker_password_from_environment()
    url = settings.engine_url.set(
        database=database, username=principal.login, password=password
    )
    value = SecretStr(url.render_as_string(hide_password=False))
    return settings.model_copy(
        update={"database_url": value, "worker_database_url": value}
    )


def worker_engine(
    settings: Settings, database: str, principal: JobPrincipal
) -> AsyncEngine:
    """The engine a test opens a job scope on (T043 step 5): `create_engine(...,
    login="worker")` on `worker_settings`, so it carries the worker guard that
    `business_scope` now requires. The caller disposes it. A test that also acts as a
    user (seeds, enqueues, serves a route) keeps a second engine on the API login."""
    return create_engine(worker_settings(settings, database, principal), login="worker")


@pytest.fixture(params=["throwaway", "real"])
def target(
    request: pytest.FixtureRequest, settings: Settings, auth_users: AuthUsers
) -> Iterator[Target]:
    if request.param == "throwaway":
        database = request.getfixturevalue("throwaway_db")
    else:
        database = "postgres"
        present = "select to_regclass('public.businesses') is not null"
        if psql(database, present) != ["t"]:
            if schema_is_required():
                pytest.fail(ABSENT + " (CI or REQUIRE_BUSINESS_SCHEMA is set)")
            pytest.skip(ABSENT)
        # T052's migration too: the API and these tests no longer name `businesses.id`.
        require_t052(database)
    made = Target(request.param, database, settings_for(settings, database))
    ids = ", ".join(f"'{u.id}'" for u in auth_users)
    try:
        yield made
    finally:
        # Only what this run's two users made; memberships go with their business.
        where = f"created_by in ({ids})" if made.name == "real" else "true"
        made.sql(f"delete from public.businesses where {where}")


@pytest.fixture
def throwaway(throwaway_db: str, settings: Settings) -> Iterator[Target]:
    made = Target("throwaway", throwaway_db, settings_for(settings, throwaway_db))
    try:
        yield made
    finally:
        made.sql("delete from public.businesses")


@pytest.fixture
async def factory(target: Target) -> AsyncIterator[SessionFactory]:
    engine = create_engine(target.settings)
    try:
        yield create_session_factory(engine)
    finally:
        await engine.dispose()


@pytest.fixture
async def http(target: Target) -> AsyncIterator[httpx.AsyncClient]:
    """The real app (real JWKS) on `target`'s database, through ASGI, no lifespan."""
    app = create_app(target.settings)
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


# --- seeding as postgres, and reading back ----------------------------------------


@dataclass(frozen=True)
class Seed:
    owner: uuid.UUID  # the creator, and the member who gets `role`
    name: str = "Salon"
    role: str = "owner"
    created_at: datetime | None = None
    id: uuid.UUID | None = None


def seed(target: Target, *seeds: Seed) -> list[uuid.UUID]:
    """Insert businesses with one membership each, as `postgres`."""
    ids = [s.id or uuid.uuid4() for s in seeds]
    businesses_sql, members_sql = [], []
    for made, s in zip(ids, seeds, strict=True):
        stamp = (s.created_at or datetime.now(UTC)).isoformat()
        businesses_sql.append(
            f"('{made}', {sql_literal(s.name)}, 'Asia/Jerusalem', 'hair_salon', "
            f"'{s.owner}', '{stamp}')"
        )
        members_sql.append(f"('{made}', '{s.owner}', '{s.role}')")
    target.sql(
        "insert into public.businesses "
        "(id, name, time_zone, category, created_by, created_at) values "
        + ", ".join(businesses_sql)
        + "; insert into public.business_members (business_id, user_id, role) values "
        + ", ".join(members_sql)
    )
    return ids


def state(target: Target, business_ids: list[uuid.UUID]) -> list[str]:
    """The rows of these businesses and their memberships, as `postgres` sees them.
    Only the given ids: on the shared database other processes make businesses too."""
    ids = ", ".join(f"'{i}'" for i in business_ids)
    return target.sql(
        "select b.id, b.name, b.time_zone, b.category, b.created_by, m.user_id, m.role "
        "from public.businesses b left join public.business_members m "
        f"on m.business_id = b.id where b.id in ({ids}) order by b.id, m.user_id"
    )


async def refusal_detail(
    factory: SessionFactory, who: uuid.UUID, sql: str, /, **params: Any
) -> tuple[str | None, str | None]:
    """Run `sql` as `user` in its own transaction: the SQLSTATE and the database's own
    message it raised, or `(None, None)` if it worked."""
    try:
        async with user_session_scope(factory, UserContext(user_id=who)) as session:
            await session.execute(text(sql), params)
    except DBAPIError as exc:
        return str(getattr(exc.orig, "sqlstate", None)), str(exc.orig)
    return None, None


async def refusal(
    factory: SessionFactory, who: uuid.UUID, sql: str, /, **params: Any
) -> str | None:
    """The SQLSTATE `sql` raised as `user`, or None."""
    return (await refusal_detail(factory, who, sql, **params))[0]


async def refusal_message(
    factory: SessionFactory, who: uuid.UUID, sql: str, /, **params: Any
) -> str | None:
    """The database's own message `sql` raised as `user`, or None."""
    return (await refusal_detail(factory, who, sql, **params))[1]


async def read_ids(
    factory: SessionFactory, who: uuid.UUID, sql: str, /, **params: Any
) -> list[Any]:
    async with user_session_scope(factory, UserContext(user_id=who)) as session:
        return [row[0] for row in (await session.execute(text(sql), params)).all()]


# --- criterion 1: the fixture -----------------------------------------------------


def test_fresh_database_every_migration_applied_and_no_cluster_change(
    throwaway_db: str,
) -> None:
    # The fixture asserted the before-and-after catalogs; here: what it built is there.
    assert psql(
        throwaway_db, "select to_regclass('public.businesses') is not null"
    ) == ["t"]
    assert psql(
        throwaway_db, "select to_regclass('public.business_members') is not null"
    ) == ["t"]
    assert DB_NAME.match(throwaway_db)


@pytest.mark.parametrize(
    ("env", "required"),
    [
        ({"REQUIRE_BUSINESS_SCHEMA": "1"}, True),
        ({"REQUIRE_BUSINESS_SCHEMA": "true"}, True),
        ({"REQUIRE_BUSINESS_SCHEMA": "yes"}, True),
        ({"REQUIRE_BUSINESS_SCHEMA": "0"}, False),
        ({"REQUIRE_BUSINESS_SCHEMA": "false"}, False),
        ({"REQUIRE_BUSINESS_SCHEMA": ""}, False),
        ({"CI": "true"}, True),
        ({"CI": "1"}, True),
        ({"CI": "false"}, False),
        ({}, False),
    ],
)
def test_a_missing_real_schema_fails_where_it_is_required_and_only_there(
    monkeypatch: pytest.MonkeyPatch, env: dict[str, str], required: bool
) -> None:
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("REQUIRE_BUSINESS_SCHEMA", raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    assert schema_is_required() is required


def test_fresh_database_a_stale_throwaway_is_swept_and_a_recent_one_is_kept(
    throwaway_db: str,
) -> None:
    stale = f"{DB_PREFIX}{int(time.time()) - 2 * STALE_SECONDS}_deadbeef"
    recent = f"{DB_PREFIX}{int(time.time())}_cafebabe"
    for name in (stale, recent):
        psql("postgres", f'create database "{name}"')
    try:
        sweep_stale_databases(DB_PREFIX)
        left = psql(
            "postgres", "select datname from pg_database where datname like 't008\\_%'"
        )
        assert stale not in left
        assert recent in left
        assert throwaway_db in left  # this run's own database is never touched
    finally:
        for name in (stale, recent):
            psql("postgres", f'drop database if exists "{name}" with (force)')


# --- criterion 2: shape -----------------------------------------------------------


COLUMNS = {
    "businesses": [
        "id|uuid|NO|true",
        "name|text|NO|false",
        "time_zone|text|NO|false",
        "category|text|NO|false",
        "created_by|uuid|NO|true",
        "created_at|timestamp with time zone|NO|true",
        "updated_at|timestamp with time zone|NO|true",
    ],
    "business_members": [
        "business_id|uuid|NO|false",
        "user_id|uuid|NO|false",
        "role|text|NO|false",
        "created_at|timestamp with time zone|NO|true",
        "updated_at|timestamp with time zone|NO|true",
    ],
}


# Only T008's two tables: a later migration's tables, keys and policies in `public` must
# not turn these tests red (the whole-schema view is the tenant-isolation suite's).
OURS = (
    "conrelid in ('public.businesses'::regclass, 'public.business_members'::regclass)"
)
OUR_TABLES = "('businesses', 'business_members')"


def compact(definition: str) -> str:
    return re.sub(r"[\s()\[\],]+", " ", definition).strip()


def test_shape_columns_types_nullability_and_defaults(target: Target) -> None:
    for table, expected in COLUMNS.items():
        found = target.sql(
            "select column_name, data_type, is_nullable, column_default is not null "
            "from information_schema.columns "
            f"where table_schema = 'public' and table_name = '{table}' "
            "order by ordinal_position"
        )
        assert found == [
            line.replace("true", "t").replace("false", "f") for line in expected
        ]
    default = target.sql(
        "select column_default from information_schema.columns where table_schema = "
        "'public' and table_name = 'businesses' and column_name = 'created_by'"
    )
    assert default == ["auth.uid()"]
    # `id` is made by the server (T052): `authenticated` cannot name it.
    assert target.sql(
        "select column_default from information_schema.columns where table_schema = "
        "'public' and table_name = 'businesses' and column_name = 'id'"
    ) == ["gen_random_uuid()"]


def test_shape_checks_keys_indexes_and_foreign_keys(target: Target) -> None:
    checks = target.sql(
        "select conrelid::regclass, conname, pg_get_constraintdef(oid) "
        "from pg_constraint "
        f"where contype = 'c' and {OURS} order by 2"
    )
    assert sorted(compact(line) for line in checks) == sorted(
        compact(line)
        for line in [
            (
                "business_members|business_members_role_check|CHECK ((role = ANY "
                "(ARRAY['owner'::text, 'administrator'::text, 'operator'::text, "
                "'viewer'::text])))"
            ),
            (
                "businesses|businesses_category_check|CHECK ((category = ANY "
                "(ARRAY['hair_salon'::text, 'barbershop'::text, 'nail_studio'::text, "
                "'beauty_salon'::text, 'other'::text])))"
            ),
            (
                "businesses|businesses_name_check|CHECK (((name = btrim(name)) AND "
                "((char_length(name) >= 1) AND (char_length(name) <= 120))))"
            ),
            (
                "businesses|businesses_time_zone_check|CHECK "
                "(((char_length(time_zone) >= 1) AND (char_length(time_zone) <= 64)))"
            ),
        ]
    )
    keys = target.sql(
        "select conrelid::regclass, conname, pg_get_constraintdef(oid) "
        "from pg_constraint "
        f"where contype = 'p' and {OURS} order by 1, 2"
    )
    assert sorted(keys) == sorted(
        [
            (
                "business_members|business_members_pkey|"
                "PRIMARY KEY (business_id, user_id)"
            ),
            "businesses|businesses_pkey|PRIMARY KEY (id)",
        ]
    )
    index = target.sql(
        "select indexdef from pg_indexes where schemaname = 'public' "
        "and indexname = 'business_members_user_id_business_id_idx'"
    )
    assert index == [
        (
            "CREATE INDEX business_members_user_id_business_id_idx "
            "ON public.business_members USING btree (user_id, business_id)"
        )
    ]
    foreign = target.sql(
        "select conrelid::regclass, confrelid::regclass, confdeltype, "
        f"pg_get_constraintdef(oid) from pg_constraint where contype = 'f' and {OURS} "
        "order by 1, 2"
    )
    assert sorted(foreign) == sorted(
        [
            (
                "business_members|auth.users|c|FOREIGN KEY (user_id) "
                "REFERENCES auth.users(id) ON DELETE CASCADE"
            ),
            (
                "business_members|businesses|c|FOREIGN KEY (business_id) "
                "REFERENCES businesses(id) ON DELETE CASCADE"
            ),
        ]
    )


JOB_ROLE_NAME = re.compile(r"aibos_job|t047j_[0-9a-f]{8}|t043j_[0-9a-f]{8}")


def job_role_on(target: Target) -> str | None:
    """The role T047's policy on `businesses` is `to` (the real `aibos_job`, or the
    throwaway name of the fixture's mode B), or None where T047 is not applied (`real`
    before the merge window). A throwaway database always has it; and the name must be
    one of those two shapes, so a policy `to` anyone else is not read as the job's."""
    rows = target.sql(
        "select roles::text from pg_policies where schemaname = 'public' "
        "and tablename = 'businesses' and policyname = 'businesses_select_job'"
    )
    if not rows:
        assert target.name != "throwaway", "T047's policy is missing from the build"
        return None
    name = rows[0].strip("{}")
    assert JOB_ROLE_NAME.fullmatch(name), rows
    return name


def test_shape_row_security_owner_and_the_five_policies(target: Target) -> None:
    flags = target.sql(
        "select relname, relrowsecurity, relforcerowsecurity, relowner::regrole "
        "from pg_class where relnamespace = 'public'::regnamespace and relname in "
        "('businesses', 'business_members') order by 1"
    )
    assert flags == ["business_members|t|t|postgres", "businesses|t|t|postgres"]
    policies = target.sql(
        "select tablename, policyname, cmd, roles::text, permissive from pg_policies "
        f"where schemaname = 'public' and tablename in {OUR_TABLES} order by 1, 2"
    )
    expected = [
        "business_members|business_members_insert|INSERT|{authenticated}|PERMISSIVE",
        "business_members|business_members_select|SELECT|{authenticated}|PERMISSIVE",
        "businesses|businesses_insert|INSERT|{authenticated}|PERMISSIVE",
        "businesses|businesses_select|SELECT|{authenticated}|PERMISSIVE",
    ]
    # T047 adds one policy, `to` the job role. Exactly this row, exactly that table.
    job = job_role_on(target)
    if job is not None:
        expected.append(f"businesses|businesses_select_job|SELECT|{{{job}}}|PERMISSIVE")
    assert sorted(policies) == sorted(expected)
    # The brief says "five policies" but lists four; four is what the scope names.
    # Expressions span several lines: take each table's text as one string.
    for table in ("businesses", "business_members"):
        clauses = "\n".join(
            target.sql(
                "select coalesce(qual, '') || ' ' || coalesce(with_check, '') "
                "from pg_policies where schemaname = 'public' "
                f"and tablename = '{table}'"
            )
        )
        # Every use is the once-per-statement form `(select auth.uid())`.
        assert clauses.count("auth.uid()") >= 2
        assert clauses.count("auth.uid()") == clauses.count("SELECT auth.uid()")
        assert "email" not in clauses.lower()
        assert "phone" not in clauses.lower()


# --- criterion 3: grants ----------------------------------------------------------

TABLES = ("businesses", "business_members")
PRIVILEGES = (
    "SELECT",
    "INSERT",
    "UPDATE",
    "DELETE",
    "TRUNCATE",
    "REFERENCES",
    "TRIGGER",
)


ROOT_INSERT_COLUMNS = (
    "category",
    "created_at",
    "created_by",
    "name",
    "time_zone",
    "updated_at",
)
OWNER_ACL = "postgres=arwdDxtm/postgres"


def test_grants_exactly_postgres_and_authenticated_select_insert(
    target: Target,
) -> None:
    # `business_members`: table-level SELECT and INSERT. `businesses` (T052):
    # table-level SELECT only, and INSERT on every column except `id`.
    expected = {
        "businesses": {OWNER_ACL, "authenticated=r/postgres"},
        "business_members": {OWNER_ACL, "authenticated=ar/postgres"},
    }
    for table, entries in expected.items():
        acl = target.sql(
            f"select relacl from pg_class where oid = 'public.{table}'::regclass"
        )
        # T047: the job role holds SELECT on `businesses` and nothing on the other.
        wanted = set(entries)
        job = job_role_on(target)
        if job is not None and table == "businesses":
            wanted.add(f"{job}=r/postgres")
        assert set(acl[0].strip("{}").split(",")) == wanted, table


def test_grants_the_root_insert_is_a_column_grant_without_id(target: Target) -> None:
    column_acls = target.sql(
        "select attname, attacl from pg_attribute "
        "where attrelid = 'public.businesses'::regclass and attnum > 0 "
        "and not attisdropped and attacl is not null order by attname"
    )
    assert column_acls == [
        f"{column}|{{authenticated=a/postgres}}" for column in ROOT_INSERT_COLUMNS
    ]
    # No column of `business_members` has an ACL of its own.
    assert target.sql(
        "select count(*) from pg_attribute "
        "where attrelid = 'public.business_members'::regclass and attacl is not null"
    ) == ["0"]
    held = target.sql(
        "select a.attname from pg_attribute a "
        "where a.attrelid = 'public.businesses'::regclass and a.attnum > 0 "
        "and not a.attisdropped and has_column_privilege("
        "'authenticated', a.attrelid, a.attnum, 'INSERT') order by 1"
    )
    assert held == list(ROOT_INSERT_COLUMNS)
    assert "id" not in held
    assert target.sql(
        "select has_table_privilege('authenticated', 'public.businesses', 'INSERT'), "
        "has_any_column_privilege('authenticated', 'public.businesses', 'INSERT'), "
        "has_column_privilege('authenticated', 'public.businesses', 'id', 'INSERT')"
    ) == ["f|t|f"]


def test_grants_nobody_else_has_any_privilege(target: Target) -> None:
    roles = ("anon", "service_role", "authenticator", "aibos_api", "aibos_queue")

    # One query for every role, table and privilege: the ones that are granted.
    def values(items: tuple[str, ...]) -> str:
        return ", ".join(f"({sql_literal(item)})" for item in items)

    granted = target.sql(
        "select r.role, t.tbl, p.priv from "
        f"(values {values((*roles, 'authenticated'))}) as r(role) "
        f"cross join (values {values(TABLES)}) as t(tbl) "
        f"cross join (values {values(PRIVILEGES)}) as p(priv) "
        "where has_table_privilege(r.role, 'public.' || t.tbl, p.priv) "
        "order by 1, 2, 3"
    )
    assert granted == [
        "authenticated|business_members|INSERT",
        "authenticated|business_members|SELECT",
        "authenticated|businesses|SELECT",
    ]
    # `has_table_privilege` reads the table-level grant only: a column grant is not in
    # it. `has_any_column_privilege` is true for a table-level or a column-level grant,
    # so nobody but `authenticated` may hold any of these on either table.
    column_privileges = ("SELECT", "INSERT", "UPDATE", "REFERENCES")
    any_column = target.sql(
        "select r.role, t.tbl, p.priv from "
        f"(values {values(roles)}) as r(role) "
        f"cross join (values {values(TABLES)}) as t(tbl) "
        f"cross join (values {values(column_privileges)}) as p(priv) "
        "where has_any_column_privilege(r.role, 'public.' || t.tbl, p.priv) "
        "order by 1, 2, 3"
    )
    assert any_column == []
    for table in TABLES:
        # PUBLIC is grantee 0 in the ACL, and in every column ACL.
        assert target.sql(
            "select count(*) from pg_class c, aclexplode(c.relacl) a "
            f"where c.oid = 'public.{table}'::regclass and a.grantee = 0"
        ) == ["0"]
        assert target.sql(
            "select count(*) from pg_attribute t, aclexplode(t.attacl) a "
            f"where t.attrelid = 'public.{table}'::regclass and a.grantee = 0"
        ) == ["0"]


def migration_file() -> Path:
    found = sorted(MIGRATIONS.glob("*_businesses.sql"))
    assert len(found) == 1
    return found[0]


def test_grants_no_role_no_membership_and_one_narrow_function() -> None:
    sql = migration_file().read_text(encoding="utf-8")
    cluster_wide = re.compile(
        r"create role|alter role|grant [a-z_]+ to aibos", re.IGNORECASE
    )
    assert cluster_wide.findall(sql) == []
    functions = re.findall(
        r"create (?:or replace )?function ([\w.]+)", sql, re.IGNORECASE
    )
    assert functions == ["private.is_business_member"]
    # The one function: definer, pinned search path, executable by `authenticated` only.
    assert "security definer" in sql
    assert "set search_path = ''" in sql
    grants = re.findall(r"grant execute on function [^;]+ to ([a-z_]+);", sql)
    assert grants == ["authenticated"]


def test_the_function_acl_search_path_and_owner(target: Target) -> None:
    found = target.sql(
        "select p.prosecdef, p.proowner::regrole, "
        "p.proconfig = array['search_path=\"\"'], p.proacl::text, "
        "p.prosrc ~ 'auth\\.', o.rolbypassrls "
        "from pg_proc p join pg_roles o on o.oid = p.proowner "
        "where p.oid = 'private.is_business_member(uuid)'::regprocedure"
    )
    # Definer, owned by `postgres`, empty search path, executable by `authenticated`
    # only, and the body calls nothing of Supabase's (S1: `auth.uid()` is not fully
    # qualified inside). The owner must bypass RLS, or the function would always say no
    # (S3: it fails closed, but members would not see their business).
    assert found == ["t|postgres|t|{postgres=X/postgres,authenticated=X/postgres}|f|t"]
    probes = ("anon", "service_role", "authenticator", "aibos_api", "aibos_queue")
    assert (
        target.sql(
            "select r.role from (values "
            + ", ".join(f"({sql_literal(r)})" for r in probes)
            + ") as r(role) where has_function_privilege("
            "r.role, 'private.is_business_member(uuid)', 'EXECUTE')"
        )
        == []
    )
    # T315 gave the API login USAGE on `private` for the webhook's lookup (the one
    # function there it may execute); `real` has the older answer until the window.
    # The API login is `aibos_api`, or its stand-in on a database made before T043's
    # window (the grants went to the stand-in).
    api_login = API_LOGIN_OF.get(target.database, ("aibos_api", ""))[0]
    api_usage = "t" if t315_applied(target.database) else "f"
    assert target.sql(
        f"select has_schema_privilege('{api_login}', 'private', 'USAGE'), "
        "has_schema_privilege('authenticated', 'private', 'USAGE')"
    ) == [f"{api_usage}|t"]


def test_migration_sorts_after_the_ones_that_were_already_merged() -> None:
    assert migration_file().name > "20261128164214_procrastinate_schema.sql"


# --- criterion 5: no email or phone authorization ---------------------------------


def test_no_email_or_phone_in_the_migration_or_the_service() -> None:
    for path in (migration_file(), Path(businesses.__file__ or "")):
        content = path.read_text(encoding="utf-8").lower()
        assert "email" not in content, path
        assert "phone" not in content, path


# --- criterion 4: fail closed without a context -----------------------------------


async def test_fail_closed_aibos_api_without_a_context_is_refused(
    target: Target, factory: SessionFactory, auth_users: AuthUsers
) -> None:
    user_a, _ = auth_users
    seed(target, Seed(user_a.id))
    for table in TABLES:
        for statement in (
            f"select count(*) from public.{table}",
            f"insert into public.{table} default values",
            f"update public.{table} set created_at = now()",
            f"delete from public.{table}",
        ):
            with pytest.raises(DBAPIError) as excinfo:
                async with session_scope(factory) as session:
                    await session.execute(text(statement))
            assert getattr(excinfo.value.orig, "sqlstate", None) == "42501", statement


async def test_fail_closed_authenticated_without_claims_sees_and_inserts_nothing(
    target: Target, factory: SessionFactory, auth_users: AuthUsers
) -> None:
    user_a, _ = auth_users
    (business,) = seed(target, Seed(user_a.id))
    async with session_scope(factory) as session:
        await session.execute(text("select set_config('role', 'authenticated', true)"))
        for table in TABLES:
            count = await session.execute(text(f"select count(*) from public.{table}"))
            assert count.scalar_one() == 0
    # No `id` here: naming it would be refused for the privilege (T052), and this case
    # is about the policy, which has no user to compare `created_by` with.
    statements: list[tuple[str, dict[str, Any]]] = [
        (
            (
                "insert into public.businesses (name, time_zone, category, created_by) "
                "values ('x', 'UTC', 'other', :user)"
            ),
            {"user": user_a.id},
        ),
        (
            (
                "insert into public.business_members (business_id, user_id, role) "
                "values (:id, :user, 'owner')"
            ),
            {"id": business, "user": user_a.id},
        ),
    ]
    for sql, params in statements:
        with pytest.raises(DBAPIError) as excinfo:
            async with session_scope(factory) as session:
                await session.execute(
                    text("select set_config('role', 'authenticated', true)")
                )
                await session.execute(text(sql), params)
        assert getattr(excinfo.value.orig, "sqlstate", None) == "42501"
        assert "row-level security" in str(excinfo.value.orig), sql


# --- criteria 6 to 8: isolation at the SQL level ----------------------------------


async def test_isolation_b_cannot_read_a_s_rows(
    target: Target, factory: SessionFactory, auth_users: AuthUsers
) -> None:
    user_a, user_b = auth_users
    business_a, business_b = seed(target, Seed(user_a.id, "A"), Seed(user_b.id, "B"))
    assert await read_ids(factory, user_b.id, "select id from public.businesses") == [
        business_b
    ]
    assert (
        await read_ids(
            factory,
            user_b.id,
            "select id from public.businesses where id = :id",
            id=business_a,
        )
        == []
    )
    members = await read_ids(
        factory, user_b.id, "select business_id from public.business_members"
    )
    assert members == [business_b]
    assert (
        await read_ids(
            factory,
            user_b.id,
            "select user_id from public.business_members where business_id = :id",
            id=business_a,
        )
        == []
    )
    # A still sees only A's.
    assert await read_ids(factory, user_a.id, "select id from public.businesses") == [
        business_a
    ]


async def test_isolation_b_cannot_write_into_a_s_business_or_as_anyone_else(
    target: Target, factory: SessionFactory, auth_users: AuthUsers
) -> None:
    user_a, user_b = auth_users
    business_a, business_b = seed(target, Seed(user_a.id, "A"), Seed(user_b.id, "B"))
    before = state(target, [business_a, business_b])
    member = (
        "insert into public.business_members (business_id, user_id, role) "
        "values (:business, :user, :role)"
    )
    cases: dict[str, tuple[str, dict[str, Any], str]] = {
        # (sql, params, expected SQLSTATE)
        **{
            f"b into a's business as {role}": (
                member,
                {"business": business_a, "user": user_b.id, "role": role},
                "42501",
            )
            for role in ("owner", "administrator", "operator", "viewer")
        },
        "a into b's business": (
            member,
            {"business": business_b, "user": user_a.id, "role": "owner"},
            "42501",
        ),
        "b into a business that does not exist": (
            member,
            {"business": uuid.uuid4(), "user": user_b.id, "role": "owner"},
            # the policy, not 23503: the error does not tell whether an id exists
            "42501",
        ),
        **{
            f"b into own business as {role}": (
                member,
                {"business": business_b, "user": user_b.id, "role": role},
                "42501",
            )
            for role in ("administrator", "operator", "viewer")
        },
        "b into own business as owner again": (
            member,
            {"business": business_b, "user": user_b.id, "role": "owner"},
            "23505",  # allowed by the policy; the row already exists
        ),
        "business with created_by = a": (
            (
                "insert into public.businesses (name, time_zone, category, created_by) "
                "values ('x', 'UTC', 'other', :creator)"
            ),
            {"creator": user_a.id},
            "42501",
        ),
    }
    for label, (sql, params, expected) in cases.items():
        assert await refusal(factory, user_b.id, sql, **params) == expected, label
    # The forge is refused by the policy, not by a missing privilege: it does not name
    # `id` (naming it gives "permission denied for table", which would pass for the
    # wrong reason), so the message is the policy's.
    forged = cases["business with created_by = a"]
    message = await refusal_message(factory, user_b.id, forged[0], **forged[1])
    assert message is not None and "row-level security" in message, message
    for table, victim in (("businesses", "id"), ("business_members", "business_id")):
        for who, business in ((user_b.id, business_a), (user_b.id, business_b)):
            for sql in (
                f"update public.{table} set created_at = now() where {victim} = :id",
                f"delete from public.{table} where {victim} = :id",
            ):
                assert await refusal(factory, who, sql, id=business) == "42501", sql
    assert state(target, [business_a, business_b]) == before  # nothing changed


async def test_isolation_the_creator_inserts_a_business_and_their_own_membership(
    target: Target, factory: SessionFactory, auth_users: AuthUsers
) -> None:
    user_a, user_b = auth_users
    async with user_session_scope(factory, UserContext(user_id=user_a.id)) as session:
        # The server makes the id, and RETURNING hands it back: it passes the SELECT
        # policy through the `created_by` clause, before any membership exists.
        business = (
            await session.execute(
                text(
                    "insert into public.businesses (name, time_zone, category) "
                    "values ('Mine', 'UTC', 'other') returning id"
                )
            )
        ).scalar_one()
        assert isinstance(business, uuid.UUID)
        # The creator can see it before any membership exists (the `created_by` clause).
        seen = await session.execute(
            text("select count(*) from public.businesses where id = :id"),
            {"id": business},
        )
        assert seen.scalar_one() == 1
        await session.execute(
            text(
                "insert into public.business_members (business_id, user_id, role) "
                "values (:id, :user, 'owner')"
            ),
            {"id": business, "user": user_a.id},
        )
    assert await read_ids(factory, user_b.id, "select id from public.businesses") == []
    assert target.sql(
        f"select created_by, (select role from public.business_members where "
        f"business_id = '{business}') from public.businesses where id = '{business}'"
    ) == [f"{user_a.id}|owner"]


def test_values_role_and_category_checks(target: Target, auth_users: AuthUsers) -> None:
    user_a, _ = auth_users
    (business,) = seed(target, Seed(user_a.id))
    cases: dict[str, str] = {}
    for index, role in enumerate(("Owner", "admin", "")):
        cases[f"role{index}"] = (
            "insert into public.business_members (business_id, user_id, role) "
            f"values ('{business}', '{user_a.id}', {sql_literal(role)})"
        )
    for index, category in enumerate(("clinic", "Hair_salon", "")):
        cases[f"category{index}"] = (
            "insert into public.businesses (id, name, time_zone, category, created_by) "
            "values (gen_random_uuid(), 'x', 'UTC', "
            f"{sql_literal(category)}, '{user_a.id}')"
        )
    for index, category in enumerate(CATEGORIES):
        cases[f"good{index}"] = (
            "insert into public.businesses (id, name, time_zone, category, created_by) "
            f"values (gen_random_uuid(), 'x', 'UTC', '{category}', '{user_a.id}')"
        )
    found = target.sqlstates(cases)
    assert {k: v for k, v in found.items() if not k.startswith("good")} == {
        "role0": "23514",
        "role1": "23514",
        "role2": "23514",
        "category0": "23514",
        "category1": "23514",
        "category2": "23514",
    }
    assert all(found[f"good{i}"] is None for i in range(len(CATEGORIES)))


def test_values_name_and_time_zone_checks(
    target: Target, auth_users: AuthUsers
) -> None:
    user_a, _ = auth_users

    def business(name: str, zone: str = "UTC") -> str:
        return (
            "insert into public.businesses (id, name, time_zone, category, created_by) "
            f"values (gen_random_uuid(), {sql_literal(name)}, {sql_literal(zone)}, "
            f"'other', '{user_a.id}')"
        )

    found = target.sqlstates(
        {
            "empty": business(""),
            "padded": business(" x "),
            "long": business("x" * 121),
            "max": business("ש" * 120),
            "no zone": business("x", ""),
            "long zone": business("x", "z" * 65),
            "max zone": business("x", "z" * 64),
        }
    )
    assert found == {
        "empty": "23514",
        "padded": "23514",
        "long": "23514",
        "max": None,
        "no zone": "23514",
        "long zone": "23514",
        "max zone": None,
    }


# --- criteria 9 to 13: the HTTP API -----------------------------------------------


def counts(target: Target, user: AuthUser) -> tuple[int, int]:
    businesses_made = target.sql(
        f"select count(*) from public.businesses where created_by = '{user.id}'"
    )
    members = target.sql(
        f"select count(*) from public.business_members where user_id = '{user.id}'"
    )
    return int(businesses_made[0]), int(members[0])


async def test_create_returns_the_view_and_writes_one_business_and_one_owner_row(
    target: Target, http: httpx.AsyncClient, auth_users: AuthUsers
) -> None:
    user_a, _ = auth_users
    body = {
        "name": "  סלון דנה  ",
        "time_zone": "Asia/Jerusalem",
        "category": "hair_salon",
    }
    response = await http.post("/v1/businesses", json=body, headers=bearer(user_a))
    assert response.status_code == 201, response.text
    view = response.json()
    assert set(view) == {"id", "name", "time_zone", "category", "role", "created_at"}
    # The server made the id (`gen_random_uuid()`, T052): a v4 UUID.
    assert uuid.UUID(view["id"]).version == 4
    assert view["name"] == "סלון דנה"
    assert view["time_zone"] == "Asia/Jerusalem"
    assert view["category"] == "hair_salon"
    assert view["role"] == "owner"
    assert "created_by" not in response.text
    stored = target.sql(
        "select b.created_by, b.name, m.user_id, m.role from public.businesses b "
        "join public.business_members m on m.business_id = b.id "
        f"where b.id = '{view['id']}'"
    )
    assert stored == [f"{user_a.id}|סלון דנה|{user_a.id}|owner"]
    # A second create makes a second business (WS-2); other zones are accepted.
    for zone in ("UTC", "Europe/London"):
        again = await http.post(
            "/v1/businesses",
            json={**body, "time_zone": zone, "category": "barbershop"},
            headers=bearer(user_a),
        )
        assert again.status_code == 201, again.text
        assert again.json()["time_zone"] == zone
    assert counts(target, user_a) == (3, 3)


BAD_CREATE: list[tuple[str, Any]] = [
    ("missing name", {"time_zone": "UTC", "category": "other"}),
    ("empty name", {"name": "", "time_zone": "UTC", "category": "other"}),
    ("spaces name", {"name": "   ", "time_zone": "UTC", "category": "other"}),
    ("121 characters", {"name": "x" * 121, "time_zone": "UTC", "category": "other"}),
    ("newline", {"name": "a\nb", "time_zone": "UTC", "category": "other"}),
    ("tab", {"name": "a\tb", "time_zone": "UTC", "category": "other"}),
    ("NUL", {"name": "a\u0000b", "time_zone": "UTC", "category": "other"}),
    ("name number", {"name": 3, "time_zone": "UTC", "category": "other"}),
    *[
        (f"name {name!r}", {"name": name, "time_zone": "UTC", "category": "other"})
        for name in (
            "\u200b",  # zero-width space: nothing visible
            "\ufeff",  # byte order mark
            "\u200ea",  # left-to-right mark (Cf)
            "\u202eevil",  # bidi override
            "a\u2066b",  # bidi isolate
            "a\u2028b",  # line separator
            "a\u2029b",  # paragraph separator
            "!!!",  # no letter or digit
            " - . ",
        )
    ],
    ("missing zone", {"name": "x", "category": "other"}),
    *[
        (f"zone {zone!r}", {"name": "x", "time_zone": zone, "category": "other"})
        for zone in (
            "",
            "Asia/Jeruslem",
            "asia/jerusalem",
            "+02:00",
            "GMT+2 ",
            " Asia/Jerusalem",
            "../../etc/passwd",
            "z" * 200,
            None,
            3,
            "Factory",  # the tz database's placeholder zone
            "EST",  # no Area/Location form
            "GMT",
            "Israel",
            "Etc/GMT+2",  # an offset zone
        )
    ],
    ("missing category", {"name": "x", "time_zone": "UTC"}),
    *[
        (f"category {value!r}", {"name": "x", "time_zone": "UTC", "category": value})
        for value in ("", "Hair_Salon", "clinic", None)
    ],
    *[
        (
            f"extra {key}",
            {"name": "x", "time_zone": "UTC", "category": "other", key: "v"},
        )
        for key in ("id", "created_by", "role")
    ],
]


async def test_create_bad_input_is_422_and_writes_nothing(
    target: Target, http: httpx.AsyncClient, auth_users: AuthUsers
) -> None:
    user_a, _ = auth_users
    before = counts(target, user_a)
    # A lone surrogate cannot be encoded by the client library: send the JSON escape as
    # raw bytes. The model refuses it (422); it would otherwise be a 500.
    raw = b'{"name": "a\\ud800b", "time_zone": "UTC", "category": "other"}'
    for label, body in [*BAD_CREATE, ("lone surrogate", raw)]:
        if isinstance(body, bytes):
            response = await http.post(
                "/v1/businesses",
                content=body,
                headers={**bearer(user_a), "Content-Type": "application/json"},
            )
        else:
            response = await http.post(
                "/v1/businesses", json=body, headers=bearer(user_a)
            )
        assert response.status_code == 422, (label, response.text)
        error = response.json()["error"]
        assert error["code"] == "validation_error", label
        for detail in error["details"]:
            assert set(detail) == {"loc", "msg", "type"}, label
        for echoed in ("../../etc/passwd", "Asia/Jeruslem", "clinic"):
            assert echoed not in response.text, (label, response.text)
    assert counts(target, user_a) == before
    # The edge of the limit: 120 Hebrew characters are accepted.
    good = {"name": "ש" * 120, "time_zone": "UTC", "category": "other"}
    ok = await http.post("/v1/businesses", json=good, headers=bearer(user_a))
    assert ok.status_code == 201, ok.text
    # The pinned zone policy: `UTC`, `Etc/UTC` and `Area/Location` names are accepted.
    for zone in ("Etc/UTC", "America/Argentina/Buenos_Aires"):
        body = {"name": "סלון 2", "time_zone": zone, "category": "other"}
        again = await http.post("/v1/businesses", json=body, headers=bearer(user_a))
        assert again.status_code == 201, (zone, again.text)


async def test_create_is_atomic_when_the_membership_insert_fails(
    target: Target,
    http: httpx.AsyncClient,
    auth_users: AuthUsers,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    user_a, _ = auth_users
    name = f"atomic-{uuid.uuid4().hex}"
    # A role the policy refuses (it runs before the check constraint): the second
    # insert fails after the first one went in.
    monkeypatch.setattr(
        businesses, "_CREATOR_ROLE", type("R", (), {"value": "bogus"})()
    )
    response = await http.post(
        "/v1/businesses",
        json={"name": name, "time_zone": "UTC", "category": "other"},
        headers=bearer(user_a),
    )
    assert response.status_code == 500, response.text
    assert response.json()["error"]["code"] == "internal_error"
    # It failed at the SECOND statement (the membership), not before the first one.
    logged = capsys.readouterr().out
    assert "[SQL: insert into public.business_members" in logged
    assert "violates row-level security policy for table" in logged
    assert "business_members" in logged
    assert target.sql(
        f"select count(*) from public.businesses where name = '{name}'"
    ) == ["0"]
    # No audit assertion here (T010 review Q2): this fails at the membership insert,
    # before either audit write, so "0 audit rows" could not fail. The audit rollbacks
    # are in `test_audit_events.py`: `..._is_atomic_when_the_audit_write_fails` and
    # `..._rolls_back_the_first_event_when_the_second_fails`.


async def test_list_is_the_callers_businesses_in_order_and_empty_for_a_new_user(
    target: Target, http: httpx.AsyncClient, auth_users: AuthUsers
) -> None:
    user_a, user_b = auth_users
    empty = await http.get("/v1/businesses", headers=bearer(user_b))
    assert empty.status_code == 200, empty.text
    assert empty.json() == {"businesses": []}
    start = datetime(2026, 1, 1, tzinfo=UTC)
    same = start + timedelta(days=2)
    # Equal `created_at`, and the row inserted first has the LARGER id: without `, b.id`
    # in the ORDER BY the rows would come back in insertion order and this would fail.
    high = uuid.UUID("ffffffff-0000-4000-8000-000000000001")
    low = uuid.UUID("00000000-0000-4000-8000-000000000002")
    ids = seed(
        target,
        Seed(user_a.id, "late", created_at=start + timedelta(days=5)),
        Seed(user_a.id, "tie-high", created_at=same, id=high),
        Seed(user_a.id, "tie-low", created_at=same, id=low),
        Seed(user_a.id, "early", created_at=start),
        Seed(user_b.id, "bs"),
    )
    expected = [
        (start, ids[3]),
        (same, low),
        (same, high),
        (start + timedelta(days=5), ids[0]),
    ]
    a = await http.get("/v1/businesses", headers=bearer(user_a))
    assert a.status_code == 200, a.text
    listed = a.json()["businesses"]
    assert [item["id"] for item in listed] == [str(i) for _, i in expected]
    assert {item["role"] for item in listed} == {"owner"}
    b = await http.get("/v1/businesses", headers=bearer(user_b))
    assert [item["id"] for item in b.json()["businesses"]] == [str(ids[4])]


async def test_get_one_business_and_the_same_404_for_a_foreign_or_a_missing_id(
    target: Target, http: httpx.AsyncClient, auth_users: AuthUsers
) -> None:
    user_a, user_b = auth_users
    (business_a,) = seed(target, Seed(user_a.id, "private"))
    own = await http.get(f"/v1/businesses/{business_a}", headers=bearer(user_a))
    assert own.status_code == 200, own.text
    assert own.json()["id"] == str(business_a)
    assert own.json()["role"] == "owner"
    foreign = await http.get(f"/v1/businesses/{business_a}", headers=bearer(user_b))
    missing = await http.get(f"/v1/businesses/{uuid.uuid4()}", headers=bearer(user_b))
    assert foreign.status_code == missing.status_code == 404
    assert foreign.json()["error"]["code"] == "not_found"

    def without_request_id(response: httpx.Response) -> dict[str, Any]:
        error = dict(response.json()["error"])
        error.pop("request_id")
        return error

    assert without_request_id(foreign) == without_request_id(missing)
    assert "private" not in foreign.text
    malformed = await http.get("/v1/businesses/not-a-uuid", headers=bearer(user_b))
    assert malformed.status_code == 422
    assert malformed.json()["error"]["code"] == "validation_error"


async def test_get_a_member_sees_the_business_with_their_own_role(
    target: Target, http: httpx.AsyncClient, auth_users: AuthUsers
) -> None:
    user_a, user_b = auth_users
    (business_a,) = seed(target, Seed(user_a.id, "shared"))
    for role in ("viewer", "operator", "administrator"):
        target.sql(
            "insert into public.business_members (business_id, user_id, role) values "
            f"('{business_a}', '{user_b.id}', '{role}') "
            "on conflict (business_id, user_id) "
            f"do update set role = excluded.role"
        )
        response = await http.get(
            f"/v1/businesses/{business_a}", headers=bearer(user_b)
        )
        assert response.status_code == 200, response.text
        assert response.json()["role"] == role
        listed = await http.get("/v1/businesses", headers=bearer(user_b))
        assert [(i["id"], i["role"]) for i in listed.json()["businesses"]] == [
            (str(business_a), role)
        ]


# --- criterion 14: the role check against the real policies -----------------------


async def test_require_role_against_the_database(
    target: Target, factory: SessionFactory, auth_users: AuthUsers
) -> None:
    user_a, user_b = auth_users
    (business_a,) = seed(target, Seed(user_a.id, "roles"))
    target.sql(
        "insert into public.business_members (business_id, user_id, role) values "
        f"('{business_a}', '{user_b.id}', 'viewer')"
    )

    async def check(user: uuid.UUID, business: uuid.UUID, allowed: set[Role]) -> Any:
        async with user_session_scope(factory, UserContext(user_id=user)) as session:
            try:
                return await require_role(session, business, frozenset(allowed))
            except AppError as exc:  # the refusal is the result being tested
                return exc

    owner = await check(user_a.id, business_a, {Role.OWNER})
    assert (owner.user_id, owner.role) == (user_a.id, Role.OWNER)
    viewer = await check(user_b.id, business_a, {Role.VIEWER, Role.OWNER})
    assert viewer.role is Role.VIEWER
    forbidden = await check(user_b.id, business_a, {Role.OWNER, Role.ADMINISTRATOR})
    assert (forbidden.status_code, str(forbidden.code)) == (403, "forbidden")
    stranger = await check(user_b.id, uuid.uuid4(), set(Role))
    assert (stranger.status_code, str(stranger.code)) == (404, "not_found")
    (business_b,) = seed(target, Seed(user_b.id, "b's"))
    other = await check(user_a.id, business_b, set(Role))
    assert (other.status_code, str(other.code)) == (404, "not_found")


# T008 review S1: under `search_path = ''` Postgres searches the session's temporary
# schema FIRST for type names. A definer body that calls a function with unqualified
# types (Supabase's `auth.uid()` casts `::jsonb` and `::uuid`) would run a type planted
# there as the function's owner, `postgres` (BYPASSRLS). The body of
# `private.is_business_member` names only `pg_catalog` types and calls no such function;
# this plants `pg_temp.uuid` and `pg_temp.jsonb` as domains whose check calls a function
# that records `current_user`, and expects the function never to run it. (The T019
# pattern, `test_queue_schema.py`.)
PLANTED = "t008.planted"
PLANT_SQL = [
    *[
        f"create function pg_temp.t008_plant_{name}(v pg_catalog.{name}) "
        "returns pg_catalog.bool language plpgsql as $$ begin "
        f"perform pg_catalog.set_config('{PLANTED}', "
        "current_user::pg_catalog.text, true); return true; end $$"
        for name in ("uuid", "jsonb")
    ],
    *[
        f"create domain pg_temp.{name} as pg_catalog.{name} "
        f"check (pg_temp.t008_plant_{name}(value))"
        for name in ("uuid", "jsonb")
    ],
]


async def test_a_type_planted_in_pg_temp_never_runs_inside_the_definer_function(
    target: Target, factory: SessionFactory, auth_users: AuthUsers
) -> None:
    user_a, _ = auth_users
    (business_a,) = seed(target, Seed(user_a.id, "planted"))
    read = text(f"select pg_catalog.current_setting('{PLANTED}', true)")
    reset = text(f"select pg_catalog.set_config('{PLANTED}', '', true)")
    async with factory() as session:
        try:
            await apply_user_context(session, UserContext(user_id=user_a.id))
            for statement in PLANT_SQL:
                await session.execute(text(statement))
            # Control: the plant works. `auth.uid()` reached from this session resolves
            # its casts in `pg_temp` first, so the plant runs, as the caller.
            await session.execute(text("select auth.uid()"))
            assert (await session.execute(read)).scalar_one() == "authenticated"
            await session.execute(reset)
            # Through the definer function: right answer, and the plant never runs.
            member = await session.execute(
                text("select private.is_business_member(:id)"), {"id": business_a}
            )
            assert member.scalar_one() is True
            assert (await session.execute(read)).scalar_one() in (None, "")
            # Through the policy: its own `(select auth.uid())` runs as the caller, so
            # the plant may run here, but never as `postgres`.
            await session.execute(text("select count(*) from public.businesses"))
            assert (await session.execute(read)).scalar_one() != "postgres"
        finally:
            await session.rollback()  # the planted objects go with the transaction


CLAIM_CASES = [
    # (name, legacy `claim.sub`, `claims` JSON, whose id `auth.uid()` returns)
    ("legacy sub only", "A", "", "A"),
    ("claims only", "", '{"sub": "A"}', "A"),
    ("legacy sub wins over claims", "B", '{"sub": "A"}', "B"),
    ("claims win over nothing", "", '{"sub": "B"}', "B"),
    ("both empty", "", "", None),
    ("claims without sub", "", "{}", None),
]


async def test_the_function_and_auth_uid_agree_on_who_the_caller_is(
    target: Target, factory: SessionFactory, auth_users: AuthUsers
) -> None:
    user_a, user_b = auth_users
    ids = {"A": str(user_a.id), "B": str(user_b.id)}
    (business_a,) = seed(target, Seed(user_a.id, "agree"))
    async with user_session_scope(factory, UserContext(user_id=user_a.id)) as session:
        for name, legacy, claims, who in CLAIM_CASES:
            for setting, value in (
                ("request.jwt.claim.sub", ids.get(legacy, legacy)),
                (
                    "request.jwt.claims",
                    claims.replace("A", ids["A"]).replace("B", ids["B"]),
                ),
            ):
                await session.execute(
                    text("select set_config(:name, :value, true)"),
                    {"name": setting, "value": value},
                )
            asked = (
                await session.execute(
                    text("select auth.uid(), private.is_business_member(:id)"),
                    {"id": business_a},
                )
            ).one()
            expected = None if who is None else uuid.UUID(ids[who])
            assert asked[0] == expected, name
            assert asked[1] is (who == "A"), name


# --- criterion 16: the database is unreachable ------------------------------------


class Proxy(Protocol):
    def free_port(self) -> int: ...


def test_database_unavailable_is_503_on_create_and_list(
    proxy: Proxy,
    settings_via: Callable[[int], Settings],
    auth_users: AuthUsers,
) -> None:
    user_a, _ = auth_users
    app = create_app(settings_via(proxy.free_port()))  # nothing listens on the port
    with TestClient(app, raise_server_exceptions=False) as client:
        created = client.post(
            "/v1/businesses",
            json={"name": "x", "time_zone": "UTC", "category": "other"},
            headers=bearer(user_a),
        )
        listed = client.get("/v1/businesses", headers=bearer(user_a))
    for response in (created, listed):
        assert response.status_code == 503, response.text
        assert response.json()["error"]["code"] == "database_unavailable"


# --- criterion 19: what the policies cost -----------------------------------------

RUNS = 200
BUDGET_MS = 5.0


async def test_policy_cost_stays_under_five_milliseconds(
    throwaway: Target, settings: Settings, auth_users: AuthUsers
) -> None:
    user_a, _ = auth_users
    # 1,000 businesses with 2 members each; the measured user is a member of 20.
    throwaway.sql(
        "insert into auth.users (id) "
        "select gen_random_uuid() from generate_series(1, 1000);"
        "create temp table seeded as select u.id as user_id, row_number() over () as n "
        "from auth.users u where u.id not in "
        f"('{auth_users[0].id}', '{auth_users[1].id}');"
        "insert into public.businesses (id, name, time_zone, category, created_by) "
        "select gen_random_uuid(), 'bulk ' || n, 'UTC', 'other', user_id from seeded;"
        "insert into public.business_members (business_id, user_id, role) "
        "select b.id, s.user_id, 'owner' from (select id, row_number() over (order by "
        "name) as n from public.businesses) b join seeded s on s.n = b.n;"
        "insert into public.business_members (business_id, user_id, role) "
        "select b.id, case when b.n <= 20 then "
        f"'{user_a.id}'::uuid else s2.user_id end, 'viewer' "
        "from (select id, row_number() over (order by name) as n "
        "from public.businesses) b "
        "join seeded s2 on s2.n = (b.n % 1000) + 1 "
        "on conflict do nothing;"
        "analyze public.businesses; analyze public.business_members;"
    )
    total = throwaway.sql(
        "select (select count(*) from public.businesses), "
        "(select count(*) from public.business_members)"
    )
    mine = throwaway.sql(
        f"select count(*) from public.business_members where user_id = '{user_a.id}'"
    )
    print("policy cost seed (businesses|members):", total, "member of:", mine)
    assert total == ["1000|2000"]  # a broken seed must not "pass"
    assert mine == ["20"]
    engine = create_async_engine(
        throwaway.settings.engine_url, hide_parameters=True, pool_size=1, max_overflow=0
    )
    db.guard_against_bypass_role(engine)
    factory = create_session_factory(engine)
    context = UserContext(user_id=user_a.id)
    try:
        async with user_session_scope(factory, context) as session:
            first = (await businesses.list_businesses(session))[0].id

        async def timed(work: Callable[[Any], Any]) -> float:
            started = time.perf_counter()
            async with user_session_scope(factory, context) as session:
                await work(session)
            return (time.perf_counter() - started) * 1000

        async def bare(session: Any) -> None:
            await session.execute(text("select 1"))

        async def listing(session: Any) -> None:
            assert len(await businesses.list_businesses(session)) == 20

        async def getting(session: Any) -> None:
            await businesses.get_business(session, first)

        samples: dict[str, list[float]] = {"select 1": [], "list": [], "get": []}
        for _ in range(RUNS):
            samples["select 1"].append(await timed(bare))
            samples["list"].append(await timed(listing))
            samples["get"].append(await timed(getting))
    finally:
        await engine.dispose()
        throwaway.sql(
            "delete from public.businesses; delete from auth.users where id not in "
            f"('{auth_users[0].id}', '{auth_users[1].id}')"
        )
    medians = {name: statistics.median(values) for name, values in samples.items()}
    print(f"policy cost medians over {RUNS} runs (ms):", medians)
    for name in ("list", "get"):
        extra = medians[name] - medians["select 1"]
        print(f"policy cost {name}: +{extra:.2f} ms over select 1")
        assert extra < BUDGET_MS, (name, medians)
