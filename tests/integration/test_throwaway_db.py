"""The shared throwaway-database fixture (T052, B6 to B8): what it refuses, what it
compares, and whose databases it sweeps.

The scanner cases are pure Python on strings and on temporary migrations directories.
The "raises before `create database`" case and the sweep case need the cluster, through
the same admin path as the fixture (`psql -U postgres` in the db container)."""

import hashlib
import shutil
import time
from pathlib import Path

import pytest

from tests.support.throwaway_db import (
    CLUSTER_WIDE_PINS,
    EXCLUDED_ROLE,
    MIGRATIONS,
    ClusterWideStatement,
    check_migrations,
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
    names = {path.name for path in files}
    assert set(CLUSTER_WIDE_PINS) <= names
    assert any(
        name.endswith("_drop_rls_probe_and_business_id_grant.sql") for name in names
    )
    # Only the two pinned files hold a cluster-wide statement.
    holders = {
        path.name
        for path in files
        if cluster_wide_matches(path.read_text(encoding="utf-8"))
    }
    assert holders == set(CLUSTER_WIDE_PINS)


def test_the_pins_are_the_hashes_of_the_merged_files() -> None:
    for name, digest in CLUSTER_WIDE_PINS.items():
        assert hashlib.sha256((MIGRATIONS / name).read_bytes()).hexdigest() == digest


def test_a_pinned_file_is_accepted_and_one_changed_by_a_byte_is_refused(
    tmp_path: Path,
) -> None:
    (name,) = [n for n in CLUSTER_WIDE_PINS if n.endswith("_queue_role.sql")]
    shutil.copy(MIGRATIONS / name, tmp_path / name)
    assert [p.name for p in check_migrations(tmp_path)] == [name]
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


def test_a_planted_migration_raises_before_any_database_is_created(
    tmp_path: Path,
) -> None:
    for path in MIGRATIONS.glob("*.sql"):
        shutil.copy(path, tmp_path / path.name)
    (tmp_path / "99990101000000_planted.sql").write_text("create role t099_planted;\n")
    databases = database_names()
    snapshot = cluster_snapshot()
    with pytest.raises(ClusterWideStatement), throwaway_database("t052s_", tmp_path):
        pytest.fail("the fixture must raise before it yields")
    assert database_names() == databases  # no database was made, none left over
    assert cluster_snapshot().text == snapshot.text
    assert psql(
        "postgres", "select count(*) from pg_roles where rolname = 't099_planted'"
    ) == ["0"]


# --- B7: the snapshot ----------------------------------------------------------------


def test_the_exclusion_applies_to_role_and_member_only_never_to_the_grantor() -> None:
    roles = ["t012_x|f", "aibos_api|f", "anon|f"]
    members = [
        "aibos_api|authenticated|postgres|f|t|t",  # kept
        "t019_r|anon|postgres|f|t|t",  # role matches: left out
        "authenticated|t044_m|postgres|f|t|t",  # member matches: left out
        "authenticated|anon|t033r_grantor|f|t|t",  # only the grantor matches: KEPT
    ]
    settings = ["t033r_x|*|{a=1}", "aibos_api|*|{b=2}", "*|postgres|{c=3}"]
    snapshot = filter_snapshot(roles, members, settings)
    assert snapshot.left_out == 4
    assert snapshot.text.splitlines() == [
        "aibos_api|f",
        "anon|f",
        "--",
        "aibos_api|authenticated|postgres|f|t|t",
        "authenticated|anon|t033r_grantor|f|t|t",
        "--",
        "aibos_api|*|{b=2}",
        "*|postgres|{c=3}",
    ]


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
    assert keep_row("authenticated", "anon")
    assert not keep_row("authenticated", "t019_m")


def test_the_snapshot_reads_every_role_membership_and_setting() -> None:
    snapshot = cluster_snapshot()
    roles, members, settings = snapshot.text.split("\n--\n")
    names = {line.split("|")[0] for line in roles.splitlines()}
    # Every role, not four: Supabase's own roles are in it too.
    assert {"postgres", "authenticator", "supabase_admin", "aibos_api"} <= names
    assert any(
        line.startswith("aibos_queue|aibos_api|") for line in members.splitlines()
    )
    assert settings.strip(), "the role and database settings are read too"
    assert not any(EXCLUDED_ROLE.match(name) for name in names)


# --- B8: one fixture, one prefix per caller -------------------------------------------


def test_each_prefix_sweeps_only_its_own_stale_databases() -> None:
    old = int(time.time()) - 2 * 3600
    own, other = f"t008_{old}_0000cafe", f"t009_{old}_0000cafe"
    recent = f"t008_{int(time.time())}_0000f00d"
    for name in (own, other, recent):
        psql("postgres", f'create database "{name}"')
    try:
        sweep_stale_databases("t008_")
        left = set(database_names())
        assert own not in left  # the t008 sweep dropped its own stale one
        assert other in left  # and left the t009 one alone
        assert recent in left  # a recent one is kept
        sweep_stale_databases("t009_")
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
