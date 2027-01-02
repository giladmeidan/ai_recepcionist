"""The worker's own login (T043, ADR-044): the role file, the grants file, the fixture's
mode B with four stand-ins, and the window gate.

THE SHARED-CLUSTER RULE. Roles are cluster-wide, and the three migrations of this task
are unmerged until the merge window. So nothing here creates the real `aibos_worker`,
changes a membership of a real role, or grants one real role to another. Every
role-dependent case runs under stand-ins carrying this run's own random tag (`t043a_`
the API login, `t043w_` the worker login, `t043j_` the job role, `t043q_` the queue
role), and drops only its own, by exact name, in a `finally`:

- the role file's own cases (attributes, memberships, run twice, extra member, extra
  membership) run the file's text with the four names switched, on stand-ins made here
  by hand in the old shape (the API login holding both roles);
- the fixture's cases plant the worker file's roles as an absent name, so mode B is
  shown whether or not the real `aibos_worker` exists on the cluster (as
  `test_job_role.py` does for T047);
- the catalog cases read the database of `build`: mode B before the window, mode A (the
  real roles) in CI and after the window.

A connection as the real worker login needs its password, `WORKER_DATABASE_URL` in the
environment or the root `.env` (`make up` writes it, T043 step 2). In mode A its absence
fails the case (a broken stack); in mode B the fixture's random password serves.
"""

import contextlib
import hashlib
import re
import secrets
import shutil
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from aibos_api.modules.sources.verify import KINDS

from tests.integration.test_job_role import ACL_ENTRIES_SQL, statements
from tests.support import migration_window as window
from tests.support import throwaway_db as fixture
from tests.support.throwaway_db import (
    CLUSTER_WIDE_PINS,
    MIGRATIONS,
    PINNED_ROLES,
    WORKER_LOGIN_FILE,
    JobPrincipal,
    RoleNames,
    login_connection,
    psql,
    rename_roles,
    stand_in_names,
    throwaway_database_with_principal,
)

REAL_ROLES = RoleNames()
WORKER_FILE = MIGRATIONS / WORKER_LOGIN_FILE
GRANTS_FILE = MIGRATIONS / "20261218100001_worker_login_grants.sql"
POLICY_FILE = MIGRATIONS / "20261218100002_proposals_job_policy.sql"
OLDER_ROLE_FILES = (
    "20261128113044_app_role_and_default_privileges.sql",
    "20261128164213_queue_role.sql",
    "20261201144440_job_role.sql",
)


# --- the files: where they sort, what they hold, how they are pinned ------------------


def test_the_three_files_sort_together_in_the_order_of_the_design() -> None:
    names = sorted(p.name for p in MIGRATIONS.glob("*.sql"))
    mine = [WORKER_FILE.name, GRANTS_FILE.name, POLICY_FILE.name]
    assert names[names.index(mine[0]) :][:3] == mine
    # After the last file that existed when they were written; later ones follow them.
    assert names[names.index(mine[0]) - 1] == "20261217140000_contact_blocks.sql"


ROLE_STATEMENTS = [
    (
        "do $$ begin if not exists (select from pg_roles where rolname = "
        "'aibos_worker') then create role aibos_worker login nosuperuser nobypassrls "
        "nocreatedb nocreaterole noreplication noinherit password null; end if; end $$"
    ),
    "alter role aibos_worker login nocreatedb nocreaterole noinherit",
    (
        "do $$ begin if exists ( select from pg_roles where rolname = 'aibos_worker' "
        "and (rolsuper or rolbypassrls or rolreplication) ) then raise exception 'role "
        "aibos_worker must not be superuser, bypassrls or replication'; end if; end $$"
    ),
    "grant aibos_queue to aibos_worker with inherit false",
    "grant aibos_queue to aibos_worker with set true",
    "grant aibos_queue to aibos_worker with admin false",
    "grant aibos_job to aibos_worker with inherit false",
    "grant aibos_job to aibos_worker with set true",
    "grant aibos_job to aibos_worker with admin false",
    "revoke aibos_queue from aibos_api",
    "revoke aibos_job from aibos_api",
    (
        "do $$ begin if exists ( select from pg_auth_members m where m.roleid = "
        "'aibos_job'::regrole and m.member not in ( 'aibos_worker'::regrole, (select "
        "r.oid from pg_roles r where r.rolname = current_user) ) ) then raise "
        "exception 'role aibos_job has a member other than aibos_worker'; end if; if "
        "exists ( select from pg_auth_members m where m.roleid = "
        "'aibos_queue'::regrole and m.member not in ( 'aibos_worker'::regrole, (select "
        "r.oid from pg_roles r where r.rolname = current_user) ) ) then raise "
        "exception 'role aibos_queue has a member other than aibos_worker'; end if; if "
        "exists ( select from pg_auth_members m where m.member = "
        "'aibos_worker'::regrole and m.roleid not in ('aibos_job'::regrole, "
        "'aibos_queue'::regrole) ) then raise exception 'role aibos_worker is a "
        "member of a role other than aibos_job and aibos_queue'; end if; if exists ( "
        "select from pg_auth_members m where m.roleid = 'aibos_worker'::regrole and "
        "m.member not in ( (select r.oid from pg_roles r where r.rolname = "
        "current_user) ) ) then raise exception 'role aibos_worker has a member other "
        "than the migration role'; end if; end $$"
    ),
]


