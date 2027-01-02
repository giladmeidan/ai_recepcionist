"""The shared throwaway-database fixture (T052, B6 to B8): what it refuses, what it
compares, and whose databases it sweeps.

The scanner cases are pure Python on strings and on temporary migrations directories.
The cases that need the cluster go through the same admin path as the fixture
(`psql`, as `postgres`; T239's cases compare it with psql in the db container). They
are written to be safe beside another session's tests on the same cluster: they look
only at names of their own (`t052s_`, `t052m_`, `t052q_`, `t052w_`, `t052x_`,
`t239_`), never at the whole cluster's list, and the one that plants a cluster-wide
change holds the fixture's lock while it does.
"""

import fcntl
import hashlib
import os
import secrets
import shutil
import subprocess
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tests.support import throwaway_db as fixture
from tests.support.stack import MAIN, chosen
from tests.support.throwaway_db import (
    CLUSTER_WIDE_PINS,
    EXCLUDED_ROLE,
    LOCK_PATH,
    MIGRATIONS,
    NEVER,
    ClusterWideStatement,
    Snapshot,
    check_migrations,
    cluster_lock,
    cluster_snapshot,
    cluster_wide_matches,
    database_names,
    filter_snapshot,
    keep_row,
    name_pattern,
    psql,
    strip_sql_comments,
    sweep_stale_databases,
    throwaway_database,
)

# --- B6: the scanner -----------------------------------------------------------------

CAUGHT = {
    "create role": "create role x",
    "create role, upper case and odd spacing": "CREATE   ROLE\n\tx",
    "create role split by a comment": "create/* hi */role x",
    "alter role": "alter role aibos_api set statement_timeout = '1s'",
    "drop role": "drop role x",
    "create user": "create user x",
    "alter user": "alter user x password 'y'",
    "drop user": "drop user x",
    "create group": "create group x",
    "drop group": "drop group x",
    "grant a role": "grant authenticated to anon",
    "grant roles with admin option": "grant a, b to c with admin option",
    "revoke a role": "revoke authenticated from anon",
    "alter database": "alter database postgres set search_path = x",
    "create database": "create database d",
    "drop database": "drop database d",
    "alter system": "alter system set max_connections = 10",
    "create tablespace": "create tablespace t location '/x'",
    "table in a tablespace": "alter table t set tablespace x",
    "reassign owned": "reassign owned by a to b",
    "drop owned": "drop owned by a",
    "comment on role": "comment on role r is 'x'",
    "comment on database": "comment on database d is 'x'",
    "security label on role": "security label on role r is 'x'",
    "security label for a provider": "security label for p on role r is 'x'",
    "inside a string run by execute": "do $$ begin execute 'create role x'; end $$",
    "inside a dollar quoted string": "select $q$ alter role x $q$",
    "after a dash dash in a string": "select '-- ' ; create role x",
    "second statement of a file": "select 1;\n\ngrant authenticated to anon;",
    "security label on database": "security label on database d is 'x'",
    "upper case grant of a role": "GRANT Authenticated TO Anon",
    "upper case revoke of a role": "REVOKE Authenticated FROM Anon",
    "revoke admin option": "revoke admin option for a from b",
    "grant on a database": "grant connect on database postgres to authenticated",
    "revoke on a database": "revoke temporary on database postgres from public",
    "grant on a database, upper case": "GRANT ALL ON DATABASE postgres TO x",
    "grant on a parameter": "grant set on parameter work_mem to authenticated",
    "revoke on a parameter": "revoke all on parameter work_mem from authenticated",
    "grant on a tablespace": "grant create on tablespace ts to authenticated",
    "create subscription": "create subscription s connection 'x' publication p",
    "alter subscription": "alter subscription s disable",
    "drop subscription": "drop subscription s",
    "create a replication slot": "select pg_create_logical_replication_slot('s', 'x')",
    "create a physical replication slot": (
        "select pg_create_physical_replication_slot('s')"
    ),
    "drop a replication slot": "select pg_drop_replication_slot('s')",
    "psql connect": "select 1;\n\\connect postgres\ncreate table t (x int);",
    "psql c": "\\c postgres",
    "psql shell": "\\! id",
    "psql include": "\\i /etc/passwd",
    "psql gexec": "select 'x' \\gexec",
    "psql meta-command after a statement on one line": "select 1; \\c postgres",
}

