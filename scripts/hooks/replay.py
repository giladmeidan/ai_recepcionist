"""Runs `bash_guard`'s rules over the Bash commands of Claude Code transcripts (T333),
read only, so false alarms are visible before a rule is enforced:
`python3 scripts/hooks/replay.py <folder> [<folder> ...]`."""

from __future__ import annotations

import argparse
import importlib
import json
import os
from collections import Counter
from multiprocessing import Pool
from pathlib import Path
from typing import Any

hooklib: Any = importlib.import_module("hooklib")
bash_guard: Any = importlib.import_module("bash_guard")


def read(path: Path) -> list[tuple[str, list[str], str]]:
    """(tool use id, rules broken, command) of every Bash call in one transcript."""
    found = []
    with path.open(encoding="utf-8", errors="replace") as lines:
        for line in lines:
            if '"name":"Bash"' not in line:
                continue
            try:
                record = json.loads(line)
                for block in record["message"]["content"]:
                    if block["type"] == "tool_use" and block["name"] == "Bash":
                        given = block["input"]
                        command = given["command"]
                        background = bool(given.get("run_in_background"))
                        cwd = str(record.get("cwd", ""))
                        broken = list(bash_guard.check(command, background, cwd))
                        found.append((block["id"], broken, command))
            except (ValueError, KeyError, TypeError, RecursionError):
                continue  # a torn or foreign line
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", nargs="+", type=Path)
    paths = [
        path
        for folder in parser.parse_args().folders
        for path in sorted(folder.rglob("*.jsonl"))
    ]
    calls: dict[str, tuple[list[str], str]] = {}
    with Pool(min(6, os.cpu_count() or 1)) as pool:
        for found in pool.imap_unordered(read, paths, chunksize=4):
            # A resumed session repeats lines of an earlier transcript.
            calls.update({ident: (broken, cmd) for ident, broken, cmd in found})
    hits: Counter[str] = Counter()
    destructive: Counter[str] = Counter()
    for broken, command in calls.values():
        hits.update(broken)
        if "destructive" in broken:
            destructive[" ".join(hooklib.scrub(command).split())[:200]] += 1
    print(f"Transcripts: {len(paths)}. Bash commands: {len(calls)}.")
    for rule in ("destructive", "sleep"):
        print(f"{rule}: {hits[rule]}")
    print(f"\nDistinct destructive commands: {len(destructive)}")
    for command, count in destructive.most_common():
        print(f"  {count}x {command}")


if __name__ == "__main__":
    main()