def test_the_role_file_holds_the_statements_of_the_design_and_nothing_else() -> None:
    """Criterion 1/3: the role, its attributes, the six membership options, the two
    revokes and the three member checks. No password and no grant on any object."""
    sql = WORKER_FILE.read_text(encoding="utf-8")
    assert statements(sql) == ROLE_STATEMENTS
    text = fixture.normalize_sql(sql)
    assert "password '" not in text
    assert not re.search(r"\bgrant\b[^;]*\bon\b", text.replace("select from", ""))


def test_the_role_file_is_pinned_and_a_changed_byte_is_refused(tmp_path: Path) -> None:
    """Name and SHA-256 in `CLUSTER_WIDE_PINS`, its role in `PINNED_ROLES`; one byte
    more and the scanner refuses, naming file and statement. The other two files hold
    nothing cluster-wide and are not pinned."""
    assert (
        CLUSTER_WIDE_PINS[WORKER_FILE.name]
        == hashlib.sha256(WORKER_FILE.read_bytes()).hexdigest()
    )
    assert PINNED_ROLES[WORKER_FILE.name] == ("aibos_worker",)
    for other in (GRANTS_FILE, POLICY_FILE):
        assert other.name not in CLUSTER_WIDE_PINS
        assert fixture.cluster_wide_matches(other.read_text(encoding="utf-8")) == []
    shutil.copy(WORKER_FILE, tmp_path / WORKER_FILE.name)
    assert [m.path.name for m in fixture.check_migrations(tmp_path)] == [
        WORKER_FILE.name
    ]
    with (tmp_path / WORKER_FILE.name).open("a", encoding="utf-8") as handle:
        handle.write("\n")
    with pytest.raises(fixture.ClusterWideStatement) as excinfo:
        fixture.check_migrations(tmp_path)
    assert WORKER_FILE.name in str(excinfo.value)
    assert "role membership" in str(excinfo.value) or "create role" in str(
        excinfo.value
    )


def test_the_older_role_files_the_fixture_leaves_out_in_mode_a_are_pinned_ones() -> (
    None
):
    """In mode A (the roles exist) the fixture applies neither older role file that
    grants the API login the switch: both are merged and pinned, so a rename of either
    is caught by the pin and not by a silent skip."""
    assert fixture.SUPERSEDED_ROLE_FILES <= set(CLUSTER_WIDE_PINS)
    assert fixture.SUPERSEDED_ROLE_FILES <= set(OLDER_ROLE_FILES)


# --- the role file under stand-ins: criteria 1 and 3 ----------------------------------


@contextlib.contextmanager
def h43_roles() -> Iterator[RoleNames]:
    """Four stand-in roles in the shape before T043 (the API login holds the queue role
    and the job role, SET only), made by hand, none of them a real role and none a
    member of or granted a real role. All four are dropped at the end, whatever a test
    left (the memberships go with the roles)."""
    names = stand_in_names(secrets.token_hex(4))
    try:
        with fixture.cluster_lock():
            fixture.apply_migration(
                "postgres",
                f"create role {names.api} login nosuperuser nobypassrls nocreatedb "
                "nocreaterole noreplication noinherit;"
                f"create role {names.queue} nologin noinherit;"
                f"create role {names.job} nologin noinherit;"
                + "".join(
                    f"grant {role} to {names.api} with {option};"
                    for role in (names.queue, names.job)
                    for option in ("inherit false", "set true", "admin false")
                ),
            )
        yield names
    finally:
        fixture.drop_stand_in_roles(names)


def run_role_file(names: RoleNames) -> None:
    with fixture.cluster_lock():
        fixture.apply_migration(
            "postgres", rename_roles(WORKER_FILE.read_text(encoding="utf-8"), names)
        )


def role_rows(names: RoleNames) -> list[str]:
    """Every `pg_roles` and `pg_auth_members` row of the four, for a re-run check."""
    listed = ", ".join(f"'{n}'" for n in names)
    return psql(
        "postgres",
        "select ('role', rolname, rolcanlogin, rolsuper, rolbypassrls, rolinherit, "
        "rolcreatedb, rolcreaterole, rolreplication)::text from pg_roles "
        f"where rolname in ({listed}) union all "
        "select ('member', r.rolname, m.rolname, g.rolname, a.set_option, "
        "a.inherit_option, a.admin_option)::text from pg_auth_members a "
        "join pg_roles r on r.oid = a.roleid join pg_roles m on m.oid = a.member "
        "join pg_roles g on g.oid = a.grantor "
        f"where r.rolname in ({listed}) or m.rolname in ({listed}) order by 1",
    )


def members_of(role: str) -> list[str]:
    return psql(
        "postgres",
        "select m.rolname || '|' || a.set_option || '|' || a.inherit_option || '|' "
        "|| a.admin_option from pg_auth_members a join pg_roles r on r.oid = a.roleid "
        f"join pg_roles m on m.oid = a.member where r.rolname = '{role}' "
        "and m.rolname <> 'postgres' order by 1",
    )


