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

PREVENT, NOT DETECT (T052, B6). Roles, role memberships, role and database settings,
database ACLs, parameter ACLs, tablespaces, subscriptions and replication slots are
cluster-wide: applying a migration to a second database would change them for every
database, the shared one included. Before this module creates any database it scans
every migration file for such statements (`check_migrations`). A file that holds one is
refused unless its name and SHA-256 are in `CLUSTER_WIDE_PINS`, which today is the two
merged migrations that create the roles. A new migration that must create or alter a
role pins its file on purpose, in the task that adds it. The scanner reads SQL with
comments stripped and string literals kept, so `execute 'create role ...'` counts, and
it refuses a psql backslash command (`\\connect` would run the rest of the file on
another database). The file is read once: the text that was scanned and hashed is the
text that is applied. KNOWN LIMIT: it cannot see SQL built at run time (concatenation,
`format()`, `chr()`, escape strings such as `E'\\x63reate role x'`, a quoted identifier
that contains the word `on`). The snapshot below is the second net, and it does not see
what it does not read.

THE SNAPSHOT (B7). `cluster_snapshot` reads every role's attributes, every
`pg_auth_members` row (the grantor is never filtered), every `pg_db_role_setting` row,
and the other shared catalogs: `pg_database` (owner, ACL, connection settings),
`pg_parameter_acl`, `pg_shdescription`, `pg_shseclabel` and `pg_tablespace`. Setting
values are compared by md5, so a failed comparison never prints a value (an unhardened
stack holds `app.settings.jwt_secret` there). Rows are left out only by `EXCLUDED_ROLE`,
the names of the throwaway roles and databases that other tests make and drop
(`t0NN...`): a role row by its role, a membership row by its MEMBER only (a membership
INTO a real role stays visible; the implicit creator row of a throwaway role is the one
exception), a setting, database or comment row by its name. The grantor is never
filtered.

THE JOB ROLE, MODES A AND B (T047). The role file that creates `aibos_job` is pinned,
and its role is in `PINNED_ROLES`. An unmerged role must never reach the shared cluster
(workflow.md: "An unmerged migration never stays on the shared database"), so before it
creates a database the fixture asks whether the pinned roles exist on the cluster:

- MODE A, they exist (CI's fresh stack; the shared stack after the merge window): every
  file is applied as written, the pinned one as a no-op, and the job principal is
  `aibos_job`, logged in as `aibos_api`.
- MODE B, they are absent (any checkout before the window): the pinned role file is LEFT
  OUT of the migrations, with one printed line naming it. The fixture makes two
  throwaway roles instead, `t047j_<hex>` (the job role, made by running the role file's
  own text with `aibos_job` -> `t047j_<hex>` and `aibos_api` -> `t047l_<hex>`) and
  `t047l_<hex>` (a LOGIN with a random password that plays `aibos_api` for jobs),
  applies every later file with `\baibos_job\b` -> `t047j_<hex>`, and drops both roles
  after the database. The scanner and the pin see the original bytes: the only change
  is that word substitution. The renamed role text runs INSIDE the new throwaway
  database, never in the shared `postgres` one (roles are cluster-wide, so any database
  serves): if a pinned role file ever did more than make roles, the rest dies with the
  database. The login's password is set in a call of its own whose failure text is
  redacted.
- Under `CI` or `REQUIRE_JOB_ROLE`, mode B is REFUSED (`JobRoleAbsent`) before `create
  database`, and nothing is created: a window or a CI run that lacks the role must fail,
  not quietly test a stand-in.

CLEANUP KEYS ON OWN NAMES ONLY. No test, fixture or agent drops a role, database or
object it did not make in its own run: the two mode-B roles carry the run's own random
tag and are dropped by it, and nothing here sweeps `t047` roles by age or pattern (a run
that is killed leaves its two roles; see `docs/process/testing.md` for the manual step).
Another session's live run owns every other `t047` name.

`throwaway_database_with_principal` yields the database name and the `JobPrincipal`
(mode, job role, login, password); `throwaway_database` is the same build and yields the
name only. The two `t047` throwaway roles match `EXCLUDED_ROLE`, so the before/after
snapshot is equal in both modes.

The admin path has two roads (T239). `psql(database, sql)` sends the script over a
libpq connection as `postgres`, kept open per database for the session, to the host and
port of `DATABASE_URL`, with the local CLI's public default password (`postgres`, not a
per-machine secret: `docs/runbooks/local-stack.md`). It prints what
`psql -X -q -At -f -` printed, statement by statement (see `psql`). `run_psql` is
`psql` through `docker exec` into the db container, for what needs psql itself: `-1`
(`apply_migration`, the stubs), `\\warn` (`sqlstates`), and a script the cutter
refuses.
"""

import atexit
import contextlib
import datetime
import fcntl
import hashlib
import os
import re
import secrets
import select
import subprocess
import tempfile
import threading
import time
import uuid
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NamedTuple

from tests.support.stack import MAIN, chosen, db_container

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = REPO_ROOT / "supabase/migrations"
STALE_SECONDS = 3600
# One lock a cluster: the second stack (T391) has roles of its own, so a run there does
# not wait for one on the main stack, whose name stays T008's.
_OTHER = "" if chosen() == MAIN else f"-{chosen()}"
LOCK_PATH = Path(tempfile.gettempdir()) / f"aibos-t008-migrations{_OTHER}.lock"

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
    # T047: the role `aibos_job` and its membership in `aibos_api`. Pinned on purpose;
    # any later edit of the file, review fixes included, needs a new hash here.
    "20261201144440_job_role.sql": (
        "b2b3a29b56524b46e2f18a376205c7069e9340ca4db61925907bb5d308c399ce"
    ),
    # T043: the role `aibos_worker`, its two memberships, and the API login's loss of
    # its two. Pinned on purpose, like the T047 file.
    "20261218100000_worker_login.sql": (
        "4493ab1b8bbabcfd0447d5e65e1036274df46b2e0754a6f6c035ecf2e21ae2af"
    ),
}

# The pinned role files whose roles an unmerged checkout must not create on the shared
# cluster: file name -> the roles it creates. The fixture applies such a file only where
# its roles already exist (mode A); otherwise it leaves it out and stands in throwaway
# roles (mode B, refused under CI or REQUIRE_JOB_ROLE). The two merged role migrations
# are not here: their roles exist on every cluster the tests run on.
PINNED_ROLES: dict[str, tuple[str, ...]] = {
    "20261201144440_job_role.sql": ("aibos_job",),
    "20261218100000_worker_login.sql": ("aibos_worker",),
}

JOB_ROLE = "aibos_job"
JOB_LOGIN = "aibos_api"
WORKER_LOGIN_FILE = "20261218100000_worker_login.sql"
# T043: the two older role files that GRANT `aibos_api` the right to become the job role
# and the queue role. Once the worker login's file has run on a cluster (the real roles
# exist: mode A) they must not run again as written: they would give the API login both
# back (cluster-wide, a moment before the worker file takes them away again), and their
# member checks refuse a role the worker is a member of. The fixture leaves them out in
# mode A; in mode B they run renamed, on stand-ins, like every other file.
SUPERSEDED_ROLE_FILES = frozenset(
    {"20261128164213_queue_role.sql", "20261201144440_job_role.sql"}
)
WORKER_LOGIN = "aibos_worker"
QUEUE_ROLE = "aibos_queue"


class RoleNames(NamedTuple):
    """The four roles of the worker-login design under the names they have on one
    database: the real ones, or (mode B, T043) the run's four stand-ins."""

    api: str = JOB_LOGIN
    worker: str = WORKER_LOGIN
    job: str = JOB_ROLE
    queue: str = QUEUE_ROLE

    def canonical(self) -> dict[str, str]:
        """The real name of each role, by the name it has here."""
        return {
            self.api: JOB_LOGIN,
            self.worker: WORKER_LOGIN,
            self.job: JOB_ROLE,
            self.queue: QUEUE_ROLE,
        }


