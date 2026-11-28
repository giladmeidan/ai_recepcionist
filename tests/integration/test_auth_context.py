"""The per-transaction auth context against real Postgres, as the API's own role.

Everything here connects exactly as the API does (`load_settings()`, the engine from
`aibos_api.core.db`) and so runs as `aibos_api`: a login role that cannot bypass
Row-Level Security (ADR-017). The tests use the test-only table `rls_probe.notes`,
random user ids and clean up their own rows, so they assume nothing about what is in
the shared database. T009 moves them onto real tenant tables and drops `rls_probe`.
"""

import asyncio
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
from aibos_api.modules.identity.service import UserContext, user_session_scope
from pydantic import ValidationError
from sqlalchemy import URL, text
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine

pytestmark = pytest.mark.anyio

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


@pytest.fixture
async def factory(engine: AsyncEngine) -> SessionFactory:
    return create_session_factory(engine)


def new_user(**claims: Any) -> UserContext:
    return UserContext(user_id=uuid.uuid4(), claims=claims)


def denied(exc_info: pytest.ExceptionInfo[DBAPIError]) -> bool:
    return isinstance(exc_info.value.orig, DENIED)


async def count_notes(session: AsyncSession) -> int:
    result = await session.execute(text("select count(*) from rls_probe.notes"))
    return int(result.scalar_one())


async def add_note(session: AsyncSession, owner: uuid.UUID, body: str = "hi") -> None:
    await session.execute(
        text("insert into rls_probe.notes (owner_sub, body) values (:o, :b)"),
        {"o": owner, "b": body},
    )


async def clean_up(factory: SessionFactory, *users: UserContext) -> None:
    """Each user deletes their own notes (the policy allows nothing else)."""
    for user in users:
        async with user_session_scope(factory, user) as session:
            await session.execute(text("delete from rls_probe.notes"))


async def plain_state(factory: SessionFactory) -> dict[str, Any]:
    """What a plain (no-context) transaction sees: the leak check for AC 11."""
    async with session_scope(factory) as session:
        row = (
            await session.execute(
                text(
                    "select current_user, pg_backend_pid(), "
                    "nullif(current_setting('request.jwt.claims', true), ''), "
                    "nullif(current_setting('request.jwt.claim.sub', true), '')"
                )
            )
        ).one()
    state = {"user": row[0], "pid": row[1], "claims": row[2], "sub": row[3]}
    # Even if a role had been left set, the probe must still be denied...
    with pytest.raises(DBAPIError) as probe:
        async with session_scope(factory) as session:
            await count_notes(session)
    assert denied(probe)
    # ...and a hand-made `authenticated` must not find a stale user behind it.
    async with session_scope(factory) as session:
        await session.execute(text("select set_config('role', 'authenticated', true)"))
        uid = (await session.execute(text("select auth.uid()"))).scalar_one()
        rows = await count_notes(session)
    state["uid_as_authenticated"] = uid
    state["rows_as_authenticated"] = rows
    return state


def assert_clean(state: dict[str, Any]) -> None:
    assert state["user"] == APP_ROLE
    assert state["claims"] is None
    assert state["sub"] is None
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
        who = (await session.execute(text("select current_user"))).scalar_one()
    assert who == APP_ROLE  # the suite really runs as the app role
    assert tuple(attrs) == (False, False, False, False, False, False, True)
    assert [tuple(m) for m in members] == [("authenticated", True, False, False)]
    assert tuple(owned) == (0, 0, 0)


# --- AC 6: a bypass connection is refused ---------------------------------------------


def test_the_suite_refuses_a_superuser_connection(settings: Settings) -> None:
    url = settings.engine_url.set(username="postgres", password="postgres")
    with pytest.raises(pytest.exit.Exception) as excinfo:  # type: ignore[attr-defined]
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
                    "current_setting('request.jwt.claim.sub')"
                )
            )
        ).one()
    assert row[0] == "authenticated"
    assert row[1] == user.user_id and row[1] != other
    assert row[2] == "authenticated"
    assert row[3] == str(user.user_id)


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


async def test_a_user_sees_and_changes_only_their_own_rows(
    factory: SessionFactory,
) -> None:
    a, b = new_user(), new_user()
    try:
        async with user_session_scope(factory, a) as session:
            await add_note(session, a.user_id, "mine")
            assert await count_notes(session) == 1
        async with user_session_scope(factory, b) as session:
            assert await count_notes(session) == 0
            updated = await session.execute(
                text("update rls_probe.notes set body = 'hacked' where owner_sub = :o"),
                {"o": a.user_id},
            )
            deleted = await session.execute(
                text("delete from rls_probe.notes where owner_sub = :o"),
                {"o": a.user_id},
            )
            assert updated.rowcount == 0  # type: ignore[attr-defined]
            assert deleted.rowcount == 0  # type: ignore[attr-defined]
        async with user_session_scope(factory, a) as session:
            body = (
                await session.execute(text("select body from rls_probe.notes"))
            ).scalar_one()
            assert body == "mine"  # unchanged
        with pytest.raises(DBAPIError) as insert:
            async with user_session_scope(factory, b) as session:
                await add_note(session, a.user_id)  # B writes a row owned by A
        assert denied(insert)
        assert "row-level security" in str(insert.value.orig)
        async with user_session_scope(factory, a) as session:
            assert await count_notes(session) == 1  # nothing was added for A
    finally:
        await clean_up(factory, a, b)


