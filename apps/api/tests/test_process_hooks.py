"""T333: the Claude Code hooks in `scripts/hooks`, run as Claude Code runs them (JSON
on stdin). No network, no stack. Nothing here runs a guarded command: the guard only
reads it.

Field names follow https://code.claude.com/docs/en/hooks ("PreToolUse input" and
"decision control", "SessionStart decision control", "Stop input" and "decision
control")."""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
# macOS's own python (3.9) when there is one: the hooks must run on it.
PYTHON = "/usr/bin/python3" if Path("/usr/bin/python3").exists() else sys.executable


@dataclass
class Hooks:
    """A copy of the hooks in a temporary checkout: own HOME, modes and flow.py."""

    root: Path

    def raw(
        self, script: str, stdin: str, *args: str
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [PYTHON, str(self.root / "scripts" / "hooks" / script), *args],
            input=stdin,
            capture_output=True,
            text=True,
            check=False,
            env={"HOME": str(self.root / "home"), "PATH": os.environ["PATH"]},
            timeout=60,
        )

    def run(self, script: str, payload: dict[str, Any]) -> Any:
        """The hook's JSON answer, or None when it printed nothing. Always exit 0."""
        done = self.raw(script, json.dumps(payload))
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout) if done.stdout.strip() else None

    def bash(self, command: str, background: bool = False, **extra: Any) -> Any:
        return self.run(
            "bash_guard.py",
            {
                "session_id": "s1",
                "cwd": "/w",
                "hook_event_name": "PreToolUse",
                "tool_name": "Bash",
                "tool_input": {"command": command, "run_in_background": background},
                **extra,
            },
        )

    def stop(self, **extra: Any) -> Any:
        return self.run(
            "stop_guard.py",
            {
                "session_id": "s1",
                "cwd": "/work/tree",
                "hook_event_name": "Stop",
                "stop_hook_active": False,
                "background_tasks": [],
                "session_crons": [],
                **extra,
            },
        )

    def modes(self, **modes: str) -> None:
        full = {"destructive": "warn", "sleep": "warn", "stop": "warn", **modes}
        (self.root / "scripts" / "hooks" / "modes.json").write_text(json.dumps(full))

    def flow(self, body: str) -> None:
        """A stand-in for T332's scripts/flow.py; it also records how it was called."""
        record = "import json, sys, pathlib\n"
        record += "argv = pathlib.Path(__file__).with_name('argv')\n"
        record += "argv.write_text(json.dumps(sys.argv[1:]))\n"
        (self.root / "scripts" / "flow.py").write_text(record + body)

    def flow_argv(self) -> Any:
        return json.loads((self.root / "scripts" / "argv").read_text())

    def log(self) -> list[dict[str, Any]]:
        path = self.root / "home" / ".cache" / "aibos" / "hooks.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text().splitlines()]


