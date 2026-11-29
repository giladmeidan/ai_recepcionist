"""The throwaway-database fixture, shared (T008 built it, T009 reuses it, T052 hardens
it).

A migration is not applied to the shared local database before it is merged
(workflow.md, "An unmerged migration never stays on the shared database"). So a test
suite makes a database `<prefix><unix seconds>_<8 hex>` on the same Postgres cluster,
stubs the part of Supabase's `auth` schema the migrations and the API use (the real
`auth.uid()` and `auth.jwt()` text, read from the shared database), applies every file
in a migrations directory in name order, each in one transaction, and drops the database
at the end. Each caller has its own prefix (`t008_` in `test_businesses.py`, `t009_` in
the tenant-isolation harness) and sweeps only its own stale databases. One machine-wide
lock serves them all.

PREVENT, NOT DETECT (T052, B6). Roles, role memberships, role settings and database
settings are cluster-wide: applying a migration to a second database would change them
for every database, the shared one included. Before this module creates any database it
scans every migration file for such statements (`check_migrations`). A file that holds
one is refused unless its name and SHA-256 are in `CLUSTER_WIDE_PINS`, which today is
the two merged migrations that create the roles. A new migration that must create or
alter a role pins its file on purpose, in the task that adds it. The scanner reads SQL
with comments stripped and string literals kept, so `execute 'create role ...'` counts.
It cannot see a statement built by string concatenation: the snapshot below is the
second net.

THE SNAPSHOT (B7). `cluster_snapshot` reads every role's attributes, every
`pg_auth_members` row (the grantor is never filtered) and every `pg_db_role_setting`
row. Rows are left out only when their role or member matches `EXCLUDED_ROLE`, the names
of the throwaway roles that other tests make and drop (`t0NN...`), so a run beside
another worktree's tests compares only what a migration could have touched.

This module is plain Python plus `psql` through `docker exec` into the db container (the
admin path, as `conftest.py`'s `admin_sql`). No credential is involved.
"""

import contextlib
import fcntl
import hashlib
import re
import secrets
import subprocess
import tempfile
import time
import uuid
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = REPO_ROOT / "supabase/migrations"
STALE_SECONDS = 3600

# Throwaway roles that tests create and drop: `t006_`, `t007_`, `t019_`, `t033r_`,
# `t044_`. The one pattern by which the snapshot leaves a row out, and only by role or
# member.
EXCLUDED_ROLE = re.compile(r"^t[0-9]{3}")

# The two merged migrations that create roles and role memberships, pinned by name and
# SHA-256 (T009 open question 9, answered by T052). A merged migration is never edited,
# so a changed hash means someone did.
CLUSTER_WIDE_PINS: dict[str, str] = {
    "20261128113044_app_role_and_default_privileges.sql": (
        "0d5dec2befbcbcd12cbd9fd6a071d52653777ea5b3b8ddb32c9c6155754c4482"
    ),
    "20261128164213_queue_role.sql": (
        "5c4c2d8e03560b39a32e3bd95e1149385b21991201832a1a0fb31721512d4805"
    ),
}


# --- the admin path to any database of the local cluster --------------------------


def container() -> str:
    config = (REPO_ROOT / "supabase/config.jsonc").read_text(encoding="utf-8")
    project = re.search(r'"project_id"\s*:\s*"([^"]+)"', config)
    assert project is not None
    return f"supabase_db_{project.group(1)}"


def run_psql(
    database: str, sql: str, *, single_transaction: bool = False, strict: bool = True
) -> subprocess.CompletedProcess[str]:
    """`psql -U postgres` in the db container, on `database`; `sql` goes in on stdin.
    `strict` stops at the first error; `single_transaction` wraps the script in one."""
    args = ["docker", "exec", "-i", container()]
    args += ["psql", "-U", "postgres", "-d", database, "-X", "-q", "-At"]
    if strict:
        args += ["-v", "ON_ERROR_STOP=1"]
    else:
        args += ["-v", "VERBOSITY=sqlstate"]
    args += ["-1", "-f", "-"] if single_transaction else ["-f", "-"]
    return subprocess.run(
        args, input=sql, capture_output=True, text=True, timeout=120, check=False
    )


