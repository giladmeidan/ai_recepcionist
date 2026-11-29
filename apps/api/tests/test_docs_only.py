"""`scripts/docs-only.sh` decides when CI may skip the stack and `make verify`
(owner decision, 2026-11-29). A docs-only pull request must never change what a test
reads, so every Markdown file a test opens has to be classified "full run"."""

import re
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = REPO_ROOT / "scripts" / "docs-only.sh"
TEST_ROOTS = [
    REPO_ROOT / "apps" / "api" / "tests",
    REPO_ROOT / "apps" / "workers" / "tests",
    REPO_ROOT / "packages" / "api-contracts" / "tests",
    REPO_ROOT / "tests",
]
# `REPO_ROOT / "docs" / "architecture" / "overview.md"`, or
# `REPO_ROOT / "docs/runbooks/x.md"`
_MD_READ = re.compile(r'ROOT((?:\s*/\s*"[^"]+")+)')


def docs_only(paths: list[str]) -> bool:
    result = subprocess.run(
        ["sh", str(SCRIPT)],
        input="".join(f"{p}\n" for p in paths),
        text=True,
        check=False,
    )
    assert result.returncode in (0, 1)
    return result.returncode == 0


@pytest.mark.parametrize(
    "paths",
    [
        ["HANDOFF.md"],
        ["tasks/BOARD.md", "tasks/T052-drop-rls-probe.md"],
        ["tasks/evidence/T024/he-sign-in-trailing-space-390.png"],
        ["docs/process/workflow.md", "docs/decisions/ADR-020-x.md"],
        [".claude/rules/database.md", "apps/web/README.md", "CLAUDE.md"],
    ],
)
def test_docs_only_accepts_documentation(paths: list[str]) -> None:
    assert docs_only(paths)


@pytest.mark.parametrize(
    "paths",
    [
        [],
        ["apps/api/src/aibos_api/app.py"],
        ["HANDOFF.md", "scripts/verify.sh"],
        ["docs/architecture/overview.md"],
        ["docs/runbooks/job-queue.md"],
        [".github/workflows/ci.yml"],
        [".claude/settings.json"],
        ["supabase/migrations/20261129000000_x.sql"],
        ["apps/web/messages/he.json"],
        ["README.txt"],
    ],
)
def test_docs_only_refuses_everything_else(paths: list[str]) -> None:
    assert not docs_only(paths)


def markdown_read_by_tests() -> set[str]:
    """Repository-relative Markdown paths that test code builds from the repo root."""
    found: set[str] = set()
    for root in TEST_ROOTS:
        for path in root.rglob("*.py"):
            for match in _MD_READ.finditer(path.read_text(encoding="utf-8")):
                parts = re.findall(r'"([^"]+)"', match.group(1))
                relative = "/".join(parts)
                if relative.endswith(".md"):
                    found.add(relative)
    return found


def test_every_markdown_file_a_test_reads_gets_the_full_run() -> None:
    read = markdown_read_by_tests()
    # the scan finds the two known readers, so it is looking in the right places
    assert {"docs/architecture/overview.md", "docs/runbooks/job-queue.md"} <= read
    fast = sorted(p for p in read if docs_only([p]))
    assert fast == [], (
        f"tests read {fast}, but scripts/docs-only.sh would let a docs-only pull "
        "request skip make verify for them; add their folder to its full-run list"
    )