@pytest.fixture
def hooks(tmp_path: Path) -> Hooks:
    shutil.copytree(
        REPO_ROOT / "scripts" / "hooks",
        tmp_path / "scripts" / "hooks",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    # The guard reads the shared stack's name from its own checkout.
    (tmp_path / "supabase").mkdir()
    shutil.copy(REPO_ROOT / "supabase" / "config.jsonc", tmp_path / "supabase")
    shutil.copy(REPO_ROOT / "scripts" / "stacks.txt", tmp_path / "scripts")
    (tmp_path / "home").mkdir()
    return Hooks(tmp_path)


def rules(hooks: Hooks) -> list[str]:
    return [entry["rule"] for entry in hooks.log()]


@pytest.mark.parametrize(
    "command",
    [
        "git push --force",
        "git push -f origin task/T1-x",
        "git push -uf origin task/T1-x",
        "git push --force-with-lease=main origin main",
        "git push origin +task/T1-x",
        "git -C /some/dir push origin x --force",
        "cd /a && FOO=1 git -c core.x=1 push --force 2>&1 | tail -3",
        "make down",
        "cd /a; make -C /a down",
        "supabase stop",
        "pnpm exec supabase --agent no stop",
        "docker stop supabase_db_ai_recepcionist",
        "docker rm -f supabase_auth_ai_recepcionist",
        "docker kill $(docker ps -q --filter name=supabase)",
        "docker ps -q --filter name=supabase | xargs docker stop",
        "docker compose -p supabase_aibos down",
        "if true; then make down; fi",
        'echo "stopping: $(make down)"',
        "docker stop supabase_auth_ai_recepcionist",
        "(cd /tmp/probe && make up); make down",
        "x=$(cd /tmp && pwd); make down",
        "d=$(mktemp -d); git -C $d/clone push -f",
        "cd /private/tmp/x/scratchpad/clone && git push --force origin main",
        "cd /tmp/x && cd - && make down",
        "cd /tmp/x; cd; make down",
        # Function bodies, `case` arms and an empty program name.
        "f() { make down; }; f",
        "function f { make down; }; f",
        "case x in a) make down;; esac",
        '"" ; make down',
        "dir/\nmake down",
        # What `make down` runs, and the shared project by its id or label.
        "sh scripts/stack.sh down",
        "bash -x ./scripts/stack.sh down",
        "scripts/stack.sh down",
        "pnpm exec supabase stop --project-id ai_recepcionist",
        "supabase stop --project-id=$P",
        # The second stack (T391): another task may be testing on it.
        "make down STACK=second",
        "supabase stop --project-id aibos_second",
        "docker stop supabase_db_aibos_second",
        "cd /tmp/s2 && make down STACK=second",
        "cd /tmp/s2 && pnpm exec supabase stop --project-id aibos_second",
        "docker rm -f aibos_storage_ai_recepcionist",
        "supabase stop --all --project-id aibos_t214_probe",
        "docker stop $(docker ps -q -f label=com.supabase.cli.project=ai_recepcionist)",
    ],
)
def test_destructive_hits(hooks: Hooks, command: str) -> None:
    hooks.modes(destructive="enforce")

    answer = hooks.bash(command)

    assert answer["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert rules(hooks) == ["destructive"]


# A throwaway stack or repository: its own folder under a temporary directory.
SCRATCH_STOPS = [
    "cd /private/tmp/claude-501/x/scratchpad/probe && make down",
    "S=/tmp/s\ncd $S/probe && pnpm exec supabase --agent no stop --no-backup",
    "cd /tmp/a && cd $UNSET && supabase stop",
    "pnpm exec supabase --workdir /tmp/probe stop",
    "make -C /var/folders/ab/T/x down",
    "docker stop supabase_auth_aibos_t020_probe",
    "pnpm exec supabase --workdir=/tmp/probe stop",
    "pnpm exec supabase stop --project-id aibos_t214_probe --no-backup",
    "supabase stop --project-id=aibos_t214_probe",
    "docker rm -f $(docker ps -aq -f label=com.supabase.cli.project=aibos_t214_probe)",
]


@pytest.mark.parametrize(
    "command",
    [
        *SCRATCH_STOPS,
        "git push",
        "git push -u origin task/T333-hooks",
        "git push --follow-tags origin task/x-f",
        "git fetch -f origin",
        'git commit -m "no make down, no git push --force"',
        "git commit -m \"$(cat <<'EOF'\nNever `make down` or git push -f.\nEOF\n)\"",
        "grep -rn 'push --force' docs/",
        'rg "supabase stop" . # then: make down',
        "cat <<EOF > brief.md\nmake down\ngit push --force\nsupabase stop\nEOF",
        "cat <<-'END' | wc -l\n\tdocker stop supabase_db_aibos\n\tEND",
        "echo make down",
        "make status && make up",
        "sh scripts/stack.sh up",
        "supabase status",
        "docker stop my-scratch-pg",
        "docker rm -f t043-pg; docker ps --filter name=supabase",
        "docker exec -i supabase_db_ai_recepcionist psql -c 'drop table x'",
        "docker compose down",
    ],
)
def test_destructive_look_alikes_pass(hooks: Hooks, command: str) -> None:
    hooks.modes(destructive="enforce")

    assert hooks.bash(command) is None
    assert hooks.log() == []


@pytest.mark.parametrize(
    "command",
    [
        "sleep 30",
        "sleep 2m && gh pr checks 5",
        "cd /a && /bin/sleep 20; tail log",
        "until grep -q passed log; do sleep 2; done",
        "while ! curl -sf localhost:8010; do\n  sleep 1\ndone",
        "for i in $(seq 1 30); do gh run view; sleep 10; done | tail -5",
        "for i in 1 2 3; do grep -q ok log && echo $i && break; sleep 10; done",
        "while true; do for f in a b; do cat $f; sleep 5; done; done",
        "timeout 900 bash -c 'while true; do sleep 5; done'",
        "x=$(sleep 45; cat log)",
        'for i in $(seq 1 60); do echo "try $i"; gh pr checks 5; sleep 10; done',
        "for i in 1 2 3; do case $(cat f) in ok) break;; esac; sleep 5; done",
        "{ until grep -q ok log; do sleep 1; done; }",
        "up() { while ! nc -z localhost 1; do sleep 1; done; }; up",
    ],
)
def test_sleep_hits(hooks: Hooks, command: str) -> None:
    hooks.modes(sleep="enforce")

    answer = hooks.bash(command)

    reason = answer["hookSpecificOutput"]["permissionDecisionReason"]
    assert "1800000" in reason and "run_in_background" in reason
    assert "do not start it again" in reason
    assert rules(hooks) == ["sleep"]


@pytest.mark.parametrize(
    "command",
    [
        "sleep 5 && curl localhost:8010",
        "for f in a b; do echo $f; done; sleep 3",
        'while read -r u; do curl "$u"; sleep 1; done < urls.txt',
        'while IFS= read -r u; do curl "$u"; sleep 1; done < urls.txt',
        'for f in a b; do upload "$f" || exit 1; sleep 1; done',
        "for s in INT TERM; do ./run.sh & sleep 2; kill -$s $!; wait; done",
        'for port in 3000 3001; do serve "${port}" & sleep 1; done',
        "make start > log 2>&1 & sleep 10; curl localhost:3000",
        "(sleep 600; pkill -f x) > /dev/null 2>&1 &",
        "while :; do date; sleep 5; done &",
        'git commit -m "replace the until loop with sleep 60"',
        "cat > brief.md <<'EOF'\nuntil x; do sleep 60; done\nEOF",
        "echo done # sleep 60",
        "python3 -c 'import time; time.sleep(60)'",
    ],
)
def test_sleep_look_alikes_pass(hooks: Hooks, command: str) -> None:
    hooks.modes(sleep="enforce")

    assert hooks.bash(command) is None
    assert hooks.log() == []


def test_a_session_in_a_scratch_folder_may_stop_its_own_stack(hooks: Hooks) -> None:
    hooks.modes(destructive="enforce")

    assert hooks.bash("make down", cwd="/private/tmp/x/scratchpad/probe") is None


def test_sleep_in_a_background_call_is_allowed(hooks: Hooks) -> None:
    hooks.modes(sleep="enforce")

    assert hooks.bash("until grep -q ok log; do sleep 5; done", background=True) is None
    assert hooks.log() == []


@pytest.mark.parametrize("mode", ["off", "warn", "enforce"])
def test_bash_guard_modes(hooks: Hooks, mode: str) -> None:
    hooks.modes(destructive=mode, sleep="off")

    answer = hooks.bash("make down; sleep 60")

    if mode == "off":
        assert answer is None and hooks.log() == []
        return
    output = answer["hookSpecificOutput"]
    assert output["hookEventName"] == "PreToolUse"
    if mode == "warn":
        # The command runs: only context, no decision.
        assert set(output) == {"hookEventName", "additionalContext"}
        assert "shared" in output["additionalContext"]
    else:
        assert set(output) == {
            "hookEventName",
            "permissionDecision",
            "permissionDecisionReason",
        }
        assert output["permissionDecision"] == "deny"
    assert [(e["rule"], e["mode"]) for e in hooks.log()] == [("destructive", mode)]


def test_log_line_has_the_session_the_agent_and_no_secret(hooks: Hooks) -> None:
    # Built in pieces so the secret scan does not flag this file.
    secrets = ["sk-" + "ant-abc123def456", "hunter2", "A1b2C3d4" * 5, "s3cr3t-pw"]
    command = (
        f"ANTHROPIC_API_KEY={secrets[0]} PGPASSWORD={secrets[1]} "
        f"curl -H 'Authorization: Bearer {secrets[2]}' "
        f"postgres://u:{secrets[3]}@h/db && make down # " + "x" * 300
    )

    hooks.bash(command, agent_id="a1", agent_type="builder")
    hooks.bash("make down")

    first, second = hooks.log()
    assert set(first) == {"time", "rule", "mode", "session", "agent", "command"}
    assert (first["session"], first["agent"], second["agent"]) == (
        "s1",
        "subagent",
        "main",
    )
    assert len(first["command"]) <= 200
    assert "make down" in first["command"]
    for secret in secrets:
        assert secret not in first["command"]


# Built in pieces so the secret scan does not flag this file.
_LOGIN = "admin" + ":zq9x"


@pytest.mark.parametrize(
    "command",
    [
        "DB_PASS=" + "zq9x",
        "passphrase=" + "zq9x",
        "curl -u " + _LOGIN + " https://h",
        "curl --user '" + _LOGIN + "' https://h",
        "curl -H 'Authorization: token " + "zq9x' https://h",
        "gh secret set NAME --body " + "zq9x",
        "gh secret set NAME -R o/r -b'" + "a zq9x'",
    ],
)
def test_log_masks_the_secret(hooks: Hooks, command: str) -> None:
    hooks.bash(command + " ; make down")

    (entry,) = hooks.log()
    assert "zq9x" not in entry["command"]
    assert entry["command"].endswith("make down")


def test_only_its_owner_reads_the_log(hooks: Hooks) -> None:
    folder = hooks.root / "home" / ".cache" / "aibos"

    hooks.bash("make down")

    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    assert stat.S_IMODE((folder / "hooks.jsonl").stat().st_mode) == 0o600
    # Other tools keep files in the folder: an existing one is left as it is.
    folder.chmod(0o755)
    (folder / "hooks.jsonl").chmod(0o644)

    hooks.bash("make down")

    assert stat.S_IMODE(folder.stat().st_mode) == 0o755
    assert stat.S_IMODE((folder / "hooks.jsonl").stat().st_mode) == 0o600


@pytest.mark.parametrize(
    "script", ["bash_guard.py", "stop_guard.py", "session_start.py"]
)
@pytest.mark.parametrize("stdin", ["", "not json", "[1]", '{"tool_input": 7}'])
def test_broken_input_fails_open(hooks: Hooks, script: str, stdin: str) -> None:
    hooks.modes(destructive="enforce", sleep="enforce", stop="enforce")

    done = hooks.raw(script, stdin)

    assert (done.returncode, done.stdout) == (0, "")


def test_exception_is_logged(hooks: Hooks) -> None:
    hooks.raw("bash_guard.py", "not json")

    (entry,) = hooks.log()
    assert entry["rule"] == "error" and "bash_guard" in entry["command"]


def test_the_committed_modes_refuse_the_destructive_and_warn_of_the_rest(
    hooks: Hooks,
) -> None:
    committed = (REPO_ROOT / "scripts" / "hooks" / "modes.json").read_text("utf-8")
    hooks.modes(**json.loads(committed))

    for command in ("make down", "git push --force-with-lease origin task/T001-x"):
        refused = hooks.bash(command)["hookSpecificOutput"]
        assert refused["permissionDecision"] == "deny", command
    warned = hooks.bash("while true; do sleep 5; done")["hookSpecificOutput"]
    assert "permissionDecision" not in warned
    assert "a warning" in warned["additionalContext"]
    assert json.loads(committed)["stop"] == "warn"


def test_missing_modes_blocks_nothing_and_is_logged(hooks: Hooks) -> None:
    (hooks.root / "scripts" / "hooks" / "modes.json").unlink()
    hooks.flow('print(\'{"ok": false, "reason": "r"}\')\n')

    answer = hooks.bash("make down")

    assert "permissionDecision" not in answer["hookSpecificOutput"]
    assert hooks.stop() is None
    assert "error" in rules(hooks)


@pytest.mark.parametrize("script", ["stop_guard.py", "session_start.py"])
@pytest.mark.parametrize(
    "flow", [None, "raise SystemExit(3)\n", "print('nonsense {')\n"]
)
def test_missing_or_broken_flow_fails_open(
    hooks: Hooks, script: str, flow: str | None
) -> None:
    hooks.modes(stop="enforce")
    if flow is not None:
        hooks.flow(flow)

    done = hooks.raw(script, json.dumps({"cwd": "/w", "session_id": "s1"}))

    assert done.returncode == 0
    if script == "stop_guard.py":
        assert done.stdout == ""
        assert rules(hooks) == ["error"]


@pytest.mark.parametrize("mode", ["off", "warn", "enforce"])
def test_stop_modes(hooks: Hooks, mode: str) -> None:
    hooks.modes(stop=mode)
    hooks.flow('print(json.dumps({"ok": False, "reason": "Push your commits."}))\n')

    answer = hooks.stop()

    if mode == "enforce":
        assert answer == {"decision": "block", "reason": "Push your commits."}
    else:
        assert answer is None
    expected = [] if mode == "off" else [("stop", mode, "Push your commits.")]
    assert [(e["rule"], e["mode"], e["command"]) for e in hooks.log()] == expected


def test_stop_asks_flow_about_the_cwd_and_allows_a_quiet_one(hooks: Hooks) -> None:
    hooks.modes(stop="enforce")
    hooks.flow('print(json.dumps({"ok": True}))\n')

    assert hooks.stop() is None
    assert hooks.flow_argv() == ["quiet", "--cwd", "/work/tree"]
    assert hooks.log() == []


@pytest.mark.parametrize(
    "extra",
    [
        {"stop_hook_active": True},
        {"background_tasks": [{"id": "t", "type": "shell", "status": "running"}]},
        {"session_crons": [{"id": "c", "schedule": "* * * * *"}]},
    ],
)
def test_stop_is_allowed_without_asking_flow(
    hooks: Hooks, extra: dict[str, Any]
) -> None:
    hooks.modes(stop="enforce")
    hooks.flow('print(json.dumps({"ok": False, "reason": "no"}))\n')

    assert hooks.stop(**extra) is None
    assert not (hooks.root / "scripts" / "argv").exists()


def test_session_start_gives_the_brief_as_context(hooks: Hooks) -> None:
    hooks.flow("print('Branch task/T1-x, 2 commits not pushed.')\n")

    answer = hooks.run(
        "session_start.py",
        {"cwd": "/work/tree", "hook_event_name": "SessionStart", "source": "resume"},
    )

    assert answer == {
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": "Branch task/T1-x, 2 commits not pushed.",
        }
    }
    assert hooks.flow_argv() == ["brief", "--cwd", "/work/tree"]


def test_report_counts_recent_hits_per_rule(hooks: Hooks) -> None:
    hooks.bash("make down")
    hooks.bash("make down")
    hooks.bash("sleep 60")
    path = hooks.root / "home" / ".cache" / "aibos" / "hooks.jsonl"
    old = {"time": "2020-01-01T00:00:00+00:00", "rule": "stop", "command": "old"}
    with path.open("a") as log:
        log.write("half a li\n" + json.dumps(old) + "\n")

    done = hooks.raw("report.py", "", "--days", "7")

    assert done.returncode == 0, done.stderr
    assert "destructive: 2" in done.stdout
    assert "sleep: 1" in done.stdout
    assert "2x make down" in done.stdout
    assert "stop" not in done.stdout


def test_replay_counts_hits_in_transcripts(hooks: Hooks) -> None:
    def use(ident: str, command: str, background: bool = False) -> str:
        block = {
            "type": "tool_use",
            "id": ident,
            "name": "Bash",
            "input": {"command": command, "run_in_background": background},
        }
        line = {"type": "assistant", "message": {"content": [block]}}
        return json.dumps(line, separators=(",", ":"))

    folder = hooks.root / "transcripts"
    (folder / "s1" / "subagents").mkdir(parents=True)
    (folder / "s1.jsonl").write_text(
        "\n".join(
            [
                use("t1", "make down"),
                use("t2", "sleep 60"),
                use("t3", "sleep 60", background=True),
                use("t4", "ls"),
                "torn line",
            ]
        )
    )
    # A resumed session repeats lines of an earlier one: counted once.
    (folder / "s1" / "subagents" / "agent.jsonl").write_text(use("t1", "make down"))
    before = sorted(p.read_text() for p in folder.rglob("*.jsonl"))

    done = hooks.raw("replay.py", "", str(folder))

    assert done.returncode == 0, done.stderr
    assert "Bash commands: 4" in done.stdout
    assert "destructive: 1" in done.stdout
    assert "sleep: 1" in done.stdout
    assert "1x make down" in done.stdout
    assert sorted(p.read_text() for p in folder.rglob("*.jsonl")) == before


def test_settings_hold_only_env_and_hooks(hooks: Hooks) -> None:
    settings = json.loads((REPO_ROOT / ".claude" / "settings.json").read_text())

    assert set(settings) == {"env", "hooks"}
    assert settings["env"] == {
        "BASH_DEFAULT_TIMEOUT_MS": "600000",
        "BASH_MAX_TIMEOUT_MS": "1800000",
    }
    assert set(settings["hooks"]) == {"PreToolUse", "Stop", "SessionStart"}
    assert settings["hooks"]["PreToolUse"][0]["matcher"] == "Bash"


@pytest.mark.parametrize("event", ["PreToolUse", "Stop", "SessionStart"])
def test_settings_command_fails_open_when_the_script_is_missing(
    tmp_path: Path, event: str
) -> None:
    """python3 exits 2 for a missing file, and exit 2 from PreToolUse blocks the call: a
    checkout without the scripts (an older main) must not lose its Bash tool."""
    settings = json.loads((REPO_ROOT / ".claude" / "settings.json").read_text())
    (hook,) = settings["hooks"][event][0]["hooks"]

    done = subprocess.run(
        ["sh", "-c", hook["command"]],
        input="{}",
        capture_output=True,
        text=True,
        check=False,
        env={"CLAUDE_PROJECT_DIR": str(tmp_path), "PATH": os.environ["PATH"]},
    )

    assert (done.returncode, done.stdout) == (0, "")
    assert hook["timeout"] <= 30


def test_bash_guard_answers_quickly(hooks: Hooks) -> None:
    command = "cat > f <<'EOF'\n" + "a line of a file\n" * 2000 + "EOF\n"
    command += 'git commit -m "' + "words " * 3000 + '" && make down'

    def seconds() -> float:
        start = time.perf_counter()
        assert hooks.bash(command) is not None
        return time.perf_counter() - start

    assert min(seconds() for _ in range(5)) < 0.15
