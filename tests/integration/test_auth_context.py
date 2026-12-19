"""The per-transaction auth context against real Postgres, as the API's own role.

Everything here connects exactly as the API does (`load_settings()`, the engine from
`aibos_api.core.db`) and so runs as `aibos_api`: a login role that cannot bypass
Row-Level Security (ADR-017). The tests use random user ids and clean up their own rows,
so they assume nothing about what is in the shared database.

`public.businesses`, the tenant root, replaced T006's test-only probe schema (T052
dropped it). It suits these tests because `created_by` has no foreign key, so a
random UUID is a valid user: no sign-up is needed. A user makes a row with an insert
that does not name `id` (the server makes it: `authenticated` cannot name it).
`authenticated` has no DELETE, so cleanup goes through the admin path (`admin_sql`,
`postgres`) in `finally`, by the `created_by` of the ids the test used. The update and
delete halves of the old probe tests are the tenant-isolation matrix's now (42501, and
the granted-branch guard). A test that creates a business as a user needs T052's
migration on the database it runs on (`needs_t052`): before the merge window it skips on
the shared database, and under `CI` or `REQUIRE_RLS_PROBE_DROPPED` it fails.
"""

import asyncio
import datetime
import os
import re
import socket
import uuid
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import psycopg
import psycopg.errors
import pytest
from aibos_api.core.db import SessionFactory, create_session_factory, session_scope
from aibos_api.core.settings import Settings, load_settings
from aibos_api.modules.identity._auth_context import apply_user_context
from aibos_api.modules.identity.service import (
    MAX_CLAIMS_BYTES,
    UserContext,
    user_session_scope,
)
from pydantic import ValidationError
from sqlalchemy import URL, text
from sqlalchemy.exc import DBAPIError, InvalidRequestError, OperationalError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine

from tests.support.migration_window import (
    job_role_required,
    real_database,
    require_t052,
    worker_login_required,
)

pytestmark = pytest.mark.anyio
AdminSql = Callable[[str], list[str]]

APP_ROLE = "aibos_api"
REPO_ROOT = Path(__file__).resolve().parents[2]
DENIED = psycopg.errors.InsufficientPrivilege
# Roles the API connection must never be able to become.
FORBIDDEN_ROLES = [
    "postgres",
    "service_role",
    "anon",
    "authenticator",
    "supabase_admin",
]


def refuse_a_bypass_connection(url: URL) -> None:
    """End the run if `url` connects as a superuser or a BYPASSRLS role: every test here
    would pass for the wrong reason (nothing would be denied). The message names the
    role the connection really is, never the URL or the password."""
    try:
        with psycopg.connect(
            host=url.host,
            port=url.port,
            user=url.username,
            password=url.password,
            dbname=url.database,
            connect_timeout=3,
        ) as connection:
            row = connection.execute(
                "select current_user, rolsuper or rolbypassrls "
                "from pg_roles where rolname = current_user"
            ).fetchone()
    except psycopg.Error as exc:
        pytest.exit(
            f"integration: cannot reach Postgres ({type(exc).__name__}). Run make up.",
            returncode=1,
        )
    assert row is not None
    role, bypasses = row
    if bypasses:
        pytest.exit(
            f"integration: DATABASE_URL connects as '{role}', which can bypass "
            f"Row-Level Security, so these tests would prove nothing. Run make up: "
            f"it points DATABASE_URL at the {APP_ROLE} role.",
            returncode=1,
        )


@pytest.fixture(scope="module", autouse=True)
def connects_as_a_role_that_cannot_bypass_rls() -> None:
    refuse_a_bypass_connection(load_settings().engine_url)


@pytest.fixture(scope="session")
def needs_t052() -> None:
    """T052's migration is on the database these tests run on, or the test skips (fails
    under `CI` / `REQUIRE_RLS_PROBE_DROPPED`): without it an insert that names no `id`
    has nothing to fill it."""
    require_t052(real_database())


@pytest.fixture
async def factory(engine: AsyncEngine) -> SessionFactory:
    return create_session_factory(engine)


def new_user(**claims: Any) -> UserContext:
    return UserContext(user_id=uuid.uuid4(), claims=claims)


def denied(exc_info: pytest.ExceptionInfo[Any]) -> bool:
    return isinstance(getattr(exc_info.value, "orig", None), DENIED)


class Undo(Exception):
    """Raised after a statement that must have been refused, to roll it back if it
    was not: the shared database is never left changed by a failing test."""


async def count_businesses(session: AsyncSession) -> int:
    result = await session.execute(text("select count(*) from public.businesses"))
    return int(result.scalar_one())


async def business_names(session: AsyncSession) -> list[str]:
    result = await session.execute(text("select name from public.businesses"))
    return list(result.scalars().all())


async def add_business(
    session: AsyncSession, owner: uuid.UUID, name: str = "hi"
) -> None:
    """Insert a business whose `created_by` is `owner`. No `id`: the server makes it."""
    await session.execute(
        text(
            "insert into public.businesses (name, time_zone, category, created_by) "
            "values (:n, 'UTC', 'other', :o)"
        ),
        {"o": owner, "n": name},
    )


def clean_up(admin_sql: AdminSql, *users: UserContext) -> None:
    """Delete what these users made, as `postgres` (`authenticated` has no DELETE)."""
    ids = ", ".join(f"'{user.user_id}'" for user in users)
    admin_sql(f"delete from public.businesses where created_by in ({ids})")
    assert admin_sql(
        f"select count(*) from public.businesses where created_by in ({ids})"
    ) == ["0"]