NOT_CAUGHT = {
    "table grant": "grant select on public.t to authenticated",
    "schema usage": "grant usage on schema s to aibos_queue",
    "revoke from public on a function": "revoke all on function f() from public",
    "column insert grant": (
        "grant insert (name, time_zone) on public.businesses to authenticated"
    ),
    "table revoke": "revoke insert on public.businesses from authenticated",
    "default privileges on several lines": (
        "alter default privileges for role postgres in schema public\n"
        "  revoke all on tables\n  from anon, authenticated, service_role"
    ),
    "a comment that names a role": "-- create role x\nselect 1",
    "a block comment": "/* grant authenticated to anon */ select 1",
    "a column called role": "alter table t add column role text",
    "a column called user_id": "alter table t drop column user_id",
    "a policy to authenticated": (
        "create policy p on t for select to authenticated using (true)"
    ),
    "comment on a column": "comment on column public.businesses.id is 'role'",
    "a backslash inside a string": "select E'a\\nb', 'c\\d', $$ \\q $$",
    "a backslash inside a comment": "-- \\connect postgres\nselect 1 /* \\q */",
    "a backslash inside a quoted identifier": 'select 1 as "a\\b"',
    "revoke on a schema": "revoke all on schema public from public",
}


@pytest.mark.parametrize("sql", CAUGHT.values(), ids=CAUGHT.keys())
def test_the_scanner_catches_each_cluster_wide_form(sql: str) -> None:
    assert cluster_wide_matches(sql), sql


@pytest.mark.parametrize("sql", NOT_CAUGHT.values(), ids=NOT_CAUGHT.keys())
def test_the_scanner_does_not_catch_what_stays_inside_one_database(sql: str) -> None:
    assert cluster_wide_matches(sql) == [], sql


def test_the_scanner_strips_comments_but_keeps_string_literals() -> None:
    assert strip_sql_comments("select 1 -- tail\nfrom t").split() == [
        "select",
        "1",
        "from",
        "t",
    ]
    assert strip_sql_comments("a /* x /* nested */ y */ b").split() == ["a", "b"]
    assert "-- not a comment" in strip_sql_comments("select '-- not a comment'")
    assert "''" in strip_sql_comments("select 'it''s' -- tail")
    assert "-- body" in strip_sql_comments("select $$ -- body $$")


def test_an_escape_string_does_not_end_early() -> None:
    # `E'...\\'...'`: the escaped quote does not end the string, so the dashes after it
    # are text, not a comment hiding what follows on the line.
    sql = "select E'a\\' -- b'; create role x"
    assert cluster_wide_matches(sql) != []
    assert "-- b'" in strip_sql_comments(sql)


def test_every_merged_migration_and_the_t052_one_pass_the_scanner() -> None:
    files = check_migrations(MIGRATIONS)
    names = {m.path.name for m in files}
    assert set(CLUSTER_WIDE_PINS) <= names
    t052 = [n for n in names if n.endswith("_drop_rls_probe_and_business_id_grant.sql")]
    assert len(t052) == 1
    # Every file that holds a cluster-wide statement is pinned (a later task that adds a
    # role pins its file; it need not edit this test), the two merged role migrations
    # are among the pins, and T052's file needs no pin.
    holders = {m.path.name for m in files if cluster_wide_matches(m.sql)}
    assert holders <= set(CLUSTER_WIDE_PINS)
    assert {
        "20261128113044_app_role_and_default_privileges.sql",
        "20261128164213_queue_role.sql",
    } <= set(CLUSTER_WIDE_PINS)
    assert t052[0] not in holders and t052[0] not in CLUSTER_WIDE_PINS


