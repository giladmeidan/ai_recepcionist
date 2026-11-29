"""T052's migration: `rls_probe` is gone, and `authenticated` cannot choose
`businesses.id`.

The migration (`*_drop_rls_probe_and_business_id_grant.sql`) is checked as a file, on a
fresh throwaway database, and on the shared database behind the window gate
(`tests/support/migration_window.py`): until the orchestrator applies it there, the
`real` half SKIPS, and a skip is not a pass. With `CI` or `REQUIRE_RLS_PROBE_DROPPED=1`
it FAILS."""

import re
import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.support.migration_window import (
    T052_ABSENT,
    flag_is_on,
    real_database,
    require_t052,
    t052_required,
    t052_state,
)
from tests.support.throwaway_db import (
    CLUSTER_WIDE_PINS,
    MIGRATIONS,
    cluster_wide_matches,
    normalize_sql,
    psql,
    throwaway_database,
)

# The migrations that existed before T052's. Its name sorts after each of them. (A later
# task's migration sorts after T052's, so "last" is checked against these, not against
# whatever the directory holds when this runs.)
PRIOR = (
    "20261128113044_app_role_and_default_privileges.sql",
    "20261128113045_rls_probe_harness.sql",
    "20261128115733_revoke_public_function_execute.sql",
    "20261128164213_queue_role.sql",
    "20261128164214_procrastinate_schema.sql",
    "20261128190330_businesses.sql",
)
SUFFIX = "_drop_rls_probe_and_business_id_grant.sql"
EXPECTED_STATEMENTS = [
    "drop table rls_probe.notes",
    "drop schema rls_probe",
    "alter table public.businesses alter column id set default gen_random_uuid()",
    "revoke insert on public.businesses from authenticated",
    (
        "grant insert (name, time_zone, category, created_by, created_at, updated_at) "
        "on public.businesses to authenticated"
    ),
    "comment on column public.businesses.id is '",  # a prefix: free text follows
]


def t052_migration() -> Path:
    found = sorted(MIGRATIONS.glob(f"*{SUFFIX}"))
    assert len(found) == 1
    return found[0]


def statements(sql: str) -> list[str]:
    return [part.strip() for part in normalize_sql(sql).split(";") if part.strip()]


def test_the_t052_migration_is_new_last_and_narrow() -> None:
    path = t052_migration()
    assert all(path.name > earlier for earlier in PRIOR)
    assert all((MIGRATIONS / earlier).exists() for earlier in PRIOR)
    # T008's `migration_file()` globs `*_businesses.sql`: this name must not match it.
    assert not path.name.endswith("_businesses.sql")
    sql = path.read_text(encoding="utf-8")
    found = statements(sql)
    assert len(found) == len(EXPECTED_STATEMENTS), found
    for statement, expected in zip(found, EXPECTED_STATEMENTS, strict=True):
        if expected.endswith("'"):
            assert statement.startswith(expected), statement
        else:
            assert statement == expected, statement
    text = normalize_sql(sql)
    assert "cascade" not in text
    assert "if exists" not in text
    # The B6 scanner accepts it, and no pin was needed.
    assert cluster_wide_matches(sql) == []
    assert path.name not in CLUSTER_WIDE_PINS


# --- absence ----------------------------------------------------------------------


@pytest.fixture(scope="module")
def probe_free_db() -> Iterator[str]:
    """A fresh database with every migration applied, T052's included. Prefix `t052_`:
    this module's own, so its sweep touches nobody else's databases."""
    with throwaway_database("t052_") as name:
        yield name


