"""`scripts/retention.py` (T384): which database it opens, what it refuses before it
opens any, that an address or a password is never printed, and that nothing is done
without the typed word. No database; the whole commands on a real one are
`tests/integration/test_retention_script.py`'s."""

import importlib
from collections.abc import Callable
from typing import Any

import pytest
from aibos_api.core.settings import Settings
from pydantic import SecretStr

from tests.support.whatsapp_sim_script import load_sim

load_sim()  # puts the scripts folder on the path, as the other script tests do
script: Any = importlib.import_module("retention")

SALON = "00000000-0000-0000-0000-000000000001"
REMOTE = "postgresql://own%40er:s3cret%2Fpw@db.example.com:6543/app"


def settings_on(host: str) -> Callable[[], Settings]:
    return lambda: Settings(
        app_env="local",
        database_url=SecretStr(f"postgresql://u:api-pw@{host}:54329/postgres"),
        supabase_url="http://127.0.0.1:54321",
    )


class Database:
    """Answers each statement by the function it calls, and keeps what was asked."""

    def __init__(self, **answers: Any) -> None:
        self.answers, self.opened = answers, dict[str, Any]()
        self.asked: list[tuple[str, tuple[Any, ...]]] = []
        self.ends: list[str] = []
        self.found: Any = None

    def connect(self, **conninfo: Any) -> Any:
        self.opened = conninfo
        return self

    def __enter__(self) -> Any:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def execute(self, statement: str, values: tuple[Any, ...] = ()) -> Any:
        self.asked.append((statement, tuple(values)))
        self.found = next(
            (answer for part, answer in self.answers.items() if part in statement), None
        )
        return self

    def fetchone(self) -> Any:
        return None if self.found is None else (self.found,)

    def fetchall(self) -> Any:
        return [] if self.found is None else [(self.found,)]

    def commit(self) -> None:
        self.ends.append("commit")

    def rollback(self) -> None:
        self.ends.append("rollback")


def run(
    *argv: str,
    database: Database | None = None,
    environ: dict[str, str] | None = None,
    host: str = "127.0.0.1",
    answers: tuple[str, ...] = (),
) -> tuple[int, Database]:
    database, typed = database or Database(), iter(answers)

    def ask(_: str) -> str:
        try:
            return next(typed)
        except StopIteration:
            raise EOFError from None

    code = script.main(
        argv,
        environ=environ or {},
        settings=settings_on(host),
        connect=database.connect,
        ask=ask,
    )
    return code, database


def test_the_default_is_the_local_stack_as_its_owner() -> None:
    code, database = run("off")
    assert code == 0
    assert database.opened == {
        "host": "127.0.0.1",
        "port": 54329,
        "dbname": "postgres",
        "user": "postgres",
        "password": "postgres",
        "connect_timeout": 10,
    }


@pytest.mark.parametrize("command", ["report", "on", "off"])
def test_a_database_url_that_is_not_this_computer_s_is_never_used(
    command: str, capsys: pytest.CaptureFixture[str]
) -> None:
    code, database = run(command, host="db.example.com", answers=("db.example.com",))
    assert (code, database.opened) == (1, {})
    assert "api-pw" not in capsys.readouterr().out


def test_another_database_is_opened_by_its_owner_s_address_alone_and_encrypted(
    capsys: pytest.CaptureFixture[str],
) -> None:
    environ = {"RETENTION_ADMIN_DATABASE_URL": REMOTE}
    code, database = run("off", environ=environ, host="db.example.com")
    assert code == 0
    assert database.opened == {
        "host": "db.example.com",
        "port": 6543,
        "dbname": "app",
        "user": "own@er",
        "password": "s3cret/pw",
        "sslmode": "require",
        "connect_timeout": 10,
    }
    said = capsys.readouterr().out
    assert "user own@er, host db.example.com, port 6543, database app\n" in said
    assert "s3cret" not in said


