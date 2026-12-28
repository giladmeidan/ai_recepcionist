"""SessionStart hook (T333): a session starts with `flow.py brief`, the live status."""

from __future__ import annotations

import importlib
from typing import Any

hooklib: Any = importlib.import_module("hooklib")


def hook(data: dict[str, Any]) -> object:
    code, brief = hooklib.flow("brief", data)
    if code != 0 or not brief:
        hooklib.log("error", "", data, f"session_start: flow.py brief exited {code}")
        return None
    return {
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": brief,
        }
    }


if __name__ == "__main__":
    hooklib.run("session_start", hook)