async def plain_state(factory: SessionFactory) -> dict[str, Any]:
    """What a plain (no-context) transaction sees: the leak check for AC 11. All three
    transactions must be on one backend, or the checks would run on a fresh one."""
    async with session_scope(factory) as session:
        row = (
            await session.execute(
                text(
                    "select current_user, pg_backend_pid(), "
                    "nullif(current_setting('request.jwt.claims', true), ''), "
                    "nullif(current_setting('request.jwt.claim.sub', true), ''), "
                    "nullif(current_setting('request.jwt.claim', true), ''), "
                    "nullif(current_setting('request.jwt.claim.role', true), ''), "
                    "nullif(current_setting('request.jwt.claim.email', true), '')"
                )
            )
        ).one()
    state: dict[str, Any] = {"user": row[0], "pid": row[1], "settings": list(row[2:])}
    pids = [row[1]]
    # Even if a role had been left set, the tenant root must still be denied...
    with pytest.raises(DBAPIError) as probe:
        async with session_scope(factory) as session:
            pids.append(
                (await session.execute(text("select pg_backend_pid()"))).scalar_one()
            )
            await count_businesses(session)
    assert denied(probe)
    # ...and a hand-made `authenticated` must not find a stale user behind it.
    async with session_scope(factory) as session:
        await session.execute(text("select set_config('role', 'authenticated', true)"))
        pids.append(
            (await session.execute(text("select pg_backend_pid()"))).scalar_one()
        )
        uid = (await session.execute(text("select auth.uid()"))).scalar_one()
        rows = await count_businesses(session)
    state["pids"] = pids
    state["uid_as_authenticated"] = uid
    state["rows_as_authenticated"] = rows
    return state


def assert_clean(state: dict[str, Any]) -> None:
    assert state["user"] == APP_ROLE
    assert state["settings"] == [None] * 5  # claims, claim.sub, claim, .role, .email
    assert len(set(state["pids"])) == 1  # one backend for all three transactions
    assert state["uid_as_authenticated"] is None
    assert state["rows_as_authenticated"] == 0


# --- AC 2: the role is what ADR-017 says ----------------------------------------------


async def test_the_app_role_has_the_attributes_and_the_one_membership_adr_017_says(
    factory: SessionFactory,
) -> None:
    async with session_scope(factory) as session:
        attrs = (
            await session.execute(
                text(
                    "select rolsuper, rolbypassrls, rolcreaterole, rolcreatedb, "
                    "rolreplication, rolinherit, rolcanlogin "
                    "from pg_roles where rolname = :r"
                ),
                {"r": APP_ROLE},
            )
        ).one()
        members = (
            await session.execute(
                text(
                    "select roleid::regrole::text, set_option, inherit_option, "
                    "admin_option from pg_auth_members where member = to_regrole(:r)"
                ),
                {"r": APP_ROLE},
            )
        ).all()
        owned = (
            await session.execute(
                text(
                    "select (select count(*) from pg_class where relowner = o.oid), "
                    "(select count(*) from pg_namespace where nspowner = o.oid), "
                    "(select count(*) from pg_proc where proowner = o.oid) "
                    "from (select oid from pg_roles where rolname = :r) o"
                ),
                {"r": APP_ROLE},
            )
        ).one()
        queue_role = (
            await session.execute(
                text("select count(*) from pg_roles where rolname = 'aibos_queue'")
            )
        ).scalar_one()
        job_role = (
            await session.execute(
                text("select count(*) from pg_roles where rolname = 'aibos_job'")
            )
        ).scalar_one()
        worker_role = (
            await session.execute(
                text("select count(*) from pg_roles where rolname = 'aibos_worker'")
            )
        ).scalar_one()
        who = (await session.execute(text("select current_user"))).scalar_one()
    assert who == APP_ROLE  # the suite really runs as the app role
    assert tuple(attrs) == (False, False, False, False, False, False, True)
    # ADR-017 Decision 1 said one membership; ADR-018 adds a second: SET ROLE to the
    # NOLOGIN queue role `aibos_queue`, never inherited, never administered. That role
    # exists once T019's `queue_role` migration is applied to this database: without
    # it only `authenticated` is expected, with it both, exactly.
    # Where the migration must have been applied (CI sets CI=true; the merge window sets
    # REQUIRE_QUEUE_SCHEMA=1) a missing queue role is a failure, not a pass.
    required = (
        os.environ.get("CI", "").strip().lower() not in ("", "0", "false")
        or os.environ.get("REQUIRE_QUEUE_SCHEMA") == "1"
    )
    assert queue_role or not required, (
        "the aibos_queue role is missing: apply T019's migration"
    )
    expected = [("authenticated", True, False, False)]
    if queue_role:
        expected.insert(0, ("aibos_queue", True, False, False))
    # T047 adds a third, the job role `aibos_job`, the same way (SET only). It follows
    # the role: absent before the merge window, present in CI and after the window,
    # where a missing one is a failure that names T047.
    assert job_role or not job_role_required(), (
        "the aibos_job role is missing: apply T047's migrations (CI or "
        "REQUIRE_JOB_ROLE is set)"
    )
    if job_role:
        expected.insert(0, ("aibos_job", True, False, False))
    # T043 (ADR-044) takes the last two away again: the worker has a login of its own
    # (`aibos_worker`, a member of both), and the API login is back to ADR-017's one
    # membership. It follows the worker role: absent before the merge window, present in
    # CI and after the window, where a missing one is a failure that names T043.
    assert worker_role or not worker_login_required(), (
        "the aibos_worker role is missing: apply T043's migrations (CI or "
        "REQUIRE_WORKER_LOGIN is set)"
    )
    if worker_role:
        expected = [("authenticated", True, False, False)]
    assert sorted(tuple(m) for m in members) == sorted(expected)
    assert tuple(owned) == (0, 0, 0)


# --- AC 6: a bypass connection is refused ---------------------------------------------


def test_the_suite_refuses_a_superuser_connection(settings: Settings) -> None:
    url = settings.engine_url.set(username="postgres", password="postgres")
    with pytest.raises(pytest.exit.Exception) as excinfo:
        refuse_a_bypass_connection(url)
    message = str(excinfo.value)
    assert "'postgres'" in message
    assert "run make up" in message.lower()
    assert "postgres:postgres" not in message
    assert (
        message.count("postgres") == 1
    )  # the role name only; the password is not shown