def psql(database: str, sql: str, *, single_transaction: bool = False) -> list[str]:
    result = run_psql(database, sql, single_transaction=single_transaction)
    assert result.returncode == 0, result.stderr
    return result.stdout.splitlines()


def sqlstates(database: str, cases: dict[str, str]) -> dict[str, str | None]:
    """Run each statement on its own; report the SQLSTATE it raised (None: it worked).
    The statements run as `postgres`, so only constraints can refuse them."""
    script = "".join(f"\\warn case:{name}\n{sql};\n" for name, sql in cases.items())
    result = run_psql(database, script, strict=False)
    found: dict[str, str | None] = {}
    current = ""
    for line in result.stderr.splitlines():
        if line.startswith("case:"):
            current = line.removeprefix("case:")
            found[current] = None
        elif (error := re.search(r"ERROR:\s+(\w{5})\b", line)) is not None:
            found[current] = error.group(1)
    assert set(found) == set(cases), result.stderr
    return found


def sql_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


# --- B6: refuse cluster-wide statements before any database is made ------------------


class ClusterWideStatement(Exception):
    """A migration holds a statement that changes the cluster, not one database."""


def strip_sql_comments(sql: str) -> str:
    """`--` and (nested) `/* */` comments removed. String literals ('...', E'...'),
    quoted identifiers and dollar-quoted bodies are copied as they are, comment markers
    inside them included: a dollar-quoted body may be run by `execute`, so a `--` there
    is never trusted to hide text."""
    out: list[str] = []
    i, n = 0, len(sql)
    while i < n:
        char = sql[i]
        if char == "-" and sql.startswith("--", i):
            end = sql.find("\n", i)
            i = n if end == -1 else end
            out.append(" ")
        elif char == "/" and sql.startswith("/*", i):
            depth, i = 1, i + 2
            while i < n and depth:
                if sql.startswith("/*", i):
                    depth, i = depth + 1, i + 2
                elif sql.startswith("*/", i):
                    depth, i = depth - 1, i + 2
                else:
                    i += 1
            out.append(" ")
        elif char in "'\"":
            escaped = (
                char == "'"
                and i > 0
                and sql[i - 1] in "eE"
                and (i < 2 or not (sql[i - 2].isalnum() or sql[i - 2] == "_"))
            )
            j = i + 1
            while j < n:
                if escaped and sql[j] == "\\":
                    j += 2
                elif sql[j] == char:
                    if sql.startswith(char, j + 1):  # a doubled quote
                        j += 2
                    else:
                        break
                else:
                    j += 1
            out.append(sql[i : j + 1])
            i = j + 1
        elif char == "$":
            tag = re.match(r"\$(?:[^\W\d]\w*)?\$", sql[i:])
            end = sql.find(tag.group(0), i + len(tag.group(0))) if tag else -1
            if tag is None or end == -1:
                out.append(char)
                i += 1
            else:
                stop = end + len(tag.group(0))
                out.append(sql[i:stop])
                i = stop
        else:
            out.append(char)
            i += 1
    return "".join(out)


def normalize_sql(sql: str) -> str:
    """Comments stripped, whitespace collapsed to single spaces, lower case."""
    return re.sub(r"\s+", " ", strip_sql_comments(sql)).strip().lower()


# (label, pattern) over `normalize_sql` text.
CLUSTER_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (label, re.compile(pattern))
    for label, pattern in (
        ("role, user or group", r"\b(?:create|alter|drop)\s+(?:role|user|group)\b"),
        ("database", r"\b(?:alter|create|drop)\s+database\b"),
        ("alter system", r"\balter\s+system\b"),
        ("tablespace", r"\btablespace\b"),
        ("reassign owned", r"\breassign\s+owned\b"),
        ("drop owned", r"\bdrop\s+owned\b"),
        ("comment on a role or database", r"\bcomment\s+on\s+(?:role|database)\b"),
        (
            "security label on a role or database",
            r"\bsecurity\s+label\b[^;]*?\bon\s+(?:role|database)\b",
        ),
    )
)
# `grant <role> to <role>` and `revoke <role> from <role>`: a grant or revoke with no
# `on` between the verb and `to` or `from` is a role membership, which is cluster-wide.
MEMBERSHIP_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("role membership (grant)", re.compile(r"\bgrant\b([^;]*?)\bto\b")),
    ("role membership (revoke)", re.compile(r"\brevoke\b([^;]*?)\bfrom\b")),
)
_ON = re.compile(r"\bon\b")