# T043 mode B: one stand-in per role, each tagged with the run's own random tag. The tag
# prefixes match `EXCLUDED_ROLE`, so the before/after cluster snapshot is equal.
STAND_IN_PREFIXES = RoleNames("t043a_", "t043w_", "t043j_", "t043q_")
# A mode-B login stops working this long after its run began (security review S5): the
# API stand-in may become `authenticated` in the shared `postgres` database, so a run
# killed before its cleanup must not leave it for good. The next run sweeps the expired.
STAND_IN_LOGIN_SECONDS = 3600


# --- the admin path to any database of the local cluster --------------------------


def container() -> str:
    return db_container()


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
    """The lines `psql -X -q -At -v ON_ERROR_STOP=1 -f -` prints for `sql` on
    `database`, as `postgres`; an error raises `AssertionError` with the server's
    message and SQLSTATE.

    Without `single_transaction` it runs over a kept connection (T239), as psql does:
    the script is cut into statements where psql cuts it (`split_statements`), each is
    sent on its own in autocommit, so each is its own transaction (or part of the
    script's own `begin` ... `commit`), and the first error stops the rest. After the
    call any open transaction is rolled back and `discard all` resets the session
    (role, settings, temp tables, locks). A custom setting (`set a.b`, or
    `set_config('a.b', ...)`) would survive that as `''` where a new session reads
    NULL, so a script that holds a `set`/`reset` statement or `set_config` closes its
    connection instead (the merged migrations hold neither; a function a test defines
    that calls `set_config` is the one case this does not see). With
    `single_transaction` (`-1`) it is psql in the
    container (`run_psql`)."""
    if single_transaction:
        result = run_psql(database, sql, single_transaction=True)
        assert result.returncode == 0, result.stderr
        return result.stdout.splitlines()
    statements = split_statements(sql)
    if any(_DROP_DATABASE.search(normalize_sql(s)) for s in statements):
        # `drop database` refuses while a session is open on it (and `with (force)`
        # would kill a kept one): no idle connection of this process stays open.
        close_connections()
    keep = not any(_SETS_STATE.search(normalize_sql(s)) for s in statements)
    with _connection(database, keep=keep) as connection:
        out: list[str] = []
        for statement in statements:
            out += _send(connection, statement)
        return "".join(out).splitlines()


# --- T239: the kept connections behind `psql` ----------------------------------------

ADMIN_USER = "postgres"
ADMIN_PASSWORD = "postgres"  # the Supabase CLI's public default, not a secret
_DROP_DATABASE = re.compile(r"\bdrop\s+database\b")
_SETS_STATE = re.compile(r"^\s*(?:set|reset)\b|\bset_config\b")
_COPY = re.compile(r"^\s*copy\b")
LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
TIMEOUT_SECONDS = 120  # as `run_psql`
# libpq sends these from the environment as startup settings, whatever the conninfo
# says (`PGOPTIONS` is overridden by `options`, these are not). `docker exec psql` never
# saw the shell's environment, so the connection must not either.
_LIBPQ_ENV_SETTINGS = ("PGTZ", "PGDATESTYLE", "PGGEQO", "PGSERVICE", "PGSERVICEFILE")
_env_lock = threading.Lock()
_idle: dict[str, list[Any]] = {}
_idle_lock = threading.Lock()


def split_statements(sql: str) -> list[str]:
    """`sql` cut into the statements psql would send one by one: at each `;` outside
    strings, quoted identifiers, dollar quotes, comments and parentheses. A part with
    only whitespace and comments is dropped (psql sends nothing for it, or the server
    answers it with nothing). A psql backslash command or a `begin atomic` body (psql
    follows its `end`) raises `ValueError`: such a script goes through `run_psql`."""
    statements: list[str] = []
    current: list[str] = []
    has_code = False
    depth = 0
    for kind, text in _segments(sql):
        if kind != "code":
            current.append(text)
            has_code = has_code or kind == "string"
            continue
        if "\\" in text:
            raise ValueError(
                "a psql backslash command cannot go over the connection; use run_psql"
            )
        start = 0
        for i, char in enumerate(text):
            if char == "(":
                depth += 1
            elif char == ")":
                depth = max(depth - 1, 0)
            elif char == ";" and depth == 0:
                current.append(text[start : i + 1])
                has_code = has_code or bool(text[start:i].strip())
                if has_code:
                    statements.append("".join(current))
                current, has_code, start = [], False, i + 1
        current.append(text[start:])
        has_code = has_code or bool(text[start:].strip())
    if has_code:
        statements.append("".join(current))
    for statement in statements:
        if _COPY.search(normalize_sql(statement)):
            raise ValueError("COPY cannot go over the connection; use run_psql")
        if re.search(r"\bbegin\s+atomic\b", normalize_sql(statement)):
            raise ValueError(
                "psql cuts a `begin atomic` body at its `end`, not here; use run_psql"
            )
    return statements


