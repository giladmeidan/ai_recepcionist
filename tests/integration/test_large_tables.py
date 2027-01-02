"""Big tables change without a pause (T384 decision 8, criterion 9).

A migration may hold `concurrently` only as its single statement
(`is_lone_concurrent_index`; the test over `supabase/migrations` itself is in
`test_queue_schema.py`), the throwaway fixture applies such a file outside a
transaction, and `scripts/check_indexes.py` names what an interrupted build leaves.

The database cases run on throwaway databases (`t384l_`) with tables of their own; only
the clean check reads the real local database. The measured numbers of criterion 9, on
300,000 rows, are `tests/load/large_index.py`.
"""

import importlib.util
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import psycopg
import pytest
from aibos_api.core.settings import load_settings

from tests.support.throwaway_db import (
    ADMIN_PASSWORD,
    ADMIN_USER,
    is_lone_concurrent_index,
    psql,
    throwaway_database,
)
from tests.support.whatsapp_sim_script import load_sim

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts/check_indexes.py"
VARIABLE = "INDEX_CHECK_DATABASE_URL"
CLEAN = "Every index of public, private and procrastinate is valid and ready."

# --- the rule ---------------------------------------------------------------------

ALLOWED = {
    "create": "create index concurrently i on public.t (a);",
    "unique, partial, over lines and under a comment": (
        "-- why: T999\n/* and /* nested */ */\nCREATE UNIQUE INDEX CONCURRENTLY i\n"
        "  ON public.t (business_id, lower(a)) -- trailing; with a semicolon\n"
        "  WHERE a is not null and a <> ';';\n-- after\n"
    ),
    "a method and no semicolon": (
        "create index concurrently i on private.t using gin (a)"
    ),
    "drop": "drop index concurrently i;",
    "drop with a schema": "drop index concurrently procrastinate.i;",
}
REFUSED = {
    "no index name": "create index concurrently on public.t (a);",
    "table without a schema": "create index concurrently i on t (a);",
    "if not exists": "create index concurrently if not exists i on public.t (a);",
    "drop if exists": "drop index concurrently if exists i;",
    "drop of two": "drop index concurrently i, j;",
    "drop cascade": "drop index concurrently i cascade;",
    "a second statement": ("create index concurrently i on public.t (a); select 1;"),
    "a statement before": "set lock_timeout = '1s'; drop index concurrently i;",
    "two indexes": (
        "create index concurrently i on public.t (a);\n"
        "create index concurrently j on public.t (b);"
    ),
    "the word again inside a string": (
        "create index concurrently i on public.t (a) where b = 'concurrently';"
    ),
    "a string": "select 'create index concurrently i on public.t (a)';",
    "a do block": (
        "do $$ begin execute 'create index concurrently i on public.t (a)'; end $$;"
    ),
    "a function body": (
        "create function public.f() returns void language sql as "
        "$$ drop index concurrently i $$;"
    ),
    "reindex": "reindex index concurrently public.i;",
    "refresh": "refresh materialized view concurrently public.v;",
    "a psql command": "drop index concurrently i \\g",
    "no concurrently at all": "create index i on public.t (a);",
    "only in a comment": "-- concurrently\ncreate index i on public.t (a);",
}


@pytest.mark.parametrize("sql", ALLOWED.values(), ids=ALLOWED.keys())
def test_a_lone_concurrent_index_statement_is_allowed(sql: str) -> None:
    assert is_lone_concurrent_index(sql)


@pytest.mark.parametrize("sql", REFUSED.values(), ids=REFUSED.keys())
def test_every_other_use_of_the_word_is_refused(sql: str) -> None:
    assert not is_lone_concurrent_index(sql)


# --- the fixture applies such a file outside a transaction ------------------------


def indexes_of(database: str, table: str) -> list[str]:
    return psql(
        database,
        "select c.relname || ' ' || i.indisvalid::text from pg_index i "
        "join pg_class c on c.oid = i.indexrelid "
        f"where i.indrelid = '{table}'::regclass order by 1",
    )