def _snippet(text: str, match: re.Match[str]) -> str:
    """The match and what follows it up to the end of its statement (at most 60
    characters more), so a refusal shows what would have run."""
    tail = text[match.end() : match.end() + 60].split(";")[0]
    return (match.group(0) + tail).strip()


def cluster_wide_matches(sql: str) -> list[str]:
    """What in `sql` changes the cluster: each match as `label: text`."""
    text = normalize_sql(sql)
    found = [
        f"{label}: {_snippet(text, match)}"
        for label, pattern in CLUSTER_PATTERNS
        for match in pattern.finditer(text)
    ]
    for label, pattern in MEMBERSHIP_PATTERNS:
        for match in pattern.finditer(text):
            if not _ON.search(match.group(1)):
                found.append(f"{label}: {_snippet(text, match)}")
    return found


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_migrations(
    migrations_dir: Path, pins: dict[str, str] | None = None
) -> list[Path]:
    """The migration files in name order, or `ClusterWideStatement` if one holds a
    cluster-wide statement and is not pinned by name and SHA-256. Nothing is created."""
    pinned = CLUSTER_WIDE_PINS if pins is None else pins
    files = sorted(migrations_dir.glob("*.sql"))
    problems: list[str] = []
    for path in files:
        matches = cluster_wide_matches(path.read_text(encoding="utf-8"))
        if matches and pinned.get(path.name) != sha256_of(path):
            problems.append(
                f"{path.name}: cluster-wide statement(s) {matches}. If the task must "
                "have it, pin the file by name and SHA-256 in CLUSTER_WIDE_PINS "
                "(tests/support/throwaway_db.py) on purpose."
            )
    if problems:
        raise ClusterWideStatement("\n".join(problems))
    return files


# --- B7: the cluster snapshot --------------------------------------------------------


@dataclass(frozen=True)
class Snapshot:
    text: str
    left_out: int


def keep_row(role: str, member: str | None = None) -> bool:
    """A row is left out only by its role, or by its member: never by its grantor."""
    return not any(
        name is not None and EXCLUDED_ROLE.match(name) for name in (role, member)
    )


def filter_snapshot(
    roles: Iterable[str], members: Iterable[str], settings: Iterable[str]
) -> Snapshot:
    """`psql -At` lines to a snapshot. Fields are `|` separated: a role row starts with
    the role name, a membership row with `role|member|grantor`, a setting row with the
    role."""
    left_out = 0
    kept: dict[str, list[str]] = {"roles": [], "members": [], "settings": []}
    for kind, lines in (("roles", roles), ("members", members), ("settings", settings)):
        for line in lines:
            fields = line.split("|")
            member = fields[1] if kind == "members" else None
            if keep_row(fields[0], member):
                kept[kind].append(line)
            else:
                left_out += 1
    text = "\n".join([*kept["roles"], "--", *kept["members"], "--", *kept["settings"]])
    return Snapshot(text, left_out)


def cluster_snapshot() -> Snapshot:
    roles = psql(
        "postgres",
        "select r.rolname, r.rolsuper, r.rolinherit, r.rolcreaterole, r.rolcreatedb, "
        "r.rolcanlogin, r.rolreplication, r.rolbypassrls, r.rolconnlimit, "
        "r.rolvaliduntil, r.rolconfig from pg_roles r order by 1",
    )
    members = psql(
        "postgres",
        "select r.rolname, m.rolname, g.rolname, a.admin_option, a.inherit_option, "
        "a.set_option from pg_auth_members a "
        "join pg_roles r on r.oid = a.roleid join pg_roles m on m.oid = a.member "
        "join pg_roles g on g.oid = a.grantor order by 1, 2, 3",
    )
    settings = psql(
        "postgres",
        "select coalesce(r.rolname, '*'), coalesce(d.datname, '*'), s.setconfig "
        "from pg_db_role_setting s left join pg_roles r on r.oid = s.setrole "
        "left join pg_database d on d.oid = s.setdatabase order by 1, 2",
    )
    return filter_snapshot(roles, members, settings)


