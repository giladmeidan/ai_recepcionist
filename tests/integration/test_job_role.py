"""The job role (T047): the fixture's modes and guard, the role file, the principal's
schema and the gated `real` checks.

THE SHARED-CLUSTER RULE. Roles are cluster-wide, and the role migration of this task is
unmerged until the merge window. So nothing here creates the real `aibos_job` or grants
anything to the real `aibos_api`. Every role-dependent case runs under throwaway names:

- the throwaway-database FIXTURE (criteria 5 and 6) is shown with a planted pinned role
  file whose role is `t047z_<hex>` (a name nobody else uses), so that mode B can be
  shown whether or not the real `aibos_job` exists on the cluster, and mode A with a
  planted role made beforehand;
- every test that makes a role drops it in a `finally` and ends with a leftover check
  on its own tag.
"""

import contextlib
import hashlib
import inspect
import re
import secrets
import shutil
import subprocess
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest
from aibos_api.core.db import (
    _ROLE_QUERY,
    create_engine,
    create_session_factory,
    session_scope,
)
from aibos_api.core.jobs.business import apply_job_business
from aibos_api.core.jobs.port import JobDefinition, JobRejected
from aibos_api.core.jobs.procrastinate_adapter import ProcrastinateJobQueue
from aibos_api.core.settings import load_settings
from pydantic import BaseModel
from sqlalchemy import text

from tests.integration.test_businesses import worker_engine
from tests.integration.test_job_queue import (
    QueueRoles,
    QueueSchema,
    create_queue_roles,
    drop_queue_roles,
    drop_queue_schema,
    install_queue_schema,
    login_settings,
)
from tests.support import migration_window
from tests.support import throwaway_db as fixture
from tests.support.migration_window import (
    T047_ABSENT,
    flag_is_on,
    job_role_required,
    real_database,
    require_t043,
    require_t047,
    t043_applied,
    t047_state,
    t206_applied,
    t207_applied,
    t315_applied,
    t378_applied,
    t379_applied,
)
from tests.support.throwaway_db import (
    CLUSTER_WIDE_PINS,
    MIGRATIONS,
    PINNED_ROLES,
    JobPrincipal,
    JobRoleAbsent,
    cluster_snapshot,
    cluster_wide_matches,
    database_names,
    login_connection,
    normalize_sql,
    psql,
    throwaway_database_with_principal,
)

AdminSql = Callable[[str], list[str]]