def test_an_inherit_only_grant_is_refused_by_both_guards() -> None:
    """S6 (ADR-044 decision 4): a membership granted `inherit true, set false` gives a
    login the other role's table rights and policies with no SET ROLE, so the guards ask
    for any membership. On stand-ins (the only roles this test makes): an API-shaped
    login holding the job role that way, and a worker-shaped login holding
    `authenticated` that way. `SET` says no for both; each connection check refuses."""
    from aibos_api.core import db
    from aibos_api.core.settings import load_settings

    names = stand_in_names(secrets.token_hex(4))
    entry = secrets.token_hex(16)  # the stand-ins' throwaway login phrase
    try:
        with fixture.cluster_lock():
            fixture.apply_migration(
                "postgres",
                f"create role {names.api} login nosuperuser nobypassrls nocreatedb "
                "nocreaterole noreplication;"
                f"create role {names.worker} login nosuperuser nobypassrls nocreatedb "
                "nocreaterole noreplication;"
                f"create role {names.job} nologin noinherit;"
                f"grant {names.job} to {names.api} with inherit true;"
                f"grant {names.job} to {names.api} with set false;"
                f"grant authenticated to {names.worker} with inherit true;"
                f"grant authenticated to {names.worker} with set false;",
            )
            for login in (names.api, names.worker):
                fixture.set_login_password(
                    "postgres", login, entry, valid_for_seconds=600
                )
        url = load_settings().engine_url
        for kind, login, role in (
            ("api", names.api, names.job),
            ("worker", names.worker, "authenticated"),
        ):
            with psycopg.connect(
                host=url.host,
                port=url.port,
                user=login,
                password=entry,
                dbname="postgres",
                connect_timeout=5,
            ) as connection:
                cursor = connection.cursor()
                cursor.execute(
                    f"select pg_has_role(current_user, '{role}', 'SET'), "
                    f"pg_has_role(current_user, '{role}', 'MEMBER')"
                )
                assert cursor.fetchone() == (False, True), kind  # SET alone says fine
                refusal = db._connection_refusal(cursor, kind)  # type: ignore[arg-type]
                assert refusal is not None and login in refusal, kind
                assert role in refusal and entry not in refusal, kind
    finally:
        fixture.drop_stand_in_roles(names)


def test_the_role_file_gives_the_worker_its_attributes_and_two_memberships() -> None:
    """Criteria 1 and 3, on stand-ins: LOGIN, nothing else; SET only on the two roles;
    the API login ends with neither; the members of each role are the worker and the
    migration role."""
    with h43_roles() as names:
        assert members_of(names.job) == [f"{names.api}|true|false|false"]  # the old way
        run_role_file(names)
        assert psql(
            "postgres",
            "select rolcanlogin, rolsuper, rolbypassrls, rolinherit, rolcreatedb, "
            "rolcreaterole, rolreplication, rolconnlimit from pg_roles "
            f"where rolname = '{names.worker}'",
        ) == ["t|f|f|f|f|f|f|-1"]
        worker = f"{names.worker}|true|false|false"
        assert members_of(names.job) == [worker]
        assert members_of(names.queue) == [worker]
        assert members_of(names.worker) == []
        # the worker's own memberships are exactly those two, nothing else
        assert psql(
            "postgres",
            "select g.rolname from pg_auth_members a join pg_roles g on g.oid = "
            "a.roleid join pg_roles m on m.oid = a.member "
            f"where m.rolname = '{names.worker}' order by 1",
        ) == sorted([names.job, names.queue])
        # the API login: no right to become either (the point of the task)
        assert psql(
            "postgres",
            f"select pg_has_role('{names.api}', '{names.job}', 'MEMBER'), "
            f"pg_has_role('{names.api}', '{names.queue}', 'MEMBER')",
        ) == ["f|f"]
        assert psql(
            "postgres",
            f"select pg_has_role('{names.worker}', '{names.job}', 'SET'), "
            f"pg_has_role('{names.worker}', '{names.job}', 'USAGE'), "
            f"pg_has_role('{names.worker}', '{names.queue}', 'SET'), "
            f"pg_has_role('{names.worker}', '{names.queue}', 'USAGE')",
        ) == ["t|f|t|f"]
        # it owns nothing
        assert psql(
            "postgres",
            "select count(*) from pg_shdepend d join pg_roles r on r.oid = d.refobjid "
            f"where r.rolname = '{names.worker}' and d.deptype = 'o'",
        ) == ["0"]


def test_running_the_role_file_twice_changes_nothing() -> None:
    """Criterion 3, first half."""
    with h43_roles() as names:
        run_role_file(names)
        first = role_rows(names)
        assert first
        run_role_file(names)
        assert role_rows(names) == first


def test_a_worker_made_beforehand_with_other_attributes_ends_as_the_design_says() -> (
    None
):
    """The attributes are enforced on a role that existed (it may not keep CREATEDB or
    lose LOGIN)."""
    with h43_roles() as names:
        with fixture.cluster_lock():
            fixture.apply_migration(
                "postgres", f"create role {names.worker} nologin createdb inherit;"
            )
        run_role_file(names)
        assert psql(
            "postgres",
            "select rolcanlogin, rolcreatedb, rolcreaterole, rolinherit "
            f"from pg_roles where rolname = '{names.worker}'",
        ) == ["t|f|f|f"]