def test_the_pins_are_the_hashes_of_the_merged_files() -> None:
    for name, digest in CLUSTER_WIDE_PINS.items():
        assert hashlib.sha256((MIGRATIONS / name).read_bytes()).hexdigest() == digest


def test_a_pinned_file_is_accepted_and_one_changed_by_a_byte_is_refused(
    tmp_path: Path,
) -> None:
    (name,) = [n for n in CLUSTER_WIDE_PINS if n.endswith("_queue_role.sql")]
    shutil.copy(MIGRATIONS / name, tmp_path / name)
    assert [m.path.name for m in check_migrations(tmp_path)] == [name]
    with (tmp_path / name).open("a", encoding="utf-8") as handle:
        handle.write("\n")
    with pytest.raises(ClusterWideStatement) as excinfo:
        check_migrations(tmp_path)
    assert name in str(excinfo.value)
    assert "create role" in str(excinfo.value)


def test_an_unpinned_file_is_refused_and_the_message_names_file_and_text(
    tmp_path: Path,
) -> None:
    (tmp_path / "20990101000000_x.sql").write_text("select 1;\ncreate role t099_x;\n")
    with pytest.raises(ClusterWideStatement) as excinfo:
        check_migrations(tmp_path)
    assert "20990101000000_x.sql" in str(excinfo.value)
    assert "create role t099_x" in str(excinfo.value)
    # The same text under a pinned name but with another hash is no pin.
    name = next(iter(CLUSTER_WIDE_PINS))
    (tmp_path / name).write_text("create role t099_y;\n")
    with pytest.raises(ClusterWideStatement) as excinfo:
        check_migrations(tmp_path)
    assert name in str(excinfo.value)


def test_the_text_that_was_scanned_is_the_text_that_is_returned_to_apply(
    tmp_path: Path,
) -> None:
    # The file is read once. An edit after the scan (the fixture may wait minutes for
    # the lock) cannot reach `psql`: the caller applies `Migration.sql`, not the path.
    path = tmp_path / "20990101000000_x.sql"
    path.write_text("select 1;\n")
    (migration,) = check_migrations(tmp_path)
    path.write_text("select 1;\ncreate role t099_late;\n")
    assert migration.sql == "select 1;\n"
    assert migration.path == path


def test_a_planted_migration_raises_before_create_database_is_sent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for path in MIGRATIONS.glob("*.sql"):
        shutil.copy(path, tmp_path / path.name)
    (tmp_path / "99990101000000_planted.sql").write_text("create role t099_planted;\n")
    sent: list[str] = []
    real = fixture.psql

    def spy(database: str, sql: str, **kwargs: Any) -> list[str]:
        sent.append(sql)
        return real(database, sql, **kwargs)

    monkeypatch.setattr(fixture, "psql", spy)
    with pytest.raises(ClusterWideStatement), throwaway_database("t052s_", tmp_path):
        pytest.fail("the fixture must raise before it yields")
    # What was sent, not what is left: moving the scan after `create database` would
    # still end with no database (the `finally` drops it), but it would be in this log.
    assert sent == [], "nothing at all may reach the cluster before the scan"
    assert [n for n in database_names() if n.startswith("t052s_")] == []
    assert psql(
        "postgres", "select count(*) from pg_roles where rolname = 't099_planted'"
    ) == ["0"]


# --- B7: the snapshot ----------------------------------------------------------------