# --- AC 7 and 8: claims reach Postgres as the caller; bad input is refused first ------


async def test_claims_reach_postgres_as_the_caller(factory: SessionFactory) -> None:
    odd = '\u05e9\u05dc\u05d5\u05dd \' ; -- "q" \\ \u200f end'
    user = new_user(note=odd, org={"n": [1, 2]})
    async with user_session_scope(factory, user) as session:
        row = (
            await session.execute(
                text(
                    "select current_user, auth.uid(), auth.role(), "
                    "auth.jwt() ->> 'sub', auth.jwt() ->> 'role', "
                    "auth.jwt() ->> 'note', auth.jwt() -> 'org' -> 'n' ->> 1"
                )
            )
        ).one()
    assert row[0] == "authenticated"
    assert row[1] == user.user_id
    assert row[2] == "authenticated"
    assert row[3] == str(user.user_id)
    assert row[4] == "authenticated"
    assert row[5] == odd  # byte for byte: bound parameter, never string-formatted
    assert row[6] == "2"


async def test_extra_claims_cannot_change_the_user_or_the_role(
    factory: SessionFactory,
) -> None:
    other = uuid.uuid4()
    user = new_user(role="service_role", sub=str(other))
    async with user_session_scope(factory, user) as session:
        row = (
            await session.execute(
                text(
                    "select current_user, auth.uid(), auth.role(), "
                    "current_setting('request.jwt.claim.sub'), "
                    "auth.jwt() ->> 'sub', auth.jwt() ->> 'role'"
                )
            )
        ).one()
    assert row[0] == "authenticated"
    assert row[1] == user.user_id and row[1] != other
    assert row[2] == "authenticated"
    assert row[3] == str(user.user_id)
    # A policy written on the JWT itself must not be forgeable either.
    assert row[4] == str(user.user_id) and row[4] != str(other)
    assert row[5] == "authenticated"


async def test_a_stale_legacy_claim_on_the_connection_cannot_win_over_the_context(
    one_connection: SessionFactory,
) -> None:
    """The helpers read the legacy `request.jwt.claim*` settings first. A session-level
    value left on a pooled connection must not beat the context (it is blanked)."""
    stale = uuid.uuid4()
    async with session_scope(one_connection) as session:
        pid = (await session.execute(text("select pg_backend_pid()"))).scalar_one()
        for name, value in [
            ("request.jwt.claim", f'{{"sub": "{stale}", "role": "service_role"}}'),
            ("request.jwt.claim.role", "service_role"),
            ("request.jwt.claim.email", "stale@example.com"),
            ("request.jwt.claim.sub", str(stale)),
        ]:
            await session.execute(
                text("select set_config(:n, :v, false)"), {"n": name, "v": value}
            )
    user = new_user()
    async with user_session_scope(one_connection, user) as session:
        row = (
            await session.execute(
                text(
                    "select pg_backend_pid(), auth.uid(), auth.role(), "
                    "auth.jwt() ->> 'sub', auth.jwt() ->> 'role', auth.email()"
                )
            )
        ).one()
    assert row[0] == pid  # the stale values really were on this backend
    assert row[1] == user.user_id
    assert row[2:5] == ("authenticated", str(user.user_id), "authenticated")
    assert row[5] is None  # no email claim: the stale legacy email is gone


@pytest.mark.parametrize("bad", ["not-a-uuid", "", None, 7])
def test_a_user_context_needs_a_uuid_user_id(bad: Any) -> None:
    with pytest.raises(ValidationError):
        UserContext(user_id=bad)


def test_a_user_context_needs_a_user_id() -> None:
    with pytest.raises(ValidationError):
        UserContext()  # type: ignore[call-arg]


def test_a_user_context_is_frozen() -> None:
    user = new_user()
    with pytest.raises(ValidationError):
        user.user_id = uuid.uuid4()  # type: ignore[misc]


def test_claims_are_read_only_all_the_way_down() -> None:
    user = new_user(org={"n": [1, {"k": "v"}]}, tags=["a"])
    with pytest.raises(TypeError):
        user.claims["x"] = 1  # type: ignore[index]
    with pytest.raises(TypeError):
        user.claims["org"]["k"] = 1
    with pytest.raises(TypeError):
        user.claims["org"]["n"][1]["k"] = "w"
    with pytest.raises(AttributeError):
        user.claims["tags"].append("b")


@pytest.mark.parametrize(
    "claims",
    [
        {"exp": datetime.datetime.now(datetime.UTC)},
        {"s": {1, 2}},
        {"id": uuid.uuid4()},
        {"n": float("nan")},
        {"big": "x" * (MAX_CLAIMS_BYTES + 1)},
        {"big": "x" * 20_000_000},
        {1: "int key"},
    ],
    ids=["datetime", "set", "uuid", "nan", "just-over-cap", "20mb", "int-key"],
)
def test_claims_that_are_not_small_json_fail_at_construction(
    claims: Any,
) -> None:
    with pytest.raises(ValidationError):
        UserContext(user_id=uuid.uuid4(), claims=claims)


def test_claims_at_the_size_cap_are_accepted() -> None:
    body = "x" * (MAX_CLAIMS_BYTES - len('{"b": ""}'))
    assert UserContext(user_id=uuid.uuid4(), claims={"b": body}).claims["b"] == body


async def test_bad_input_is_refused_before_any_sql(settings: Settings) -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        dead_port = probe.getsockname()[1]
    url = settings.engine_url.set(host="127.0.0.1", port=dead_port)
    dead = create_async_engine(url, hide_parameters=True)
    try:
        factory = create_session_factory(dead)
        # A valid context does try to connect, so a connection error is what we would
        # see if the validation did not come first...
        with pytest.raises(OperationalError):
            async with user_session_scope(factory, new_user()):
                pass
        # ...but an invalid one fails at construction, before any session exists.
        with pytest.raises(ValidationError):
            async with user_session_scope(
                factory,
                UserContext(user_id="nope"),  # type: ignore[arg-type]
            ):
                pass
    finally:
        await dead.dispose()