GONE = {
    "a namespace": "select count(*) from pg_namespace where nspname = 'rls_probe'",
    "a relation in it": (
        "select count(*) from pg_class c join pg_namespace n on n.oid = c.relnamespace "
        "where n.nspname = 'rls_probe'"
    ),
    "a type in it": (
        "select count(*) from pg_type t join pg_namespace n on n.oid = t.typnamespace "
        "where n.nspname = 'rls_probe'"
    ),
    "a function in it": (
        "select count(*) from pg_proc p join pg_namespace n on n.oid = p.pronamespace "
        "where n.nspname = 'rls_probe'"
    ),
    "a policy on a relation in it": (
        "select count(*) from pg_policy p join pg_class c on c.oid = p.polrelid "
        "join pg_namespace n on n.oid = c.relnamespace where n.nspname = 'rls_probe'"
    ),
    # A default privilege names a schema by oid: none may point at a schema that is not
    # there (the one `rls_probe` had), and none at all may name it.
    "a default privilege on a schema that is gone": (
        "select count(*) from pg_default_acl d where d.defaclnamespace <> 0 "
        "and not exists (select 1 from pg_namespace n where n.oid = d.defaclnamespace)"
    ),
    "a schema ACL entry naming it": (
        "select count(*) from pg_namespace n where n.nspacl::text like '%rls_probe%'"
    ),
    "a relation ACL entry naming it": (
        "select count(*) from pg_class c where c.relacl::text like '%rls_probe%'"
    ),
}


def assert_gone(database: str) -> None:
    for label, query in GONE.items():
        assert psql(database, query) == ["0"], f"rls_probe left {label}"


@pytest.mark.parametrize("where", ["throwaway", "real"])
def test_rls_probe_is_gone(where: str, probe_free_db: str) -> None:
    if where == "throwaway":
        database = probe_free_db
    else:
        database = real_database()  # the same source as `needs_t052`
        require_t052(database)  # skips before the window, fails under the flags
    assert_gone(database)
    assert psql(database, "select to_regnamespace('rls_probe') is null") == ["t"]


def test_the_checks_would_notice_a_left_over_schema(probe_free_db: str) -> None:
    # The probe can fail: with the schema and a table put back (and removed again), the
    # same queries count them.
    try:
        psql(
            probe_free_db,
            "create schema rls_probe; "
            "create table rls_probe.notes (id int primary key)",
            single_transaction=True,
        )
        assert psql(probe_free_db, GONE["a namespace"]) == ["1"]
        assert psql(probe_free_db, GONE["a relation in it"]) == [
            "2"
        ]  # the table and its key index
    finally:
        psql(probe_free_db, "drop schema if exists rls_probe cascade")
    assert_gone(probe_free_db)