# --- AC 10: no context fails closed ---------------------------------------------------


async def test_without_a_context_the_probe_is_denied(factory: SessionFactory) -> None:
    for sql, params in [
        ("select * from rls_probe.notes", {}),
        (
            "insert into rls_probe.notes (owner_sub, body) values (:o, 'x')",
            {"o": uuid.uuid4()},
        ),
    ]:
        with pytest.raises(DBAPIError) as excinfo:
            async with session_scope(factory) as session:
                await session.execute(text(sql), params)
        assert denied(excinfo)


async def test_a_role_without_claims_sees_nothing_and_cannot_write(
    factory: SessionFactory,
) -> None:
    victim = new_user()
    try:
        async with user_session_scope(factory, victim) as session:
            await add_note(session, victim.user_id)
        async with session_scope(factory) as session:
            await session.execute(
                text("select set_config('role', 'authenticated', true)")
            )
            assert await count_notes(session) == 0  # the victim's row is not visible
        with pytest.raises(DBAPIError) as excinfo:
            async with session_scope(factory) as session:
                await session.execute(
                    text("select set_config('role', 'authenticated', true)")
                )
                await add_note(session, victim.user_id)
        assert denied(excinfo)
    finally:
        await clean_up(factory, victim)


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
    one_connection: SessionFactory,
) -> None:
    a = new_user()
    try:
        async with user_session_scope(one_connection, a) as session:
            pid = (await session.execute(text("select pg_backend_pid()"))).scalar_one()
            await add_note(session, a.user_id)
        state = await plain_state(one_connection)
        assert state["pid"] == pid  # the same backend: the pool really reused it
        assert_clean(state)
    finally:
        await clean_up(one_connection, a)


async def test_nothing_leaks_after_a_rolled_back_scope(
    one_connection: SessionFactory,
) -> None:
    a = new_user()
    with pytest.raises(RuntimeError, match="boom"):
        async with user_session_scope(one_connection, a) as session:
            pid = (await session.execute(text("select pg_backend_pid()"))).scalar_one()
            await add_note(session, a.user_id)
            raise RuntimeError("boom")
    state = await plain_state(one_connection)
    assert state["pid"] == pid
    assert_clean(state)
    async with user_session_scope(one_connection, a) as session:
        assert await count_notes(session) == 0  # the insert was rolled back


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
    one_connection: SessionFactory,
) -> None:
    a, b = new_user(), new_user()
    try:
        async with user_session_scope(one_connection, a) as session:
            pid_a = (
                await session.execute(text("select pg_backend_pid()"))
            ).scalar_one()
            await add_note(session, a.user_id, "a-note")
        async with user_session_scope(one_connection, b) as session:
            pid_b = (
                await session.execute(text("select pg_backend_pid()"))
            ).scalar_one()
            await add_note(session, b.user_id, "b-note")
            bodies = (
                (await session.execute(text("select body from rls_probe.notes")))
                .scalars()
                .all()
            )
            uid = (await session.execute(text("select auth.uid()"))).scalar_one()
        assert pid_a == pid_b
        assert bodies == ["b-note"]
        assert uid == b.user_id
    finally:
        await clean_up(one_connection, a, b)


# --- AC 12: a mid-scope commit or rollback does not keep or widen the context ---------


async def test_a_commit_inside_a_scope_does_not_keep_the_context(
    factory: SessionFactory,
) -> None:
    a = new_user()
    try:
        with pytest.raises(Exception) as excinfo:
            async with user_session_scope(factory, a) as session:
                await add_note(session, a.user_id)
                await session.commit()
                await count_notes(
                    session
                )  # must not run as `authenticated` with A's claims
        # Pinned: SQLAlchemy refuses further statements once `session.begin()`'s own
        # transaction has been committed under it, so the context cannot be kept.
        assert "closed transaction" in str(excinfo.value).lower()
    finally:
        await clean_up(factory, a)


async def test_a_rollback_inside_a_scope_does_not_keep_the_context(
    factory: SessionFactory,
) -> None:
    a = new_user()
    with pytest.raises(Exception) as excinfo:
        async with user_session_scope(factory, a) as session:
            await add_note(session, a.user_id)
            await session.rollback()
            await count_notes(session)
    assert "closed transaction" in str(excinfo.value).lower()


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


