"""Live mode and the tunnel (T318 step 6, criterion 8): the refusals that keep a live
run apart from the simulator, and the tunnel's command. Nothing here starts a server or
touches the network: the tunnel's process is a stub and `cloudflared` is never run."""

import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from tests.support.whatsapp_live_script import load_live

live = load_live()
REPO = Path(__file__).resolve().parents[3]

# Sentinels: none of them may appear in anything the script prints.
SECRET = "sentinel-app-secret-4471"
TOKEN = "sentinel-verify-token-9120"
KEY = "sentinel-credentials-key-3306"
API_KEY = "sentinel-model-key-8815"
WORKER_URL = "postgresql://sentinel-worker:sentinel-pw-2207@127.0.0.1:1/postgres"

GOOD = {
    "WHATSAPP_APP_SECRET": SECRET,
    "WHATSAPP_VERIFY_TOKEN": TOKEN,
    "CONNECTION_CREDENTIALS_KEY": KEY,
    "ANTHROPIC_API_KEY": API_KEY,
    "WORKER_DATABASE_URL": WORKER_URL,
}


def test_good_settings_have_nothing_to_refuse() -> None:
    assert live.problems(GOOD) == []


@pytest.mark.parametrize("flag", ["WHATSAPP_SIM", "WHATSAPP_GRAPH_FAKE"])
@pytest.mark.parametrize("on", ["1", "true", "yes", "on", "anything"])
def test_a_simulator_or_fake_graph_flag_that_is_on_is_refused(
    flag: str, on: str
) -> None:
    found = live.problems({**GOOD, flag: on})
    assert len(found) == 1 and found[0].startswith(f"{flag} is on")


@pytest.mark.parametrize("off", ["", "0", "false", "no", "off", "OFF"])
def test_a_flag_that_is_off_is_not_refused(off: str) -> None:
    assert (
        live.problems({**GOOD, "WHATSAPP_SIM": off, "WHATSAPP_GRAPH_FAKE": off}) == []
    )


@pytest.mark.parametrize("name", sorted(live.NEEDED))
@pytest.mark.parametrize("blank", [None, "", "   "])
def test_a_missing_or_blank_value_is_refused_by_name(
    name: str, blank: str | None
) -> None:
    values = dict(GOOD)
    if blank is None:
        del values[name]
    else:
        values[name] = blank
    found = live.problems(values)
    assert len(found) == 1 and found[0].startswith(f"{name} is missing")


@pytest.mark.parametrize(
    ("name", "test_value"),
    [
        ("WHATSAPP_APP_SECRET", "local-test-app-secret"),
        ("WHATSAPP_VERIFY_TOKEN", "local-test-verify-token"),
    ],
)
def test_the_local_test_values_are_refused(name: str, test_value: str) -> None:
    found = live.problems({**GOOD, name: test_value})
    assert len(found) == 1 and found[0].startswith(f"{name} is the local test value")
    assert test_value not in found[0].replace(f"{name} is the local test value", "")


