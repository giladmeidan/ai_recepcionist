"""`make billing-adjust` and `make billing-close` (T455): the refusals that need no
database. Both stop before anything is read or sent unless the stack, and for the close
Docker, are this computer's; a reason with a control character is refused before the
settings are even read; the aging script reaches psql only through `-v` variables. The
whole run on a database is `tests/integration/test_billing_scripts.py`."""

import importlib
import re
from collections.abc import Mapping
from typing import Any

import pytest
from aibos_api.core.settings import Settings
from pydantic import SecretStr

from tests.support.whatsapp_sim_script import load_sim

load_sim()  # puts the scripts folder on the path, as the other script tests do
adjust: Any = importlib.import_module("billing_adjust")
card: Any = importlib.import_module("billing_card")
collector: Any = importlib.import_module("billing_collect")
closer: Any = importlib.import_module("billing_close")

LOCAL = Settings(
    app_env="local",
    database_url=SecretStr("postgresql://u:pw@127.0.0.1:54322/postgres"),
    supabase_url="http://127.0.0.1:54321",
)
REMOTE = Settings(
    app_env="local",
    database_url=SecretStr("postgresql://u:pw@db.example.com:5432/postgres"),
    supabase_url="http://127.0.0.1:54321",
)


def test_adjust_refuses_a_stack_that_is_not_local_before_sending_anything(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = adjust.main(
        ["--credit-minor", "100", "--reason", "x"], settings=REMOTE, transport=None
    )
    assert code == 2
    assert "Nothing was done" in capsys.readouterr().out


@pytest.mark.parametrize("reason", ["a\x00b", "a\nb", "a\u202eb", "a\u200bb", " ", ""])
def test_adjust_refuses_a_reason_with_control_or_invisible_characters_first(
    reason: str,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def no_settings() -> Settings:
        raise AssertionError("the settings were read before the reason was checked")

    monkeypatch.setattr(adjust, "load_settings", no_settings)
    code = adjust.main(["--credit-minor", "100", "--reason", reason])
    assert code == 1
    assert "1 to 200 characters" in capsys.readouterr().out


def test_adjust_takes_exactly_one_of_credit_or_percent() -> None:
    for argv in (
        ["--reason", "x"],
        ["--credit-minor", "1", "--percent-bp", "1", "--reason", "x"],
    ):
        with pytest.raises(SystemExit) as exit_:
            adjust.main(argv)
        assert exit_.value.code == 2


@pytest.mark.parametrize(
    ("settings", "docker"),
    [
        (REMOTE, None),
        (LOCAL, "DOCKER_HOST names a Docker that is not a local socket."),
    ],
)
def test_close_refuses_a_stack_or_docker_that_is_not_local_and_changes_nothing(
    settings: Settings,
    docker: str | None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls: list[Any] = []

    def run_sql(sql: str, variables: Mapping[str, str]) -> list[str]:
        calls.append(sql)
        return []

    code = closer.main(
        [], settings=settings, docker_check=lambda: docker, run_sql=run_sql
    )
    assert code == 2 and calls == []
    assert "Nothing was changed" in capsys.readouterr().out


def test_the_aging_script_has_no_interpolated_value() -> None:
    names = set(re.findall(r":'(\w+)'", closer.AGE_SQL))
    assert names == {"business", "zone", "months"}
    assert "{" not in closer.AGE_SQL and "%" not in closer.AGE_SQL


def test_close_says_docker_is_down_in_plain_words_not_the_class_name(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The simulator's psql raises its own error class when Docker is down; the owner
    reads its hint, not "Something unexpected went wrong (SimError)"."""
    sim: Any = importlib.import_module("whatsapp_sim")

    def down(sql: str, variables: Mapping[str, str], **kwargs: Any) -> list[str]:
        raise sim.SimError("Could not reach the local database. Is Docker running?")

    monkeypatch.setattr(sim, "local_psql", down)

    async def reach(*args: Any, **kwargs: Any) -> None:
        closer.local_psql("select 1", {})

    monkeypatch.setattr(closer, "command", reach)
    code = closer.main([], settings=LOCAL, docker_check=lambda: None)
    out = capsys.readouterr().out
    assert code == 1 and "Is Docker running?" in out and "SimError" not in out


def test_card_and_collect_refuse_a_stack_that_is_not_local_and_change_nothing(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """T457: both stop before anything is read, sent or written."""
    assert card.main(["--card", "approve"], settings=REMOTE) == 2
    assert collector.main([], settings=REMOTE) == 2
    assert capsys.readouterr().out.count("Nothing was") == 2


def test_collect_ages_only_with_docker_and_runs_no_sql_when_refused() -> None:
    calls: list[str] = []

    def run_sql(sql: str, variables: Mapping[str, str]) -> list[str]:
        calls.append(sql)
        return []

    code = collector.main(
        ["--age"],
        settings=LOCAL,
        docker_check=lambda: "Docker is not running",
        run_sql=run_sql,
    )
    assert code == 2 and calls == []


def test_the_collect_aging_script_has_no_interpolated_value() -> None:
    assert set(re.findall(r":'(\w+)'", collector.AGE_SQL)) == {"business", "days"}
    assert "{" not in collector.AGE_SQL and "%" not in collector.AGE_SQL


def test_the_card_script_needs_the_credentials_key_and_a_known_outcome(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert (
        card.main(["--card", "approve"], settings=LOCAL) == 1
    )  # no key on this machine
    assert "CONNECTION_CREDENTIALS_KEY" in capsys.readouterr().out
    with pytest.raises(SystemExit) as refused:
        card.main(["--card", "nope"], settings=LOCAL)
    assert refused.value.code == 2