# --- the window gate ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("env", "required"),
    [
        ({"REQUIRE_RLS_PROBE_DROPPED": "1"}, True),
        ({"REQUIRE_RLS_PROBE_DROPPED": "true"}, True),
        ({"REQUIRE_RLS_PROBE_DROPPED": "yes"}, True),
        ({"REQUIRE_RLS_PROBE_DROPPED": "0"}, False),
        ({"REQUIRE_RLS_PROBE_DROPPED": "false"}, False),
        ({"REQUIRE_RLS_PROBE_DROPPED": ""}, False),
        ({"REQUIRE_RLS_PROBE_DROPPED": "FALSE"}, False),
        ({"REQUIRE_RLS_PROBE_DROPPED": "False"}, False),
        ({"REQUIRE_RLS_PROBE_DROPPED": "  "}, False),
        # T008's `flag_is_on`, moved unchanged: only "", 0 and false turn a flag off, so
        # any other word is on, `no` and `off` included. Pinned, not endorsed.
        ({"REQUIRE_RLS_PROBE_DROPPED": "no"}, True),
        ({"REQUIRE_RLS_PROBE_DROPPED": "off"}, True),
        ({"CI": "true"}, True),
        ({"CI": "1"}, True),
        ({"CI": "false"}, False),
        ({"CI": "FALSE"}, False),
        # CI wins over a flag that says no, in either spelling.
        ({"CI": "true", "REQUIRE_RLS_PROBE_DROPPED": "0"}, True),
        ({"CI": "1", "REQUIRE_RLS_PROBE_DROPPED": "false"}, True),
        ({"CI": "false", "REQUIRE_RLS_PROBE_DROPPED": "1"}, True),
        ({}, False),
    ],
)
def test_the_window_gate_fails_where_it_is_required_and_only_there(
    monkeypatch: pytest.MonkeyPatch, env: dict[str, str], required: bool
) -> None:
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("REQUIRE_RLS_PROBE_DROPPED", raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    assert t052_required() is required


@pytest.fixture(scope="module")
def unmigrated_db(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """The migrations that existed before T052's, and nothing later: the shared database
    before the window. A later migration may rely on the server-made id or the column
    grant, and must not break this fixture."""
    directory = tmp_path_factory.mktemp("migrations_without_t052")
    for name in PRIOR:
        shutil.copy(MIGRATIONS / name, directory / name)
    with throwaway_database("t052a_", directory) as name:
        yield name


def test_before_the_window_the_gate_skips_and_under_the_flags_it_fails(
    unmigrated_db: str, probe_free_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("REQUIRE_RLS_PROBE_DROPPED", raising=False)
    assert t052_state(unmigrated_db) == "absent"
    assert t052_state(probe_free_db) == "applied"
    require_t052(probe_free_db)  # applied: returns
    with pytest.raises(pytest.skip.Exception) as skipped:
        require_t052(unmigrated_db)
    assert T052_ABSENT in str(skipped.value)
    for key, value in (("REQUIRE_RLS_PROBE_DROPPED", "1"), ("CI", "true")):
        with monkeypatch.context() as scoped:
            scoped.setenv(key, value)
            with pytest.raises(pytest.fail.Exception) as failed:
                require_t052(unmigrated_db)
            assert T052_ABSENT in str(failed.value)
            assert "CI or REQUIRE_RLS_PROBE_DROPPED is set" in str(failed.value)


def test_a_partly_applied_database_fails_and_never_skips(
    probe_free_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("REQUIRE_RLS_PROBE_DROPPED", raising=False)
    plants = {
        "id insertable again": (
            "grant insert (id) on public.businesses to authenticated",
            "revoke insert (id) on public.businesses from authenticated",
        ),
        "rls_probe back": ("create schema rls_probe", "drop schema rls_probe"),
    }
    for label, (plant, undo) in plants.items():
        try:
            psql(probe_free_db, plant)
            # A skip must not get through: catch both, then insist on a failure.
            for call in (t052_state, require_t052):
                with pytest.raises(
                    (pytest.fail.Exception, pytest.skip.Exception)
                ) as outcome:
                    call(probe_free_db)
                assert isinstance(outcome.value, pytest.fail.Exception), (label, call)
                assert "partly applied" in str(outcome.value), label
        finally:
            psql(probe_free_db, undo)
        assert t052_state(probe_free_db) == "applied", label


# --- the gate is wired in (Q5) -----------------------------------------------------

REPO = Path(__file__).resolve().parents[2]


def function_body(path: str, header: str) -> str:
    """The source of the function that starts at `header`, up to the next top-level
    statement. A source scan, like the repo's other guards: after the window the gate is
    invisible, so only a scan shows that it is still called."""
    source = (REPO / path).read_text(encoding="utf-8")
    start = source.index(header)
    end = source.find("\n\n\n", start)
    return source[start : end if end != -1 else len(source)]


def test_the_gate_is_called_where_the_real_database_is_used() -> None:
    target = function_body("tests/integration/test_businesses.py", "def target(")
    assert 'request.param == "throwaway"' in target
    assert "require_t052(database)" in target.split("else:", 1)[1]
    needs = function_body("tests/integration/test_auth_context.py", "def needs_t052(")
    assert "require_t052(real_database())" in needs
    gone = function_body(
        "tests/integration/test_rls_probe_dropped.py", "def test_rls_p"
    )
    assert "require_t052(database)" in gone
    # and every test that creates a business as a user asks for the fixture
    context = (REPO / "tests/integration/test_auth_context.py").read_text("utf-8")
    tests = re.split(r"(?m)^(?=(?:async )?def test_)", context)
    makers = [t for t in tests if t.startswith(("def test_", "async def test_"))]
    makers = [t for t in makers if "await add_business(" in t]
    assert len(makers) >= 8
    assert [t.split("(")[0] for t in makers if "needs_t052" not in t] == []


def test_the_gate_flag_rule_is_t008s_and_documented() -> None:
    assert flag_is_on.__doc__ is not None and "`no` and `off`" in flag_is_on.__doc__