@pytest.mark.parametrize("which", ["job", "queue", "worker"])
def test_an_extra_member_of_the_job_queue_or_worker_role_makes_the_run_fail(
    which: str,
) -> None:
    """Criterion 3, second half: a member other than the worker and the migration role
    (a SET-only grant is enough to read what the role reads) is refused; for the worker
    role itself no member but the migration role is allowed (security review S1: SET
    ROLE follows a chain, so a member of the worker can become both roles). The file
    runs in one transaction, so its other statements are rolled back too."""
    with h43_roles() as names:
        stranger = f"t043x_{names.api.removeprefix('t043a_')}"
        group = {"job": names.job, "queue": names.queue, "worker": names.worker}[which]
        expected = (
            f"role {names.worker} has a member other than the migration role"
            if which == "worker"
            else f"role {group} has a member other than {names.worker}"
        )
        try:
            with fixture.cluster_lock():
                fixture.apply_migration(
                    "postgres",
                    (
                        f"create role {names.worker} login noinherit;"
                        if which == "worker"
                        else ""
                    )
                    + f"create role {stranger} nologin;"
                    f"grant {group} to {stranger} with set true;",
                )
            before = role_rows(names)
            with pytest.raises(AssertionError, match=expected):
                run_role_file(names)
            assert [r for r in role_rows(names) if stranger not in r] == [
                r for r in before if stranger not in r
            ]
            if which != "worker":
                assert (
                    psql(
                        "postgres",
                        "select rolname from pg_roles "
                        f"where rolname = '{names.worker}'",
                    )
                    == []
                )  # the worker was never made: nothing is left behind
            assert [m for m in members_of(names.job) if stranger not in m] == [
                f"{names.api}|true|false|false"
            ]
        finally:
            fixture.run_psql("postgres", f"drop role if exists {stranger}")
        assert fixture.roles_on_cluster((stranger,)) == set()


def test_an_extra_membership_of_the_worker_makes_the_run_fail_and_leaves_nothing() -> (
    None
):
    """Criterion 3: the worker is a member of the job role and the queue role and of
    nothing else. A role it already belongs to (here a stand-in group made for the case,
    never a real role) is refused."""
    with h43_roles() as names:
        group = f"t043x_{names.api.removeprefix('t043a_')}"
        try:
            with fixture.cluster_lock():
                fixture.apply_migration(
                    "postgres",
                    f"create role {names.worker} login noinherit;"
                    f"create role {group} nologin;"
                    f"grant {group} to {names.worker} with set true;",
                )
            before = role_rows(names)
            with pytest.raises(
                AssertionError, match="is a member of a role other than"
            ):
                run_role_file(names)
            assert role_rows(names) == before  # one transaction: nothing kept
            assert members_of(names.job) == [f"{names.api}|true|false|false"]
        finally:
            fixture.run_psql("postgres", f"drop role if exists {group}")
        assert fixture.roles_on_cluster((group,)) == set()


def test_a_worker_made_beforehand_that_can_bypass_rls_is_refused() -> None:
    with h43_roles() as names:
        with fixture.cluster_lock():
            fixture.apply_migration(
                "postgres", f"create role {names.worker} login bypassrls;"
            )
        with pytest.raises(AssertionError, match="must not be superuser, bypassrls"):
            run_role_file(names)


# --- the fixture: mode B with four stand-ins (criterion 14) ---------------------------


def absent_worker_pins() -> dict[str, tuple[str, ...]]:
    """`PINNED_ROLES` with the worker file's role under a name nobody has: mode B is
    shown whether or not the real `aibos_worker` exists on this cluster."""
    return {WORKER_LOGIN_FILE: (f"t043z_{secrets.token_hex(4)}",)}


def rendered(names: RoleNames) -> dict[str, str]:
    """Every migration as mode B applies it: the four names switched, nothing else."""
    return {
        m.path.name: rename_roles(m.sql, names)
        for m in fixture.check_migrations(MIGRATIONS)
    }


def test_the_rendered_sql_grants_no_real_role_to_a_stand_in_or_back() -> None:
    """Criterion 14: after the rewrite no file names a real role of the design; every
    role membership statement names stand-ins only, with the one exception of
    `authenticated` (a role Supabase makes, which the API login must be able to become:
    the stand-in is the member, never the other way round)."""
    names = stand_in_names("abcd1234")
    stand_ins = set(names)
    seen = 0
    for file, sql in rendered(names).items():
        text = fixture.normalize_sql(sql)
        for real in REAL_ROLES:
            assert not re.search(rf"\b{real}\b", text), (file, real)
        for label, pattern in fixture.MEMBERSHIP_PATTERNS:
            for match in pattern.finditer(text):
                if fixture._ON.search(match.group(1)):
                    continue  # a grant on an object, not a role membership
                statement = text[match.start() :].split(";")[0]
                found = re.match(
                    r"(?:grant|revoke)\s+(?P<roles>[\w, ]+?)\s+(?:to|from)\s+"
                    r"(?P<who>[\w, ]+?)(?:\s+with\b.*)?$",
                    statement,
                )
                assert found is not None, (file, statement)
                roles = {r.strip() for r in found["roles"].split(",")}
                who = {w.strip() for w in found["who"].split(",")}
                assert (roles | who) <= stand_ins | {"authenticated"}, (file, statement)
                if "authenticated" in roles | who:
                    assert roles == {"authenticated"} and who == {names.api}
                    assert label.endswith("(grant)")
                seen += 1
    assert seen >= 10  # the older role files and this one, not a vacuous pass