# --- AC 9: RLS applies through the API's path -----------------------------------------


async def test_a_user_sees_only_their_own_rows(
    factory: SessionFactory, admin_sql: AdminSql, needs_t052: None
) -> None:
    # Update and delete are not granted to `authenticated` (42501 for everyone): the
    # tenant-isolation matrix covers them and guards the day one is granted.
    a, b = new_user(), new_user()
    try:
        async with user_session_scope(factory, a) as session:
            await add_business(session, a.user_id, "mine")
            assert await count_businesses(session) == 1
        async with user_session_scope(factory, b) as session:
            assert await count_businesses(session) == 0
        async with user_session_scope(factory, a) as session:
            assert await business_names(session) == ["mine"]
        with pytest.raises(DBAPIError) as insert:
            async with user_session_scope(factory, b) as session:
                await add_business(session, a.user_id)  # B forges a row owned by A
        assert denied(insert)
        assert "row-level security" in str(insert.value.orig)
        async with user_session_scope(factory, a) as session:
            assert await count_businesses(session) == 1  # nothing was added for A
    finally:
        clean_up(admin_sql, a, b)


# --- AC 10: no context fails closed ---------------------------------------------------


async def test_without_a_context_the_tenant_root_is_denied(
    factory: SessionFactory,
) -> None:
    insert = (
        "insert into public.businesses (name, time_zone, category, created_by) "
        "values ('x', 'UTC', 'other', :o)"
    )
    for sql, params in [
        ("select * from public.businesses", {}),
        (insert, {"o": uuid.uuid4()}),
    ]:
        with pytest.raises(DBAPIError) as excinfo:
            async with session_scope(factory) as session:
                await session.execute(text(sql), params)
        assert denied(excinfo)


async def test_a_role_without_claims_sees_nothing_and_cannot_write(
    factory: SessionFactory, admin_sql: AdminSql, needs_t052: None
) -> None:
    victim = new_user()
    try:
        async with user_session_scope(factory, victim) as session:
            await add_business(session, victim.user_id)
        async with session_scope(factory) as session:
            await session.execute(
                text("select set_config('role', 'authenticated', true)")
            )
            assert (
                await count_businesses(session) == 0
            )  # the victim's row is not visible
        with pytest.raises(DBAPIError) as excinfo:
            async with session_scope(factory) as session:
                await session.execute(
                    text("select set_config('role', 'authenticated', true)")
                )
                await add_business(session, victim.user_id)
        assert denied(excinfo)
    finally:
        clean_up(admin_sql, victim)


# --- AC 11: nothing leaks to the next transaction on the same pooled connection -------


@pytest.fixture
async def one_connection(settings: Settings) -> AsyncIterator[SessionFactory]:
    """An engine whose pool holds exactly one connection, so every transaction is on the
    same backend unless the connection was dropped."""
    created = create_async_engine(
        settings.engine_url,
        hide_parameters=True,
        pool_size=1,
        max_overflow=0,
        pool_pre_ping=True,
        pool_timeout=5,
    )
    try:
        yield create_session_factory(created)
    finally:
        await created.dispose()


async def test_nothing_leaks_after_a_committed_scope(
    one_connection: SessionFactory, admin_sql: AdminSql, needs_t052: None
) -> None:
    a = new_user()
    try:
        async with user_session_scope(one_connection, a) as session:
            pid = (await session.execute(text("select pg_backend_pid()"))).scalar_one()
            await add_business(session, a.user_id)
        state = await plain_state(one_connection)
        assert state["pid"] == pid  # the same backend: the pool really reused it
        assert_clean(state)
    finally:
        clean_up(admin_sql, a)


async def test_nothing_leaks_after_a_rolled_back_scope(
    one_connection: SessionFactory, needs_t052: None
) -> None:
    a = new_user()
    with pytest.raises(RuntimeError, match="boom"):
        async with user_session_scope(one_connection, a) as session:
            pid = (await session.execute(text("select pg_backend_pid()"))).scalar_one()
            await add_business(session, a.user_id)
            raise RuntimeError("boom")
    state = await plain_state(one_connection)
    assert state["pid"] == pid
    assert_clean(state)
    async with user_session_scope(one_connection, a) as session:
        assert await count_businesses(session) == 0  # the insert was rolled back


async def test_nothing_leaks_after_a_scope_cancelled_by_a_timeout(
    one_connection: SessionFactory,
) -> None:
    async with session_scope(one_connection) as session:
        pid_before = (
            await session.execute(text("select pg_backend_pid()"))
        ).scalar_one()
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.5):
            async with user_session_scope(one_connection, new_user()) as session:
                await session.execute(text("select pg_sleep(30)"))
    state = await plain_state(one_connection)
    assert_clean(state)
    # Pinned (2026-11-28, psycopg 3 and SQLAlchemy 2): a statement cancelled mid-flight
    # invalidates its connection, so the pool opens a new backend and nothing of the old
    # transaction can be on it. If this ever turns into "same pid, clean", the line
    # above (`assert_clean`) is the property that matters; update this one and say so.
    assert state["pid"] != pid_before