def _connect(database: str) -> Any:
    from aibos_api.core.settings import load_settings  # lazy, as `login_connection`
    from psycopg import conninfo, pq

    url = load_settings().engine_url
    if url.host not in LOCAL_HOSTS:
        raise AssertionError(
            f"the admin connection goes only to the local stack, not to {url.host!r}"
        )
    info = conninfo.make_conninfo(
        host=url.host,
        port=url.port,
        user=ADMIN_USER,
        password=ADMIN_PASSWORD,
        dbname=database,
        connect_timeout=5,
        client_encoding="UTF8",
        application_name="aibos-tests-admin",
        options="",  # not the shell's PGOPTIONS
    )
    with _env_lock:
        saved = {k: os.environ.pop(k) for k in _LIBPQ_ENV_SETTINGS if k in os.environ}
        try:
            connection = pq.PGconn.connect(info.encode())
        finally:
            os.environ.update(saved)
    if connection.status != pq.ConnStatus.OK:
        message = connection.get_error_message()
        connection.finish()
        raise AssertionError(f"could not connect to {database} as postgres: {message}")
    try:
        identity = _send(connection, _IDENTITY)
    except AssertionError:
        connection.finish()
        raise
    if identity != ["postgres|postgres|0\n"]:
        connection.finish()
        raise AssertionError(
            "the admin connection must run as postgres with no setting from the client "
            f"(user|session user|settings from the client): {identity}"
        )
    return connection


# Who the connection is, and how many settings came from the client beyond the two the
# conninfo names (`PGTZ`, a role in `options`, ... would show here).
_IDENTITY = (
    "select current_user, session_user, (select count(*) from pg_catalog.pg_settings "
    "where source = 'client' and name not in ('client_encoding', 'application_name'))"
)


def _usable(connection: Any) -> bool:
    """An idle kept connection still works: the server did not end it (a dropped
    database, a terminated backend, a restart) while it waited. One empty query, a
    round trip of well under a millisecond."""
    import psycopg
    from psycopg import pq

    if connection.status != pq.ConnStatus.OK:
        return False
    try:
        _send(connection, "")
    except (AssertionError, psycopg.Error):
        return False
    return bool(
        connection.status == pq.ConnStatus.OK
        and connection.transaction_status == pq.TransactionStatus.IDLE
    )


@contextlib.contextmanager
def _connection(database: str, *, keep: bool = True) -> Iterator[Any]:
    """An idle kept connection to `database`, or a new one; one caller at a time, so
    two threads never share one. It goes back reset, or is closed (always, when not
    `keep`)."""
    import psycopg
    from psycopg import pq

    connection = None
    while connection is None:
        with _idle_lock:
            pool = _idle.get(database)
            candidate = pool.pop() if pool else None
        if candidate is None:
            break
        if _usable(candidate):  # pinged outside the lock: a slow one blocks no other
            connection = candidate
        else:
            candidate.finish()
    if connection is None:
        connection = _connect(database)
    try:
        yield connection
    finally:
        kept = False
        if keep and connection.status == pq.ConnStatus.OK:
            try:
                if connection.transaction_status != pq.TransactionStatus.IDLE:
                    _send(connection, "rollback")
                _send(connection, "discard all")
                kept = connection.transaction_status == pq.TransactionStatus.IDLE
            except (AssertionError, psycopg.Error):
                kept = False
        if kept:
            with _idle_lock:
                _idle.setdefault(database, []).append(connection)
        else:
            connection.finish()


def close_connections() -> None:
    """Close every idle kept connection (a `drop database` is coming, or the session
    ends). A connection in use by another thread is left to that call."""
    with _idle_lock:
        pools = list(_idle.values())
        _idle.clear()
    for pool in pools:
        for connection in pool:
            connection.finish()


atexit.register(close_connections)


def _text(value: bytes | None) -> str:
    return "" if value is None else value.decode("utf-8")


def _send(connection: Any, statement: str) -> list[str]:
    """One statement, its rows as psql `-At` prints them: one line per row, fields
    joined by `|`, NULL as empty, each line ending in a newline."""
    from psycopg import pq

    connection.send_query(statement.encode("utf-8"))
    lines: list[str] = []
    error: str | None = None
    while (result := _next_result(connection)) is not None:
        status = result.status
        if status == pq.ExecStatus.TUPLES_OK:
            for row in range(result.ntuples):
                fields = (result.get_value(row, col) for col in range(result.nfields))
                lines.append("|".join(_text(f) for f in fields) + "\n")
        elif status == pq.ExecStatus.FATAL_ERROR:
            error = error or _error_text(result, connection)
        elif status in (pq.ExecStatus.COPY_OUT, pq.ExecStatus.COPY_IN):
            # `split_statements` refuses COPY; one reached anyway (inside a rule?) would
            # wait for data forever, so the connection is given up.
            connection.finish()
            raise AssertionError("COPY cannot go over the connection; use run_psql")
    if error is None and connection.status != pq.ConnStatus.OK:
        error = _text(connection.get_error_message()) or "the connection was lost"
    if error is not None:
        raise AssertionError(error)
    return lines


def _next_result(connection: Any) -> Any:
    """`get_result`, waiting in `select` (which lets other threads run) instead of in
    libpq (which would hold the GIL for as long as the statement takes)."""
    deadline = time.monotonic() + TIMEOUT_SECONDS
    while connection.is_busy():
        left = deadline - time.monotonic()
        ready, _, _ = select.select([connection.socket], [], [], max(left, 0))
        if not ready:
            connection.get_cancel().cancel()
            connection.finish()
            raise AssertionError(
                f"no answer in {TIMEOUT_SECONDS} s; the call was cancelled"
            )
        connection.consume_input()
    return connection.get_result()


def _error_text(result: Any, connection: Any) -> str:
    """The server's error as psql prints it at default verbosity, plus the SQLSTATE."""
    from psycopg import pq

    field = pq.DiagnosticField
    if result.error_field(field.MESSAGE_PRIMARY) is None:  # libpq's own: a lost link
        return _text(result.error_message or connection.get_error_message())
    severity = _text(result.error_field(field.SEVERITY))
    parts = [f"{severity}:  {_text(result.error_field(field.MESSAGE_PRIMARY))}"]
    for label, code in (
        ("DETAIL", field.MESSAGE_DETAIL),
        ("HINT", field.MESSAGE_HINT),
        ("CONTEXT", field.CONTEXT),
    ):
        if (value := result.error_field(code)) is not None:
            parts.append(f"{label}:  {_text(value)}")
    parts.append(f"SQLSTATE: {_text(result.error_field(field.SQLSTATE))}")
    return "\n".join(parts)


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