# --- the flag rule -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("env", "required"),
    [
        ({"REQUIRE_JOB_ROLE": "1"}, True),
        ({"REQUIRE_JOB_ROLE": "true"}, True),
        ({"REQUIRE_JOB_ROLE": "yes"}, True),
        ({"REQUIRE_JOB_ROLE": "0"}, False),
        ({"REQUIRE_JOB_ROLE": "false"}, False),
        ({"REQUIRE_JOB_ROLE": ""}, False),
        ({"CI": "true"}, True),
        ({"CI": "1"}, True),
        ({"CI": "false"}, False),
        ({}, False),
    ],
)
def test_an_absent_job_role_fails_where_it_is_required_and_only_there(
    monkeypatch: pytest.MonkeyPatch, env: dict[str, str], required: bool
) -> None:
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("REQUIRE_JOB_ROLE", raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    assert job_role_required() is required
    assert flag_is_on("REQUIRE_JOB_ROLE") is (
        env.get("REQUIRE_JOB_ROLE", "").lower() not in ("", "0", "false")
    )


# --- planted pinned role files (criteria 5 and 6) -------------------------------------


def plant_table(role: str) -> str:
    return f"{role}_applied"


def planted_role_sql(role: str, *, grant_to_login: bool) -> str:
    """A role file of the shape `queue_role.sql` has. The mode-A variant grants nothing
    to a login: it is applied as written, so it must not touch the real `aibos_api`."""
    grant = (
        f"grant {role} to aibos_api with inherit false;\n"
        f"grant {role} to aibos_api with set true;\n"
        f"grant {role} to aibos_api with admin false;\n"
        if grant_to_login
        else ""
    )
    return (
        "do $$\nbegin\n"
        f"  if not exists (select from pg_roles where rolname = '{role}') then\n"
        f"    create role {role} nologin nosuperuser nobypassrls nocreatedb\n"
        "      nocreaterole noreplication noinherit;\n"
        "  end if;\nend\n$$;\n"
        f"alter role {role} nologin nocreatedb nocreaterole noinherit;\n"
        f"{grant}"
        # A marker of "this file ran here", named by the planted role (so it is this
        # run's own). Mode B runs the file's text in the NEW database (S3), mode A
        # applies the file there as a migration: never in the shared `postgres`.
        f"create table public.{plant_table(role)} (x int);\n"
    )


def planted_principal_sql(role: str) -> str:
    return f"grant select on public.businesses to {role};\n"


class Planted:
    """A migrations directory: every real migration that does not belong to the T047
    role, name `aibos_job` or need the tables of one that does, then a planted pinned
    role file and a planted file that uses its role. The real role file is
    never copied, so a planted build cannot create the real role, whatever state the
    checkout is in."""

    def __init__(self, directory: Path, role: str, *, grant_to_login: bool) -> None:
        for path in MIGRATIONS.glob("*.sql"):
            text = path.read_text(encoding="utf-8")
            if path.name in PINNED_ROLES or re.search(r"\baibos_job\b", text):
                continue
            if path.name.endswith(T206_SUFFIXES):
                continue
            shutil.copy(path, directory / path.name)
        self.role = role
        self.role_file = "99990101000001_planted_role.sql"
        sql = planted_role_sql(role, grant_to_login=grant_to_login)
        (directory / self.role_file).write_text(sql, encoding="utf-8")
        (directory / "99990101000002_planted_principal.sql").write_text(
            planted_principal_sql(role), encoding="utf-8"
        )
        self.directory = directory
        self.pins = {
            **CLUSTER_WIDE_PINS,
            self.role_file: hashlib.sha256(sql.encode()).hexdigest(),
        }
        self.pinned_roles: dict[str, tuple[str, ...]] = {self.role_file: (role,)}

    def build(self, prefix: str) -> Any:
        return throwaway_database_with_principal(
            prefix,
            self.directory,
            pins=self.pins,
            pinned_roles=self.pinned_roles,
            job_role=self.role,
        )


def t047_roles() -> set[str]:
    return set(psql("postgres", "select rolname from pg_roles where rolname ~ '^t047'"))


def relations_named(name: str) -> list[str]:
    """Relations called exactly `name`, in any schema of the shared `postgres` DB."""
    return psql(
        "postgres",
        "select n.nspname || '.' || c.relname from pg_class c join pg_namespace n "
        f"on n.oid = c.relnamespace where c.relname = '{name}'",
    )


@pytest.fixture
def planted_role() -> Iterator[str]:
    """A unique planted role name, dropped by that name if a test made it. The plant (a
    table the planted file makes, named after the role) must never exist on the shared
    database: the test fails if it does. Only names this test made are touched."""
    role = f"t047z_{secrets.token_hex(4)}"
    try:
        yield role
    finally:
        fixture.run_psql("postgres", f"drop role if exists {role}")
        assert role not in t047_roles()
        leaked = relations_named(plant_table(role))
        fixture.run_psql(
            "postgres", f'drop table if exists public."{plant_table(role)}"'
        )
        assert not leaked, "the planted file reached the shared database"


def test_mode_b_builds_a_faithful_database_and_leaves_the_cluster_as_it_found_it(
    tmp_path: Path,
    planted_role: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """AC 5: the pinned role file is left out with one printed line; two throwaway
    roles are made and the later file is applied with the role renamed; the snapshot is
    equal before and after; both roles are gone at the end."""
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("REQUIRE_JOB_ROLE", raising=False)
    planted = Planted(tmp_path, planted_role, grant_to_login=True)
    before = cluster_snapshot()
    with planted.build("t047f_") as (database, principal):
        assert principal is not None and principal.mode == "B"
        assert re.fullmatch(r"t047j_[0-9a-f]{8}", principal.role)
        assert principal.login == principal.role.replace("t047j_", "t047l_")
        assert principal.password and len(principal.password) >= 32
        # The planted role file was left out as a migration; its renamed text ran in
        # the NEW database (it made its marker there) and never in the shared one (S3).
        table = plant_table(planted_role)
        assert psql(database, f"select to_regclass('public.{table}')") == [table]
        assert relations_named(table) == []
        assert fixture.roles_on_cluster([planted_role]) == set()
        # The throwaway roles exist, with the role file's shape (renamed).
        row = psql(
            "postgres",
            "select rolcanlogin, rolsuper, rolbypassrls, rolinherit, rolcreatedb, "
            "rolcreaterole, rolreplication from pg_roles "
            f"where rolname = '{principal.role}'",
        )
        assert row == ["f|f|f|f|f|f|f"]
        member = psql(
            "postgres",
            "select m.rolname, a.set_option, a.inherit_option, a.admin_option "
            "from pg_auth_members a join pg_roles r on r.oid = a.roleid "
            "join pg_roles m on m.oid = a.member "
            f"where r.rolname = '{principal.role}' and m.rolname <> 'postgres'",
        )
        assert member == [f"{principal.login}|t|f|f"]
        # The later file was applied with the word renamed to the throwaway role.
        assert psql(
            database,
            f"select has_table_privilege('{principal.role}', 'public.businesses', "
            "'SELECT')",
        ) == ["t"]
        assert psql(
            database,
            "select count(*) from pg_class where relname = 'businesses' "
            f"and relacl::text like '%{planted_role}%'",
        ) == ["0"]
        # The snapshot equals the one from before (the roles are `t047` throwaways).
        assert cluster_snapshot().text == before.text
        # The shared role name was never made.
        assert planted_role not in t047_roles()
    out = capsys.readouterr().out
    assert out.count("left out (role(s)") == 1
    assert planted.role_file in out and planted_role in out
    assert fixture.roles_on_cluster([principal.role, principal.login]) == set()
    assert cluster_snapshot().text == before.text


def test_mode_a_applies_the_pinned_file_as_written_and_changes_nothing_cluster_wide(
    tmp_path: Path,
    planted_role: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AC 6, third bullet: the role exists beforehand (standing in for the real one
    after the window), so the planted file is applied unmodified and the snapshot is
    unchanged."""
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("REQUIRE_JOB_ROLE", raising=False)
    planted = Planted(tmp_path, planted_role, grant_to_login=False)
    psql("postgres", f"create role {planted_role} nologin")
    before = cluster_snapshot()
    with planted.build("t047f_") as (database, principal):
        assert principal is not None and principal.mode == "A"
        assert principal.role == planted_role and principal.login == "aibos_api"
        assert principal.password is None
        # Applied unmodified: the table the file creates is there, and the later file
        # granted the role (not a renamed one) its right.
        table = plant_table(planted_role)
        assert psql(database, f"select to_regclass('public.{table}')") == [table]
        assert relations_named(table) == []
        assert psql(
            database,
            f"select has_table_privilege('{planted_role}', "
            "'public.businesses', 'SELECT')",
        ) == ["t"]
        assert cluster_snapshot().text == before.text
    assert cluster_snapshot().text == before.text
    assert fixture.roles_on_cluster([planted_role]) == {planted_role}  # kept: not ours


@pytest.mark.parametrize(("flag", "value"), [("REQUIRE_JOB_ROLE", "1"), ("CI", "true")])
def test_the_guard_refuses_mode_b_before_create_database_under_the_flags(
    tmp_path: Path,
    planted_role: str,
    monkeypatch: pytest.MonkeyPatch,
    flag: str,
    value: str,
) -> None:
    """AC 6, first bullet: with the planted role absent, under `REQUIRE_JOB_ROLE=1` and
    again under `CI=true`, the fixture raises before `create database`; the list of
    databases is unchanged and no role is created."""
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("REQUIRE_JOB_ROLE", raising=False)
    monkeypatch.setenv(flag, value)
    planted = Planted(tmp_path, planted_role, grant_to_login=True)
    sent: list[str] = []
    real_psql, real_run = fixture.psql, fixture.run_psql

    def spy_psql(database: str, sql: str, **kwargs: Any) -> list[str]:
        sent.append(sql)
        return real_psql(database, sql, **kwargs)

    def spy_run(database: str, sql: str, **kwargs: Any) -> Any:
        sent.append(sql)
        return real_run(database, sql, **kwargs)

    monkeypatch.setattr(fixture, "psql", spy_psql)
    monkeypatch.setattr(fixture, "run_psql", spy_run)
    # Only the databases of this test's own prefix: other sessions come and go.
    databases = [n for n in database_names() if n.startswith("t047f_")]
    with pytest.raises(JobRoleAbsent) as excinfo, planted.build("t047f_"):
        pytest.fail("the fixture must raise before it yields")
    assert planted_role in str(excinfo.value)
    monkeypatch.undo()
    lowered = " ".join(sent).lower()
    assert "create database" not in lowered and "create role" not in lowered
    assert [n for n in database_names() if n.startswith("t047f_")] == databases
    assert fixture.roles_on_cluster([planted_role]) == set()


def test_a_pinned_file_whose_roles_are_only_partly_there_is_refused(
    tmp_path: Path, planted_role: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("REQUIRE_JOB_ROLE", raising=False)
    planted = Planted(tmp_path, planted_role, grant_to_login=False)
    other = f"{planted_role}x"
    planted.pinned_roles = {planted.role_file: (planted_role, other)}
    psql("postgres", f"create role {planted_role} nologin")
    databases = [n for n in database_names() if n.startswith("t047f_")]
    with (
        pytest.raises(JobRoleAbsent, match="only some of its roles"),
        planted.build("t047f_"),
    ):
        pytest.fail("must not yield")
    assert [n for n in database_names() if n.startswith("t047f_")] == databases


def test_a_failed_password_statement_never_puts_the_password_in_the_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """S5: psql quotes the failing statement; the error the fixture raises does not."""
    secret = secrets.token_hex(16)

    def failing(database: str, sql: str, **kwargs: Any) -> Any:
        return subprocess.CompletedProcess(
            [], 1, "", f"ERROR: boom\nLINE 1: alter role x password '{secret}';"
        )

    monkeypatch.setattr(fixture, "run_psql", failing)
    with pytest.raises(AssertionError) as raised:
        fixture.set_login_password("postgres", "t047l_x", secret)
    assert secret not in str(raised.value) and "boom" in str(raised.value)


def test_the_fixture_takes_test_only_pins_and_the_module_defaults_are_unchanged() -> (
    None
):
    """AC 6, last bullet: the pins and the roles are parameters, and a planted build
    leaves the module's own tables as they were."""
    parameters = inspect.signature(fixture.throwaway_database).parameters
    assert {"pins", "pinned_roles", "job_role"} <= set(parameters)
    assert all(parameters[p].default is None for p in ("pins", "pinned_roles"))
    assert parameters["job_role"].default == fixture.JOB_ROLE == "aibos_job"


# === step 2: the three migrations, the pin, and H1 ===================================

ROLE_FILE = next(iter(PINNED_ROLES))
AUDIT_FILE = "20261129165422_audit_events.sql"


def migration_named(suffix: str) -> Path:
    (path,) = sorted(MIGRATIONS.glob(f"*{suffix}"))
    return path


def statements(sql: str) -> list[str]:
    """The statements of a migration, comments dropped, whitespace collapsed and lower
    case. A semicolon inside a string, a quoted name or a dollar-quoted body does not
    end one."""
    found: list[str] = []
    current = ""
    for kind, piece in fixture._segments(sql):
        if kind == "comment":
            continue
        if kind == "code":
            parts = piece.split(";")
            for part in parts[:-1]:
                found.append(current + part)
                current = ""
            current += parts[-1]
        else:
            current += piece
    found.append(current)
    return [re.sub(r"\s+", " ", x).strip().lower() for x in found if x.strip()]


def test_the_three_migrations_sort_after_the_audit_one_in_the_order_of_the_design() -> (
    None
):
    """AC 1. Ordering compares with the previous file only, never "last" (T010 Q1)."""
    role = migration_named("_job_role.sql")
    principal = migration_named("_job_principal.sql")
    prefix = migration_named("_procrastinate_enqueue_task_prefix.sql")
    assert role.name == ROLE_FILE
    assert AUDIT_FILE < role.name < principal.name < prefix.name
    for path in (role, principal, prefix):
        assert re.fullmatch(r"\d{14}_[a-z_]+\.sql", path.name), path.name
    # No other file sits between them: each is the next one after the previous.
    names = sorted(p.name for p in MIGRATIONS.glob("*.sql"))
    assert names[names.index(role.name) :][:3] == [
        role.name,
        principal.name,
        prefix.name,
    ]


ROLE_STATEMENTS = [
    (
        "do $$ begin if not exists (select from pg_roles where rolname = 'aibos_job') "
        "then create role aibos_job nologin nosuperuser nobypassrls nocreatedb "
        "nocreaterole noreplication noinherit; end if; end $$"
    ),
    "alter role aibos_job nologin nocreatedb nocreaterole noinherit",
    (
        "do $$ begin if exists ( select from pg_roles where rolname = 'aibos_job' and "
        "(rolsuper or rolbypassrls or rolreplication) ) then raise exception 'role "
        "aibos_job must not be superuser, bypassrls or replication'; end if; end $$"
    ),
    "grant aibos_job to aibos_api with inherit false",
    "grant aibos_job to aibos_api with set true",
    "grant aibos_job to aibos_api with admin false",
    (
        "do $$ begin if exists ( select from pg_auth_members m where m.roleid = "
        "'aibos_job'::regrole and m.member not in ( 'aibos_api'::regrole, (select "
        "r.oid from pg_roles r where r.rolname = current_user) ) ) then raise "
        "exception 'role aibos_job has a member other than aibos_api'; end if; end $$"
    ),
]


def test_the_role_file_holds_the_statements_of_the_design_and_nothing_else() -> None:
    """AC 1, first bullet: the role, its attributes, the three membership options and
    the member check. No password and no object grant."""
    sql = migration_named("_job_role.sql").read_text(encoding="utf-8")
    assert statements(sql) == ROLE_STATEMENTS
    text = normalize_sql(sql)
    assert "password" not in text
    assert not re.search(r"\bgrant\b[^;]*\bon\b", text.replace("select from", ""))


def test_the_principal_file_holds_only_the_objects_of_the_design() -> None:
    """AC 1, second bullet: the helper, its ACL, the businesses grant and policy, the
    enqueue pair; nothing cluster-wide."""
    sql = migration_named("_job_principal.sql").read_text(encoding="utf-8")
    found = statements(sql)
    assert found[0].startswith(
        "create function private.job_business_id() returns pg_catalog.uuid "
        "language sql stable set search_path = '' as $$ select case"
    )
    assert found[1:] == [
        "revoke all on function private.job_business_id() from public",
        "grant usage on schema private to aibos_job",
        "grant execute on function private.job_business_id() to aibos_job",
        "grant select on public.businesses to aibos_job",
        (
            "create policy businesses_select_job on public.businesses for select to "
            "aibos_job using (id = (select private.job_business_id()))"
        ),
        "grant usage on schema procrastinate to aibos_job",
        (
            "grant execute on function procrastinate.aibos_enqueue_v1(text, jsonb) "
            "to aibos_job"
        ),
    ]
    assert "security definer" not in found[0]
    assert cluster_wide_matches(sql) == []
    assert migration_named("_job_principal.sql").name not in CLUSTER_WIDE_PINS


def test_the_prefix_file_holds_only_the_create_or_replace_and_no_grant() -> None:
    """AC 1, third bullet (and Design 8): one statement, the same signature, no grant,
    no mention of the job role, and the bracketed form that survives `switch_names`."""
    path = migration_named("_procrastinate_enqueue_task_prefix.sql")
    sql = path.read_text(encoding="utf-8")
    (only,) = statements(sql)
    assert only.startswith(
        "create or replace function procrastinate.aibos_enqueue_v1(task_name text, "
        "payload jsonb) returns bigint language plpgsql security definer set "
        "search_path = '' as $$"
    )
    assert "aibos_job" not in only and "grant" not in only
    assert "procrastinat[e]\\." in only  # not the word `procrastinate`: see the trap
    assert not re.search(r"'\^?procrastinate\\?\.", only)
    assert cluster_wide_matches(sql) == []
    assert path.name not in CLUSTER_WIDE_PINS


def test_the_role_file_is_pinned_and_a_changed_byte_is_refused(tmp_path: Path) -> None:
    """AC 2: the name and SHA-256 are in `CLUSTER_WIDE_PINS`, the role in
    `PINNED_ROLES`; one byte more and the scanner refuses, naming file and statement.
    Neither of the other two files is pinned."""
    path = migration_named("_job_role.sql")
    assert CLUSTER_WIDE_PINS[path.name] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert PINNED_ROLES == {
        path.name: ("aibos_job",),
        "20261218100000_worker_login.sql": ("aibos_worker",),  # T043's own file
    }
    for suffix in ("_job_principal.sql", "_procrastinate_enqueue_task_prefix.sql"):
        assert migration_named(suffix).name not in CLUSTER_WIDE_PINS
    shutil.copy(path, tmp_path / path.name)
    assert [m.path.name for m in fixture.check_migrations(tmp_path)] == [path.name]
    with (tmp_path / path.name).open("a", encoding="utf-8") as handle:
        handle.write("\n")
    with pytest.raises(fixture.ClusterWideStatement) as excinfo:
        fixture.check_migrations(tmp_path)
    assert path.name in str(excinfo.value) and "create role" in str(excinfo.value)


# --- H1: the role file's own text, under throwaway names ------------------------------


@contextlib.contextmanager
def h1_roles() -> Iterator[tuple[str, str]]:
    """`(job role, login)` names, neither made yet; both dropped at the end, whatever
    a test left (the membership goes with the role)."""
    tag = secrets.token_hex(4)
    role, login = f"t047j_{tag}", f"t047l_{tag}"
    try:
        yield role, login
    finally:
        with fixture.cluster_lock():
            for name in (login, role):
                fixture.apply_migration("postgres", f"drop role if exists {name};")
        assert fixture.roles_on_cluster((role, login)) == set()


def role_file_for(role: str, login: str) -> str:
    return fixture.rename_job_names(
        migration_named("_job_role.sql").read_text(encoding="utf-8"), role, login
    )


def run_role_file(role: str, login: str) -> None:
    with fixture.cluster_lock():
        fixture.apply_migration("postgres", role_file_for(role, login))


def make_login(login: str) -> None:
    with fixture.cluster_lock():
        fixture.apply_migration("postgres", fixture.throwaway_login_sql(login))


def role_rows(role: str, login: str) -> list[str]:
    """Every `pg_roles` and `pg_auth_members` row of the pair, for a re-run
    comparison."""
    names = f"'{role}', '{login}'"
    return psql(
        "postgres",
        "select ('role', rolname, rolcanlogin, rolsuper, rolbypassrls, rolinherit, "
        f"rolcreatedb, rolcreaterole, rolreplication)::text from pg_roles "
        f"where rolname in ({names}) union all "
        "select ('member', r.rolname, m.rolname, g.rolname, a.set_option, "
        "a.inherit_option, a.admin_option)::text from pg_auth_members a "
        "join pg_roles r on r.oid = a.roleid join pg_roles m on m.oid = a.member "
        "join pg_roles g on g.oid = a.grantor "
        f"where r.rolname in ({names}) order by 1",
    )


def test_h1_the_role_has_the_attributes_and_the_membership_of_the_design() -> None:
    """AC 3."""
    with h1_roles() as (role, login):
        make_login(login)
        run_role_file(role, login)
        assert psql(
            "postgres",
            "select rolcanlogin, rolsuper, rolbypassrls, rolinherit, rolcreatedb, "
            f"rolcreaterole, rolreplication from pg_roles where rolname = '{role}'",
        ) == ["f|f|f|f|f|f|f"]
        members = psql(
            "postgres",
            "select m.rolname, a.set_option, a.inherit_option, a.admin_option "
            "from pg_auth_members a join pg_roles r on r.oid = a.roleid "
            "join pg_roles m on m.oid = a.member "
            f"where r.rolname = '{role}' and m.rolname <> 'postgres'",
        )
        # Besides the migration role (Postgres's own row for the creator), only the
        # login, with SET only.
        assert members == [f"{login}|t|f|f"]
        # It owns nothing, and the login does not inherit from it (SET only).
        assert psql(
            "postgres",
            "select count(*) from pg_shdepend d join pg_roles r on r.oid = d.refobjid "
            f"where r.rolname = '{role}' and d.deptype = 'o'",
        ) == ["0"]
        assert psql(
            "postgres",
            f"select pg_has_role('{login}', '{role}', 'USAGE'), "
            f"pg_has_role('{login}', '{role}', 'MEMBER'), "
            f"pg_has_role('{login}', '{role}', 'SET')",
        ) == ["f|t|t"]


def test_h1_running_the_role_file_twice_changes_nothing() -> None:
    """AC 4, first bullet."""
    with h1_roles() as (role, login):
        make_login(login)
        run_role_file(role, login)
        first = role_rows(role, login)
        assert first
        run_role_file(role, login)
        assert role_rows(role, login) == first


def test_h1_a_role_made_beforehand_with_login_ends_without_it() -> None:
    """AC 4, second bullet: the attributes are enforced on a role that existed."""
    with h1_roles() as (role, login):
        make_login(login)
        with fixture.cluster_lock():
            fixture.apply_migration("postgres", f"create role {role} login createdb;")
        run_role_file(role, login)
        assert psql(
            "postgres",
            "select rolcanlogin, rolcreatedb, rolcreaterole, rolinherit "
            f"from pg_roles where rolname = '{role}'",
        ) == ["f|f|f|f"]


def test_h1_a_third_member_makes_the_run_fail_and_leaves_nothing_behind() -> None:
    """AC 4, third bullet: a member other than the login and the migration role is
    refused. The file runs in one transaction, so the login's grant is rolled back."""
    with h1_roles() as (role, login):
        make_login(login)
        stranger = f"t047x_{role.removeprefix('t047j_')}"
        try:
            with fixture.cluster_lock():
                fixture.apply_migration(
                    "postgres",
                    f"create role {role} nologin;"
                    f"create role {stranger} nologin;"
                    f"grant {role} to {stranger} with set true;",
                )
            before = role_rows(role, login)
            with pytest.raises(AssertionError, match="has a member other than"):
                run_role_file(role, login)
            assert role_rows(role, login) == before  # nothing left behind
            assert psql(
                "postgres",
                "select count(*) from pg_auth_members a join pg_roles r on "
                f"r.oid = a.roleid join pg_roles m on m.oid = a.member where "
                f"r.rolname = '{role}' and m.rolname = '{login}'",
            ) == ["0"]
        finally:
            fixture.run_psql("postgres", f"drop role if exists {stranger}")
        assert stranger not in t047_roles()


def test_h1_a_role_made_beforehand_that_can_bypass_rls_is_refused() -> None:
    with h1_roles() as (role, login):
        make_login(login)
        with fixture.cluster_lock():
            fixture.apply_migration(
                "postgres", f"create role {role} nologin bypassrls;"
            )
        with pytest.raises(AssertionError, match="must not be superuser, bypassrls"):
            run_role_file(role, login)


# === the principal's schema: H2 (a throwaway database) and the real database ======

A = "11111111-1111-4111-8111-111111111111"
B = "22222222-2222-4222-8222-222222222222"
TENANT_TABLES = ("public.businesses", "public.business_members", "public.audit_events")


@pytest.fixture(scope="module")
def real_job_role_before() -> int:
    return int(
        psql("postgres", "select count(*) from pg_roles where rolname = 'aibos_job'")[0]
    )


@pytest.fixture(scope="module")
def real_worker_role_before() -> int:
    """1 where `aibos_worker` is on the cluster (CI, the shared stack after T043's
    window), 0 before: the fixture's mode (A or B) follows this role, T043."""
    return int(
        psql(
            "postgres", "select count(*) from pg_roles where rolname = 'aibos_worker'"
        )[0]
    )


@pytest.fixture(scope="module")
def principal_db(real_job_role_before: int) -> Iterator[tuple[str, JobPrincipal]]:
    """Every migration applied, as `throwaway_database` does it: mode B (throwaway job
    role and login) where the real role is absent, mode A where it exists (CI, and the
    shared stack after the window). Prefix `t047_`: this module's own."""
    with throwaway_database_with_principal("t047_") as (name, principal):
        assert principal is not None
        yield name, principal


SET_BUSINESS = (
    "select set_config('aibos.job_business_id', %s, %s), "
    "set_config('aibos.job_xact', %s, %s)"
)
OWN_MARKER = "select set_config('aibos.job_business_id', %s, true), " + (
    "set_config('aibos.job_xact', pg_current_xact_id()::text, true)"
)
HELPER = "select private.job_business_id()::text"


def helper_in_a_transaction(
    connection: psycopg.Connection[Any],
    role: str,
    *,
    business: str | None = None,
    marker: str | None = None,
    own_marker: bool = False,
    savepoint: bool = False,
    xid_first: bool = True,
) -> list[str | None]:
    """One transaction as the scope runs it (business and marker, then the role
    switch), then the helper's answer(s); always rolled back. `own_marker` is the
    scope's own statement; `marker` a literal marker.

    `xid_first` assigns this transaction's id before anything else, as a real job's
    transaction always has one (`apply_job_business` takes it): without it the helper
    returns NULL for ANY marker, and a copied or made-up marker would test nothing
    (review R1). Pass `False` only for the case "no transaction id assigned"."""
    answers: list[str | None] = []
    try:
        if xid_first:
            connection.execute("select pg_current_xact_id()")
        if own_marker:
            assert business is not None
            connection.execute(OWN_MARKER, (business,))
        elif business is not None:
            assert marker is not None
            connection.execute(SET_BUSINESS, (business, True, marker, True))
        connection.execute(f"set local role {role}")
        answers.append(connection.execute(HELPER).fetchone()[0])  # type: ignore[index]
        if savepoint:
            connection.execute("savepoint s")
            answers.append(connection.execute(HELPER).fetchone()[0])  # type: ignore[index]
            connection.execute("rollback to s")
    finally:
        connection.rollback()
    return answers


def negative_answers(
    connection: psycopg.Connection[Any], role: str
) -> dict[str, str | None]:
    """The helper's answer in each state that must give no business. All but `no_xid`
    run in a transaction that HAS an id, so the comparison of the marker is reached."""
    answers: dict[str, str | None] = {}
    answers["none"] = helper_in_a_transaction(connection, role)[0]
    # A business set at session level in an earlier transaction: its marker is old.
    try:
        connection.execute(
            "select set_config('aibos.job_business_id', %s, false), "
            "set_config('aibos.job_xact', pg_current_xact_id()::text, false)",
            (A,),
        )
        connection.commit()
        answers["session"] = helper_in_a_transaction(connection, role)[0]
    finally:
        connection.rollback()
        connection.execute(
            "select set_config('aibos.job_business_id', '', false), "
            "set_config('aibos.job_xact', '', false)"
        )
        connection.commit()
    # A marker copied from an earlier transaction (a real, once-assigned id).
    old = connection.execute("select pg_current_xact_id()::text").fetchone()[0]  # type: ignore[index]
    connection.rollback()
    answers["copied"] = helper_in_a_transaction(
        connection, role, business=A, marker=old
    )[0]
    answers["made_up"] = helper_in_a_transaction(
        connection, role, business=A, marker="99999999999"
    )[0]
    answers["empty"] = helper_in_a_transaction(connection, role, business=A, marker="")[
        0
    ]
    # No transaction id assigned: nothing here assigns one, so no marker can equal it.
    answers["no_xid"] = helper_in_a_transaction(
        connection, role, business=A, marker="1", xid_first=False
    )[0]
    return answers


def test_the_helper_returns_the_business_only_with_this_transactions_marker(
    principal_db: tuple[str, JobPrincipal],
) -> None:
    """AC 7, behaviour. Every statement runs as the job role (`set local role`)."""
    database, principal = principal_db
    role = principal.role
    with login_connection(database, principal) as connection:
        # The scope's own statements, then inside a savepoint.
        assert helper_in_a_transaction(
            connection, role, business=A, own_marker=True, savepoint=True
        ) == [A, A]
        assert negative_answers(connection, role) == dict.fromkeys(
            ("none", "session", "copied", "made_up", "empty", "no_xid")
        )


@contextlib.contextmanager
def helper_ignoring_the_marker_value(database: str) -> Iterator[None]:
    """The reviewer's mutant (R1): a helper that returns the business whenever a
    transaction id is assigned and a marker is set, whatever the marker's value. The
    real definition is put back in `finally`."""
    (original,) = [
        "\n".join(
            psql(
                database,
                "select pg_get_functiondef('private.job_business_id()'::regprocedure)",
            )
        )
    ]
    mutant = (
        "create or replace function private.job_business_id() "
        "returns pg_catalog.uuid language sql stable set search_path = '' as $$ "
        "select nullif(pg_catalog.current_setting('aibos.job_business_id', true), '')"
        "::pg_catalog.uuid where "
        "pg_catalog.pg_current_xact_id_if_assigned() is not null "
        "and pg_catalog.current_setting('aibos.job_xact', true) <> '' $$;"
    )
    try:
        psql(database, mutant)
        yield
    finally:
        psql(database, original + ";")


def test_the_negative_marker_cases_kill_a_helper_that_ignores_the_marker_value(
    principal_db: tuple[str, JobPrincipal],
) -> None:
    """R1: each negative case must discriminate. With the mutant installed, a copied and
    a made-up marker (in a transaction that has an id) return the business, and the
    session-level case does too: the cases fail. The case with no id still gives NULL
    (the mutant checks that), and with the real helper everything is NULL again."""
    database, principal = principal_db
    with login_connection(database, principal) as connection:
        with helper_ignoring_the_marker_value(database):
            leaked = negative_answers(connection, principal.role)
        assert leaked["copied"] == A and leaked["made_up"] == A
        assert leaked["session"] == A
        assert leaked["no_xid"] is None and leaked["empty"] is None
        assert negative_answers(connection, principal.role) == dict.fromkeys(
            ("none", "session", "copied", "made_up", "empty", "no_xid")
        )
    check_helper_catalog(database, principal.role)  # the real definition is back


def test_the_helper_raises_for_a_value_that_is_not_a_uuid_with_a_valid_marker(
    principal_db: tuple[str, JobPrincipal],
) -> None:
    database, principal = principal_db
    with login_connection(database, principal) as connection:
        try:
            connection.execute(OWN_MARKER, ("not-a-uuid",))
            connection.execute(f"set local role {principal.role}")
            with pytest.raises(psycopg.errors.InvalidTextRepresentation) as raised:
                connection.execute(HELPER)
            assert raised.value.sqlstate == "22P02"  # an error, never a row
        finally:
            connection.rollback()


def helper_row(database: str) -> list[str]:
    """The helper's catalog row as separate values (the body holds newlines, so the
    values are split on a control character, not on `|`)."""
    fields = (
        "p.prosecdef::text, p.provolatile::text, p.proconfig::text, "
        "pg_get_userbyid(p.proowner), p.prosrc, p.proacl::text, "
        "p.prorettype::regtype::text, pg_get_function_identity_arguments(p.oid)"
    )
    lines = psql(
        database,
        f"select concat_ws(chr(1), {fields}) from pg_proc p join pg_namespace n "
        "on n.oid = p.pronamespace where n.nspname = 'private' "
        "and p.proname = 'job_business_id'",
    )
    return "\n".join(lines).split("\x01")


def check_helper_catalog(database: str, role: str) -> None:
    """AC 7, catalog shape: not a definer, stable, `search_path=""`, owner `postgres`,
    ACL exactly {postgres, job role} EXECUTE (no PUBLIC entry), and every type and
    function in the body `pg_catalog`-qualified."""
    secdef, volatility, config, owner, source, acl, returns, arguments = helper_row(
        database
    )
    assert secdef == "false"
    assert volatility == "s"
    assert config == '{"search_path=\\"\\""}'
    assert owner == "postgres"
    assert returns == "uuid" and arguments == ""
    assert sorted(acl.strip("{}").split(",")) == sorted(
        ["postgres=X/postgres", f"{role}=X/postgres"]
    )
    body = source.lower()
    assert re.findall(r"::(?!pg_catalog\.)\w+", body) == []  # every type qualified
    # Every function called by name is `pg_catalog.`-qualified (NULLIF is syntax).
    assert re.findall(r"(?<![\w.])(?!nullif\b)([a-z_][a-z0-9_]*)\s*\(", body) == []
    assert "execute" not in body and "request.jwt" not in body
    assert "aibos.job_business_id" in body and "aibos.job_xact" in body
    assert "pg_current_xact_id_if_assigned()" in body
    assert " is not distinct from " not in body  # NULL = NULL must not pass


def test_the_helper_has_the_shape_the_design_says(
    principal_db: tuple[str, JobPrincipal],
) -> None:
    database, principal = principal_db
    check_helper_catalog(database, principal.role)


# --- AC 8: the grants are exactly Q3 and Q5 -------------------------------------------

# Every ACL entry naming `role`, wherever it is: tables, sequences and views, columns,
# functions, schemas, types, databases and default privileges.
ACL_ENTRIES_SQL = """
select 'relation ' || n.nspname || '.' || c.relname || ' ' || a.privilege_type
from pg_class c join pg_namespace n on n.oid = c.relnamespace
  cross join lateral aclexplode(c.relacl) a
where a.grantee = '{role}'::regrole
union all
select 'column ' || n.nspname || '.' || c.relname || '.' || t.attname || ' '
  || a.privilege_type
from pg_attribute t join pg_class c on c.oid = t.attrelid
  join pg_namespace n on n.oid = c.relnamespace
  cross join lateral aclexplode(t.attacl) a
where a.grantee = '{role}'::regrole
union all
select 'function ' || n.nspname || '.' || p.proname || ' ' || a.privilege_type
from pg_proc p join pg_namespace n on n.oid = p.pronamespace
  cross join lateral aclexplode(p.proacl) a
where a.grantee = '{role}'::regrole
union all
select 'schema ' || n.nspname || ' ' || a.privilege_type
from pg_namespace n cross join lateral aclexplode(n.nspacl) a
where a.grantee = '{role}'::regrole
union all
select 'type ' || n.nspname || '.' || t.typname || ' ' || a.privilege_type
from pg_type t join pg_namespace n on n.oid = t.typnamespace
  cross join lateral aclexplode(t.typacl) a
where a.grantee = '{role}'::regrole
union all
select 'database ' || d.datname || ' ' || a.privilege_type
from pg_database d cross join lateral aclexplode(d.datacl) a
where a.grantee = '{role}'::regrole
union all
select 'default privilege ' || d.defaclobjtype::text
from pg_default_acl d cross join lateral aclexplode(d.defaclacl) a
where a.grantee = '{role}'::regrole
order by 1
"""

JOB_ACL = [
    "function private.job_business_id EXECUTE",
    "function procrastinate.aibos_enqueue_v1 EXECUTE",
    "relation public.businesses SELECT",
    "schema private USAGE",
    "schema procrastinate USAGE",
]
# T206 (owner, 2026-12-06, question 1): what the job role holds besides T047's.
T206_SELECT = (
    "business_hours",
    "business_locations",
    "documents",
    "employees",
    "faqs",
    "knowledge_sources",
    "policies",
    "preferences",
    "proposals",
    "services",
)
T206_COLUMNS: dict[tuple[str, str], list[str]] = {
    ("knowledge_sources", "UPDATE"): [
        "dropped_count",
        "failure_code",
        "finished_at",
        "known_count",
        "over_cap_count",
        "rejected_before_count",
        "started_at",
        "status",
        "suggested_count",
        "updated_at",
    ],
    ("proposals", "INSERT"): [
        "business_id",
        "confidence",
        "entry_id",
        "id",
        "kind",
        "match_key",
        "note",
        "quote",
        "source",
        "source_date",
        "source_date_kind",
        "source_name",
        "source_place",
        "suggested",
    ],
    ("proposals", "UPDATE"): ["decided_at", "status"],
    ("llm_calls", "INSERT"): [
        "business_id",
        "cache_creation_tokens",
        "cache_read_tokens",
        "conversation_id",
        "cost_usd",
        "input_tokens",
        "latency_ms",
        "outcome",
        "output_tokens",
        "prompt_version",
        "provider",
        "provider_request_id",
        "purpose",
        "reported_model",
        "requested_model",
        "stop_reason",
    ],
    ("audit_events", "INSERT"): [
        "action",
        "business_id",
        "payload",
        "target_id",
        "target_type",
    ],
}


# T207 (owner, 2026-12-07, question 2): a website's pages and the new counts.
T207_COLUMNS: dict[tuple[str, str], list[str]] = {
    ("knowledge_sources", "UPDATE"): [
        "characters",
        "pages",
        "pages_not_read",
        "pages_without_text",
        "suggested_kinds",
    ],
    ("documents", "INSERT"): [
        "business_id",
        "page_url",
        "position",
        "source_id",
        "text",
    ],
}


# T378 (owner, 2027-01-01): what the worker measured of a file, and its page numbers.
T378_COLUMNS: dict[tuple[str, str], list[str]] = {
    ("knowledge_sources", "UPDATE"): ["file_type", "sha256", "size_bytes"],
    ("documents", "INSERT"): ["page_number"],
}


# T315 (owner, 2026-12-11, question 1 and two follow-ups; ADR-032 decision 3).
T315_WRITTEN = (
    "bookings",
    "channel_messages",
    "contact_identities",
    "contacts",
    "conversation_events",
    "conversations",
    "handoffs",
    "leads",
    "messages_taken",
    "tool_invocations",
)
T315_SELECT = (
    *T315_WRITTEN,
    "active_snapshots",
    "channel_connections",
    "llm_calls",
    "snapshots",
)
T315_COLUMNS: dict[tuple[str, str], list[str]] = {
    ("channel_messages", "UPDATE"): [
        "delivery_error_code",
        "delivery_status",
        "delivery_status_at",
        "provider_message_id",
    ],
    ("contacts", "UPDATE"): ["phone", "phone_verified"],
}


# T303 (owner, 2026-12-11, question 4; ADR-034 decision 9): the worker books in Google.
T303_SELECT = ("booking_claims", "integration_credentials", "integrations")
# Its writes are column grants only (review S1, S3): no table-wide INSERT on the claims.
T303_WRITTEN: tuple[str, ...] = ()
T303_COLUMNS: dict[tuple[str, str], list[str]] = {
    ("booking_claims", "INSERT"): [
        "booking_key",
        "business_id",
        "ends_at",
        "starts_at",
    ],
    ("booking_claims", "UPDATE"): ["lease_ends_at", "outcome", "settled_at"],
    ("integrations", "UPDATE"): ["status", "updated_at"],
}


# T318 (the owner's Q1, 2026-12-17; ADR-033): the worker opens the WhatsApp token
# to send. SELECT only, no write.
T318_SELECT = ("channel_credentials",)

# T321 (ADR-043): the webhook and the worker read whether a contact is blocked. SELECT
# only: a block is the owner's act.
T321_SELECT = ("contact_blocks",)


def t321_applied(database: str) -> bool:
    return psql(
        database, "select to_regclass('public.contact_blocks') is not null"
    ) == ["t"]


# T306 (owner, 2026-12-14, question 4; ADR-036): the worker plays a run's scenarios. It
# reads the runs and the results and writes a result per scenario (table-wide SELECT and
# INSERT).
T306_SELECT = ("simulation_results", "simulation_runs")
T306_WRITTEN = ("simulation_results",)


# T452 (the brief of 2026-12-16; ADR-038): the billing service starts a trial and moves
# its status. Table-wide SELECT on the subscription and its items; the INSERTs and the
# updates are column grants.
T452_TABLES = ("billing_subscription_items", "billing_subscriptions")
T452_COLUMNS: dict[tuple[str, str], list[str]] = {
    ("billing_subscriptions", "INSERT"): [
        "anchor_date",
        "business_id",
        "catalog_version",
        "cycle",
        "status",
        "trial_ends_at",
    ],
    ("billing_subscriptions", "UPDATE"): ["canceled_at", "status", "updated_at"],
    ("billing_subscription_items", "INSERT"): [
        "active_from",
        "business_id",
        "price_id",
        "quantity",
        "subscription_id",
    ],
    ("billing_subscription_items", "UPDATE"): ["active_to", "updated_at"],
}


# T453 (the same go; ADR-038): the usage ledger. The job appends a row through five
# named columns and holds no table-wide privilege on it (no SELECT: the writer counts
# rows).
T453_COLUMNS: dict[tuple[str, str], list[str]] = {
    ("usage_events", "INSERT"): [
        "business_id",
        "metric",
        "quantity",
        "source_id",
        "source_kind",
    ],
}


# T455 (the owner's go of 2026-12-16; ADR-040): the period close reads the ledger and
# its own tables (table-wide SELECT), appends adjustments, statements and lines through
# named columns, and moves the subscription's due time.
T455_SELECT = (
    "billing_adjustments",
    "billing_statement_lines",
    "billing_statements",
    "usage_events",
)
T455_COLUMNS: dict[tuple[str, str], list[str]] = {
    ("billing_adjustments", "INSERT"): [
        "amount_minor",
        "basis_points",
        "business_id",
        "currency",
        "kind",
        "reason",
        "source",
    ],
    ("billing_statements", "INSERT"): [
        "adjustment_ids",
        "business_id",
        "carry_forward_minor",
        "catalog_version",
        "currency",
        "fingerprint",
        "gross_minor",
        "limits_exceeded",
        "net_minor",
        "period_days",
        "period_end",
        "period_end_day",
        "period_first_day",
        "period_number",
        "period_start",
        "subscription_id",
        "trial_end_day",
        "trial_usage",
        "usage",
        "vat_basis_points",
        "vat_minor",
    ],
    ("billing_statement_lines", "INSERT"): [
        "amount_minor",
        "business_id",
        "currency",
        "kind",
        "metric",
        "position",
        "price_id",
        "quantity",
        "reason",
        "statement_id",
    ],
    ("billing_subscriptions", "UPDATE"): ["next_close_at"],
}


# T457 (the owner's go of 2026-12-16; ADR-041): the collection reads the buyer's
# details, the card and the charges (table-wide SELECT), writes the card and the charges
# through named columns, and moves the subscription's `next_collect_at`.
T457_SELECT = ("billing_accounts", "billing_charges", "billing_payment_methods")
T457_COLUMNS: dict[tuple[str, str], list[str]] = {
    ("billing_payment_methods", "INSERT"): [
        "business_id",
        "ciphertext",
        "expiry_month",
        "expiry_year",
        "id",
        "key_id",
        "last_four",
        "nonce",
        "provider",
    ],
    ("billing_payment_methods", "UPDATE"): ["replaced_at", "status"],
    ("billing_charges", "INSERT"): [
        "amount_minor",
        "attempt",
        "business_id",
        "currency",
        "idempotency_key",
        "payment_method_id",
        "reason",
        "retry_at",
        "statement_id",
        "status",
    ],
    ("billing_charges", "UPDATE"): [
        "allocation_number",
        "document_number",
        "lookups",
        "next_lookup_at",
        "provider_reference",
        "reason",
        "retry_at",
        "settled_at",
        "status",
    ],
    ("billing_subscriptions", "UPDATE"): ["next_collect_at"],
}


# T309 (ADR-042): the worker sends a person's reply and the turn reads whether a chat
# was resumed: table-wide SELECT on both tables, no write (the INSERT on
# `channel_messages` it already holds covers the reply's row).
T309_SELECT = ("conversation_resumes", "staff_replies")


def t309_applied(database: str) -> bool:
    return psql(database, "select to_regclass('public.staff_replies') is not null") == [
        "t"
    ]


def t457_applied(database: str) -> bool:
    return psql(
        database, "select to_regclass('public.billing_charges') is not null"
    ) == ["t"]


def t455_applied(database: str) -> bool:
    return psql(
        database, "select to_regclass('public.billing_statements') is not null"
    ) == ["t"]


def t453_applied(database: str) -> bool:
    return psql(database, "select to_regclass('public.usage_events') is not null") == [
        "t"
    ]


def t452_applied(database: str) -> bool:
    return psql(
        database, "select to_regclass('public.billing_subscriptions') is not null"
    ) == ["t"]


def t306_applied(database: str) -> bool:
    return psql(
        database, "select to_regclass('public.simulation_runs') is not null"
    ) == ["t"]


def t303_applied(database: str) -> bool:
    return psql(database, "select to_regclass('public.integrations') is not null") == [
        "t"
    ]


def t331_applied(database: str) -> bool:
    return psql(
        database,
        "select to_regprocedure('private.calendar_claims_due(integer, integer, "
        "integer)') is not null",
    ) == ["t"]


# T352 (the owner's "yes" of 2026-12-30; ADR-046): the worker reads our diary and adds
# appointments through named columns. T353: it updates the named columns of one the
# receptionist booked; it removes none.
T352_SELECT = (
    "diary_appointments",
    "diary_settings",
    "diary_staff",
    "diary_staff_hours",
    "diary_staff_services",
    "diary_time_off",
)
T352_COLUMNS: dict[tuple[str, str], list[str]] = {
    ("diary_appointments", "INSERT"): [
        "answers",
        "business_id",
        "customer_name",
        "ends_at",
        "phone",
        "request_key",
        "service_id",
        "service_name",
        "staff_id",
        "starts_at",
    ],
}


T353_COLUMNS: dict[tuple[str, str], list[str]] = {
    ("diary_appointments", "UPDATE"): [
        "customer_change",
        "ends_at",
        "staff_id",
        "starts_at",
        "status",
        "updated_at",
    ],
}


# T381 (the owner's yes of 2027-01-01; ADR-051): what a refused send found out about its
# own business's connection.
T381_COLUMNS: dict[tuple[str, str], list[str]] = {
    ("channel_connections", "UPDATE"): [
        "last_check_code",
        "last_checked_at",
        "updated_at",
    ],
}


# T384 (the owner's yes of 2027-01-01; ADR-053): one salon's old data, by its own job.
T384_FUNCTIONS = [
    f"function private.retention_{name} EXECUTE"
    for name in ("delete", "file_deleted", "files", "finish", "start")
]


# T394 (the owner's yes of 2027-01-02, T394-2; ADR-046): how a waiting request ends.
T394_FUNCTIONS = [
    f"function private.waitlist_{name} EXECUTE" for name in ("asks", "clean", "end")
]


def t394_applied(database: str) -> bool:
    return psql(
        database, "select to_regclass('public.diary_waitlist') is not null"
    ) == ["t"]


def t384_applied(database: str) -> bool:
    return psql(
        database, "select to_regclass('private.retention_switch') is not null"
    ) == ["t"]


def t381_applied(database: str) -> bool:
    return psql(
        database, "select to_regclass('private.watch_incidents') is not null"
    ) == ["t"]


def t353_applied(database: str) -> bool:
    return psql(
        database,
        "select count(*) from pg_attribute where attrelid = "
        "to_regclass('public.diary_appointments') and attname = 'by_receptionist'",
    ) == ["1"]


def t352_applied(database: str) -> bool:
    return psql(
        database,
        "select count(*) from pg_attribute where attrelid = "
        "to_regclass('public.diary_appointments') and attname = 'answers'",
    ) == ["1"]


def expected_job_acl(database: str) -> list[str]:
    """T047's entries, and T206's where its migration is applied (`real`, until the
    merge window, has only T047's)."""
    if not t206_applied(database):
        return sorted(JOB_ACL)
    later = T207_COLUMNS if t207_applied(database) else {}
    uploads = T378_COLUMNS if t378_applied(database) else {}
    chat = T315_COLUMNS if t315_applied(database) else {}
    calendar = T303_COLUMNS if t303_applied(database) else {}
    calendar_relations = (
        [f"relation public.{table} SELECT" for table in T303_SELECT]
        + [f"relation public.{table} INSERT" for table in T303_WRITTEN]
        if calendar
        else []
    )
    chat_relations = (
        [f"relation public.{table} SELECT" for table in T315_SELECT]
        + [f"relation public.{table} INSERT" for table in T315_WRITTEN]
        # the delayed, deduplicated enqueue the webhook and the turn call (ADR-032)
        + ["function procrastinate.aibos_enqueue_v2 EXECUTE"]
        if chat
        else []
    )
    simulation_relations = (
        [f"relation public.{table} SELECT" for table in T306_SELECT]
        + [f"relation public.{table} INSERT" for table in T306_WRITTEN]
        if t306_applied(database)
        else []
    )
    billing = T452_COLUMNS if t452_applied(database) else {}
    usage = T453_COLUMNS if t453_applied(database) else {}
    close = T455_COLUMNS if t455_applied(database) else {}
    close_relations = (
        [f"relation public.{table} SELECT" for table in T455_SELECT] if close else []
    )
    payments = T457_COLUMNS if t457_applied(database) else {}
    payment_relations = (
        [f"relation public.{table} SELECT" for table in T457_SELECT] if payments else []
    )
    inbox_relations = (
        [f"relation public.{table} SELECT" for table in T309_SELECT]
        if t309_applied(database)
        else []
    )
    # T043 (the owner's D7): the job role reads no token table; it calls a definer.
    token_relations = (
        ["function private.job_channel_token EXECUTE"]
        if t043_applied(database)
        else [f"relation public.{table} SELECT" for table in T318_SELECT]
    )
    block_relations = (
        [f"relation public.{table} SELECT" for table in T321_SELECT]
        if t321_applied(database)
        else []
    )
    # T331: the claims sweep deletes (policy `booking_claims_delete_job`).
    sweep_relations = (
        ["relation public.booking_claims DELETE"] if t331_applied(database) else []
    )
    # T379: the lane-aware enqueues, the plain one and the delayed one.
    lanes = (
        [f"function procrastinate.aibos_enqueue_v{n} EXECUTE" for n in (3, 4)]
        if t379_applied(database)
        else []
    )
    retention = T384_FUNCTIONS if t384_applied(database) else []
    waitlist = T394_FUNCTIONS if t394_applied(database) else []
    diary = T352_COLUMNS if t352_applied(database) else {}
    changes = T353_COLUMNS if t353_applied(database) else {}
    marks = T381_COLUMNS if t381_applied(database) else {}
    diary_relations = (
        [f"relation public.{table} SELECT" for table in T352_SELECT] if diary else []
    )
    billing_relations = (
        [
            f"relation public.{table} {privilege}"
            for table in T452_TABLES
            for privilege in ("SELECT",)
        ]
        if billing
        else []
    )
    return sorted(
        JOB_ACL
        + [f"relation public.{table} SELECT" for table in T206_SELECT]
        + billing_relations
        + close_relations
        + payment_relations
        + inbox_relations
        + token_relations
        + block_relations
        + sweep_relations
        + lanes
        + retention
        + waitlist
        + chat_relations
        + calendar_relations
        + simulation_relations
        + diary_relations
        + [
            f"column public.{table}.{column} {privilege}"
            for (table, privilege), columns in [
                *T206_COLUMNS.items(),
                *later.items(),
                *uploads.items(),
                *chat.items(),
                *calendar.items(),
                *billing.items(),
                *usage.items(),
                *close.items(),
                *payments.items(),
                *diary.items(),
                *changes.items(),
                *marks.items(),
            ]
            for column in columns
        ]
    )


POLICY_SQL = (
    "select roles::text, cmd, qual, coalesce(with_check, '') from pg_policies "
    "where schemaname = 'public' and tablename = 'businesses' "
    "and policyname = 'businesses_select_job'"
)


def check_grants_and_policy(database: str, role: str, login: str) -> None:
    """AC 8, on `database` with the job role's real name there."""
    assert sorted(psql(database, ACL_ENTRIES_SQL.format(role=role))) == (
        expected_job_acl(database)
    ), (
        "the job role's ACL entries are exactly T047's (SELECT on businesses, the "
        "helper, the enqueue pair) and T206's (question 1). A later task that grants "
        "it more edits JOB_ACL and T206_COLUMNS here and JOB_GRANTS and "
        "JOB_COLUMN_GRANTS in test_schema_self_check.py in the same change"
    )
    for table in TENANT_TABLES:
        held = psql(
            database,
            "select p, has_table_privilege('" + role + "', '" + table + "', p) from "
            "unnest(array['SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE', "
            "'REFERENCES', 'TRIGGER']) p order by p",
        )
        granted = [x.split("|")[0] for x in held if x.endswith("|t")]
        assert granted == (["SELECT"] if table == "public.businesses" else []), (
            f"{table}: the job role holds {granted}. A later task that grants it more "
            "edits JOB_ACL here and JOB_GRANTS in test_schema_self_check.py"
        )
    assert psql(database, POLICY_SQL) == [
        "{" + role + "}|SELECT|(id = ( SELECT private.job_business_id() AS "
        "job_business_id))|"
    ]
    # The job login holds nothing on any tenant table (T053 S2): the role is reached
    # per transaction, and the login never gets a right of its own.
    privileges = "array['SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE', 'TRIGGER']"
    for table in TENANT_TABLES:
        assert (
            psql(
                database,
                f"select has_table_privilege('{login}', '{table}', p) or "
                f"has_any_column_privilege('{login}', '{table}', 'SELECT') "
                f"from unnest({privileges}) p",
            )
            == ["f"] * 6
        ), table
    assert not [
        x
        for x in psql(database, ACL_ENTRIES_SQL.format(role=login))
        if re.search(r"public\.(businesses|business_members|audit_events)\b", x)
    ]


def test_the_job_role_holds_exactly_the_grants_and_the_policy_of_the_design(
    principal_db: tuple[str, JobPrincipal],
) -> None:
    database, principal = principal_db
    check_grants_and_policy(database, principal.role, principal.login)


AUTHENTICATED_SQL = """
select 'policy ' || p.tablename || ' ' || p.policyname || ' ' || p.cmd || ' '
  || p.roles::text || ' ' || coalesce(p.qual, '') || ' ' || coalesce(p.with_check, '')
from pg_policies p where p.roles::text like '%authenticated%'
  and p.schemaname in ('public', 'private')
union all
select 'acl ' || n.nspname || '.' || c.relname || ' ' || a.privilege_type
from pg_class c join pg_namespace n on n.oid = c.relnamespace
  cross join lateral aclexplode(c.relacl) a
where a.grantee = 'authenticated'::regrole and n.nspname in ('public', 'private')
union all
select 'column ' || c.relname || '.' || t.attname || ' ' || a.privilege_type
from pg_attribute t join pg_class c on c.oid = t.attrelid
  join pg_namespace n on n.oid = c.relnamespace
  cross join lateral aclexplode(t.attacl) a
where a.grantee = 'authenticated'::regrole and n.nspname in ('public', 'private')
union all
select 'function ' || n.nspname || '.' || p.proname || ' ' || a.privilege_type
from pg_proc p join pg_namespace n on n.oid = p.pronamespace
  cross join lateral aclexplode(p.proacl) a
where a.grantee = 'authenticated'::regrole and n.nspname in ('public', 'private')
union all
select 'schema ' || n.nspname || ' ' || a.privilege_type
from pg_namespace n cross join lateral aclexplode(n.nspacl) a
where a.grantee = 'authenticated'::regrole and n.nspname in ('public', 'private')
order by 1
"""


# A record about one of T206's two tables, by the table the record is ABOUT (a policy
# `policy <table> <name> ...`, `acl public.<table> ...`, `column <table>.<column> ...`),
# not by a word anywhere in it (review Q5).
# T315's four tables are left out the same way (their grants are the tenant-isolation
# suite's too).
_OWN_TABLES = (
    "knowledge_sources|documents|channel_connections|channel_messages|contacts"
    "|contact_identities|staff_replies|conversation_resumes"  # T309's two, the same way
    "|channel_credentials"  # T318's token table
    "|contact_blocks"  # T321's block periods
)
OWN_TABLE_RECORD = (
    rf"(policy ({_OWN_TABLES}) |acl public\.({_OWN_TABLES}) |column ({_OWN_TABLES})\.)"
)
# T321 (S3, the owner's Q1) narrowed one policy of a table that exists in both
# databases: the handoff insert of a user, which now asks for an owner or an
# administrator on a WhatsApp chat. Both sides of the comparison leave that one record
# out; its text is pinned by the self-check (`HANDOFF_INSERT_CHECK`).
NARROWED_RECORD = r"policy handoffs handoffs_insert "
# T353 narrowed a member's INSERT of `diary_appointments` from the table to the columns
# it had before, so that neither of T353's two new ones can be named in it.
T353_TABLE_INSERT = "acl public.diary_appointments INSERT"
T353_INSERT_COLUMNS = [
    "id",
    "business_id",
    "staff_id",
    "service_id",
    "service_name",
    "starts_at",
    "ends_at",
    "customer_name",
    "phone",
    "status",
    "request_key",
    "created_at",
    "updated_at",
    "answers",
]


def authenticated_records(database: str) -> list[str]:
    """One string per policy or grant: a policy's text spans lines in `psql` output."""
    records: list[str] = []
    for line in psql(database, AUTHENTICATED_SQL):
        if re.match(r"(policy|acl|column|function|schema) ", line) or not records:
            records.append(line)
        else:
            records[-1] += "\n" + line
    return records


T047_SUFFIXES = (
    "_job_role.sql",
    "_job_principal.sql",
    "_procrastinate_enqueue_task_prefix.sql",
    # T043's three files change the job role's memberships, grants and one policy, so a
    # database "as it was before T047" is built without them too (and they need the
    # roles that file makes).
    "_worker_login.sql",
    "_worker_login_grants.sql",
    "_proposals_job_policy.sql",
)


# T206's two files need the job role and the helper, and change `authenticated`'s
# surface, so a database "as it was before T047" is built without them too.
T206_SUFFIXES = (
    "_knowledge_sources.sql",
    "_documents_storage.sql",
    "_website_sources.sql",  # T207's: it needs T206's tables
    "_direct_uploads.sql",  # T378's: it alters T206's tables
    "_configuration_job_policy.sql",  # T301's: it narrows T206's job policy
    "_whatsapp_channel.sql",  # T315's: the job role's chat writes, four tables
    "_integrations_job_policy.sql",  # T303's: the job role's calendar connection
    "_simulation_job_policy.sql",  # T306's: the job role's simulation runs and results
    "_bookings_contact.sql",  # T324's: a booking's contact, which needs T315's contacts
    "_billing_job_policy.sql",  # T452's: the job role's subscription writes
    "_usage_events_job_policy.sql",  # T453's: the job role's usage insert
    "_billing_statements_job_policy.sql",  # T455's: the close's reads and writes
    "_billing_payments_job_policy.sql",  # T457's: the collection's reads and writes
    "_conversations_inbox.sql",  # T309's: it alters T315's channel_messages
    "_whatsapp_connection.sql",  # T318's: it alters T315's channel_connections
    "_whatsapp_connection_job_policy.sql",  # T318's: the job role's token read
    "_contact_blocks.sql",  # T321's: it needs T315's contacts; the job role's read
    "_booking_claims_sweep.sql",  # T331's: DELETE on the claims, and the due lookup
    "_diary_receptionist.sql",  # T352's: the job role's diary reads and its insert
    "_diary_customer_changes.sql",  # T353's: the job role's diary update
    "_enqueue_lanes_job_grants.sql",  # T379's: the job role's two EXECUTE
    "_inbox_indexes.sql",  # T380's: it needs T315's channel_messages
    "_watch.sql",  # T381's: grants to T043's worker login, over T315's tables
    "_retention.sql",  # T384's: functions over T206's and T315's tables
    "_watch_job_grants.sql",  # T381's: the job role's connection mark
)


@pytest.fixture(scope="module")
def baseline_db(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """The migrations without T047's three files, nothing later: a database as it was
    before this task (no role file, so no mode, and no real role is involved)."""
    directory = tmp_path_factory.mktemp("migrations_without_t047")
    for path in MIGRATIONS.glob("*.sql"):
        if not path.name.endswith(T047_SUFFIXES + T206_SUFFIXES):
            shutil.copy(path, directory / path.name)
    with fixture.throwaway_database("t047b_", directory) as name:
        yield name


def test_authenticated_has_the_same_grants_and_policies_as_before_this_task(
    principal_db: tuple[str, JobPrincipal], baseline_db: str
) -> None:
    """AC 8: `authenticated`'s policies and ACLs on `public` and `private` are
    byte-identical to those the migrations before T047's three files give."""
    database, _principal = principal_db
    before = [
        record
        for record in authenticated_records(baseline_db)
        if not re.match(NARROWED_RECORD, record)
    ]
    assert before  # the query sees the three tables' policies and grants
    # T206 added two tables of its own (`knowledge_sources`, `documents`), the one
    # change to `authenticated`'s surface since; they are left out of this comparison
    # (their grants are the tenant-isolation suite's), and nothing else may differ but
    # T353's one column, which a change at the desk clears, and its INSERT by column.
    now = [
        record
        for record in authenticated_records(database)
        if not re.match(OWN_TABLE_RECORD, record)
        and not re.match(NARROWED_RECORD, record)
        and record != "column diary_appointments.customer_change UPDATE"
    ]
    assert T353_TABLE_INSERT in before
    expected = [r for r in before if r != T353_TABLE_INSERT] + [
        f"column diary_appointments.{column} INSERT" for column in T353_INSERT_COLUMNS
    ]
    assert sorted(now) == sorted(expected)


def test_the_window_gate_knows_applied_absent_and_partly_applied(
    principal_db: tuple[str, JobPrincipal],
    baseline_db: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Design 9: `applied` and `absent` are the two answers; anything else fails the
    test (it never skips); `require_t047` skips before the window and fails under the
    flags, with the T047 text. A role is cluster-wide, so the baseline database (no
    T047 objects) is asked about a role name that exists nowhere."""
    database, principal = principal_db
    nowhere = "t047_nowhere"
    assert t047_state(database, principal.role) == "applied"
    assert t047_state(baseline_db, nowhere) == "absent"
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("REQUIRE_JOB_ROLE", raising=False)
    require_t047(database, principal.role)  # applied: returns
    with pytest.raises(pytest.skip.Exception) as skipped:
        require_t047(baseline_db, nowhere)
    assert T047_ABSENT in str(skipped.value)
    for key, value in (("REQUIRE_JOB_ROLE", "1"), ("CI", "true")):
        with monkeypatch.context() as scoped:
            scoped.setenv(key, value)
            with pytest.raises(pytest.fail.Exception) as failed:
                require_t047(baseline_db, nowhere)
            assert T047_ABSENT in str(failed.value)
    # One of the four there and the others not: the test fails, never skips.
    psql(
        baseline_db,
        "create function private.job_business_id() returns int "
        "language sql as 'select 1'",
    )
    try:
        with pytest.raises(pytest.fail.Exception, match="partly applied"):
            t047_state(baseline_db, nowhere)
        with pytest.raises(pytest.fail.Exception, match="partly applied"):
            require_t047(baseline_db, nowhere)
    finally:
        psql(baseline_db, "drop function private.job_business_id()")
    assert t047_state(baseline_db, nowhere) == "absent"
    # And a database that has the objects but not the role is partly applied too.
    with pytest.raises(pytest.fail.Exception, match="partly applied"):
        t047_state(database, nowhere)


# --- AC 19: the prefix refusal on a throwaway database (the real schema name) ---------

REFUSED_NAMES = ("procrastinate.builtin_tasks.remove_old_jobs", "procrastinate.x")
ACCEPTED_NAMES = ("sample.ping", "procrastinatex.y", "test.procrastinate")


def enqueue_outcome(
    connection: psycopg.Connection[Any], role: str, name: str
) -> tuple[str | None, str | None]:
    """`(job id, SQLSTATE)` of one enqueue as `role`, in a transaction with the job's
    business set, always rolled back (so no row is ever left)."""
    try:
        connection.execute(OWN_MARKER, (A,))
        connection.execute(f"set local role {role}")
        row = connection.execute(
            "select procrastinate.aibos_enqueue_v1(%s, '{}'::jsonb)::text", (name,)
        ).fetchone()
        assert row is not None
        return row[0], None
    except psycopg.Error as error:
        return None, error.sqlstate
    finally:
        connection.rollback()


def test_the_enqueue_function_refuses_the_library_s_own_task_names(
    principal_db: tuple[str, JobPrincipal],
) -> None:
    """AC 19, throwaway database with the real schema name, as the job role (Q5: the
    job role holds EXECUTE): a name in the library's namespace gives 22023 and queues
    nothing; the others are accepted."""
    database, principal = principal_db
    with login_connection(database, principal) as connection:
        for name in REFUSED_NAMES:
            assert enqueue_outcome(connection, principal.role, name) == (None, "22023")
        for name in ACCEPTED_NAMES:
            job_id, state = enqueue_outcome(connection, principal.role, name)
            assert state is None and job_id is not None and int(job_id) > 0, name
    assert psql(database, "select count(*) from procrastinate.procrastinate_jobs") == [
        "0"
    ]  # every case was rolled back


def test_the_enqueue_function_keeps_the_acl_of_the_first_version(
    principal_db: tuple[str, JobPrincipal],
) -> None:
    """AC 19: `create or replace` kept the owner and the ACL: postgres, `aibos_api` and
    the job role hold EXECUTE, nobody else (no PUBLIC entry)."""
    database, principal = principal_db
    (acl,) = psql(
        database,
        "select p.proacl::text from pg_proc p join pg_namespace n "
        "on n.oid = p.pronamespace where n.nspname = 'procrastinate' "
        "and p.proname = 'aibos_enqueue_v1'",
    )
    assert sorted(acl.strip("{}").split(",")) == sorted(
        [
            "postgres=X/postgres",
            f"{principal.api_login}=X/postgres",  # a user route enqueues (T043 D5)
            f"{principal.role}=X/postgres",
        ]
    )
    assert psql(
        database,
        "select pg_get_userbyid(proowner), prosecdef, proconfig::text from pg_proc "
        "where proname = 'aibos_enqueue_v1'",
    ) == ['postgres|t|{"search_path=\\"\\""}']


# --- AC 5 with the real files, and the shared-cluster count ---------------------------


def real_role_count() -> str:
    return psql(
        "postgres", "select count(*) from pg_roles where rolname = 'aibos_job'"
    )[0]


def test_the_real_migrations_build_a_faithful_database_and_never_make_the_real_role(
    principal_db: tuple[str, JobPrincipal],
    real_job_role_before: int,
    real_worker_role_before: int,
) -> None:
    """AC 5 on the real files. Where `aibos_worker` is absent (any checkout before
    T043's window) the build is mode B with the run's four stand-ins, and the shared
    cluster still has the roles it had while the throwaway database exists and after
    it; where it exists (CI, after the window) it is mode A and the principal is the
    real worker login with the real job role."""
    database, principal = principal_db
    assert int(real_role_count()) == real_job_role_before
    if real_worker_role_before == 0:
        assert principal.mode == "B"
        assert re.fullmatch(r"t043j_[0-9a-f]{8}", principal.role)
        assert re.fullmatch(r"t043w_[0-9a-f]{8}", principal.login)
        assert re.fullmatch(r"t043a_[0-9a-f]{8}", principal.api_login)
        assert re.fullmatch(r"t043q_[0-9a-f]{8}", principal.queue_role)
    else:
        assert (principal.mode, principal.role) == ("A", "aibos_job")
        assert principal.login == "aibos_worker"
        assert principal.api_login == "aibos_api"
    assert psql(
        database,
        f"select has_table_privilege('{principal.role}', 'public.businesses', "
        "'SELECT')",
    ) == ["t"]
    assert psql(database, POLICY_SQL)[0].startswith(f"{{{principal.role}}}|SELECT|")


def test_the_shared_cluster_has_no_real_job_role_unless_the_window_made_it(
    real_job_role_before: int,
) -> None:
    """After every fixture build and role test above, the count is what it was."""
    assert int(real_role_count()) == real_job_role_before


# === the gated `real` checks (AC 20), written once and run twice ======================
#
# Every check below is a function of (database, principal). It runs on the shared
# database behind the window gate (the real `aibos_job` and `aibos_api`) and, so that it
# has executed once before the window, on the throwaway database of `principal_db`
# (mode B: the throwaway pair; mode A: the real pair). The first version of the
# `_ROLE_QUERY` check ran `set role aibos_api` as `postgres` and could never pass:
# every probe here connects as the principal's login, as the API and the worker do.


def check_role_shape(database: str, principal: JobPrincipal) -> None:
    role = principal.role
    assert psql(
        database,
        "select rolcanlogin, rolsuper, rolbypassrls, rolinherit, rolcreatedb, "
        f"rolcreaterole, rolreplication from pg_roles where rolname = '{role}'",
    ) == ["f|f|f|f|f|f|f"]
    assert psql(
        database,
        "select m.rolname from pg_auth_members a join pg_roles r on r.oid = a.roleid "
        f"join pg_roles m on m.oid = a.member where r.rolname = '{role}' order by 1",
    ) == sorted([principal.login, "postgres"])
    assert psql(
        database,
        "select count(*) from pg_db_role_setting s "
        f"join pg_roles r on r.oid = s.setrole where r.rolname = '{role}'",
    ) == ["0"]
    assert psql(
        database,
        "select count(*) from pg_shdepend d join pg_roles r on r.oid = d.refobjid "
        f"where r.rolname = '{role}' and d.deptype = 'o'",
    ) == ["0"]


def check_login_memberships(database: str, principal: JobPrincipal) -> None:
    """T043: the worker login's memberships are the queue role and the job role, each
    SET only (no inherit, no admin), and nothing else; the API login's is
    `authenticated` alone, SET only."""

    def memberships(login: str) -> list[str]:
        return sorted(
            psql(
                database,
                "select g.rolname || '|' || m.set_option || '|' || m.inherit_option "
                "|| '|' || m.admin_option "
                "from pg_auth_members m join pg_roles g on g.oid = m.roleid "
                "join pg_roles r on r.oid = m.member "
                f"where r.rolname = '{login}'",
            )
        )

    assert memberships(principal.login) == sorted(
        [
            f"{principal.role}|true|false|false",
            f"{principal.queue_role}|true|false|false",
        ]
    )
    assert memberships(principal.api_login) == ["authenticated|true|false|false"]


def check_login_finds_no_bypass(database: str, principal: JobPrincipal) -> None:
    """`db._ROLE_QUERY`, on a connection that logs in as the login: the API's and the
    worker's own startup check still finds no bypass role among what it can SET."""
    with login_connection(database, principal) as connection:
        row = connection.execute(_ROLE_QUERY).fetchone()
        connection.rollback()
    assert row == (principal.login, False, False, False)
    with login_connection(database, principal, api=True) as connection:
        row = connection.execute(_ROLE_QUERY).fetchone()
        connection.rollback()
    assert row == (principal.api_login, False, False, False)


def check_builtin_refused(database: str, principal: JobPrincipal) -> None:
    """The enqueue function refuses the library's own task names to both ways in: the
    job role (the worker login's transaction) and the API login itself."""
    with login_connection(database, principal) as connection:
        for name in REFUSED_NAMES:
            assert enqueue_outcome(connection, principal.role, name) == (
                None,
                "22023",
            )
    with login_connection(database, principal, api=True) as connection:
        for name in REFUSED_NAMES:
            assert enqueue_outcome(connection, principal.api_login, name) == (
                None,
                "22023",
            )


def test_the_job_role_has_the_attributes_and_the_members_of_the_design(
    principal_db: tuple[str, JobPrincipal],
) -> None:
    check_role_shape(*principal_db)


def test_the_login_has_the_memberships_the_design_says(
    principal_db: tuple[str, JobPrincipal],
) -> None:
    check_login_memberships(*principal_db)


@pytest.mark.anyio
async def test_the_login_still_finds_no_bypass_role_and_the_engine_guard_passes(
    principal_db: tuple[str, JobPrincipal],
) -> None:
    database, principal = principal_db
    check_login_finds_no_bypass(database, principal)
    # The same decision through the worker's own engine (it refuses a login that fails,
    # and a login that may become the API's role). T043: the worker's password, and the
    # worker guard; the API's password would be refused by the server.
    engine = worker_engine(load_settings(), database, principal)
    try:
        async with session_scope(create_session_factory(engine)) as session:
            assert (await session.execute(text("select 1"))).scalar_one() == 1
    finally:
        await engine.dispose()


def test_the_builtin_task_name_is_refused_to_the_job_role(
    principal_db: tuple[str, JobPrincipal],
) -> None:
    check_builtin_refused(*principal_db)


REAL_PRINCIPAL = JobPrincipal("A", "aibos_job", "aibos_worker", None)


@pytest.fixture
def real() -> str:
    """The shared database, when T043's migrations (and so T047's) are applied there:
    otherwise this skips with the T043 text, and fails under CI or
    REQUIRE_WORKER_LOGIN."""
    database = real_database()
    require_t043(database)
    return database


def test_real_the_job_role_has_the_attributes_and_the_members_of_the_design(
    real: str,
) -> None:
    check_role_shape(real, REAL_PRINCIPAL)


def test_real_the_logins_have_exactly_the_memberships_of_the_design(real: str) -> None:
    check_login_memberships(real, REAL_PRINCIPAL)


def test_real_the_api_login_still_finds_no_bypass_role(real: str) -> None:
    check_login_finds_no_bypass(real, REAL_PRINCIPAL)


def test_real_the_helper_the_grants_and_the_policy_are_as_in_the_design(
    real: str,
) -> None:
    check_helper_catalog(real, "aibos_job")
    check_grants_and_policy(real, "aibos_job", "aibos_worker")


def test_real_the_builtin_task_name_is_refused(real: str) -> None:
    check_builtin_refused(real, REAL_PRINCIPAL)


# --- AC 19, second half: a seam schema (the check survived `switch_names`) ------------


class Note(BaseModel):
    note: str


@pytest.fixture(scope="module")
def seam_roles(admin_sql: AdminSql) -> Iterator[QueueRoles]:
    roles = create_queue_roles(admin_sql)
    try:
        yield roles
    finally:
        drop_queue_roles(admin_sql, roles)


@pytest.fixture(scope="module")
def seam_schema(
    admin_sql: AdminSql, seam_roles: QueueRoles, queue_run_tag: str
) -> Iterator[QueueSchema]:
    """One throwaway queue schema: the migrations' own text, every later queue
    migration included (so the T045 file), with the names switched."""
    name = install_queue_schema(admin_sql, seam_roles, queue_run_tag)
    try:
        yield name
    finally:
        drop_queue_schema(admin_sql, name)


def seam_enqueue_outcome(
    seam_roles: QueueRoles, schema: str, name: str
) -> tuple[str | None, str | None]:
    url = load_settings().engine_url
    with psycopg.connect(
        host=url.host,
        port=url.port,
        user=seam_roles.login,
        password=seam_roles.password,
        dbname=url.database,
        connect_timeout=5,
    ) as connection:
        try:
            connection.execute(OWN_MARKER, (A,))
            row = connection.execute(
                f"select \"{schema}\".aibos_enqueue_v1(%s, '{{}}'::jsonb)::text",
                (name,),
            ).fetchone()
            assert row is not None
            return row[0], None
        except psycopg.Error as error:
            return None, error.sqlstate
        finally:
            connection.rollback()


def test_the_seam_schema_keeps_the_bracketed_prefix_check_after_switch_names(
    admin_sql: AdminSql, seam_roles: QueueRoles, seam_schema: QueueSchema
) -> None:
    """The word `procrastinate` is rewritten everywhere in a seam install; the check is
    written so that the rewrite leaves it intact, and it refuses the library's own names
    in the seam too."""
    (source,) = admin_sql(
        "select replace(prosrc, E'\\n', ' ') from pg_proc p join pg_namespace n "
        f"on n.oid = p.pronamespace where n.nspname = '{seam_schema}' "
        "and p.proname = 'aibos_enqueue_v1'"
    )
    assert "procrastinat[e]" in source
    for name in REFUSED_NAMES:
        assert seam_enqueue_outcome(seam_roles, seam_schema, name) == (None, "22023")
    for name in ACCEPTED_NAMES:
        job_id, state = seam_enqueue_outcome(seam_roles, seam_schema, name)
        assert state is None and job_id is not None, name
    assert admin_sql(f'select count(*) from "{seam_schema}".procrastinate_jobs') == [
        "0"
    ]


@pytest.mark.anyio
async def test_the_adapter_turns_a_library_task_name_into_job_rejected_and_no_row(
    admin_sql: AdminSql, seam_roles: QueueRoles, seam_schema: QueueSchema
) -> None:
    settings = login_settings(load_settings(), seam_roles)
    jobs = [
        JobDefinition(name=name, payload_model=Note)
        for name in (*REFUSED_NAMES, *ACCEPTED_NAMES)
    ]
    queue = ProcrastinateJobQueue(
        settings, jobs, schema=seam_schema, queue_role=seam_roles.queue_role
    )
    engine = create_engine(settings, login="worker")
    try:
        for job in jobs:
            async with session_scope(create_session_factory(engine)) as session:
                await apply_job_business(session, uuid.UUID(A))
                enqueue = queue.enqueue(
                    session,
                    job,
                    business_id=uuid.UUID(A),
                    payload=Note(note="secret-note"),
                )
                if job.name in REFUSED_NAMES:
                    with pytest.raises(JobRejected) as refused:
                        await enqueue
                    assert "secret-note" not in str(refused.value)
                    assert refused.value.__cause__ is None
                else:
                    assert int(await enqueue) > 0
                await session.rollback()  # leave no row, whichever way it went
    finally:
        await engine.dispose()
        await queue.close()
    assert admin_sql(f'select count(*) from "{seam_schema}".procrastinate_jobs') == [
        "0"
    ]


def test_the_t206_gate_fails_under_ci_and_the_flag_and_answers_false_otherwise(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review Q4: a database without T206's migration is `False` locally (the older
    shapes are pinned), and a FAILURE under CI or REQUIRE_T206, as T047's gate is."""
    monkeypatch.setattr(migration_window, "psql", lambda database, sql: ["f"])
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("REQUIRE_T206", raising=False)
    assert t206_applied("postgres") is False
    for name in ("CI", "REQUIRE_T206"):
        monkeypatch.setenv(name, "1")
        with pytest.raises(pytest.fail.Exception, match="T206 migration"):
            t206_applied("postgres")
        monkeypatch.delenv(name)
    monkeypatch.setattr(migration_window, "psql", lambda database, sql: ["t"])
    monkeypatch.setenv("CI", "1")
    assert t206_applied("postgres") is True  # applied is never a failure


def test_the_t207_gate_fails_under_ci_and_the_flag_and_answers_false_otherwise(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review Q3: as T206's. A database without T207's migration is `False` locally and
    a FAILURE under CI or REQUIRE_T207; without it every T207 case would skip silently
    on a stack that lacks the migration."""
    monkeypatch.setattr(migration_window, "psql", lambda database, sql: ["f"])
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("REQUIRE_T207", raising=False)
    assert t207_applied("postgres") is False
    for name in ("CI", "REQUIRE_T207"):
        monkeypatch.setenv(name, "1")
        with pytest.raises(pytest.fail.Exception, match="T207 migration"):
            t207_applied("postgres")
        monkeypatch.delenv(name)
    monkeypatch.setattr(migration_window, "psql", lambda database, sql: ["t"])
    monkeypatch.setenv("CI", "1")
    assert t207_applied("postgres") is True  # applied is never a failure