async def test_the_next_scope_sees_only_its_own_user(
    one_connection: SessionFactory, admin_sql: AdminSql, needs_t052: None
) -> None:
    a, b = new_user(), new_user()
    try:
        async with user_session_scope(one_connection, a) as session:
            pid_a = (
                await session.execute(text("select pg_backend_pid()"))
            ).scalar_one()
            await add_business(session, a.user_id, "a-note")
        async with user_session_scope(one_connection, b) as session:
            pid_b = (
                await session.execute(text("select pg_backend_pid()"))
            ).scalar_one()
            await add_business(session, b.user_id, "b-note")
            bodies = (
                (await session.execute(text("select name from public.businesses")))
                .scalars()
                .all()
            )
            uid = (await session.execute(text("select auth.uid()"))).scalar_one()
        assert pid_a == pid_b
        assert bodies == ["b-note"]
        assert uid == b.user_id
        state = await plain_state(one_connection)  # and nothing is left after B either
        assert state["pid"] == pid_a
        assert_clean(state)
    finally:
        clean_up(admin_sql, a, b)


async def test_many_users_at_once_each_see_only_their_own_context(
    settings: Settings, admin_sql: AdminSql, needs_t052: None
) -> None:
    """20 users through a pool of 5, overlapping: a context kept in a module-level or
    `contextvars` cache instead of the transaction would show one user another's id."""
    created = create_async_engine(
        settings.engine_url,
        hide_parameters=True,
        pool_size=5,
        max_overflow=0,
        pool_timeout=30,
    )
    factory = create_session_factory(created)
    users = [new_user() for _ in range(20)]

    async def one(user: UserContext) -> tuple[uuid.UUID, list[str]]:
        async with user_session_scope(factory, user) as session:
            await add_business(session, user.user_id, str(user.user_id))
            await session.execute(text("select pg_sleep(0.05)"))
            uid = (await session.execute(text("select auth.uid()"))).scalar_one()
            bodies = (
                (await session.execute(text("select name from public.businesses")))
                .scalars()
                .all()
            )
        return uid, list(bodies)

    try:
        results = await asyncio.gather(*(one(user) for user in users))
        for user, (uid, bodies) in zip(users, results, strict=True):
            assert uid == user.user_id
            assert bodies == [str(user.user_id)]
    finally:
        clean_up(admin_sql, *users)
        await created.dispose()


# --- AC 12: a mid-scope commit or rollback does not keep or widen the context ---------


async def test_a_commit_inside_a_scope_does_not_keep_the_context(
    one_connection: SessionFactory, admin_sql: AdminSql, needs_t052: None
) -> None:
    a = new_user()
    try:
        with pytest.raises(InvalidRequestError):
            async with user_session_scope(one_connection, a) as session:
                await add_business(session, a.user_id)
                await session.commit()
                await count_businesses(session)  # refused: the transaction is closed
        # The property that matters: nothing of A's context is left on the connection.
        state = await plain_state(one_connection)
        assert_clean(state)
    finally:
        clean_up(admin_sql, a)


async def test_a_rollback_inside_a_scope_does_not_keep_the_context(
    one_connection: SessionFactory, needs_t052: None
) -> None:
    a = new_user()
    with pytest.raises(InvalidRequestError):
        async with user_session_scope(one_connection, a) as session:
            await add_business(session, a.user_id)
            await session.rollback()
            await count_businesses(session)
    assert_clean(await plain_state(one_connection))


async def test_a_statement_after_a_mid_scope_commit_runs_as_the_app_role(
    one_connection: SessionFactory,
) -> None:
    """If a caller drives the transaction itself (no `session.begin()` context), a later
    statement starts a new transaction, which must be `aibos_api` with no claims."""
    a = new_user()
    async with one_connection() as session:
        await session.begin()
        await apply_user_context(session, a)
        inside = (await session.execute(text("select current_user"))).scalar_one()
        await session.commit()
        after = (
            await session.execute(
                text("select current_user, current_setting('request.jwt.claims', true)")
            )
        ).one()
        await session.rollback()
    assert inside == "authenticated"
    assert after[0] == APP_ROLE
    assert not after[1]
    assert_clean(await plain_state(one_connection))


# --- AC 13: no escalation -------------------------------------------------------------


@pytest.fixture(params=["plain", "with_context"])
def open_scope(
    request: pytest.FixtureRequest, factory: SessionFactory
) -> Callable[[], Any]:
    """A transaction as `aibos_api` (plain) and again with the user context set."""
    if request.param == "plain":
        return lambda: session_scope(factory)
    return lambda: user_session_scope(factory, new_user())


@pytest.mark.parametrize("role", FORBIDDEN_ROLES)
async def test_the_connection_cannot_become_a_bypass_or_admin_role(
    open_scope: Callable[[], Any], role: str
) -> None:
    for sql in (f"set local role {role}", f"set role {role}"):
        with pytest.raises(DBAPIError) as excinfo:
            async with open_scope() as session:
                await session.execute(text(sql))
        assert denied(excinfo), sql
    with pytest.raises(DBAPIError) as excinfo:
        async with open_scope() as session:
            await session.execute(
                text("select set_config('role', :r, true)"), {"r": role}
            )
    assert denied(excinfo)


async def test_the_connection_cannot_change_its_session_authorization(
    open_scope: Callable[[], Any],
) -> None:
    with pytest.raises(DBAPIError) as excinfo:
        async with open_scope() as session:
            await session.execute(text("set session authorization postgres"))
    assert denied(excinfo)


async def test_turning_row_security_off_does_not_expose_the_tenant_root(
    factory: SessionFactory, admin_sql: AdminSql, needs_t052: None
) -> None:
    victim = new_user()
    try:
        async with user_session_scope(factory, victim) as session:
            await add_business(session, victim.user_id)
        other = new_user()
        # As `authenticated` the policy would apply, so `row_security = off` makes the
        # query an error, not a bypass. (As `aibos_api` the privilege check is first.)
        with pytest.raises(DBAPIError) as excinfo:
            async with user_session_scope(factory, other) as session:
                await session.execute(text("set local row_security = off"))
                await count_businesses(session)
        assert denied(excinfo)
        with pytest.raises(DBAPIError) as excinfo:
            async with session_scope(factory) as session:
                await session.execute(text("set local row_security = off"))
                await count_businesses(session)
        assert denied(excinfo)
    finally:
        clean_up(admin_sql, victim)