def _segments(sql: str) -> list[tuple[str, str]]:
    """`sql` cut into `(kind, text)`: `code`, `comment` (`--` and nested `/* */`) and
    `string` (single-quoted, E'...' with backslash escapes, double-quoted identifiers,
    dollar-quoted bodies). Together they are the whole text, in order."""
    out: list[tuple[str, str]] = []
    code: list[str] = []

    def emit(kind: str, text: str) -> None:
        if code:
            out.append(("code", "".join(code)))
            code.clear()
        out.append((kind, text))

    i, n = 0, len(sql)
    while i < n:
        char = sql[i]
        if char == "-" and sql.startswith("--", i):
            end = sql.find("\n", i)
            end = n if end == -1 else end
            emit("comment", sql[i:end])
            i = end
        elif char == "/" and sql.startswith("/*", i):
            start, depth, i = i, 1, i + 2
            while i < n and depth:
                if sql.startswith("/*", i):
                    depth, i = depth + 1, i + 2
                elif sql.startswith("*/", i):
                    depth, i = depth - 1, i + 2
                else:
                    i += 1
            emit("comment", sql[start:i])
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
            emit("string", sql[i : j + 1])
            i = j + 1
        elif char == "$":
            tag = re.match(r"\$(?:[^\W\d]\w*)?\$", sql[i:])
            end = sql.find(tag.group(0), i + len(tag.group(0))) if tag else -1
            if tag is None or end == -1:
                code.append(char)
                i += 1
            else:
                stop = end + len(tag.group(0))
                emit("string", sql[i:stop])
                i = stop
        else:
            code.append(char)
            i += 1
    if code:
        out.append(("code", "".join(code)))
    return out


def strip_sql_comments(sql: str) -> str:
    """`--` and (nested) `/* */` comments removed. String literals, quoted identifiers
    and dollar-quoted bodies are copied as they are, comment markers inside them
    included: a dollar-quoted body may be run by `execute`, so a `--` there is never
    trusted to hide text."""
    return "".join(" " if kind == "comment" else text for kind, text in _segments(sql))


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
        # `pg_database`, `pg_parameter_acl` and `pg_tablespace` are shared catalogs: a
        # grant on a database or a parameter changes it for every database.
        (
            "grant or revoke on a database, parameter or tablespace",
            r"\b(?:grant|revoke)\b[^;]*?\bon\s+(?:database|parameter|tablespace)\b",
        ),
        ("subscription", r"\b(?:create|alter|drop)\s+subscription\b"),
        ("replication slot", r"\bpg_(?:create_\w*|drop_)replication_slot\b"),
    )
)
# `grant <role> to <role>` and `revoke <role> from <role>`: a grant or revoke with no
# `on` between the verb and `to` or `from` is a role membership, which is cluster-wide.
MEMBERSHIP_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("role membership (grant)", re.compile(r"\bgrant\b([^;]*?)\bto\b")),
    ("role membership (revoke)", re.compile(r"\brevoke\b([^;]*?)\bfrom\b")),
)
_ON = re.compile(r"\bon\b")
_META_COMMAND = re.compile(r"\\\S*")


def _snippet(text: str, match: re.Match[str]) -> str:
    """The match and what follows it up to the end of its statement (at most 60
    characters more), so a refusal shows what would have run."""
    tail = text[match.end() : match.end() + 60].split(";")[0]
    return (match.group(0) + tail).strip()


def cluster_wide_matches(sql: str) -> list[str]:
    """What in `sql` changes the cluster, or escapes it: each match as `label: text`.
    A psql backslash command outside a string, identifier, dollar body or comment is one
    (the fixture applies files with psql, which runs it; the real CLI would not)."""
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
    for kind, segment in _segments(sql):
        if kind == "code":
            found += [
                f"psql meta-command: {match.group(0)[:40]}"
                for match in _META_COMMAND.finditer(segment)
            ]
    return found


class Migration(NamedTuple):
    """One migration file as it was read, once: the text that was scanned and hashed is
    the text that is applied."""

    path: Path
    sql: str


def check_migrations(
    migrations_dir: Path, pins: dict[str, str] | None = None
) -> list[Migration]:
    """The migration files in name order, or `ClusterWideStatement` if one holds a
    cluster-wide statement and is not pinned by name and SHA-256. Nothing is created."""
    pinned = CLUSTER_WIDE_PINS if pins is None else pins
    found: list[Migration] = []
    problems: list[str] = []
    for path in sorted(migrations_dir.glob("*.sql")):
        data = path.read_bytes()  # one read: the hash and the scan see the same bytes
        sql = data.decode("utf-8")
        matches = cluster_wide_matches(sql)
        if matches and pinned.get(path.name) != hashlib.sha256(data).hexdigest():
            problems.append(
                f"{path.name}: cluster-wide statement(s) {matches}. If the task must "
                "have it, pin the file by name and SHA-256 in CLUSTER_WIDE_PINS "
                "(tests/support/throwaway_db.py) on purpose."
            )
        found.append(Migration(path, sql))
    if problems:
        raise ClusterWideStatement("\n".join(problems))
    return found


# --- B7: the cluster snapshot --------------------------------------------------------


@dataclass(frozen=True)
class Snapshot:
    text: str
    left_out: int


NEVER = re.compile(r"(?!)")  # matches nothing: an unfiltered snapshot
MEMBERS = "members"


def keep_row(name: str, exclude: re.Pattern[str] = EXCLUDED_ROLE) -> bool:
    """A row is left out only by the name it is about: its role, its member (for a
    membership), its database. Never by its grantor."""
    return not exclude.match(name)


def filter_snapshot(
    sections: Mapping[str, Iterable[str]], exclude: re.Pattern[str] = EXCLUDED_ROLE
) -> Snapshot:
    """`psql -At` lines to a snapshot. Fields are `|` separated. The first field names
    what a row is about (a role, a setting's role, a database, a parameter). A
    membership row is `role|member|grantor|...`: it is left out when its MEMBER is a
    throwaway role, or when it is the implicit row PostgreSQL adds for the creator of a
    throwaway role (that role, with `postgres` as the member). A membership INTO a real
    role stays, whoever the throwaway role is, and the grantor is never looked at."""
    left_out = 0
    parts: list[str] = []
    for kind, lines in sections.items():
        kept: list[str] = []
        for line in lines:
            fields = line.split("|")
            if kind == MEMBERS:
                hidden = not keep_row(fields[1], exclude) or (
                    not keep_row(fields[0], exclude) and fields[1] == "postgres"
                )
            else:
                hidden = not keep_row(fields[0], exclude)
            if hidden:
                left_out += 1
            else:
                kept.append(line)
        parts.append(f"-- {kind}\n" + "\n".join(kept))
    return Snapshot("\n".join(parts), left_out)