def test_a_missing_worker_login_is_named_for_start_live(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """T043: the worker and the listener refuse to start without `WORKER_DATABASE_URL`,
    so `make start-live` says so first, by name and never with a value."""
    env = tmp_path / ".env"
    env.write_text(
        "\n".join(f"{k}={v}" for k, v in GOOD.items() if k != "WORKER_DATABASE_URL")
    )
    for name in GOOD:
        monkeypatch.delenv(name, raising=False)
    assert live.check(env) == 1
    seen = capsys.readouterr()
    assert "WORKER_DATABASE_URL is missing in .env" in seen.err
    assert "make up" in seen.err and "Nothing was started" in seen.err


def test_the_test_values_are_the_ones_make_start_uses() -> None:
    script = (REPO / "scripts" / "start.sh").read_text()
    for value in live.TEST_VALUES.values():
        assert value in script


def test_the_environment_wins_over_the_env_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = tmp_path / ".env"
    env.write_text("WHATSAPP_SIM=1\nWHATSAPP_APP_SECRET=from-the-file\n")
    monkeypatch.setenv("WHATSAPP_SIM", "0")
    monkeypatch.delenv("WHATSAPP_APP_SECRET", raising=False)
    values = live.read_values(env)
    assert (
        values["WHATSAPP_SIM"] == "0"
        and values["WHATSAPP_APP_SECRET"] == "from-the-file"
    )


def test_check_prints_names_and_never_a_value(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    env = tmp_path / ".env"
    env.write_text(
        "\n".join(f"{k}={v}" for k, v in GOOD.items())
        + "\nWHATSAPP_SIM=1\nWHATSAPP_GRAPH_FAKE=1\n"
    )
    for name in (*GOOD, "WHATSAPP_SIM", "WHATSAPP_GRAPH_FAKE"):
        monkeypatch.delenv(name, raising=False)
    assert live.check(env) == 1
    seen = capsys.readouterr()
    text = seen.out + seen.err
    assert "WHATSAPP_SIM is on" in text and "WHATSAPP_GRAPH_FAKE is on" in text
    assert "Nothing was started" in text
    for secret in (SECRET, TOKEN, KEY, API_KEY, WORKER_URL, "sentinel-pw-2207"):
        assert secret not in text
    env.write_text("\n".join(f"{k}={v}" for k, v in GOOD.items()))
    assert live.check(env) == 0
    again = capsys.readouterr()
    for secret in (SECRET, TOKEN, KEY, API_KEY, WORKER_URL, "sentinel-pw-2207"):
        assert secret not in again.out + again.err


# --- the whole script refuses before it starts anything ---


def run_start_live(extra: dict[str, str]) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("WHATSAPP_")}
    env.update({"WHATSAPP_LIVE": "1", **GOOD, **extra})
    return subprocess.run(
        ["sh", "scripts/start.sh"],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


@pytest.mark.skipif(
    shutil.which("uv") is None, reason="needs uv, as every test run does"
)
@pytest.mark.parametrize(
    ("extra", "named"),
    [
        ({"WHATSAPP_SIM": "1"}, "WHATSAPP_SIM is on"),
        ({"WHATSAPP_GRAPH_FAKE": "1"}, "WHATSAPP_GRAPH_FAKE is on"),
        ({"WHATSAPP_APP_SECRET": ""}, "WHATSAPP_APP_SECRET is missing"),
        ({"WHATSAPP_VERIFY_TOKEN": ""}, "WHATSAPP_VERIFY_TOKEN is missing"),
        (
            {"WHATSAPP_APP_SECRET": "local-test-app-secret"},
            "WHATSAPP_APP_SECRET is the local test value",
        ),
        (
            {"WHATSAPP_VERIFY_TOKEN": "local-test-verify-token"},
            "WHATSAPP_VERIFY_TOKEN is the local test value",
        ),
    ],
)
def test_start_live_refuses_each_bad_start_before_it_starts_anything(
    extra: dict[str, str], named: str
) -> None:
    done = run_start_live(extra)
    text = done.stdout + done.stderr
    if "Node 24 is needed" in text:
        pytest.skip(
            "this shell has no Node 24; the refusals themselves are pinned above"
        )
    assert done.returncode == 1
    assert named in text and "Nothing was started" in text
    # It stopped at the check: no stack, no server, and no value printed.
    assert "stack" not in text.lower().replace("nothing was started", "")
    for secret in (SECRET, TOKEN, KEY, API_KEY, WORKER_URL, "sentinel-pw-2207"):
        assert secret not in text


# --- what start.sh gives each process ---


def start_sh() -> str:
    return (REPO / "scripts" / "start.sh").read_text()


def test_live_mode_gives_the_api_and_worker_no_simulator_demo_calendar_or_webhook() -> (
    None
):
    script = start_sh()
    live_block = re.search(
        r'if \[ -n "\$LIVE" \]; then\n  WHATSAPP_ENV="([^"]+)"\n'
        r'  DEMO_CALENDAR="([^"]+)"\nfi',
        script,
    )
    assert live_block is not None
    assert dict(p.split("=") for p in live_block.group(1).split()) == {
        "WHATSAPP_WEBHOOK_ENABLED": "0",
        "WHATSAPP_SIM": "0",
        "WHATSAPP_GRAPH_FAKE": "0",
    }
    assert live_block.group(2) == "CALENDAR_DEMO=0"
    assert "WHATSAPP_APP_SECRET" not in live_block.group(0)


def test_the_listener_gets_the_webhook_on_and_no_secret_on_a_command_line() -> None:
    script = start_sh()
    line = re.search(
        r"^  env (APP_ENV=local WHATSAPP_WEBHOOK_ENABLED=1 [^\n]*?) \\\n"
        r"((?:    [A-Z_]+= \\\n)+)"
        r"    uv run [^\n]*create_webhook_listener[^\n]*\\\n"
        r'    --host 127\.0\.0\.1 --port "\$LISTENER_PORT"',
        script,
        re.MULTILINE,
    )
    assert line is not None
    first = line.group(1)
    assert "WHATSAPP_SIM=0" in first and "WHATSAPP_GRAPH_FAKE=0" in first
    assert "SECRET" not in first and "TOKEN" not in first
    # S2: the one process the internet reaches holds none of the three secrets it
    # never uses.
    assert dict(p.split("=", 1) for p in line.group(2).replace("\\", " ").split()) == {
        "CONNECTION_CREDENTIALS_KEY": "",
        "ANTHROPIC_API_KEY": "",
        "GOOGLE_OAUTH_CLIENT_SECRET": "",
    }


def test_only_the_listener_and_the_worker_hold_the_workers_login_in_live_mode() -> None:
    """T043 (ADR-044 decision 2): `make up` writes WORKER_DATABASE_URL into `.env`, and
    every process reads `.env`. In live mode the main API has the webhook off and must
    not hold the worker's login, so its command line blanks it (the environment wins
    over the file); the worker and the listener keep it. Plain `make start` blanks
    nothing: the simulator's webhook runs in the main API (the recorded residual)."""
    script = start_sh()
    assert re.search(
        r'^API_LOGINS=\n\[ -n "\$LIVE" \] && API_LOGINS="WORKER_DATABASE_URL="$',
        script,
        re.MULTILINE,
    )
    api = re.search(r"^env APP_ENV=local \$DEMO_CALENDAR [^\n]*$", script, re.MULTILINE)
    assert api is not None and "$API_LOGINS" in api.group(0)
    assert "uvicorn --factory aibos_api.app:create_app" in api.group(0)
    worker = re.search(
        r"^env APP_ENV=local WEBSITE_DEMO_SITES=1[^\n]*\n[^\n]*\n[^\n]*aibos_workers",
        script,
        re.MULTILINE,
    )
    assert worker is not None and "API_LOGINS" not in worker.group(0)
    assert "WORKER_DATABASE_URL" not in script.split("create_webhook_listener")[1]


def test_the_check_runs_before_the_stack_starts() -> None:
    script = start_sh()
    assert script.index("whatsapp_live.py check") < script.index("scripts/stack.sh up")


def test_plain_start_still_gives_the_simulator_and_the_demo_calendar() -> None:
    script = start_sh()
    assert re.search(r'^DEMO_CALENDAR="CALENDAR_DEMO=1"$', script, re.MULTILINE)
    assert re.search(
        r'^WHATSAPP_ENV="WHATSAPP_WEBHOOK_ENABLED=1 WHATSAPP_SIM=1 ',
        script,
        re.MULTILINE,
    )
    # Live mode is opt-in: only the make target (or the variable) turns it on.
    assert 'LIVE=\n[ "${WHATSAPP_LIVE:-}" = 1 ] && LIVE=1' in script
    makefile = (REPO / "Makefile").read_text()
    assert re.search(r"^start:.*\n\t@sh scripts/start\.sh$", makefile, re.MULTILINE)
    assert re.search(
        r"^start-live:.*\n\t@WHATSAPP_LIVE=1 sh scripts/start\.sh$",
        makefile,
        re.MULTILINE,
    )


def test_neither_live_target_is_in_the_verify_gate() -> None:
    gate = (REPO / "scripts" / "verify.sh").read_text()
    rule = re.search(
        r"^verify:[^\n]*\n(\t[^\n]*\n)*", (REPO / "Makefile").read_text(), re.MULTILINE
    )
    assert rule is not None
    for text in (gate, rule.group(0)):
        for name in ("start-live", "whatsapp-tunnel", "whatsapp_live", "cloudflared"):
            assert name not in text


# --- the tunnel ---


class Stub:
    def __init__(self, lines: list[str]) -> None:
        self.stdout = iter(lines)
        self.terminated = False

    def poll(self) -> int | None:
        return None if not self.terminated else 0

    def terminate(self) -> None:
        self.terminated = True

    def wait(self, timeout: float) -> int:
        return 0

    def kill(self) -> None:
        self.terminated = True


def test_the_tunnel_command_points_only_at_the_listener_port() -> None:
    assert live.tunnel_command("/bin/cloudflared", 8011) == [
        "/bin/cloudflared",
        "tunnel",
        "--url",
        "http://127.0.0.1:8011",
    ]
    assert live.LISTENER_PORT == 8011
    assert live.LISTENER_PORT != 8010  # never the normal API's port
    assert "LISTENER_PORT=8011" in start_sh()


def test_the_callback_url_is_the_tunnels_address_plus_the_webhook_path() -> None:
    line = "2026-12-17T10:00:00Z INF |  https://quiet-river-1234.trycloudflare.com  |"
    assert (
        live.callback_url(line)
        == "https://quiet-river-1234.trycloudflare.com/v1/webhooks/whatsapp"
    )
    assert (
        live.callback_url("INF Requesting new quick Tunnel on trycloudflare.com...")
        is None
    )


def test_a_dry_run_prints_the_command_and_starts_nothing(
    capsys: pytest.CaptureFixture[str],
) -> None:
    def boom(*_: Any) -> Any:
        raise AssertionError("a dry run started something")

    code = live.tunnel(
        8011,
        dry_run=True,
        which=lambda _: "/bin/cloudflared",
        listening=boom,
        spawn=boom,
    )
    out = capsys.readouterr().out
    assert code == 0 and "tunnel --url http://127.0.0.1:8011" in out


def test_without_cloudflared_it_says_so_and_starts_nothing(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert live.tunnel(8011, which=lambda _: None) == 1
    assert "not installed" in capsys.readouterr().err


def test_with_nothing_listening_it_says_to_start_the_app_and_starts_nothing(
    capsys: pytest.CaptureFixture[str],
) -> None:
    def boom(*_: Any) -> Any:
        raise AssertionError("it started cloudflared with no listener")

    code = live.tunnel(
        8011, which=lambda _: "/bin/cloudflared", listening=lambda _: False, spawn=boom
    )
    assert code == 1 and "make start-live" in capsys.readouterr().err


def test_it_prints_the_callback_url_and_no_other_line_of_the_tunnels_output(
    capsys: pytest.CaptureFixture[str],
) -> None:
    stub = Stub(
        [
            "INF Thank you for trying Cloudflare Tunnel.\n",
            "INF |  https://quiet-river-1234.trycloudflare.com  |\n",
            "INF Registered tunnel connection connIndex=0 connection=abc\n",
            "2026-12-17T10:00:01Z ERR failed to reach the edge\n",
        ]
    )
    seen: list[list[str]] = []

    def spawn(command: list[str]) -> Any:
        seen.append(command)
        return stub

    code = live.tunnel(
        8011, which=lambda _: "/bin/cloudflared", listening=lambda _: True, spawn=spawn
    )
    out = capsys.readouterr()
    assert code == 0
    assert seen == [["/bin/cloudflared", "tunnel", "--url", "http://127.0.0.1:8011"]]
    assert "https://quiet-river-1234.trycloudflare.com/v1/webhooks/whatsapp" in out.out
    assert "Registered tunnel" not in out.out + out.err
    assert "failed to reach the edge" in out.err
    assert "WHATSAPP_VERIFY_TOKEN" in out.out  # it names the variable, not a value


def test_a_tunnel_that_ends_without_an_address_fails(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = live.tunnel(
        8011,
        which=lambda _: "/bin/cloudflared",
        listening=lambda _: True,
        spawn=lambda _: Stub(["INF nothing useful\n"]),
    )
    assert code == 1