async def test_reset_role_inside_a_user_scope_goes_back_to_the_app_role(
    factory: SessionFactory,
) -> None:
    with pytest.raises(DBAPIError) as excinfo:
        async with user_session_scope(factory, new_user()) as session:
            await session.execute(text("reset role"))
            who = (await session.execute(text("select current_user"))).scalar_one()
            assert who == APP_ROLE
            await count_businesses(session)
    assert denied(excinfo)


# --- AC 14: no DDL, no policy changes -------------------------------------------------

# `{n}` is a fresh name per run. A statement that is wrongly allowed is rolled back by
# `Undo`, so the shared database (and the cluster-wide roles) are never left changed.
DDL = [
    "create table public.{n} (x int)",
    "create table private.{n} (x int)",
    "create schema {n}",
    "create role {n}",
    "alter table public.businesses disable row level security",
    "alter table public.businesses no force row level security",
    "drop policy businesses_select on public.businesses",
    "create policy {n} on public.businesses for select using (true)",
]


@pytest.mark.parametrize("template", DDL)
async def test_the_connection_cannot_run_ddl_or_change_policies(
    open_scope: Callable[[], Any], template: str
) -> None:
    sql = template.format(n=f"t006_{uuid.uuid4().hex[:12]}")
    with pytest.raises((DBAPIError, Undo)) as excinfo:
        async with open_scope() as session:
            await session.execute(text(sql))
            raise Undo  # only reached if the statement was allowed
    assert denied(excinfo), sql


async def test_a_grant_to_anon_gives_anon_nothing(factory: SessionFactory) -> None:
    # As `aibos_api` there is no privilege to pass on, so it raises. As `authenticated`
    # the table privilege has no grant option, so Postgres only warns ("no privileges
    # were granted") and does not raise: the property is that anon still has nothing.
    grant = text("grant select on public.businesses to anon")
    with pytest.raises((DBAPIError, Undo)) as excinfo:
        async with session_scope(factory) as session:
            await session.execute(grant)
            raise Undo
    assert denied(excinfo)
    with pytest.raises((DBAPIError, Undo)) as excinfo:
        async with user_session_scope(factory, new_user()) as session:
            await session.execute(grant)
            has = text(
                "select has_table_privilege('anon', 'public.businesses', 'select')"
            )
            assert (await session.execute(has)).scalar_one() is False
            raise Undo
    assert isinstance(excinfo.value, Undo) or denied(excinfo)


@pytest.mark.parametrize("role", [APP_ROLE, "authenticated"])
async def test_no_role_the_api_can_become_may_create_in_any_schema(
    factory: SessionFactory, role: str
) -> None:
    async with session_scope(factory) as session:
        creatable = (
            (
                await session.execute(
                    text(
                        "select nspname from pg_namespace "
                        "where has_schema_privilege(:r, oid, 'CREATE') order by 1"
                    ),
                    {"r": role},
                )
            )
            .scalars()
            .all()
        )
    assert creatable == []


# --- AC 15: nothing is exposed to the Data API roles ----------------------------------


async def test_the_root_and_default_privileges_expose_nothing_to_the_data_api_roles(
    factory: SessionFactory,
) -> None:
    async with user_session_scope(factory, new_user()) as session:
        # as `authenticated` the root is reachable, so the checks below mean something
        assert await count_businesses(session) == 0
    async with session_scope(factory) as session:
        row = (
            await session.execute(
                text(
                    "select has_schema_privilege('anon', 'private', 'USAGE'), "
                    "has_schema_privilege('service_role', 'private', 'USAGE'), "
                    "has_schema_privilege('authenticated', 'private', 'USAGE')"
                )
            )
        ).one()
        assert tuple(row) == (False, False, True)
        # `to_regclass` needs USAGE the app role lacks, so look the table up by name.
        table = (
            await session.execute(
                text(
                    "select c.oid from pg_class c join pg_namespace n "
                    "on n.oid = c.relnamespace "
                    "where n.nspname = 'public' and c.relname = 'businesses'"
                )
            )
        ).scalar_one()
        privs = (
            await session.execute(
                text(
                    "select has_table_privilege('anon', :t, :p), "
                    "has_table_privilege('service_role', :t, :p)"
                ),
                {"t": table, "p": "select,insert,update,delete"},
            )
        ).one()
        assert tuple(privs) == (False, False)
        # A column-level grant is not in `has_table_privilege`: ask about columns too.
        column_privs = (
            await session.execute(
                text(
                    "select has_any_column_privilege('anon', :t, :p), "
                    "has_any_column_privilege('service_role', :t, :p)"
                ),
                {"t": table, "p": "select,insert,update,references"},
            )
        ).one()
        assert tuple(column_privs) == (False, False)
        # The migration role really is `postgres`: the default-privilege checks below
        # read its rows, so they mean nothing if migrations ran as someone else.
        owner = (
            await session.execute(
                text(
                    "select c.relowner::regrole::text from pg_class c "
                    "join pg_namespace n on n.oid = c.relnamespace "
                    "where n.nspname = 'public' and c.relname = 'businesses'"
                )
            )
        ).scalar_one()
        assert owner == "postgres"
        # Migration 3: the GLOBAL (no schema) default for functions has no PUBLIC entry
        # (grantee 0), so a new function is not executable by PUBLIC.
        function_defaults = (
            (
                await session.execute(
                    text(
                        "select a.grantee::regrole::text from pg_default_acl d, "
                        "aclexplode(d.defaclacl) a "
                        "where d.defaclrole = 'postgres'::regrole "
                        "and d.defaclnamespace = 0 and d.defaclobjtype = 'f'"
                    )
                )
            )
            .scalars()
            .all()
        )
        assert function_defaults == ["postgres"]  # present, and no PUBLIC ('-')
        granted = (
            await session.execute(
                text(
                    "select count(*) from pg_default_acl d, aclexplode(d.defaclacl) a "
                    "where d.defaclrole = 'postgres'::regrole "
                    "and d.defaclnamespace = 'public'::regnamespace "
                    "and a.grantee in (select oid from pg_roles "
                    "where rolname in ('anon', 'authenticated', 'service_role'))"
                )
            )
        ).scalar_one()
        assert granted == 0


