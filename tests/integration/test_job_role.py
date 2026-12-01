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

import hashlib
import inspect
import re
import secrets
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tests.support import throwaway_db as fixture
from tests.support.migration_window import flag_is_on, job_role_required
from tests.support.throwaway_db import (
    CLUSTER_WIDE_PINS,
    MIGRATIONS,
    PINNED_ROLES,
    JobRoleAbsent,
    cluster_snapshot,
    database_names,
    psql,
    throwaway_database_with_principal,
)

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
        "create table public.t047_planted_role_file_applied (x int);\n"
    )


def planted_principal_sql(role: str) -> str:
    return f"grant select on public.businesses to {role};\n"


class Planted:
    """A migrations directory: every real migration that does not belong to the T047
    role or name `aibos_job`, then a planted pinned role file and a planted file that
    uses its role. The real role file is never copied, so a planted build cannot create
    the real role, whatever state the checkout is in."""

    def __init__(self, directory: Path, role: str, *, grant_to_login: bool) -> None:
        for path in MIGRATIONS.glob("*.sql"):
            text = path.read_text(encoding="utf-8")
            if path.name in PINNED_ROLES or re.search(r"\baibos_job\b", text):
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


@pytest.fixture
def planted_role() -> Iterator[str]:
    """A unique planted role name; if a test made the role, it is dropped."""
    role = f"t047z_{secrets.token_hex(4)}"
    try:
        yield role
    finally:
        fixture.run_psql("postgres", f"drop role if exists {role}")
        assert role not in t047_roles()


@pytest.fixture(autouse=True)
def no_t047_role_is_left_by_a_test() -> Iterator[None]:
    """Each test ends with the cluster's `t047` roles as it began (the roles of another
    session's run are not ours to judge, so this compares before and after)."""
    before = t047_roles()
    yield
    assert t047_roles() == before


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
        # The planted role file was left out; the real planted role does not exist.
        assert (
            psql(
                database, "select to_regclass('public.t047_planted_role_file_applied')"
            )[0]
            == ""
        )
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
        assert (
            psql(
                database, "select to_regclass('public.t047_planted_role_file_applied')"
            )[0]
            == "t047_planted_role_file_applied"
        )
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
    databases = database_names()
    roles = t047_roles()
    with pytest.raises(JobRoleAbsent) as excinfo, planted.build("t047f_"):
        pytest.fail("the fixture must raise before it yields")
    assert planted_role in str(excinfo.value)
    monkeypatch.undo()
    lowered = " ".join(sent).lower()
    assert "create database" not in lowered and "create role" not in lowered
    assert database_names() == databases
    assert t047_roles() == roles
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
    databases = database_names()
    try:
        with (
            pytest.raises(JobRoleAbsent, match="only some of its roles"),
            planted.build("t047f_"),
        ):
            pytest.fail("must not yield")
    finally:
        fixture.run_psql("postgres", f"drop role if exists {other}")
    assert database_names() == databases


def test_the_fixture_takes_test_only_pins_and_the_module_defaults_are_unchanged() -> (
    None
):
    """AC 6, last bullet: the pins and the roles are parameters, and a planted build
    leaves the module's own tables as they were."""
    parameters = inspect.signature(fixture.throwaway_database).parameters
    assert {"pins", "pinned_roles", "job_role"} <= set(parameters)
    assert all(parameters[p].default is None for p in ("pins", "pinned_roles"))
    assert parameters["job_role"].default == fixture.JOB_ROLE == "aibos_job"