# What a setting list is: its names, and an md5 of the values. A comparison that fails
# prints the names and a hash, never `app.settings.jwt_secret`'s value.
def _settings_sql(column: str) -> str:
    return (
        f"coalesce((select string_agg(split_part(c, '=', 1), ',' order by c) "
        f"from unnest({column}) c), ''), md5({column}::text)"
    )


def _about_sql(alias: str) -> str:
    """The name of the shared object a `pg_shdescription` or `pg_shseclabel` row is
    about, so the exclusion can see a throwaway role or database."""
    return (
        f"coalesce(r.rolname, d.datname, t.spcname, {alias}.objoid::text), "
        f"{alias}.classoid::regclass"
    )


def _about_joins(alias: str) -> str:
    return (
        f"left join pg_roles r on {alias}.classoid = 'pg_authid'::regclass "
        f"and r.oid = {alias}.objoid "
        f"left join pg_database d on {alias}.classoid = 'pg_database'::regclass "
        f"and d.oid = {alias}.objoid "
        f"left join pg_tablespace t on {alias}.classoid = 'pg_tablespace'::regclass "
        f"and t.oid = {alias}.objoid"
    )


SNAPSHOT_QUERIES: dict[str, str] = {
    "roles": (
        "select r.rolname, r.rolsuper, r.rolinherit, r.rolcreaterole, r.rolcreatedb, "
        "r.rolcanlogin, r.rolreplication, r.rolbypassrls, r.rolconnlimit, "
        f"r.rolvaliduntil, {_settings_sql('r.rolconfig')} from pg_roles r order by 1"
    ),
    MEMBERS: (
        "select r.rolname, m.rolname, g.rolname, a.admin_option, a.inherit_option, "
        "a.set_option from pg_auth_members a "
        "join pg_roles r on r.oid = a.roleid join pg_roles m on m.oid = a.member "
        "join pg_roles g on g.oid = a.grantor order by 1, 2, 3"
    ),
    "settings": (
        "select coalesce(r.rolname, '*'), coalesce(d.datname, '*'), "
        f"{_settings_sql('s.setconfig')} "
        "from pg_db_role_setting s left join pg_roles r on r.oid = s.setrole "
        "left join pg_database d on d.oid = s.setdatabase order by 1, 2"
    ),
    "databases": (
        "select d.datname, d.datdba::regrole, d.datacl, d.datallowconn, "
        "d.datconnlimit, d.datistemplate from pg_database d order by 1"
    ),
    "parameters": "select parname, paracl from pg_parameter_acl order by 1",
    "descriptions": (
        f"select {_about_sql('s')}, md5(s.description) from pg_shdescription s "
        f"{_about_joins('s')} order by 1, 2"
    ),
    "labels": (
        f"select {_about_sql('s')}, s.provider, md5(s.label) from pg_shseclabel s "
        f"{_about_joins('s')} order by 1, 2, 3"
    ),
    "tablespaces": (
        "select spcname, spcowner::regrole, spcacl, spcoptions from pg_tablespace "
        "order by 1"
    ),
}


def cluster_snapshot(exclude: re.Pattern[str] = EXCLUDED_ROLE) -> Snapshot:
    """Everything of the cluster that is not inside one database, as `postgres` (see the
    module docstring). `exclude` is `EXCLUDED_ROLE`; a test passes `NEVER` to see
    all."""
    return filter_snapshot(
        {kind: psql("postgres", query) for kind, query in SNAPSHOT_QUERIES.items()},
        exclude,
    )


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