# --- AC 16: no session-level auth state in source -------------------------------------

_SET_ROLE_WITHOUT_LOCAL = re.compile(r"\bset\s+(?!local\b)role\b", re.IGNORECASE)
_SET_SESSION = re.compile(r"\bset\s+session\b", re.IGNORECASE)
_SET_CONFIG = re.compile(r"\bset_config\s*\(", re.IGNORECASE)
_REQUEST_JWT = re.compile(r"request\.jwt")
_SET_JWT_SETTING = re.compile(r"\bset\s+(?!local\b)\"?request\.jwt", re.IGNORECASE)
IDENTITY_DIR = Path("apps/api/src/aibos_api/modules/identity")
# Owner decision 2026-11-28 (T019, ADR-018): the worker's queue pool switches role with
# a session-level SET ROLE (a pool connection has no per-transaction scope). The
# exemption is that one statement, in the one file that holds it, matched by exact
# repo-relative path and exact text. Any other SET ROLE in that file, the same
# statement in any other file, and every other rule everywhere are still caught.
SET_ROLE_EXEMPT_FILE = "apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py"
SET_ROLE_EXEMPT_STATEMENT = (
    "await connection.execute(f'set role \"{self._queue_role}\"')"
)


def _call_arguments(source: str, open_paren: int) -> list[str]:
    """The top-level arguments of the call whose '(' is at `open_paren`."""
    depth, quote, args, current = 0, "", [], []
    for char in source[open_paren:]:
        if quote:
            current.append(char)
            if char == quote:
                quote = ""
            continue
        if char in "'\"":
            quote = char
        elif char in "([{":
            depth += 1
            if depth == 1:
                continue
        elif char in ")]}":
            depth -= 1
            if depth == 0:
                args.append("".join(current).strip())
                return args
        elif char == "," and depth == 1:
            args.append("".join(current).strip())
            current = []
            continue
        current.append(char)
    return args


def session_state_violations(path: str, source: str) -> list[str]:
    found = []
    checked = source
    if path == SET_ROLE_EXEMPT_FILE:
        checked = source.replace(SET_ROLE_EXEMPT_STATEMENT, "", 1)
    if _SET_ROLE_WITHOUT_LOCAL.search(checked):
        found.append(f"{path}: SET ROLE without LOCAL")
    if _SET_SESSION.search(source):
        found.append(f"{path}: SET SESSION")
    for match in _SET_CONFIG.finditer(source):
        args = _call_arguments(source, match.end() - 1)
        if len(args) != 3 or args[2].lower() != "true":
            found.append(f"{path}: set_config whose third argument is not true")
    if _SET_JWT_SETTING.search(source):
        found.append(f"{path}: SET of a request.jwt setting without LOCAL")
    if _REQUEST_JWT.search(source) and not path.startswith(IDENTITY_DIR.as_posix()):
        found.append(f"{path}: request.jwt outside the identity module")
    return found


def scan_source() -> list[str]:
    found = []
    for path in sorted(REPO_ROOT.glob("apps/*/src/**/*.py")):
        relative = path.relative_to(REPO_ROOT).as_posix()
        found += session_state_violations(relative, path.read_text(encoding="utf-8"))
    return found


def test_source_sets_no_session_level_auth_state() -> None:
    scanned = [
        path.relative_to(REPO_ROOT).as_posix()
        for path in REPO_ROOT.glob("apps/*/src/**/*.py")
    ]
    # Guard: a wrong root or glob would scan nothing and pass.
    assert "apps/api/src/aibos_api/core/db.py" in scanned
    assert f"{IDENTITY_DIR.as_posix()}/_auth_context.py" in scanned
    assert scan_source() == []


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("await s.execute(text('SET ROLE authenticated'))", "SET ROLE without LOCAL"),
        ("text('set   role anon')", "SET ROLE without LOCAL"),
        ("text('SET SESSION AUTHORIZATION x')", "SET SESSION"),
        ("text(\"select set_config('role','x',false)\")", "third argument"),
        ("text(\"select set_config('a', f(b, c), false)\")", "third argument"),
        ("text(\"select set_config('role','x')\")", "third argument"),
        (
            "text(\"select set_config('request.jwt.claims', :c, true)\")",
            "outside the identity",
        ),
        ("text(\"set request.jwt.claim.sub = 'x'\")", "without LOCAL"),
        ("text('set \"request.jwt.claims\" = 1')", "without LOCAL"),
    ],
)
def test_the_source_scan_catches_a_planted_line(line: str, expected: str) -> None:
    found = session_state_violations("apps/api/src/aibos_api/core/x.py", line)
    assert any(expected in item for item in found), found


ADAPTER_PATH = SET_ROLE_EXEMPT_FILE


def adapter_with(extra: str) -> str:
    return f"        {SET_ROLE_EXEMPT_STATEMENT}\n        {extra}\n"


@pytest.mark.parametrize(
    "path",
    [
        "apps/api/src/aibos_api/core/jobs/business.py",  # a sibling in the same package
        "apps/api/src/aibos_api/core/jobs/fake.py",
        "apps/api/src/aibos_api/core/jobs/port.py",
        "apps/api/src/aibos_api/core/x.py",
        "apps/api/src/aibos_api/modules/identity/_x.py",
        "apps/workers/src/aibos_workers/core/jobs/procrastinate_adapter.py",  # suffix
        "apps/api/src/other/core/jobs/procrastinate_adapter.py",  # other package
        "./apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py",
        "/abs/apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py",
        "apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py/x.py",
        "apps/api/src/aibos_api/core/jobs/procrastinate_adapter.pyc.py",
    ],
)
def test_the_set_role_exemption_covers_the_statement_in_no_other_file(
    path: str,
) -> None:
    found = session_state_violations(path, SET_ROLE_EXEMPT_STATEMENT)
    assert any("SET ROLE without LOCAL" in item for item in found), found