def test_the_exclusion_is_by_role_or_member_never_by_grantor_or_target_role() -> None:
    sections = {
        "roles": ["t012_x|f", "aibos_api|f", "anon|f"],
        "members": [
            "aibos_api|authenticated|postgres|f|t|t",  # kept
            "t019_r|anon|postgres|f|t|t",  # a throwaway role INTO a real one: KEPT
            "authenticated|t044_m|postgres|f|t|t",  # member matches: left out
            "t019_r|postgres|supabase_admin|t|f|f",  # the creator's implicit row: out
            "t019_r|aibos_api|postgres|f|t|t",  # INTO a real role: KEPT
            "authenticated|anon|t033r_grantor|f|t|t",  # only the grantor matches: KEPT
        ],
        "settings": ["t033r_x|*|a|h", "aibos_api|*|b|h", "*|postgres|c|h"],
        "databases": ["t008_1_00000000|postgres", "postgres|postgres"],
    }
    snapshot = filter_snapshot(sections)
    assert snapshot.left_out == 5
    assert snapshot.text.splitlines() == [
        "-- roles",
        "aibos_api|f",
        "anon|f",
        "-- members",
        "aibos_api|authenticated|postgres|f|t|t",
        "t019_r|anon|postgres|f|t|t",
        "t019_r|aibos_api|postgres|f|t|t",
        "authenticated|anon|t033r_grantor|f|t|t",
        "-- settings",
        "aibos_api|*|b|h",
        "*|postgres|c|h",
        "-- databases",
        "postgres|postgres",
    ]
    assert filter_snapshot(sections, NEVER).left_out == 0


def test_the_exclusion_is_one_pattern_for_every_throwaway_role_the_tests_make() -> None:
    for name in (
        "t006_x",
        "t007_x",
        "t019_x",
        "t019l_x",
        "t019q_x",
        "t033r_x",
        "t044_x",
    ):
        assert EXCLUDED_ROLE.match(name), name
        assert not keep_row(name)
    for name in ("aibos_api", "authenticated", "postgres", "tt006", "x_t006", "t06_x"):
        assert keep_row(name), name
    assert keep_row("t044_x", NEVER)


def test_the_snapshot_reads_every_kind_of_shared_catalog() -> None:
    snapshot = cluster_snapshot()
    sections: dict[str, str] = {}
    current = ""
    for line in snapshot.text.splitlines():
        if line.startswith("-- "):
            current = line.removeprefix("-- ")
            sections[current] = ""
        else:
            sections[current] += line + "\n"
    assert set(sections) == set(fixture.SNAPSHOT_QUERIES)
    names = {line.split("|")[0] for line in sections["roles"].splitlines()}
    # Every role, not four: Supabase's own roles are in it too.
    assert {"postgres", "authenticator", "supabase_admin", "aibos_api"} <= names
    assert not any(EXCLUDED_ROLE.match(name) for name in names)
    assert any(
        line.startswith("authenticated|aibos_api|")  # on every cluster, T043 or not
        for line in sections["members"].splitlines()
    )
    assert any(
        line.startswith("postgres|") for line in sections["databases"].splitlines()
    )
    assert "pg_default" in sections["tablespaces"]