def test_mode_b_builds_with_four_stand_ins_and_leaves_the_cluster_as_it_found_it(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Criterion 14: the fixture makes the four stand-ins (tagged per run), applies
    every file with their names, hands over a principal that works, and drops exactly
    its own four. The cluster snapshot is the same before and after, and the real
    roles' own rows (attributes and memberships) are untouched while it runs."""
    for flag in ("CI", "REQUIRE_JOB_ROLE", "REQUIRE_WORKER_LOGIN"):
        monkeypatch.delenv(flag, raising=False)

    def real_rows() -> list[str]:
        listed = ", ".join(f"'{n}'" for n in REAL_ROLES)
        return psql(
            "postgres",
            "select ('role', rolname, rolcanlogin, rolsuper, rolbypassrls, rolinherit, "
            "rolcreatedb, rolcreaterole, rolreplication, rolconnlimit)::text "
            f"from pg_roles where rolname in ({listed}) union all "
            "select ('member', r.rolname, m.rolname, g.rolname, a.set_option, "
            "a.inherit_option, a.admin_option)::text from pg_auth_members a "
            "join pg_roles r on r.oid = a.roleid join pg_roles m on m.oid = a.member "
            "join pg_roles g on g.oid = a.grantor "
            f"where r.rolname in ({listed}) or m.rolname in ({listed}) order by 1",
        )

    before_real = real_rows()
    with fixture.cluster_lock():
        before = fixture.cluster_snapshot()
    with throwaway_database_with_principal(
        "t043m_", pinned_roles=absent_worker_pins()
    ) as (database, principal):
        assert principal is not None and principal.mode == "B"
        names = principal.names
        for role, prefix in zip(
            names, ("t043a_", "t043w_", "t043j_", "t043q_"), strict=True
        ):
            assert re.fullmatch(rf"{prefix}[0-9a-f]{{8}}", role), role
        assert len({role[6:] for role in names}) == 1  # one tag for the run
        assert fixture.roles_on_cluster(names) == set(names)
        assert real_rows() == before_real  # the real four were not touched
        assert window.t043_state(database, names) == "applied"
        # security review S5: both logins stop working an hour after the run began
        assert psql(
            "postgres",
            "select rolname, rolvaliduntil > now() "
            "and rolvaliduntil <= now() + interval '3601 seconds' from pg_roles "
            f"where rolname in ('{names.api}', '{names.worker}') order by 1",
        ) == sorted([f"{names.api}|t", f"{names.worker}|t"])
        # the job principal works: the worker logs in and becomes the job role
        with login_connection(database, principal) as connection:
            assert connection.execute("select current_user").fetchone() == (
                names.worker,
            )
            connection.execute(f"set local role {principal.role}")
            assert connection.execute("select current_user").fetchone() == (
                principal.role,
            )
            connection.rollback()
        assert "mode B for T043" in capsys.readouterr().out
    assert fixture.roles_on_cluster(names) == set()  # exactly its own four, dropped
    assert real_rows() == before_real
    with fixture.cluster_lock():
        assert fixture.cluster_snapshot().text == before.text


def test_the_sweep_drops_the_stand_ins_of_a_killed_run_and_only_those() -> None:
    """Security review S5: a run killed before its cleanup leaves four stand-ins; its
    two logins expired after an hour, and the next mode-B run drops that tag. A tag
    whose logins have not expired (a run in progress) and a role that merely looks
    alike are left alone."""
    dead = stand_in_names(secrets.token_hex(4))
    alive = stand_in_names(secrets.token_hex(4))
    lookalike = f"t043a_{secrets.token_hex(4)}z"  # not eight hex digits: not a stand-in
    try:
        with fixture.cluster_lock():
            for names, until in ((dead, "2000-01-01"), (alive, "2099-01-01")):
                fixture.apply_migration(
                    "postgres",
                    f"create role {names.api} login valid until '{until}';"
                    f"create role {names.worker} login valid until '{until}';"
                    f"create role {names.job} nologin;"
                    f"create role {names.queue} nologin;",
                )
            fixture.apply_migration("postgres", f"create role {lookalike} login;")
        dropped = fixture.sweep_stale_stand_in_roles()
        assert dead.api[6:] in dropped
        assert alive.api[6:] not in dropped
        assert fixture.roles_on_cluster(dead) == set()
        assert fixture.roles_on_cluster(alive) == set(alive)
        assert fixture.roles_on_cluster((lookalike,)) == {lookalike}
    finally:
        fixture.drop_stand_in_roles(dead)
        fixture.drop_stand_in_roles(alive)
        with fixture.cluster_lock():
            fixture.apply_migration("postgres", f"drop role if exists {lookalike};")


@pytest.mark.parametrize("flag", ["CI", "REQUIRE_WORKER_LOGIN"])
def test_mode_b_is_refused_under_the_flags_before_anything_is_created(
    flag: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Criterion 14: a run that needs the real worker login must fail, not test a
    stand-in. The refusal comes before the cluster lock, the sweep and `create
    database`: nothing here may be reached."""
    monkeypatch.setenv(flag, "true" if flag == "CI" else "1")

    def reached(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("something was created before the refusal")

    monkeypatch.setattr(fixture, "cluster_snapshot", reached)
    monkeypatch.setattr(fixture, "sweep_stale_databases", reached)
    monkeypatch.setattr(fixture, "stand_in_names", reached, raising=True)
    with (
        pytest.raises(fixture.JobRoleAbsent, match="nothing was created"),
        throwaway_database_with_principal("t043m_", pinned_roles=absent_worker_pins()),
    ):
        pytest.fail("the fixture yielded")


def test_a_failed_mode_b_build_drops_its_four_stand_ins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A file that fails half way leaves neither the database nor a stand-in (the
    roles are made while the files apply, so the cleanup cannot wait for the yield)."""
    for flag in ("CI", "REQUIRE_JOB_ROLE", "REQUIRE_WORKER_LOGIN"):
        monkeypatch.delenv(flag, raising=False)
    for name in OLDER_ROLE_FILES:
        shutil.copy(MIGRATIONS / name, tmp_path / name)
    shutil.copy(WORKER_FILE, tmp_path / WORKER_LOGIN_FILE)
    (tmp_path / "99999999999999_bad.sql").write_text(
        "select 1 / 0;\n", encoding="utf-8"
    )
    with (
        pytest.raises(AssertionError, match="division by zero"),
        throwaway_database_with_principal(
            "t043m_", tmp_path, pinned_roles=absent_worker_pins()
        ),
    ):
        pytest.fail("the fixture yielded")
    shown = re.search(
        r"-> (t043a_\w+), (t043w_\w+), (t043j_\w+), (t043q_\w+)",
        capsys.readouterr().out,
    )
    assert shown is not None
    assert fixture.roles_on_cluster(shown.groups()) == set()


# --- the real worker's password: the environment, else the root .env (T043 QA) --


def test_the_real_workers_password_is_read_from_the_root_env_and_never_skips(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`make up` writes `WORKER_DATABASE_URL` into `.env`, and nothing exports `.env`
    into pytest: the lookup reads the file as `conftest.stack_value` does. The process's
    environment wins over the file. A missing value is an `AssertionError` saying to run
    make up, never a skip (CI could not tell a skip from a pass)."""
    monkeypatch.delenv("WORKER_DATABASE_URL", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text("DATABASE_URL=postgresql://a:api-pw@h:1/d\n")
    with pytest.raises(AssertionError, match="make up"):
        fixture.worker_password_from_environment(env_file)
    env_file.write_text(
        "DATABASE_URL=postgresql://a:api-pw@h:1/d\n"
        "WORKER_DATABASE_URL=postgresql://aibos_worker:file-pw@h:1/d\n"
    )
    assert fixture.worker_password_from_environment(env_file) == "file-pw"
    monkeypatch.setenv("WORKER_DATABASE_URL", "postgresql://aibos_worker:env-pw@h:1/d")
    assert fixture.worker_password_from_environment(env_file) == "env-pw"
    monkeypatch.delenv("WORKER_DATABASE_URL")
    with pytest.raises(AssertionError, match="make up"):
        fixture.worker_password_from_environment(tmp_path / "missing.env")


# --- the catalog of a built database (criteria 1 and 2): mode B here, mode A in CI ---


@pytest.fixture(scope="module")
def build() -> Iterator[tuple[str, JobPrincipal]]:
    """Every migration applied, as the harness does it: the four stand-ins before the
    window, the real roles (mode A) where they exist. Prefix `t043_`: this module's."""
    with throwaway_database_with_principal("t043_") as (name, principal):
        assert principal is not None
        yield name, principal


def worker_connection(database: str, principal: JobPrincipal):  # type: ignore[no-untyped-def]
    """A connection as the worker login. Mode B always has the fixture's password;
    mode A (the real `aibos_worker`) reads `WORKER_DATABASE_URL`, and a missing one
    FAILS (run make up): the only skip is the pre-window one, behind `require_t043`."""
    return login_connection(database, principal)


def test_the_worker_login_has_the_attributes_and_exactly_the_memberships_of_the_design(
    build: tuple[str, JobPrincipal],
) -> None:
    """Criterion 1 (CI's fresh stack and mode B; the `real` twin below runs after the
    window): `aibos_worker` is LOGIN only, inherits nothing, is a member of the queue
    role and the job role (SET only) and nothing else; the API login is a member of
    `authenticated` only; each of the two roles has exactly the worker and the migration
    role as members."""
    database, principal = build
    names = principal.names
    check_the_design(database, names)


def check_the_design(database: str, names: RoleNames) -> None:
    assert psql(
        database,
        "select rolcanlogin, rolsuper, rolbypassrls, rolinherit, rolcreatedb, "
        "rolcreaterole, rolreplication from pg_roles "
        f"where rolname = '{names.worker}'",
    ) == ["t|f|f|f|f|f|f"]

    def memberships_of(member: str) -> list[str]:
        return sorted(
            psql(
                database,
                "select g.rolname || '|' || a.set_option || '|' || a.inherit_option "
                "|| '|' || a.admin_option from pg_auth_members a "
                "join pg_roles g on g.oid = a.roleid "
                f"join pg_roles m on m.oid = a.member where m.rolname = '{member}'",
            )
        )

    assert memberships_of(names.worker) == sorted(
        [f"{names.job}|true|false|false", f"{names.queue}|true|false|false"]
    )
    assert memberships_of(names.api) == ["authenticated|true|false|false"]

    def members(role: str) -> list[str]:
        return sorted(
            psql(
                database,
                "select m.rolname from pg_auth_members a "
                "join pg_roles r on r.oid = a.roleid "
                f"join pg_roles m on m.oid = a.member where r.rolname = '{role}'",
            )
        )

    assert members(names.job) == sorted([names.worker, "postgres"])
    assert members(names.queue) == sorted([names.worker, "postgres"])
    assert members(names.worker) == ["postgres"]
    assert psql(
        database,
        "select count(*) from pg_db_role_setting s "
        "join pg_roles r on r.oid = s.setrole "
        f"where r.rolname in ('{names.worker}', '{names.api}')",
    ) == ["0"]


def test_the_api_login_cannot_become_the_job_role_or_the_queue_role(
    build: tuple[str, JobPrincipal],
) -> None:
    """Criterion 2: on an API-login connection `set role`, in a transaction or not, and
    `set_config('role', ...)` each fail with 42501 for both roles; the same login can
    still become `authenticated`. The worker login can become the two and not
    `authenticated`."""
    database, principal = build
    names = principal.names
    with login_connection(database, principal, api=True) as connection:
        for role in (names.job, names.queue):
            for statement in (
                f"set role {role}",
                f"set local role {role}",
                f"select set_config('role', '{role}', true)",
                f"select set_config('role', '{role}', false)",
            ):
                with pytest.raises(psycopg.errors.InsufficientPrivilege) as refused:
                    connection.execute(statement)
                assert refused.value.sqlstate == "42501", statement
                connection.rollback()
        connection.execute("set local role authenticated")
        assert connection.execute("select current_user").fetchone() == (
            "authenticated",
        )
        connection.rollback()
    with worker_connection(database, principal) as connection:
        for role in (names.job, names.queue):
            connection.execute(f"set local role {role}")
            assert connection.execute("select current_user").fetchone() == (role,)
            connection.rollback()
        for role in ("authenticated", names.api):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                connection.execute(f"set role {role}")
            connection.rollback()


def test_the_worker_login_holds_exactly_the_grants_of_the_design(
    build: tuple[str, JobPrincipal],
) -> None:
    """Criterion 4, catalog half (the self-check holds the plants): the worker holds
    USAGE on `private` and EXECUTE on the lookups of decision 5, T331's, the watch's
    (T381) and the clean-up's (T384), and nothing else anywhere; the API login lost the
    three lookups and kept the enqueue function and the spend number; the job role reads
    no token table and calls the sealed-token function."""
    database, principal = build
    names = principal.names
    held = sorted(psql(database, ACL_ENTRIES_SQL.format(role=names.worker)))
    assert held == sorted(
        [
            "function private.billing_collect_due EXECUTE",
            "function private.billing_due_businesses EXECUTE",
            "function private.calendar_claims_due EXECUTE",  # T331
            "function private.channel_connection_for_webhook EXECUTE",
            "function private.platform_llm_spend EXECUTE",
            "function private.retention_due EXECUTE",  # T384
            "function private.retention_jobs EXECUTE",
            *[
                f"function private.watch_{name} EXECUTE"  # T381
                for name in (
                    "beat",
                    "claim_mail",
                    "close",
                    "incidents",
                    "look_age",
                    "mail_done",
                    "numbers",
                    "open",
                    "pickup",
                    "remind",
                    "waiting",
                )
            ],
            "schema private USAGE",
        ]
    )

    def can_execute(role: str, function: str) -> str:
        return psql(
            database,
            f"select has_function_privilege('{role}', '{function}', 'EXECUTE')",
        )[0]

    lookups = (
        "private.billing_due_businesses(integer)",
        "private.billing_collect_due(integer)",
        "private.calendar_claims_due(integer, integer, integer)",  # T331
        "private.channel_connection_for_webhook(text, text)",
    )
    for function in lookups:
        assert can_execute(names.worker, function) == "t", function
        assert can_execute(names.api, function) == "f", function
        assert can_execute(names.job, function) == "f", function
    spend = "private.platform_llm_spend(integer, numeric)"
    assert (can_execute(names.worker, spend), can_execute(names.api, spend)) == (
        "t",
        "t",
    )
    for enqueue in (
        "procrastinate.aibos_enqueue_v1(text, jsonb)",
        "procrastinate.aibos_enqueue_v3(text, jsonb, text, integer, integer)",
    ):
        assert (
            can_execute(names.api, enqueue),
            can_execute(names.job, enqueue),
            can_execute(names.worker, enqueue),
        ) == ("t", "t", "f"), enqueue  # a user route enqueues; the worker does as a job
    token = "private.job_channel_token(uuid, uuid, text)"
    assert [can_execute(r, token) for r in (names.job, names.worker, names.api)] == [
        "t",
        "f",
        "f",
    ]
    assert (
        psql(
            database,
            f"select has_table_privilege('{names.job}', "
            "'public.channel_credentials', p) "
            "or has_any_column_privilege("
            f"'{names.job}', 'public.channel_credentials', 'SELECT') "
            "from unnest(array['SELECT', 'INSERT', 'UPDATE', 'DELETE']) p",
        )
        == ["f"] * 4
    )
    assert psql(
        database,
        "select count(*) from pg_policies where tablename = 'channel_credentials' "
        f"and roles::text like '%{names.job}%'",
    ) == ["0"]
    assert psql(
        database,
        "select prosecdef, proconfig::text, pg_get_userbyid(proowner) from pg_proc "
        "where proname = 'job_channel_token'",
    ) == ['t|{"search_path=\\"\\""}|postgres']


# --- the window gate (t043_state) -----------------------------------------------------

BEFORE_T043_SUFFIXES = (
    "_worker_login.sql",
    "_worker_login_grants.sql",
    "_proposals_job_policy.sql",
)


@pytest.fixture(scope="module")
def before_db(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """The migrations without T043's three files and without every file that names the
    job role (no pinned role file, so no mode and no real role involved): a database as
    it was before T043 and before T047, for the gate's `absent` answer."""
    directory = tmp_path_factory.mktemp("migrations_without_t043")
    from tests.integration.test_job_role import T047_SUFFIXES, T206_SUFFIXES

    for path in MIGRATIONS.glob("*.sql"):
        if not path.name.endswith(T047_SUFFIXES + T206_SUFFIXES + BEFORE_T043_SUFFIXES):
            shutil.copy(path, directory / path.name)
    with fixture.throwaway_database("t043b_", directory) as name:
        yield name


NOWHERE = RoleNames(
    "t043_nowhere_a", "t043_nowhere_w", "t043_nowhere_j", "t043_nowhere_q"
)


def test_the_window_gate_knows_applied_absent_and_partly_applied(
    build: tuple[str, JobPrincipal], before_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Applied and absent are the two answers; anything else fails the test (it never
    skips); `require_t043` skips before the window and fails under the flags, with the
    T043 text. A role is cluster-wide, so the older database is asked about names that
    exist nowhere."""
    database, principal = build
    names = principal.names
    assert window.t043_state(database, names) == "applied"
    assert window.t043_state(before_db, NOWHERE) == "absent"
    for flag in ("CI", "REQUIRE_WORKER_LOGIN"):
        monkeypatch.delenv(flag, raising=False)
    window.require_t043(database, names)  # applied: returns
    with pytest.raises(pytest.skip.Exception) as skipped:
        window.require_t043(before_db, NOWHERE)
    assert window.T043_ABSENT in str(skipped.value)
    for key, value in (("REQUIRE_WORKER_LOGIN", "1"), ("CI", "true")):
        with monkeypatch.context() as scoped:
            scoped.setenv(key, value)
            with pytest.raises(pytest.fail.Exception) as failed:
                window.require_t043(before_db, NOWHERE)
            assert window.T043_ABSENT in str(failed.value)
    # one of the four there and the others not: the test fails, never skips
    psql(
        before_db,
        "create function private.job_channel_token(uuid, uuid, text) returns int "
        "language sql as 'select 1'",
    )
    try:
        with pytest.raises(pytest.fail.Exception, match="partly applied"):
            window.t043_state(before_db, NOWHERE)
        with pytest.raises(pytest.fail.Exception, match="partly applied"):
            window.require_t043(before_db, NOWHERE)
    finally:
        psql(before_db, "drop function private.job_channel_token(uuid, uuid, text)")
    assert window.t043_state(before_db, NOWHERE) == "absent"
    # the objects there but the role names not (a cluster whose roles are another's):
    with pytest.raises(pytest.fail.Exception, match="partly applied"):
        window.t043_state(database, NOWHERE)
    # and the memberships alone: the API login still holding the job role is partly
    # applied too (a role file that did not run its revokes)
    with pytest.raises(pytest.fail.Exception, match="the memberships=f"):
        window.t043_state(database, names._replace(api=names.worker, worker=names.api))


@pytest.mark.parametrize("which", ["job", "queue"])
def test_the_window_gate_fails_while_the_api_login_still_holds_a_role(
    build: tuple[str, JobPrincipal], which: str
) -> None:
    """QA 3: the worker holds both roles, so only the `not member(job|queue, api)` term
    can tell. The API stand-in is granted the role (cluster-wide, but all four are this
    run's own) and the gate must say the memberships are not as designed; revoked again,
    it says applied."""
    database, principal = build
    names = principal.names
    role = names.job if which == "job" else names.queue
    assert window.t043_state(database, names) == "applied"
    try:
        with fixture.cluster_lock():
            fixture.apply_migration(
                "postgres", f"grant {role} to {names.api} with set true;"
            )
        with pytest.raises(pytest.fail.Exception, match="the memberships=f"):
            window.t043_state(database, names)
    finally:
        with fixture.cluster_lock():
            fixture.apply_migration("postgres", f"revoke {role} from {names.api};")
    assert window.t043_state(database, names) == "applied"


def test_the_worker_files_are_applied_in_one_transaction_each_on_a_fresh_database(
    build: tuple[str, JobPrincipal],
) -> None:
    """The build above applied them in order, each in one transaction
    and the fixture checked the cluster snapshot: here only that the three leave the
    database with what each is for."""
    database, _ = build
    assert psql(
        database,
        "select to_regprocedure('private.job_channel_token(uuid, uuid, text)') "
        "is not null",
    ) == ["t"]
    check = psql(
        database,
        "select with_check from pg_policies where policyname = 'proposals_insert_job'",
    )[0]
    listed = set(
        re.findall(r"'(\w+)'::text", check.split("kind = ANY")[1].split("]")[0])
    )
    assert listed == set(KINDS)
    assert "<>" not in check.split("kind = ANY")[0][-5:]  # a list, not a refusal


def test_the_job_policys_kinds_are_the_kinds_a_source_can_name() -> None:
    """Security review S2: the list in the policy file is `sources/verify.py` KINDS, so
    widening one without the other goes red here (the self-check pins the clause)."""
    text = POLICY_FILE.read_text(encoding="utf-8")
    listed = re.search(r"kind in \(([^)]*)\)", fixture.normalize_sql(text))
    assert listed is not None
    assert set(re.findall(r"'(\w+)'", listed[1])) == set(KINDS)
    assert "<> 'configuration'" not in text.replace("\n", " ").split("alter policy")[1]


# --- the real database, after the window ---------------------------------------------


@pytest.fixture
def real() -> str:
    """The shared database, when T043's migrations are applied there: otherwise this
    skips with the T043 text, and fails under CI or REQUIRE_WORKER_LOGIN."""
    database = window.real_database()
    window.require_t043(database)
    return database


def test_real_the_worker_login_and_the_memberships_are_as_in_the_design(
    real: str,
) -> None:
    check_the_design(real, REAL_ROLES)


def test_real_the_api_login_cannot_become_the_job_role_or_the_queue_role(
    real: str,
) -> None:
    principal = JobPrincipal("A", "aibos_job", "aibos_worker", None)
    with login_connection(real, principal, api=True) as connection:
        for role in ("aibos_job", "aibos_queue"):
            for statement in (
                f"set role {role}",
                f"select set_config('role', '{role}', true)",
            ):
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    connection.execute(statement)
                connection.rollback()