def stub_storage_sql() -> str:
    """The part of Supabase's `storage` schema the migrations use (T206): the buckets
    table and the objects table, with the columns the bucket row and the policies on
    `storage.objects` name. The real Storage is only on the shared stack: a test of the
    policies over HTTP builds its own bucket and policies there
    (`test_storage_policies`),
    from the migration's own text."""
    return (
        "create schema storage;\n"
        "create table storage.buckets (id text primary key, name text not null, "
        "public boolean not null default false, file_size_limit bigint, "
        "allowed_mime_types text[]);\n"
        "create table storage.objects (id uuid primary key default gen_random_uuid(), "
        "bucket_id text references storage.buckets (id), name text, owner_id text, "
        "created_at timestamptz default now());\n"
        "alter table storage.objects enable row level security;\n"
        "grant usage on schema storage to authenticated;\n"
        "grant select, insert on storage.objects to authenticated;\n"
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
    with LOCK_PATH.open("w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


# T384: the one form in which a migration may say `concurrently`, over one statement
# with comments stripped, whitespace collapsed and in lower case. An index to create has
# a name of its own and a table with its schema, and no `if not exists`, which would
# skip over the broken index an interrupted build leaves.
_NAME = r"[a-z_][a-z0-9_]*"
_CONCURRENT_INDEX = re.compile(
    rf"create (?:unique )?index concurrently {_NAME} on {_NAME}\.{_NAME}\b.*"
    rf"|drop index concurrently (?:{_NAME}\.)?{_NAME} ?;?"
)


def is_lone_concurrent_index(sql: str) -> bool:
    """The file is one concurrent index statement and nothing else. PostgreSQL refuses
    such a statement in a transaction, and the CLI (3.4.0) applies a file that holds one
    without a transaction, so anything beside it would stay half applied."""
    if normalize_sql(sql).count("concurrently") != 1:
        return False
    try:
        statements = split_statements(sql)
    except ValueError:  # a psql command, COPY, `begin atomic`
        return False
    return len(statements) == 1 and bool(
        _CONCURRENT_INDEX.fullmatch(normalize_sql(statements[0]))
    )


def apply_migration(database: str, sql: str) -> None:
    """One file in one transaction, except a lone concurrent index (T384), which runs
    outside one. A migration is re-runnable, so a clash with another process that
    changes the same role row (another worktree's tests make and drop roles) is retried
    instead of failing the run."""
    alone = is_lone_concurrent_index(sql)
    for attempt in range(5):
        result = run_psql(database, sql, single_transaction=not alone)
        if result.returncode == 0:
            return
        if "tuple concurrently updated" not in result.stderr or attempt == 4:
            raise AssertionError(result.stderr)
        time.sleep(0.5)


class JobRoleAbsent(Exception):
    """A pinned role is absent where CI or `REQUIRE_JOB_ROLE` demands it (mode B is
    refused), or only some of a file's roles exist. Raised before `create
    database`; nothing has been created."""


@dataclass(frozen=True)
class JobPrincipal:
    """The role a job runs as, and the login that opens job scopes.

    T043: `login` is the WORKER's login (`aibos_worker`), the one that may switch to the
    job role and the queue role; the API login (`api_login`) may switch to neither.
    Mode A: the real roles (`password` is None: the worker's real password is the one in
    `WORKER_DATABASE_URL`, `api_password` None: the one in `DATABASE_URL`). Mode B: the
    run's four stand-ins (`t043a_`, `t043w_`, `t043j_`, `t043q_` + a tag) with the
    random passwords the fixture set. A principal built by hand before T043's window
    (`JobPrincipal("A", "aibos_job", "aibos_api", None)`) still reads: its `login` is
    then the API login, and it can open a job scope only where the old membership
    holds."""

    mode: str
    role: str
    login: str
    password: str | None
    api_login: str = JOB_LOGIN
    api_password: str | None = None
    queue_role: str = QUEUE_ROLE

    @property
    def names(self) -> RoleNames:
        return RoleNames(self.api_login, self.login, self.role, self.queue_role)


def rename_job_names(
    sql: str, role: str, login: str | None = None, job_role: str = JOB_ROLE
) -> str:
    """`sql` with the word `job_role` (`aibos_job`) replaced by `role` (and `aibos_api`
    by `login`, when given): the one rewrite mode B makes."""
    sql = re.sub(rf"\b{re.escape(job_role)}\b", role, sql)
    if login is not None:
        sql = re.sub(r"\baibos_api\b", login, sql)
    return sql


# T043 mode B: a throwaway database made with stand-ins is reached as the API through
# the stand-in API login, not the real `aibos_api` (every grant in it went to the
# stand-in). `settings_for` (tests/integration/test_businesses.py) reads this: database
# name -> (login, password), set while the database exists, removed with it.
API_LOGIN_OF: dict[str, tuple[str, str]] = {}
# The same for the worker's stand-in login (T043 step 5): `settings_for` puts it in
# `worker_database_url`, so `create_engine(settings, login="worker")` on a throwaway
# database logs in as the stand-in.
# T383: the throwaway databases this process has open now. The counts of the per-user
# limits are rows, which the integration fixtures empty in those that a test used.
OPEN_DATABASES: set[str] = set()
WORKER_LOGIN_OF: dict[str, tuple[str, str]] = {}


def rename_roles(sql: str, names: RoleNames) -> str:
    """`sql` with each of the four roles' real names replaced by `names`' (one pass, so
    a stand-in is never renamed twice): the one rewrite mode B (T043) makes."""
    real = RoleNames()
    mapping = dict(zip(real, names, strict=True))
    return re.sub(
        r"\b(?:" + "|".join(re.escape(r) for r in real) + r")\b",
        lambda match: mapping[match.group(0)],
        sql,
    )


def stand_in_names(tag: str) -> RoleNames:
    """The run's four stand-in names for `tag` (8 hex)."""
    return RoleNames(*(prefix + tag for prefix in STAND_IN_PREFIXES))


def throwaway_login_sql(login: str) -> str:
    """A login that plays `aibos_api`: it may SET ROLE `authenticated` (SET only, no
    inherit, no admin) and has no right of its own. It has no password yet: the password
    is set by `set_login_password`, whose failure text is redacted (psql echoes the
    failing statement)."""
    return (
        f"create role {login} login nosuperuser nobypassrls nocreatedb nocreaterole "
        "noreplication noinherit;\n"
        f"grant authenticated to {login} with inherit false;\n"
        f"grant authenticated to {login} with set true;\n"
        f"grant authenticated to {login} with admin false;\n"
    )


def set_login_password(
    database: str, login: str, password: str, *, valid_for_seconds: int | None = None
) -> None:
    """`alter role ... password`, in a call of its own: if psql fails, its stderr (which
    quotes the statement, so the password) never reaches an error message. With
    `valid_for_seconds` the login stops working after that long (T043 mode B: a run
    killed before its cleanup leaves a login that expires by itself, security review
    S5)."""
    until = ""
    if valid_for_seconds is not None:
        stop = datetime.datetime.now(datetime.UTC) + datetime.timedelta(
            seconds=valid_for_seconds
        )
        until = f" valid until '{stop.isoformat()}'"
    sql = f"alter role {login} password '{password}'{until};"
    result = run_psql(database, sql, single_transaction=True)
    if result.returncode != 0:
        raise AssertionError(
            f"setting the password of {login} failed: "
            + result.stderr.replace(password, "***")
        )


def roles_on_cluster(names: Iterable[str]) -> set[str]:
    listed = ", ".join(sql_literal(name) for name in names)
    return set(
        psql("postgres", f"select rolname from pg_roles where rolname in ({listed})")
    )


def api_login_grants_beyond_authenticated() -> list[str]:
    """The memberships the REAL `aibos_api` holds on the cluster other than
    `authenticated`, as `role|grantor` lines; empty on a cluster before T043's window
    (the worker role is absent, so the older grants are still the design there) and on
    every cluster after it. A fixture must never leave a grant to a real role (R1): a
    run starts and ends on this check."""
    if roles_on_cluster((WORKER_LOGIN,)) != {WORKER_LOGIN}:
        return []
    return psql(
        "postgres",
        "select r.rolname || '|' || g.rolname from pg_auth_members m "
        "join pg_roles r on r.oid = m.roleid join pg_roles g on g.oid = m.grantor "
        "join pg_roles u on u.oid = m.member where u.rolname = 'aibos_api' "
        "and r.rolname <> 'authenticated' order by 1",
    )


def drop_throwaway_job_roles(principal: JobPrincipal) -> None:
    """Drop the two mode-B roles (the database is gone, so nothing depends on them)."""
    assert principal.mode == "B"
    for name in (principal.login, principal.role):
        assert name.startswith(("t047j_", "t047l_")), name
    with cluster_lock():
        for name in (principal.login, principal.role):
            apply_migration("postgres", f"drop role if exists {name};")
        assert roles_on_cluster((principal.login, principal.role)) == set()


WORKER_URL_MISSING = (
    "no WORKER_DATABASE_URL (process environment or the root .env), so the real worker "
    "login cannot be used. Run make up: it writes the value once T043's role file is "
    "applied on this stack"
)


def worker_password_from_environment(env_file: Path | None = None) -> str:
    """The real worker login's password: `WORKER_DATABASE_URL` from the process's
    environment, else from the root `.env` that `make up` writes (read the way
    `conftest.stack_value` reads its values: nothing exports `.env` into pytest).

    Only mode A asks for it, and mode A means the real `aibos_worker` exists (before the
    merge window the fixture is in mode B with its own random password, and a `real`
    case waits behind `require_t043`'s declared skip). So a missing value is a broken
    stack, never a skip: raises `AssertionError` saying to run make up (T043 QA)."""
    from dotenv import dotenv_values
    from sqlalchemy.engine import make_url

    source = REPO_ROOT / ".env" if env_file is None else env_file
    raw = os.environ.get("WORKER_DATABASE_URL") or dotenv_values(source).get(
        "WORKER_DATABASE_URL"
    )
    password = make_url(raw).password if raw else None
    assert password, WORKER_URL_MISSING
    return password


def sweep_stale_stand_in_roles() -> list[str]:
    """Drop the stand-in roles of earlier runs whose two logins have expired (a run that
    was killed before its cleanup), by exact tag; returns the tags dropped. It holds the
    cluster lock, so a run that is still building (its logins have no expiry yet) is
    never seen half made. A tag whose roles still own something in a database that is
    left (another suite's) is skipped: its logins are expired and harmless, and the next
    sweep tries again."""
    dropped: list[str] = []
    with cluster_lock():
        tags: dict[str, int] = {}
        for line in psql(
            "postgres",
            "select substr(rolname, 7) || '|' || "
            "coalesce(rolvaliduntil < now(), false)::text "
            "from pg_roles where rolname ~ '^t043[aw]_[0-9a-f]{8}$' and rolcanlogin",
        ):
            tag, expired = line.split("|")
            tags[tag] = tags.get(tag, 0) + (1 if expired == "true" else 0)
        for tag, expired_logins in tags.items():
            if expired_logins < 2:  # a live run, or one login only: not ours to drop
                continue
            try:
                drop_stand_in_roles_locked(stand_in_names(tag))
            except AssertionError:
                continue
            dropped.append(tag)
    return dropped


def drop_stand_in_roles(names: RoleNames) -> None:
    """Drop the run's four mode-B stand-ins (the database is gone, so nothing depends on
    them). Only a name that carries a stand-in prefix: never a real role, never another
    run's."""
    with cluster_lock():
        drop_stand_in_roles_locked(names)


def drop_stand_in_roles_locked(names: RoleNames) -> None:
    """`drop_stand_in_roles` for a caller that already holds the cluster lock."""
    ordered = (names.worker, names.api, names.job, names.queue)
    for name, prefix in zip(
        ordered,
        (
            STAND_IN_PREFIXES.worker,
            STAND_IN_PREFIXES.api,
            STAND_IN_PREFIXES.job,
            STAND_IN_PREFIXES.queue,
        ),
        strict=True,
    ):
        assert re.fullmatch(rf"{prefix}[0-9a-f]{{8}}", name), name
    for name in ordered:
        apply_migration("postgres", f"drop role if exists {name};")
    assert roles_on_cluster(ordered) == set()


@contextlib.contextmanager
def login_connection(
    database: str, principal: JobPrincipal, *, api: bool = False
) -> Iterator[Any]:
    """A `psycopg` connection to `database` as the principal's login, the way the worker
    connects (T043: the worker's own login; `aibos_worker` in mode A, its stand-in in
    mode B): the login holds no tenant right, and `set local role <job role>` is how a
    transaction becomes the job. (As `postgres` one cannot SET ROLE to the job role: the
    creator's row has no SET option.) With `api=True` the login is the API's instead,
    which may become `authenticated` and nothing else. Host and port come from
    `DATABASE_URL`; the password is the fixture's (mode B), the API's from
    `DATABASE_URL` or the worker's from `WORKER_DATABASE_URL` (mode A)."""
    import psycopg  # lazy: the rest of this module is plain Python plus psql
    from aibos_api.core.settings import load_settings

    url = load_settings().engine_url
    if api:
        user = principal.api_login
        password = (
            principal.api_password
            if principal.api_password is not None
            else url.password
        )
    else:
        user = principal.login
        if principal.password is not None:
            password = principal.password
        elif user == WORKER_LOGIN:
            password = worker_password_from_environment()
        else:
            password = url.password  # a hand-made pre-T043 principal: the API login
    with psycopg.connect(
        host=url.host,
        port=url.port,
        user=user,
        password=password,
        dbname=database,
        connect_timeout=5,
    ) as connection:
        yield connection


@contextlib.contextmanager
def throwaway_database_with_principal(
    prefix: str,
    migrations_dir: Path = MIGRATIONS,
    auth_user_ids: Iterable[uuid.UUID] = (),
    *,
    pins: dict[str, str] | None = None,
    pinned_roles: dict[str, tuple[str, ...]] | None = None,
    job_role: str = JOB_ROLE,
) -> Iterator[tuple[str, JobPrincipal | None]]:
    """The build of `throwaway_database`, with the job principal it made or found.

    `pins` and `pinned_roles` are for tests that plant a pinned file; the module's
    `CLUSTER_WIDE_PINS` and `PINNED_ROLES` are the defaults. `job_role` is the name the
    pinned role file gives the job role (a test plants another name, so that mode B can
    be shown whether or not the real `aibos_job` exists). The principal is None when
    `migrations_dir` holds no pinned file that creates `job_role`."""
    from tests.support.migration_window import (  # cycle: lazy
        job_role_required,
        worker_login_required,
    )

    migrations = check_migrations(migrations_dir, pins)
    roles_of = PINNED_ROLES if pinned_roles is None else pinned_roles
    left_out: dict[str, tuple[str, ...]] = {}
    for migration in migrations:
        roles = roles_of.get(migration.path.name)
        if not roles:
            continue
        present = roles_on_cluster(roles)
        if present == set(roles):
            continue  # mode A for this file
        if present:
            raise JobRoleAbsent(
                f"{migration.path.name}: only some of its roles exist on the cluster "
                f"({sorted(present)} of {list(roles)}); nothing was created"
            )
        left_out[migration.path.name] = roles
    # T043 mode B: the worker-login file is absent from the cluster, so the real roles
    # it changes memberships of (`aibos_api`, `aibos_job`, `aibos_queue`) must not be
    # touched by this run: the four roles are stood in for, and every file is applied
    # with their names switched (see the module docstring).
    stand_in = WORKER_LOGIN_FILE in left_out
    # The real worker login is on the cluster (mode A after T043's window), so the two
    # older role files are superseded (see `SUPERSEDED_ROLE_FILES`), whatever directory
    # this build applies: a "database as it was before migration X" build leaves the
    # worker file out of its list, and replaying the older role files as written would
    # fail their member checks (R1). The cluster decides, not the file list.
    worker_in_mode_a = not stand_in and roles_on_cluster((WORKER_LOGIN,)) == {
        WORKER_LOGIN
    }
    if left_out and (job_role_required() or (stand_in and worker_login_required())):
        raise JobRoleAbsent(
            f"{sorted(left_out)}: the role(s) {sorted(sum(left_out.values(), ()))} are "
            "absent from this cluster, and CI, REQUIRE_JOB_ROLE or "
            "REQUIRE_WORKER_LOGIN is set, so the fixture will not stand in throwaway "
            "roles; nothing was created"
        )
    principal: JobPrincipal | None = None
    names: RoleNames | None = None
    if stand_in:
        names = stand_in_names(secrets.token_hex(4))
        principal = JobPrincipal(
            "B",
            names.job,
            names.worker,
            secrets.token_hex(16),
            api_login=names.api,
            api_password=secrets.token_hex(16),
            queue_role=names.queue,
        )
    else:
        for migration in migrations:
            if job_role not in (roles_of.get(migration.path.name) or ()):
                continue
            if migration.path.name in left_out:
                tag = secrets.token_hex(4)
                principal = JobPrincipal(
                    "B", f"t047j_{tag}", f"t047l_{tag}", secrets.token_hex(16)
                )
            else:
                has_worker = any(m.path.name == WORKER_LOGIN_FILE for m in migrations)
                principal = JobPrincipal(
                    "A", job_role, WORKER_LOGIN if has_worker else JOB_LOGIN, None
                )
    sweep_stale_databases(prefix)
    if stand_in:
        sweep_stale_stand_in_roles()
    name = f"{prefix}{int(time.time())}_{secrets.token_hex(4)}"
    assert name_pattern(prefix).match(name)
    made_roles = False
    try:
        with cluster_lock():
            before = cluster_snapshot()
            print(
                f"cluster snapshot: {before.left_out} row(s) left out "
                f"(roles matching {EXCLUDED_ROLE.pattern})"
            )
            for file, roles in left_out.items():
                print(
                    f"throwaway fixture: {file} left out (role(s) {', '.join(roles)} "
                    "absent from this cluster, mode B)"
                    + (
                        f"; throwaway {principal.role} / {principal.login} instead"
                        if principal is not None and principal.mode == "B"
                        else ""
                    )
                )
            if stand_in:
                assert names is not None
                print(
                    "throwaway fixture: mode B for T043: every file applied with "
                    "aibos_api/aibos_worker/aibos_job/aibos_queue -> "
                    f"{', '.join(names)}"
                )
            old_b = principal is not None and principal.mode == "B" and not stand_in
            if old_b:
                assert principal is not None and principal.password is not None
                role_file = next(
                    m
                    for m in migrations
                    if m.path.name in left_out and job_role in left_out[m.path.name]
                )
            psql("postgres", f'create database "{name}"')
            psql(name, stub_auth_sql() + stub_storage_sql(), single_transaction=True)
            if old_b:
                assert principal is not None
                # The renamed role file runs in the NEW database, not in the shared
                # `postgres` one: roles are cluster-wide, so any database serves, and
                # anything else such a file did would die with the database (S3).
                made_roles = True  # known before the call, so a failed call is undone
                apply_migration(
                    name,
                    throwaway_login_sql(principal.login)
                    + rename_job_names(
                        role_file.sql, principal.role, principal.login, job_role
                    ),
                )
                assert principal.password is not None
                set_login_password(name, principal.login, principal.password)
            made_roles = made_roles or stand_in  # known before the first file runs
            for migration in migrations:  # the text that was scanned, not a second read
                sql = migration.sql
                if stand_in:
                    assert names is not None
                    # The three earlier role files run too, renamed: they make the
                    # stand-ins and their memberships in this database's own text.
                    sql = rename_roles(sql, names)
                elif migration.path.name in left_out:
                    continue
                elif worker_in_mode_a and migration.path.name in SUPERSEDED_ROLE_FILES:
                    print(
                        f"throwaway fixture: {migration.path.name} left out (the "
                        "worker login's file supersedes it; its roles exist, mode A)"
                    )
                    continue
                elif principal is not None and principal.mode == "B":
                    sql = rename_job_names(sql, principal.role, job_role=job_role)
                apply_migration(name, sql)
            if stand_in and principal is not None:
                assert principal.password is not None
                assert principal.api_password is not None
                set_login_password(
                    name,
                    principal.login,
                    principal.password,
                    valid_for_seconds=STAND_IN_LOGIN_SECONDS,
                )
                set_login_password(
                    name,
                    principal.api_login,
                    principal.api_password,
                    valid_for_seconds=STAND_IN_LOGIN_SECONDS,
                )
            if stand_in and principal is not None:
                assert principal.api_password is not None
                API_LOGIN_OF[name] = (principal.api_login, principal.api_password)
                assert principal.password is not None
                WORKER_LOGIN_OF[name] = (principal.login, principal.password)
            users = ", ".join(f"('{user}')" for user in auth_user_ids)
            if users:
                psql(name, f"insert into auth.users (id) values {users}")
            # Roles and memberships are cluster-wide: applying the earlier migrations to
            # a second database must have changed none of them.
            assert cluster_snapshot().text == before.text
        OPEN_DATABASES.add(name)
        yield name, principal
    finally:
        OPEN_DATABASES.discard(name)
        API_LOGIN_OF.pop(name, None)
        WORKER_LOGIN_OF.pop(name, None)
        psql("postgres", f'drop database if exists "{name}" with (force)')
        assert (
            psql("postgres", f"select 1 from pg_database where datname = '{name}'")
            == []
        )
        if stand_in and made_roles and names is not None:
            drop_stand_in_roles(names)
        elif made_roles and principal is not None:
            drop_throwaway_job_roles(principal)


@contextlib.contextmanager
def throwaway_database(
    prefix: str,
    migrations_dir: Path = MIGRATIONS,
    auth_user_ids: Iterable[uuid.UUID] = (),
    *,
    pins: dict[str, str] | None = None,
    pinned_roles: dict[str, tuple[str, ...]] | None = None,
    job_role: str = JOB_ROLE,
) -> Iterator[str]:
    """A fresh database `<prefix><seconds>_<8 hex>` with every migration of
    `migrations_dir` applied, dropped at the end. The migrations are scanned first
    (`check_migrations`): a cluster-wide statement that is not pinned raises before
    `create database`. The cluster snapshot must be the same before and after. A pinned
    role that is absent from the cluster is mode B (see the module docstring)."""
    with throwaway_database_with_principal(
        prefix,
        migrations_dir,
        auth_user_ids,
        pins=pins,
        pinned_roles=pinned_roles,
        job_role=job_role,
    ) as (name, _principal):
        yield name