async def test_turning_row_security_off_does_not_expose_the_probe(
    factory: SessionFactory,
) -> None:
    victim = new_user()
    try:
        async with user_session_scope(factory, victim) as session:
            await add_note(session, victim.user_id)
        other = new_user()
        # As `authenticated` the policy would apply, so `row_security = off` makes the
        # query an error, not a bypass. (As `aibos_api` the privilege check is first.)
        with pytest.raises(DBAPIError) as excinfo:
            async with user_session_scope(factory, other) as session:
                await session.execute(text("set local row_security = off"))
                await count_notes(session)
        assert denied(excinfo)
        with pytest.raises(DBAPIError) as excinfo:
            async with session_scope(factory) as session:
                await session.execute(text("set local row_security = off"))
                await count_notes(session)
        assert denied(excinfo)
    finally:
        await clean_up(factory, victim)


async def test_reset_role_inside_a_user_scope_goes_back_to_the_app_role(
    factory: SessionFactory,
) -> None:
    with pytest.raises(DBAPIError) as excinfo:
        async with user_session_scope(factory, new_user()) as session:
            await session.execute(text("reset role"))
            who = (await session.execute(text("select current_user"))).scalar_one()
            assert who == APP_ROLE
            await count_notes(session)
    assert denied(excinfo)


# --- AC 14: no DDL, no policy changes -------------------------------------------------

DDL = [
    "create table public.t006_tmp (x int)",
    "create table rls_probe.t006_tmp (x int)",
    "create schema t006_tmp",
    "create role t006_tmp",
    "alter table rls_probe.notes disable row level security",
    "alter table rls_probe.notes no force row level security",
    "drop policy notes_select on rls_probe.notes",
    "create policy t006_tmp on rls_probe.notes for select using (true)",
]


@pytest.mark.parametrize("sql", DDL)
async def test_the_connection_cannot_run_ddl_or_change_policies(
    open_scope: Callable[[], Any], sql: str
) -> None:
    with pytest.raises(DBAPIError) as excinfo:
        async with open_scope() as session:
            await session.execute(text(sql))
    assert denied(excinfo), sql


async def test_a_grant_to_anon_gives_anon_nothing(factory: SessionFactory) -> None:
    # As `aibos_api` there is no privilege to pass on, so it raises. As `authenticated`
    # the table privilege has no grant option, so Postgres only warns ("no privileges
    # were granted") and does not raise: the property is that anon still has nothing.
    with pytest.raises(DBAPIError) as excinfo:
        async with session_scope(factory) as session:
            await session.execute(text("grant select on rls_probe.notes to anon"))
    assert denied(excinfo)
    async with user_session_scope(factory, new_user()) as session:
        try:
            await session.execute(text("grant select on rls_probe.notes to anon"))
        except DBAPIError as exc:
            assert isinstance(exc.orig, DENIED)
            return
        granted = (
            await session.execute(
                text("select has_table_privilege('anon', 'rls_probe.notes', 'select')")
            )
        ).scalar_one()
        assert granted is False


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


async def test_the_probe_and_default_privileges_expose_nothing_to_the_data_api_roles(
    factory: SessionFactory,
) -> None:
    async with user_session_scope(factory, new_user()) as session:
        # as `authenticated` the probe is reachable, so the checks below mean something
        assert await count_notes(session) == 0
    async with session_scope(factory) as session:
        row = (
            await session.execute(
                text(
                    "select has_schema_privilege('anon', 'rls_probe', 'USAGE'), "
                    "has_schema_privilege('service_role', 'rls_probe', 'USAGE'), "
                    "has_schema_privilege('authenticated', 'rls_probe', 'USAGE')"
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
                    "where n.nspname = 'rls_probe' and c.relname = 'notes'"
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
IDENTITY_DIR = Path("apps/api/src/aibos_api/modules/identity")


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
    if _SET_ROLE_WITHOUT_LOCAL.search(source):
        found.append(f"{path}: SET ROLE without LOCAL")
    if _SET_SESSION.search(source):
        found.append(f"{path}: SET SESSION")
    for match in _SET_CONFIG.finditer(source):
        args = _call_arguments(source, match.end() - 1)
        if len(args) != 3 or args[2].lower() != "true":
            found.append(f"{path}: set_config whose third argument is not true")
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
    ],
)
def test_the_source_scan_catches_a_planted_line(line: str, expected: str) -> None:
    found = session_state_violations("apps/api/src/aibos_api/core/x.py", line)
    assert any(expected in item for item in found), found


def test_the_source_scan_accepts_the_local_forms() -> None:
    ok = "text('SET LOCAL ROLE x'); text(\"select set_config('a', f(b, c), true)\")"
    assert session_state_violations("apps/api/src/aibos_api/core/x.py", ok) == []
    jwt = "set_config('request.jwt.claims', :c, true)"
    assert session_state_violations(f"{IDENTITY_DIR.as_posix()}/_x.py", jwt) == []
