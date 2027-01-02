"""Which local stack this checkout uses (T391), for the tests and the evals.

`make up STACK=second` writes `AIBOS_STACK=second` into the root `.env`, beside the
`DATABASE_URL` of that same stack; no line means the main one. The stacks are listed in
`scripts/stacks.txt`. Only `.env` counts here, never the shell's environment: the name
must come from the same place as the address, or a test would clean up in one database
what it wrote in another.

Standard library only: the hooks' Python is macOS's 3.9.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
MAIN = "main"


def known(root: Path = REPO_ROOT) -> dict[str, tuple[str, int]]:
    """Name to project id and what is added to every port."""
    lines = (root / "scripts/stacks.txt").read_text(encoding="utf-8").splitlines()
    rows = [line.split() for line in lines if line and not line.startswith("#")]
    return {name: (project, int(offset)) for name, project, offset in rows}


def chosen(root: Path = REPO_ROOT) -> str:
    """The stack named in `.env`; the last non-empty line wins, as in stack.sh."""
    try:
        text = (root / ".env").read_text(encoding="utf-8")
    except FileNotFoundError:
        return MAIN
    names = re.findall(r"^AIBOS_STACK=([^\r\n]+)", text, re.MULTILINE)
    return names[-1] if names else MAIN


def project_id(root: Path = REPO_ROOT) -> str:
    """The Supabase project id. An unknown name is a KeyError, never main."""
    name = chosen(root)
    if name != MAIN:
        return known(root)[name][0]
    config = (root / "supabase/config.jsonc").read_text(encoding="utf-8")
    found = re.search(r'"project_id"\s*:\s*"([^"]+)"', config)
    if found is None:
        raise ValueError("supabase/config.jsonc has no project_id")
    return found[1]


def db_port(root: Path = REPO_ROOT) -> int:
    """The host port `DATABASE_URL` must have on this checkout's stack."""
    config = (root / "supabase/config.jsonc").read_text(encoding="utf-8")
    found = re.search(r'(?m)^  "db"\s*:\s*\{[^}]*?"port"\s*:\s*(\d+)', config)
    if found is None:
        raise ValueError("supabase/config.jsonc has no db.port")
    return int(found[1]) + known(root)[chosen(root)][1]


def db_container(root: Path = REPO_ROOT) -> str:
    return f"supabase_db_{project_id(root)}"