def test_the_throwaway_database_applies_such_a_file(tmp_path: Path) -> None:
    files = {
        "1_table.sql": "create table public.t (a int, b int);\n",
        "2_a.sql": "-- why\ncreate index concurrently t_a on public.t (a);\n",
        "3_b.sql": "create index concurrently t_b on public.t (b);\n",
        "4_drop.sql": "drop index concurrently t_a;\n",
    }
    for name, sql in files.items():
        (tmp_path / name).write_text(sql, encoding="utf-8")
    with throwaway_database("t384l_", migrations_dir=tmp_path) as database:
        assert indexes_of(database, "public.t") == ["t_b true"]


# --- the check --------------------------------------------------------------------


def run_check(url: str | None = None) -> subprocess.CompletedProcess[str]:
    environ = {k: v for k, v in os.environ.items() if k != VARIABLE}
    if url is not None:
        environ[VARIABLE] = url
    return subprocess.run(
        [sys.executable, str(SCRIPT)],
        env=environ,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def url_of(database: str) -> str:
    """`database` as the unprivileged login of `DATABASE_URL` reaches it: the check
    needs no owner."""
    url = load_settings().engine_url.set(drivername="postgresql", database=database)
    return url.render_as_string(hide_password=False)


def test_the_local_database_has_no_unfinished_index() -> None:
    done = run_check()
    assert (done.returncode, done.stdout.splitlines()) == (
        0,
        ["Checked the local database.", CLEAN],
    ), done.stdout + done.stderr


def load_check() -> Any:
    load_sim()  # puts the scripts folder on the path: the check reads `demo_salon`
    spec = importlib.util.spec_from_file_location("check_indexes", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    "url",
    [
        "",  # a shell variable that expanded to nothing must not mean "the local one"
        "not a url hunter2",
        "postgresql://who:hunter2@127.0.0.1:1/nothing",
    ],
    ids=["empty", "malformed", "unreachable"],
)
def test_a_database_that_cannot_be_checked_is_exit_2_and_says_no_secret(
    url: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert load_check().main({VARIABLE: url}) == 2
    said = capsys.readouterr()
    text = said.out + said.err
    assert "NOT checked" in text and CLEAN not in text
    for secret in ("hunter2", "postgresql://", "who"):
        assert secret not in text


@pytest.mark.parametrize(
    "environ",
    [
        {VARIABLE: "postgresql://who:hunter2@127.0.0.1:1/x?hostaddr=10.0.0.9"},
        {VARIABLE: "postgresql://who:hunter2@127.0.0.1:1/x?host="},
        {"PGHOSTADDR": "10.0.0.9"},
        {"PGSERVICE": "elsewhere"},
        {"DATABASE_URL": "postgresql://who:hunter2@127.0.0.1:1/x?hostaddr=10.0.0.9"},
    ],
    ids=["a part", "an empty part", "a variable", "a service", "the default"],
)
def test_an_address_that_could_go_elsewhere_is_refused(
    environ: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    if "DATABASE_URL" in environ:
        monkeypatch.setenv("DATABASE_URL", environ["DATABASE_URL"])
    check = load_check()
    monkeypatch.setattr(check, "unfinished", lambda url: pytest.fail("it connected"))
    assert check.main(environ) == 2
    text = capsys.readouterr().out
    assert "elsewhere." in text and "hunter2" not in text and "10.0.0.9" not in text


def test_a_database_url_on_another_host_is_not_the_default(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv(
        "DATABASE_URL", "postgresql://who:hunter2@db.example.com:5432/postgres"
    )
    assert load_check().main({}) == 2
    text = capsys.readouterr().out
    assert VARIABLE in text
    assert "hunter2" not in text and "example.com" not in text


# --- the database cases -----------------------------------------------------------


@pytest.fixture(scope="module")
def database() -> Iterator[str]:
    """Every migration, so the check reads all three schemas."""
    with throwaway_database("t384l_") as name:
        yield name


@contextmanager
def connection(
    database: str, *, autocommit: bool = False
) -> Iterator[psycopg.Connection[Any]]:
    url = load_settings().engine_url
    with psycopg.connect(
        host=url.host,
        port=url.port,
        user=ADMIN_USER,
        password=ADMIN_PASSWORD,
        dbname=database,
        connect_timeout=5,
        autocommit=autocommit,
        options="-c statement_timeout=30000",  # nothing here may hang the run
    ) as made:
        yield made


def wait_for(done: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 20
    while not done():
        assert time.monotonic() < deadline, "the build never reached its wait"
        time.sleep(0.02)


@contextmanager
def held_concurrent_build(
    database: str, statement: str
) -> Iterator[tuple[int, list[psycopg.Error]]]:
    """`statement` running in a thread and waiting for the writers of the moment; yields
    its backend pid and, filled once it ends, its error. The caller ends the wait
    (commits the writer, or cancels the pid) inside the block."""
    errors: list[psycopg.Error] = []
    with connection(database, autocommit=True) as builder:

        def build() -> None:
            try:
                builder.execute(statement.encode())
            except psycopg.Error as error:
                errors.append(error)

        pid = builder.info.backend_pid
        thread = threading.Thread(target=build)
        thread.start()
        try:
            wait_for(
                lambda: (
                    psql(
                        database,
                        "select phase from pg_stat_progress_create_index "
                        f"where pid = {pid}",
                    )
                    == ["waiting for writers before build"]
                )
            )
            yield pid, errors
        finally:
            thread.join(40)
            assert not thread.is_alive()


def make_table(database: str, table: str) -> None:
    psql(database, f"create table public.{table} (a int)")


def test_an_interrupted_concurrent_build_is_found_and_repaired(database: str) -> None:
    make_table(database, "t384_broken")
    create = "create index concurrently t384_broken_a on public.t384_broken (a)"
    with connection(database) as writer:
        writer.execute("insert into public.t384_broken values (1)")  # left open
        with held_concurrent_build(database, create) as (pid, errors):
            psql(database, f"select pg_cancel_backend({pid})")
        assert [e.sqlstate for e in errors] == ["57014"]  # query_canceled

    found = run_check(url_of(database))
    assert found.returncode == 1, found.stdout + found.stderr
    assert "public.t384_broken_a on public.t384_broken: not valid" in found.stdout
    assert CLEAN not in found.stdout

    # The repair the runbook gives: drop what is left, build again.
    with connection(database, autocommit=True) as owner:
        owner.execute("drop index concurrently public.t384_broken_a")
        owner.execute(create.encode())
    clean = run_check(url_of(database))
    assert clean.returncode == 0, clean.stdout + clean.stderr
    assert CLEAN in clean.stdout


def write_one(database: str, table: str) -> None:
    """A write that gives up after half a second of waiting for a lock."""
    with connection(database, autocommit=True) as other:
        other.execute("set lock_timeout = '500ms'")
        other.execute(f"insert into public.{table} values (2)".encode())


def test_writes_go_on_while_an_index_is_built_concurrently(database: str) -> None:
    make_table(database, "t384_busy")
    with connection(database) as writer:
        writer.execute("insert into public.t384_busy values (1)")  # left open
        with held_concurrent_build(
            database, "create index concurrently t384_busy_a on public.t384_busy (a)"
        ) as (_, errors):
            write_one(database, "t384_busy")  # the build is in progress: no wait
            writer.commit()
        assert errors == []
    assert indexes_of(database, "public.t384_busy") == ["t384_busy_a true"]


def test_a_plain_index_build_holds_writes_up(database: str) -> None:
    make_table(database, "t384_plain")
    with connection(database) as builder:
        builder.execute("create index t384_plain_a on public.t384_plain (a)")
        with pytest.raises(psycopg.errors.LockNotAvailable):  # 55P03
            write_one(database, "t384_plain")
        builder.rollback()
