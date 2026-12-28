"""Stop hook (T333): a session does not go quiet with unfinished work. `flow.py quiet`
decides what is unfinished; this asks it once per stop, and never twice in a row."""

from __future__ import annotations

import importlib
import json
from typing import Any

hooklib: Any = importlib.import_module("hooklib")


def hook(data: dict[str, Any]) -> object:
    # One nudge, never a trap. With work or a wake-up pending, it is not going quiet.
    if (
        data.get("stop_hook_active")
        or data.get("background_tasks")
        or data.get("session_crons")
    ):
        return None
    mode = hooklib.mode("stop", data)
    if mode == "off":
        return None
    quiet = json.loads(hooklib.flow("quiet", data)[1])
    if quiet["ok"] is not False:
        return None
    reason = str(quiet["reason"])
    hooklib.log("stop", mode, data, reason)
    return {"decision": "block", "reason": reason} if mode == "enforce" else None


if __name__ == "__main__":
    hooklib.run("stop_guard", hook)