def test_the_set_role_exemption_covers_the_one_statement_in_the_adapter() -> None:
    assert session_state_violations(ADAPTER_PATH, adapter_with("pass")) == []


@pytest.mark.parametrize(
    "second",
    [
        "await session.execute(text('SET ROLE postgres'))",
        "await connection.execute('set role postgres')",
        "await connection.execute(f'set role \"{role}\"')",  # not the exact statement
        "await connection.execute(f'set  role \"{self._queue_role}\"')",  # spacing
        "await connection.execute(f'SET ROLE \"{self._queue_role}\"')",  # case
        SET_ROLE_EXEMPT_STATEMENT,  # a second copy is not exempt
    ],
)
def test_a_second_set_role_in_the_adapter_is_caught(second: str) -> None:
    found = session_state_violations(ADAPTER_PATH, adapter_with(second))
    assert any("SET ROLE without LOCAL" in item for item in found), found


def test_the_adapter_holds_exactly_one_session_level_set_role() -> None:
    source = (REPO_ROOT / SET_ROLE_EXEMPT_FILE).read_text(encoding="utf-8")
    matches = _SET_ROLE_WITHOUT_LOCAL.findall(source)
    assert len(matches) == 1, "the adapter may switch role in exactly one statement"
    assert source.count(SET_ROLE_EXEMPT_STATEMENT) == 1
    # It names the queue role it was constructed with, never a literal role.
    assert "self._queue_role = queue_role" in source


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("text('SET SESSION AUTHORIZATION x')", "SET SESSION"),
        ("text(\"select set_config('x', :v, false)\")", "third argument"),
        ("text(\"select set_config('x', :v)\")", "third argument"),
        (
            "text(\"select set_config('request.jwt.claims', :c, true)\")",
            "outside the identity",
        ),
        ("text(\"set request.jwt.claim.sub = 'x'\")", "without LOCAL"),
    ],
)
def test_every_other_rule_still_applies_inside_the_adapter(
    line: str, expected: str
) -> None:
    found = session_state_violations(ADAPTER_PATH, adapter_with(line))
    assert any(expected in item for item in found), found
    # The exempt statement does not hide anything else on the page, and the other line's
    # own rule is reported although the exempt statement sits next to it.
    assert not any("SET ROLE without LOCAL" in item for item in found)


def test_the_source_scan_accepts_the_local_forms() -> None:
    ok = "text('SET LOCAL ROLE x'); text(\"select set_config('a', f(b, c), true)\")"
    assert session_state_violations("apps/api/src/aibos_api/core/x.py", ok) == []
    jwt = "set_config('request.jwt.claims', :c, true)"
    assert session_state_violations(f"{IDENTITY_DIR.as_posix()}/_x.py", jwt) == []
    local = "text('set local request.jwt.claim.sub = 1')"
    assert session_state_violations(f"{IDENTITY_DIR.as_posix()}/_x.py", local) == []


# --- AC 15 (functions): a new function is executable by nobody until granted --------
# `aibos_api` cannot create a function in `public`, so these tests use the admin path
# (`admin_sql` in conftest.py: one `psql -U postgres` inside the db container), in a
# transaction that is always rolled back. It is never used by API code.


def function_privileges(
    admin_sql: Callable[[str], list[str]], prelude: str = ""
) -> dict[str, list[str]]:
    """Create a function as `postgres` and report who can execute it, before and after
    an explicit grant to `authenticated`, then roll everything back."""
    name = f"public.t006_fn_{uuid.uuid4().hex[:12]}"

    def who(label: str) -> str:
        checks = ", ".join(
            f"has_function_privilege('{role}', '{name}()', 'execute')::text"
            for role in ("anon", "authenticated", "service_role", "aibos_api")
        )
        return f"select '{label}', {checks};"

    lines = admin_sql(
        "begin;\n"
        f"{prelude}\n"
        f"create function {name}() returns int language sql as 'select 1';\n"
        f"{who('new')}\n"
        f"grant execute on function {name}() to authenticated;\n"
        f"{who('granted')}\n"
        "rollback;\n"
    )
    return {line.split("|")[0]: line.split("|")[1:] for line in lines}


def test_a_new_function_is_executable_by_nobody_until_it_is_granted(
    admin_sql: Callable[[str], list[str]],
) -> None:
    # order: anon, authenticated, service_role, aibos_api
    seen = function_privileges(admin_sql)
    assert seen["new"] == ["false"] * 4
    # An explicit grant reaches the granted role only (aibos_api does not inherit it).
    assert seen["granted"] == ["false", "true", "false", "false"]


def test_the_function_probe_would_notice_an_open_default(
    admin_sql: Callable[[str], list[str]],
) -> None:
    """The probe above can fail: with the old default (PUBLIC gets EXECUTE) restored
    inside the rolled-back transaction, a new function is open to everyone."""
    reopened = function_privileges(
        admin_sql,
        "alter default privileges for role postgres "
        "grant execute on functions to public;",
    )
    assert reopened["new"] == ["true"] * 4
    # The default itself was rolled back: still no PUBLIC entry, and nothing left over.
    after = admin_sql(
        "select count(*) from pg_default_acl d, aclexplode(d.defaclacl) a "
        "where d.defaclrole = 'postgres'::regrole and d.defaclnamespace = 0 "
        "and d.defaclobjtype = 'f' and a.grantee = 0;"
        "select count(*) from pg_proc where proname like 't006_fn_%';"
    )
    assert after == ["0", "0"]