def as_supabase_admin(sql: str) -> None:
    """One statement as `supabase_admin` (a superuser) over the db container's socket,
    as `make up` does for its hardening. For what `postgres` may not do."""
    result = subprocess.run(
        ["docker", "exec", "-i", fixture.container()]
        + ["psql", "-U", "supabase_admin", "-d", "postgres", "-X", "-q"]
        + ["-v", "ON_ERROR_STOP=1", "-c", sql],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def lines_of(snapshot: Snapshot) -> set[str]:
    return set(snapshot.text.splitlines())


def test_the_snapshot_sees_each_kind_of_cluster_wide_change_and_prints_no_value() -> (
    None
):
    """The snapshot SQL can fail: each change below is planted (and removed), and the
    unfiltered snapshot shows it. The names carry `t052q_`, so the default pattern
    leaves them out and no other session's fixture compares them; the lock is held
    anyway, for the parameter ACL row, which names the role."""
    tag = secrets.token_hex(3)
    role, member, scratch = (f"t052q_{tag}_{x}" for x in ("r", "m", "db"))
    secret = "5123kB"  # a setting value: it must never be printed
    with cluster_lock():
        before = cluster_snapshot(NEVER)
        try:
            psql(
                "postgres",
                f"create role {role} nologin connection limit 7;"
                f"create role {member} nologin;"
                f"grant {role} to {member};"
                f"alter role {role} set work_mem = '{secret}';"
                f"comment on role {role} is 'planted';",
            )
            # `postgres` cannot grant a parameter privilege (it is not a superuser).
            as_supabase_admin(f"grant set on parameter work_mem to {role}")
            psql(
                "postgres",
                f'create database "{scratch}";'
                f"comment on database \"{scratch}\" is 'planted';"
                f'revoke temporary on database "{scratch}" from public;'
                f"alter database \"{scratch}\" set work_mem = '3MB';",
            )
            after = cluster_snapshot(NEVER)
            hidden = cluster_snapshot()
        finally:
            psql("postgres", f'drop database if exists "{scratch}" with (force)')
            # Each step on its own, so one failure leaves nothing else behind. The roles
            # own nothing; the parameter grant is the one thing that blocks `drop role`.
            as_supabase_admin(f"revoke all on parameter work_mem from {role}")
            for statement in (
                f"drop role if exists {member}",
                f"drop role if exists {role}",
            ):
                fixture.run_psql("postgres", statement)
        # All removed. Only lines with this test's tag: other sessions' throwaway roles
        # and databases come and go in the unfiltered text.
        assert [x for x in lines_of(cluster_snapshot(NEVER)) if tag in x] == []
    assert after.text != before.text
    new = lines_of(after) - lines_of(before)
    assert any(x.startswith(f"{role}|f|") and "|7|" in x for x in new), "role attribute"
    assert any(x.startswith(f"{role}|{member}|") for x in new), "membership"
    assert any(x.startswith(f"{role}|*|work_mem|") for x in new), "role setting"
    assert any(x.startswith(f"{scratch}|") and "|" in x for x in new), "database row"
    assert any(x.startswith(f"*|{scratch}|work_mem|") for x in new), "database setting"
    assert any(x.startswith("work_mem|") and role in x for x in new), "parameter ACL"
    assert any(x.startswith(f"{role}|") and "pg_authid" in x for x in new), "comment"
    assert any(x.startswith(f"{scratch}|") and "pg_database" in x for x in new), (
        "comment"
    )
    # A setting's value is never in the text, only its name and a hash.
    assert secret not in after.text
    # The default exclusion leaves the planted roles, member and database out.
    assert not [
        x for x in lines_of(hidden) if f"t052q_{tag}" in x and "work_mem|" not in x
    ]


def test_the_fixture_fails_when_the_cluster_snapshot_changes_during_the_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Mutation guard for the comparison itself: with the assert gone, this goes red.
    (tmp_path / "20990101000000_x.sql").write_text("select 1;\n")
    answers = iter([Snapshot("before", 0), Snapshot("after", 0)])
    monkeypatch.setattr(fixture, "cluster_snapshot", lambda *a, **k: next(answers))
    with pytest.raises(AssertionError), throwaway_database("t052m_", tmp_path):
        pytest.fail("the fixture must not yield when the snapshot differs")
    assert [n for n in database_names() if n.startswith("t052m_")] == []  # dropped


# --- B8: one fixture, one prefix per caller -------------------------------------------


def test_each_prefix_sweeps_only_its_own_stale_databases() -> None:
    # Prefixes of this test's own: no real suite's sweep (`t008_`, `t009_`) can touch
    # these, and none of theirs is touched here.
    old = int(time.time()) - 2 * 3600
    own, other = f"t052w_{old}_0000cafe", f"t052x_{old}_0000cafe"
    recent = f"t052w_{int(time.time())}_0000f00d"
    for name in (own, other, recent):
        psql("postgres", f'create database "{name}"')
    try:
        sweep_stale_databases("t052w_")
        left = set(database_names())
        assert own not in left  # the sweep dropped its own stale one
        assert other in left  # and left the other prefix's alone
        assert recent in left  # a recent one is kept
        sweep_stale_databases("t052x_")
        left = set(database_names())
        assert other not in left
        assert recent in left
    finally:
        for name in (own, other, recent):
            psql("postgres", f'drop database if exists "{name}" with (force)')


def test_the_name_pattern_is_per_prefix() -> None:
    assert name_pattern("t008_").match("t008_1760000000_deadbeef")
    assert not name_pattern("t008_").match("t009_1760000000_deadbeef")
    assert not name_pattern("t008_").match("t008_1760000000_deadbeefff")
    assert name_pattern("t009_").match("t009_1_00000000")


def test_one_machine_wide_lock_serves_every_prefix() -> None:
    assert fixture.cluster_lock.__wrapped__.__code__.co_argcount == 0  # type: ignore[attr-defined]
    other = "" if chosen() == MAIN else f"-{chosen()}"  # T008's name, kept on main
    assert LOCK_PATH.name == f"aibos-t008-migrations{other}.lock"
    probe = (
        "import fcntl, sys\n"
        f"handle = open({str(LOCK_PATH)!r}, 'w')\n"
        "try:\n"
        "    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
        "except BlockingIOError:\n"
        "    sys.exit(7)\n"
    )
    with cluster_lock():
        held = subprocess.run(["python3", "-c", probe], check=False)
        assert held.returncode == 7  # a second process cannot take it while we hold it
    with LOCK_PATH.open("w") as handle:  # and it is free again afterwards
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)