@pytest.mark.parametrize(
    "environ",
    [
        {"RETENTION_ADMIN_DATABASE_URL": f"{REMOTE}?hostaddr=10.0.0.9"},
        {"RETENTION_ADMIN_DATABASE_URL": f"{REMOTE}?sslmode=disable"},
        {"RETENTION_ADMIN_DATABASE_URL": f"{REMOTE}?sslmode=prefer"},
        {"RETENTION_ADMIN_DATABASE_URL": "db.example.com"},
        {"RETENTION_ADMIN_DATABASE_URL": " "},
        {"RETENTION_ADMIN_DATABASE_URL": "postgresql://o:p@[::1/x"},
        {"RETENTION_ADMIN_DATABASE_URL": "https://o:p@db.example.com/x"},
        {"PGHOSTADDR": "10.0.0.9"},
        {"PGSERVICE": "elsewhere"},
    ],
)
def test_an_address_that_could_go_elsewhere_is_refused_and_not_repeated(
    environ: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    code, database = run("off", environ=environ)
    assert (code, database.opened) == (1, {})
    said = capsys.readouterr().out
    assert said.startswith("Stopped: ")
    assert not any(part in said for part in ("s3cret", "10.0.0.9", "o:p", "elsewhere:"))


COUNTS = {"private.retention_counts": {"chats": 3, "drafts": 0}, "select id": SALON}


@pytest.mark.parametrize(
    "typed", [(), ("",), ("yes",), ("127.0.0.1",), ("127.0.0.1/app",)]
)
def test_on_needs_the_host_and_the_database_typed(
    typed: tuple[str, ...], capsys: pytest.CaptureFixture[str]
) -> None:
    code, database = run("on", database=Database(**COUNTS), answers=typed)
    assert (code, database.ends) == (1, [])
    assert not any("insert" in s for s, _ in database.asked)
    assert "chats 3" in capsys.readouterr().out  # shown before the question


def test_on_with_both_typed_writes_the_switch() -> None:
    code, database = run(
        "on", database=Database(**COUNTS), answers=("127.0.0.1/postgres",)
    )
    assert (code, database.ends) == (0, ["commit"])
    assert "insert into private.retention_switch" in database.asked[-1][0]


def test_a_number_is_not_an_argument() -> None:
    for argv in (
        ["erase", "--business", SALON, "--phone", "0501234567"],
        ["erase", "--business", SALON, "0501234567"],
        ["erase"],
    ):
        with pytest.raises(SystemExit):
            run(*argv)


HERS = {"private.erase_customer": {"contacts": 1, "chats": 2, "leads": 0}}
ERASE = ("erase", "--business", SALON)


@pytest.mark.parametrize("flag", [(), ("--calendar-cancelled",)])
def test_erase_says_that_the_calendar_was_cancelled_only_when_told(
    flag: tuple[str, ...],
) -> None:
    _, database = run(
        *ERASE, *flag, database=Database(**HERS), answers=("0501234567", "erase")
    )
    assert [values[3] for _, values in database.asked] == [bool(flag)] * 2


def test_erase_says_twice_that_her_bookings_hold_other_numbers(
    capsys: pytest.CaptureFixture[str],
) -> None:
    found = {"bookings": 2, "other_numbers": 1}
    code, _ = run(
        *ERASE,
        database=Database(**{"private.erase_customer": found}),
        answers=("0501234567", "erase"),
    )
    said = capsys.readouterr().out
    assert code == 0
    assert said.count("Other numbers on her bookings: 1. If one is an old number") == 2
    assert "other numbers 1" not in said  # not counted among what is hers


def test_erase_shows_how_much_then_asks_then_does_it(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, database = run(
        *ERASE, database=Database(**HERS), answers=("050-123-4567", "erase")
    )
    assert (code, database.ends) == (0, ["rollback", "commit"])
    assert [values[2] for _, values in database.asked] == ["+972501234567"] * 2
    said = capsys.readouterr().out
    assert "contacts 1, chats 2" in said and "501234567" not in said


@pytest.mark.parametrize("typed", ["", "yes", "ERASE "])
def test_erase_takes_it_back_without_the_word(typed: str) -> None:
    code, database = run(
        *ERASE, database=Database(**HERS), answers=("0501234567", typed)
    )
    assert (code, database.ends) == (1, ["rollback"])


def test_erase_finds_nobody_or_no_number(capsys: pytest.CaptureFixture[str]) -> None:
    nobody = Database(**{"private.erase_customer": {"contacts": 0}})
    code, database = run(*ERASE, database=nobody, answers=("0501234567", "erase"))
    assert (code, database.ends) == (1, ["rollback"])
    code, database = run(*ERASE, answers=("not a number",))
    assert (code, database.asked) == (1, [])
    assert "not a number" not in capsys.readouterr().out
