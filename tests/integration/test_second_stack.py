"""T391: a checkout that chose the second stack reaches it, and only it, everywhere.

Nothing here starts or stops a stack: the script's `status` and its lifted functions run
against scratch files."""

import os
import re
import subprocess
from pathlib import Path

import pytest

from tests.support import stack  # noqa: F401  (puts scripts/ on the path)

import stacks  # isort: skip

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = (REPO_ROOT / "scripts/stack.sh").read_text(encoding="utf-8")
MANAGED = "AIBOS_STACK_SIGNING_KEYS_PATH"


@pytest.fixture(scope="session", autouse=True)
def stack_is_up() -> None:
    """Replaces the conftest gate: these tests do not need a reachable database."""


@pytest.fixture
def checkout(tmp_path: Path) -> Path:
    for name in ("scripts/stacks.txt", "supabase/config.jsonc"):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_bytes((REPO_ROOT / name).read_bytes())
    return tmp_path


def head(checkout: Path, tail: str, **extra: str) -> subprocess.CompletedProcess[str]:
    """The script up to its first action, then `tail`, in a scratch checkout."""
    top = SCRIPT.split("\nfail() {")[0].replace("cmd=${1:-}", "cmd=status")
    env = {k: v for k, v in os.environ.items() if not re.match("AIBOS_|SUPABASE_", k)}
    return subprocess.run(
        ["sh", "-c", top + "\n" + tail],
        cwd=checkout,
        env=env | extra,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


SHOW = 'echo "$STACK_NAME $DB_CONTAINER $PORTS"'


def function(name: str) -> str:
    found = re.search(rf"^{name}\(\) \{{\n.*?^\}}\n", SCRIPT, re.DOTALL | re.MULTILINE)
    assert found is not None, name
    return found.group(0)


def test_no_line_in_env_is_the_main_stack_as_the_config_says(checkout: Path) -> None:
    out = head(checkout, SHOW).stdout
    assert out == (
        "main supabase_db_ai_recepcionist 54321:api 54322:postgres 54324:mailpit\n"
    )
    assert stacks.db_container(checkout) == "supabase_db_ai_recepcionist"


def test_the_line_in_env_moves_the_script_and_the_tests_together(
    checkout: Path,
) -> None:
    (checkout / ".env").write_text("AIBOS_STACK=\nA=1\nAIBOS_STACK=second\r\n")
    out = head(checkout, SHOW).stdout
    assert out == (
        "second supabase_db_aibos_second 56321:api 56322:postgres 56324:mailpit\n"
    )
    assert stacks.db_container(checkout) == "supabase_db_aibos_second"


@pytest.mark.parametrize("name", ["secnod", " second", "second # mine"])
def test_an_unknown_name_stops_and_never_means_main(checkout: Path, name: str) -> None:
    (checkout / ".env").write_text(f"AIBOS_STACK={name}\n")
    done = head(checkout, SHOW)
    assert done.returncode == 1 and f"no stack called '{name}'" in done.stdout
    with pytest.raises(KeyError):
        stacks.db_container(checkout)


def test_the_command_line_wins_over_env(checkout: Path) -> None:
    (checkout / ".env").write_text("AIBOS_STACK=second\n")
    assert head(checkout, SHOW, AIBOS_STACK="main").stdout.startswith("main ")


def test_no_two_stacks_share_a_port_or_a_project() -> None:
    config = (REPO_ROOT / "supabase/config.jsonc").read_text(encoding="utf-8")
    ports = {int(n) for n in re.findall(r'"\w*port"\s*:\s*(\d{5})', config)} | {54328}
    rows = stacks.known().values()
    every = [port + offset for _, offset in rows for port in ports]
    assert len(every) == len(set(every))
    assert len({project for project, _ in rows}) == len(rows)


def cli_env(checkout: Path, name: str, old: str) -> str:
    """supabase/.env.local after `up`'s write_cli_env, on stack `name`."""
    target = checkout / "supabase/.env.local"
    target.write_text(old)
    variables = re.search(r'^STACK_VARS=".*"$', SCRIPT, re.MULTILINE)
    assert variables is not None
    tail = "\n".join(
        [
            "fail() { echo FAIL $*; exit 1; }",
            "file_mode() { echo 600; }",
            variables.group(0),
            "SEC_JWK=/keys.json",
            function("load_stack_overrides"),
            function("write_cli_env"),
            'load_stack_overrides; echo "cli=$SUPABASE_PROJECT_ID"; write_cli_env',
        ]
    )
    done = head(checkout, tail, AIBOS_STACK=name)
    assert done.returncode == 0, done.stdout + done.stderr
    return done.stdout.splitlines()[0] + "\n" + target.read_text()


def test_a_manual_supabase_command_follows_and_comes_back(checkout: Path) -> None:
    second = cli_env(checkout, "second", "KEEP=1\n")
    for line in (
        "cli=aibos_second",
        "KEEP=1",
        "SUPABASE_PROJECT_ID=aibos_second",
        "SUPABASE_DB_PORT=56322",
        "SUPABASE_LOCAL_SMTP_SMTP_PORT=56325",
    ):
        assert line in second.splitlines()
    # Back on main: the old lines would still send the CLI to the second one, so main's
    # own values stand over them for this run, and the lines are gone after it.
    back = cli_env(checkout, "main", second.split("\n", 1)[1])
    assert back.splitlines()[0] == "cli=ai_recepcionist"
    assert "KEEP=1" in back and "SUPABASE_PROJECT_ID" not in back
    assert "SUPABASE_DB_PORT" not in back


def test_main_that_was_never_elsewhere_sets_no_override(checkout: Path) -> None:
    assert cli_env(checkout, "main", "KEEP=1\n").splitlines()[0] == "cli="


def start_of_up() -> str:
    """`cmd_up` until it needs Docker."""
    up = function("cmd_up").split("  require_docker up\n")[0] + "  echo went on\n}\n"
    stubs = """
fail() { echo "FAIL $*"; exit 1; }
check_app_role_name() { :; }
check_worker_role_name() { :; }
"""
    return stubs + up + "cmd_up"


def test_the_main_checkout_stays_on_the_main_stack(checkout: Path) -> None:
    git = checkout / ".git"
    git.mkdir()
    refused = head(checkout, start_of_up(), AIBOS_STACK="second")
    assert refused.returncode == 1 and "this is the main checkout" in refused.stdout
    assert head(checkout, start_of_up()).stdout == "went on\n"
    (checkout / ".env").write_text("AIBOS_STACK=second\n")  # one moved earlier:
    assert head(checkout, start_of_up()).returncode == 1  # it stops as well,
    back = head(checkout, start_of_up(), AIBOS_STACK="main")
    assert back.stdout == "went on\n"  # and can come back
    git.rmdir()
    git.write_text("gitdir: /elsewhere\n")  # a worktree
    assert head(checkout, start_of_up()).stdout == "went on\n"


def test_a_shared_env_file_is_not_moved(checkout: Path) -> None:
    shared = checkout / "shared.env"
    shared.write_text("KEEP=1\n")
    (checkout / ".env").symlink_to(shared)
    tail = start_of_up()
    moved = head(checkout, tail, AIBOS_STACK="second")
    assert moved.returncode == 1 and "is a symlink" in moved.stdout
    assert head(checkout, tail).stdout == "went on\n"  # staying is as before


def test_the_address_and_the_container_are_the_same_stack(checkout: Path) -> None:
    assert stacks.db_port(checkout) == 54322
    (checkout / ".env").write_text("AIBOS_STACK=second\n")
    assert stacks.db_port(checkout) == 56322


def test_make_takes_the_stack_from_its_command_line_only() -> None:
    def dry(*args: str, **extra: str) -> str:
        env = {k: v for k, v in os.environ.items() if k not in ("STACK", "MAKEFLAGS")}
        return subprocess.run(
            ["make", "-n", "up", *args],
            cwd=REPO_ROOT,
            env=env | extra,
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        ).stdout

    assert "AIBOS_STACK='second' sh scripts/stack.sh up" in dry("STACK=second")
    assert "AIBOS_STACK" not in dry(STACK="second")
    with pytest.raises(subprocess.CalledProcessError):  # not silently on main
        dry("STACK=second", "e2e")