def test_apply_retries_a_clash_over_a_role_row_and_nothing_else(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def result(code: int, err: str) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess([], code, "", err)

    clash = result(1, "ERROR: tuple concurrently updated")
    calls: list[int] = []

    def run(answers: list[subprocess.CompletedProcess[str]]) -> Any:
        def fake(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
            calls.append(1)
            return answers.pop(0)

        return fake

    monkeypatch.setattr(time, "sleep", lambda _: None)
    monkeypatch.setattr(fixture, "run_psql", run([clash, clash, result(0, "")]))
    fixture.apply_migration("x", "select 1")
    assert len(calls) == 3  # retried twice, then applied
    calls.clear()
    monkeypatch.setattr(fixture, "run_psql", run([result(1, "ERROR: syntax error")]))
    with pytest.raises(AssertionError, match="syntax error"):
        fixture.apply_migration("x", "select 1")
    assert len(calls) == 1  # any other error is not retried
    calls.clear()
    monkeypatch.setattr(fixture, "run_psql", run([clash] * 5))
    with pytest.raises(AssertionError):
        fixture.apply_migration("x", "select 1")
    assert len(calls) == 5  # and a clash that never clears gives up


# --- T239: `psql` over a kept connection prints what `psql -X -q -At` prints ---------

PARITY_SCRIPT = (
    "select 1 as a, 'x' as b union all select 2, null order by 1;\n"
    "select true, false, null::boolean;\n"
    "select array[1, 2, null]::int[], array['a|b', 'c d', null]::text[];\n"
    "select 'a|b' || chr(10) || 'line two', E'tab\\there', 'שלום', '';\n"
    "select '{\"k\": [1, 2]}'::jsonb, 1.50::numeric, 1e-7::float8, "
    "'2026-12-14 10:00:00+00'::timestamptz, interval '1 day 02:03:04';\n"
    "create temporary table t239_parity (x int);\n"
    "insert into t239_parity values (1), (2);\n"
    "insert into t239_parity values (3) returning x, x * 2;\n"
    "select where false;\n"
    "select 'semi;colon', $$dollar; body$$ /* a ; comment */; -- trailing ; comment\n"
    "select (select count(*) from generate_series(1, 3))"  # no final `;`
)


@pytest.fixture
def scratch_db() -> Iterator[str]:
    """A database of this test's own (`t239_`), dropped at the end: the shared
    `postgres` database's data is never written."""
    name = f"t239_{int(time.time())}_{secrets.token_hex(4)}"
    psql("postgres", f'create database "{name}"')
    try:
        yield name
    finally:
        psql("postgres", f'drop database if exists "{name}" with (force)')


def test_the_connection_prints_what_psql_prints(
    scratch_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    expected = fixture.run_psql(scratch_db, PARITY_SCRIPT)
    assert expected.returncode == 0, expected.stderr

    def no_docker(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("psql() must not start docker exec")

    monkeypatch.setattr(fixture, "run_psql", no_docker)
    assert psql(scratch_db, PARITY_SCRIPT) == expected.stdout.splitlines()
    assert len(expected.stdout.splitlines()) == 10  # every kind above was printed


def test_an_error_raises_with_the_sqlstate_and_the_message() -> None:
    with pytest.raises(AssertionError, match=r"(?s)division by zero.*22012"):
        psql("postgres", "select 1 / 0")


def test_each_statement_is_its_own_transaction_and_the_first_error_stops(
    scratch_db: str,
) -> None:
    """As `psql -f` without `-1`: what ran before the error stays, nothing after runs,
    and a statement that refuses a transaction block runs inside a script."""
    with pytest.raises(AssertionError, match="22012"):
        psql(
            scratch_db,
            "create table t (x int); insert into t values (1); select 1 / 0; "
            "insert into t values (2)",
        )
    assert psql(scratch_db, "select array_agg(x) from t") == ["{1}"]
    assert psql(scratch_db, "vacuum t; select count(*) from t") == ["1"]


def test_no_session_state_reaches_the_next_call(scratch_db: str) -> None:
    psql(scratch_db, "create table t (x int)")
    psql(
        scratch_db,
        "set work_mem = '1234kB'; create temporary table tmp (x int); "
        "begin; insert into t values (1); set role authenticated",
    )
    assert psql(scratch_db, "select current_user, to_regclass('tmp') is null") == [
        "postgres|t"
    ]
    assert psql(scratch_db, "show work_mem") != ["1234kB"]
    assert psql(scratch_db, "select count(*) from t") == ["0"]  # rolled back
    with pytest.raises(AssertionError):
        psql(scratch_db, "begin; select 1 / 0")
    assert psql(scratch_db, "select 1") == ["1"]


def test_a_dropped_and_recreated_database_is_reached_again(scratch_db: str) -> None:
    """Criterion 4: the kept connection never blocks `drop database` (without
    `force`) and never answers for the old database."""
    psql(scratch_db, "create table old (x int)")
    psql("postgres", f'drop database "{scratch_db}"')
    psql("postgres", f'create database "{scratch_db}"')
    assert psql(scratch_db, "select to_regclass('old') is null") == ["t"]


def test_a_terminated_connection_is_replaced(scratch_db: str) -> None:
    """A restarted server or a killed backend (the `freeze` and proxy tests) leaves
    no broken connection for the next call."""
    (pid,) = psql(scratch_db, "select pg_backend_pid()")
    killed = fixture.run_psql("postgres", f"select pg_terminate_backend({pid})")
    assert killed.stdout.split() == ["t"], killed.stderr
    gone = f"select count(*) from pg_stat_activity where pid = {pid}"
    for _ in range(100):
        if fixture.run_psql("postgres", gone).stdout.split() == ["0"]:
            break
        time.sleep(0.05)
    assert psql(scratch_db, "select pg_backend_pid()") != [pid]


def test_two_threads_use_two_connections(scratch_db: str) -> None:
    """A test that waits in one thread on a lock another call releases must not
    deadlock on a shared connection."""
    psql(scratch_db, "create table t (x int); insert into t values (1)")
    locked = threading.Event()

    def hold() -> None:
        psql(scratch_db, "begin; lock table t; select pg_sleep(0.5); commit")

    holder = threading.Thread(target=hold)
    holder.start()
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not locked.is_set():
        held = "select count(*) from pg_locks where relation = 't'::regclass"
        if psql(scratch_db, held) != ["0"]:
            locked.set()
    holder.join()
    assert locked.is_set()


@pytest.mark.parametrize(
    ("script", "statements"),
    [
        ("select 1", ["select 1"]),
        ("select 1;select 2;", ["select 1;", "select 2;"]),
        ("select ';'; select 2", ["select ';';", " select 2"]),
        ("select $x$;$x$; select $$a;b$$;", ["select $x$;$x$;", " select $$a;b$$;"]),
        ("select 1 -- a; b\n;", ["select 1 -- a; b\n;"]),
        ("select /* ; */ 1;", ["select /* ; */ 1;"]),
        ('select 1 as ";";', ['select 1 as ";";']),
        ("create rule r as on insert to t do (select 1; select 2);", None),
        ("select 1; -- only a comment\n", ["select 1;"]),
        ("select E'it\\'s; x'; select 2", ["select E'it\\'s; x';", " select 2"]),
        (
            "select /* /* ; */ ; */ 1; select 2",
            ["select /* /* ; */ ; */ 1;", " select 2"],
        ),
        ('select 1 as "a"";b"; select 2', ['select 1 as "a"";b";', " select 2"]),
        ("  \n-- nothing\n", []),
    ],
)
def test_a_script_is_cut_where_psql_cuts_it(
    script: str, statements: list[str] | None
) -> None:
    cut = fixture.split_statements(script)
    assert cut == (statements if statements is not None else [script])


@pytest.mark.parametrize(
    "script",
    [
        "\\warn x\nselect 1",
        "select 1;\n\\connect x",
        "create function f() returns int language sql begin atomic select 1; end",
        "select 1; copy (select 1) to stdout",
    ],
)
def test_a_script_the_cutter_cannot_follow_is_refused(script: str) -> None:
    with pytest.raises(ValueError, match="run_psql"):
        fixture.split_statements(script)


def test_the_shells_libpq_settings_do_not_reach_the_connection(
    scratch_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`docker exec psql` never saw the shell's PG* variables; the connection must not
    either: no other role, time zone or date style."""
    script = (
        "select current_user, session_user, current_setting('TimeZone');\n"
        "select '2026-12-14 10:00:00+00'::timestamptz, date '2026-12-14'"
    )
    expected = fixture.run_psql(scratch_db, script)
    assert expected.stdout.splitlines()[0] == "postgres|postgres|UTC"
    monkeypatch.setenv("PGOPTIONS", "-c role=authenticated")
    monkeypatch.setenv("PGTZ", "Asia/Jerusalem")
    monkeypatch.setenv("PGDATESTYLE", "SQL, DMY")
    fixture.close_connections()  # a new connection, opened under these variables
    assert psql(scratch_db, script) == expected.stdout.splitlines()
    assert os.environ["PGTZ"] == "Asia/Jerusalem"  # put back after the connect


def test_the_connection_goes_only_to_a_local_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(fixture, "LOCAL_HOSTS", frozenset({"db.example.com"}))
    with pytest.raises(AssertionError, match="only to the local stack"):
        fixture._connect("postgres")


def test_a_custom_setting_does_not_reach_the_next_call(scratch_db: str) -> None:
    """A fresh psql reads an unknown custom setting as NULL; `discard all` would leave
    `''`, so a script that sets one is not kept."""
    unset = "select current_setting('t239.x', true) is null"
    psql(scratch_db, "set t239.x = 'v'")
    assert psql(scratch_db, unset) == ["t"]
    psql(scratch_db, "begin; select set_config('t239.x', 'v', true); commit")
    assert psql(scratch_db, unset) == ["t"]
