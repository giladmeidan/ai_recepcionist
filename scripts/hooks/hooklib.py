"""Shared by the Claude Code hooks (T333): modes, the hit log and failing open.

The hooks run under macOS's /usr/bin/python3 (3.9), standard library only. They are
guard rails for a co-operating agent, not a security boundary, so every failure lets the
work go on: exit 0, nothing blocked, a line in the log."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
LOG = Path.home() / ".cache" / "aibos" / "hooks.jsonl"

_WORD = r"(?:key|token|secret|pass(?:w(?:or)?d|phrase)?(?![a-z])|pwd|credential|auth)"
_SECRETS = [
    (
        re.compile(
            r"(?i)(authorization:\s*(?:(?:bearer|basic|token|apikey|digest)\s+)?)"
            r"[^\s\"']+"
        ),
        r"\1***",
    ),
    # `curl -u name:password`
    (
        re.compile(r"((?<!\S)(?:-u|--user)[\s=]*[\"']?[^\s:\"'/]*:)[^\s\"']+"),
        r"\1***",
    ),
    (
        re.compile(
            r"(\bgh\s+(?:secret|variable)\s+set\b[^\n;&|]*?(?<!\S)(?:--body|-b)[\s=]*)"
            r"(\"[^\"]*\"|'[^']*'|[^\s;&|]+)"
        ),
        r"\1***",
    ),
    (re.compile(r"(?i)\b(bearer|basic)\s+[\w.~+/=-]{8,}"), r"\1 ***"),
    (re.compile(r"(://[^/\s:@]*):[^/\s@]+@"), r"\1:***@"),
    (
        re.compile(rf"(?i)({_WORD}[\w-]*[\"']?\s*[=:]\s*)(\"[^\"]*\"|'[^']*'|\S+)"),
        r"\1***",
    ),
    (re.compile(rf"(?i)(--?[\w-]*{_WORD}\s+)\S+"), r"\1***"),
    (
        re.compile(
            r"\b(?:sk-|sb_secret_|sb_publishable_|gh[opsu]_|github_pat_|AIza|EAA"
            r"|AKIA|GOCSPX-|ya29\.|xox[abprs]-|eyJ)[\w.-]{6,}"
        ),
        "***",
    ),
    # Any other long run with both letters and digits.
    (
        re.compile(r"(?<![\w+=-])(?=[\w+=-]*\d)(?=[\w+=-]*[A-Za-z])[\w+=-]{32,}"),
        "***",
    ),
]


def scrub(text: str) -> str:
    for pattern, replacement in _SECRETS:
        text = pattern.sub(replacement, text)
    return text


def log(rule: str, mode: str, data: dict[str, Any], text: str) -> None:
    now = datetime.now(timezone.utc)  # noqa: UP017 (no datetime.UTC on 3.9)
    entry = {
        "time": now.isoformat(timespec="seconds"),
        "rule": rule,
        "mode": mode,
        "session": data.get("session_id"),
        # `agent_id` is only in the input of a hook that fired inside a subagent.
        "agent": "subagent" if data.get("agent_id") else "main",
        "command": scrub(text[:2000])[:200],
    }
    try:
        LOG.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        handle = os.open(LOG, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(handle, "a", encoding="utf-8") as file:
            os.fchmod(handle, 0o600)  # one that was there before, too
            file.write(json.dumps(entry) + "\n")
    except OSError:
        pass


def mode(rule: str, data: dict[str, Any]) -> str:
    """`off`, `warn` or `enforce`; `warn` (blocks nothing) when it cannot be read."""
    try:
        value = json.loads((HERE / "modes.json").read_text())[rule]
        if value in ("off", "warn", "enforce"):
            return str(value)
        problem = f"unknown mode {value!r}"
    except (OSError, ValueError, KeyError, TypeError) as error:
        problem = f"{type(error).__name__}: {error}"
    log("error", "", data, f"modes.json, {rule}: {problem}")
    return "warn"


def run(name: str, hook: Callable[[dict[str, Any]], object]) -> None:
    """Gives the hook its JSON input and prints its answer. Never fails the caller."""
    data: dict[str, Any] = {}
    try:
        read = json.loads(sys.stdin.buffer.read())
        if not isinstance(read, dict):
            raise TypeError("the input is not a JSON object")
        data = read
        answer = hook(data)
        if answer is not None:
            print(json.dumps(answer))
    except Exception as error:  # noqa: BLE001 (fail open, whatever it was)
        log("error", "", data, f"{name}: {type(error).__name__}: {error}")


def flow(verb: str, data: dict[str, Any]) -> tuple[int, str]:
    """`scripts/flow.py <verb> --cwd <cwd>` of the hooks' own checkout (T332)."""
    done = subprocess.run(
        [sys.executable, str(HERE.parent / "flow.py"), verb, "--cwd", data["cwd"]],
        capture_output=True,
        encoding="utf-8",
        timeout=15,
        check=False,
    )
    return done.returncode, done.stdout.strip()