def database_names() -> list[str]:
    return psql("postgres", "select datname from pg_database order by 1")


# --- stubs, sweep, lock, apply -----------------------------------------------------


def stub_auth_sql() -> str:
    """The part of Supabase's `auth` schema the migrations and the API use: users table
    (ids only), and the two helper functions with the real definitions."""
    definitions = "\n".join(
        "\n".join(
            psql("postgres", f"select pg_get_functiondef('auth.{name}'::regproc)")
        )
        + ";"
        for name in ("uid", "jwt")
    )
    return (
        "create schema auth;\n"
        "create table auth.users (id uuid primary key);\n"
        f"{definitions}\n"
        "grant usage on schema auth to authenticated;\n"
        "grant execute on function auth.uid(), auth.jwt() to authenticated;\n"
    )


def name_pattern(prefix: str) -> re.Pattern[str]:
    return re.compile(rf"^{re.escape(prefix)}(\d+)_[0-9a-f]{{8}}$")


def sweep_stale_databases(prefix: str) -> None:
    """Drop `<prefix>*` databases whose embedded time is over an hour old (killed run).
    Only this prefix: another suite's databases are never touched."""
    pattern = name_pattern(prefix)
    like = prefix.replace("\\", "\\\\").replace("_", "\\_").replace("%", "\\%") + "%"
    for name in psql(
        "postgres", f"select datname from pg_database where datname like '{like}'"
    ):
        found = pattern.match(name)
        if found and time.time() - int(found.group(1)) > STALE_SECONDS:
            psql("postgres", f'drop database if exists "{name}" with (force)')


@contextlib.contextmanager
def cluster_lock() -> Iterator[None]:
    """One run at a time applies the migrations. Two runs on the same machine would
    otherwise update the same role rows together ("tuple concurrently updated"), because
    the earlier migrations hold cluster-wide statements (roles, memberships). One lock
    for every prefix. The file name is T008's, so a checkout that still has the old
    fixture waits on the same lock."""
    path = Path(tempfile.gettempdir()) / "aibos-t008-migrations.lock"
    with path.open("w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def apply_migration(database: str, sql: str) -> None:
    """One file in one transaction. A migration is re-runnable, so a clash with another
    process that changes the same role row (another worktree's tests make and drop
    roles) is retried instead of failing the run."""
    for attempt in range(5):
        result = run_psql(database, sql, single_transaction=True)
        if result.returncode == 0:
            return
        if "tuple concurrently updated" not in result.stderr or attempt == 4:
            raise AssertionError(result.stderr)
        time.sleep(0.5)


@contextlib.contextmanager
def throwaway_database(
    prefix: str,
    migrations_dir: Path = MIGRATIONS,
    auth_user_ids: Iterable[uuid.UUID] = (),
) -> Iterator[str]:
    """A fresh database `<prefix><seconds>_<8 hex>` with every migration of
    `migrations_dir` applied, dropped at the end. The migrations are scanned first
    (`check_migrations`): a cluster-wide statement that is not pinned raises before
    `create database`. The cluster snapshot must be the same before and after."""
    files = check_migrations(migrations_dir)
    sweep_stale_databases(prefix)
    name = f"{prefix}{int(time.time())}_{secrets.token_hex(4)}"
    assert name_pattern(prefix).match(name)
    try:
        with cluster_lock():
            before = cluster_snapshot()
            print(
                f"cluster snapshot: {before.left_out} row(s) left out "
                f"(roles matching {EXCLUDED_ROLE.pattern})"
            )
            psql("postgres", f'create database "{name}"')
            psql(name, stub_auth_sql(), single_transaction=True)
            for path in files:
                apply_migration(name, path.read_text(encoding="utf-8"))
            users = ", ".join(f"('{user}')" for user in auth_user_ids)
            if users:
                psql(name, f"insert into auth.users (id) values {users}")
            # Roles and memberships are cluster-wide: applying the earlier migrations to
            # a second database must have changed none of them.
            assert cluster_snapshot().text == before.text
        yield name
    finally:
        psql("postgres", f'drop database if exists "{name}" with (force)')
        assert (
            psql("postgres", f"select 1 from pg_database where datname = '{name}'")
            == []
        )
