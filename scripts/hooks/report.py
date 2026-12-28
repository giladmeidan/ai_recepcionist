"""What the hooks of T333 caught: `python3 scripts/hooks/report.py [--days 7]`."""

from __future__ import annotations

import argparse
import importlib
import json
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any

hooklib: Any = importlib.import_module("hooklib")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=float, default=7)
    days = parser.parse_args().days
    now = datetime.now(timezone.utc)  # noqa: UP017 (3.9)
    since = now - timedelta(days=days)
    hits: dict[str, Counter[str]] = {}
    try:
        lines = hooklib.LOG.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        lines = []
    for line in lines:
        try:
            entry = json.loads(line)
            if datetime.fromisoformat(entry["time"]) >= since:
                command = " ".join(entry["command"].split())
                hits.setdefault(entry["rule"], Counter())[command] += 1
        except (ValueError, KeyError, TypeError):
            continue  # a torn or foreign line
    print(f"Hook hits, last {days:g} days ({hooklib.LOG}):")
    for rule, commands in sorted(hits.items()):
        print(f"\n{rule}: {sum(commands.values())}")
        for command, count in commands.most_common(5):
            print(f"  {count}x {command}")


if __name__ == "__main__":
    main()
