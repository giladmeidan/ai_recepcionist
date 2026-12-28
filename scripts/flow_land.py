"""`flow.py land` (T332): may this pull request be merged? Reads only, never merges."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from flow_files import (
    GITHUB_ACTIONS_APP,
    REPO_API,
    FlowError,
    gh,
    git,
    one_line,
    parse,
    questions,
    read,
    run,
    task_of,
    worktrees,
)

GUARDED_PREFIXES = (
    ".github/",
    "scripts/",
    ".gitleaks",
    ".claude/agents/",
    ".claude/skills/",
    "docs/process/",
)
GUARDED_FILES = ("Makefile", ".pre-commit-config.yaml", ".claude/settings.json")
GUARD_TESTS = ("test_ci_workflow.py", "test_docs_only.py")
# Comments go, string literals stay (dynamic SQL hides in them).
SQL_COMMENT = re.compile(r"('(?:[^']|'')*')|/\*.*?\*/|--[^\n]*", re.DOTALL)
# Red is what loses data or opens access. Replacing a constraint, index, function or
# trigger is not: the full-track review covers those (orchestrator, 2026-12-28).
RED_SQL = (
    (
        "drops",
        (
            r"\bdrop\s+(table|schema|column|materialized\s+view|type|database|owned)\b"
            # `alter table a drop b`: the word COLUMN is optional
            r"|\balter\s+table\b[^;]*?\bdrop(?!\s+(constraint|not|default|expression"
            r"|identity)\b)\s"
        ),
    ),
    ("deletes rows", r"\bdelete\s+from\b"),
    ("turns row security off", r"\b(disable|no\s+force)\s+row\s+level\s+security\b"),
    ("grants to anon", r"\bgrant\b[^;]*\bto\b[^;]*\banon\b"),
)
POLICY = r'\bpolicy\s+(?:if\s+exists\s+)?("[^"]+"|\w+)\s+on\s+(?:public\.)?([\w."]+)'
NO_EVIDENCE = (  # the placeholder of tasks/TEMPLATE.md
    "Per acceptance criterion: the command or steps, "
    "and the output lines that prove it."
)


def table_cells(line: str) -> list[str]:
    """A Markdown table row; a `|` inside backticks or after a backslash is text."""
    line = line.strip()[1:]
    if line.endswith("|") and not line.endswith("\\|"):
        line = line[:-1]
    cells, current, code = [], "", False
    for char in line:
        code ^= char == "`"
        if char == "|" and not code and not current.endswith("\\"):
            cells.append(current.strip())
            current = ""
        else:
            current += char
    if code:  # an unpaired backtick
        return [part.strip() for part in line.split("|")]
    return [*cells, current.strip()]


def section(text: str, heading: str) -> list[str]:
    """The lines under every `## <heading>...`, ignoring headings inside code."""
    lines = text.split("\n")
    fences = sum(line.lstrip().startswith("```") for line in lines) % 2 == 0
    inside, fenced, found = False, False, []
    for line in lines:
        if fences and line.lstrip().startswith("```"):
            fenced = not fenced
        elif not fenced and line.startswith("## "):
            inside = line[3:].strip().startswith(heading)
            continue
        if inside:
            found.append(line)
    return found


def unresolved_findings(body: str) -> list[str]:
    """Blockers and majors in the Review tables not marked `fixed in` or `dropped`."""
    found, header = [], None
    for line in section(body, "Review"):
        if not line.lstrip().startswith("|"):
            header = None
            continue
        cells = table_cells(line)
        if header is None:
            header = [c.strip("* ").lower() for c in cells]
            continue
        row = {name: cells[i] for i, name in enumerate(header) if i < len(cells)}
        severity = row.get("severity") or row.get("sev") or row.get("grade") or ""
        grave = re.search(r"\b(blocker|major)\b", severity, re.IGNORECASE)
        status = row.get("status") or row.get("result") or ""
        if grave and not re.match(r"[\W_]*(fixed in|dropped)\b", status, re.IGNORECASE):
            found.append(f"{one_line(cells[0], 30)} ({grave.group(1).lower()})")
    return found


def has_evidence(body: str) -> bool:
    lines = "\n".join(section(body, "Verification"))
    lines = re.sub(r"<!--.*?-->", "", lines, flags=re.DOTALL)
    return any(
        line.strip() not in ("", "---", NO_EVIDENCE) for line in lines.split("\n")
    )


def red_words(sql: str) -> list[str]:
    sql = SQL_COMMENT.sub(lambda m: m.group(1) or " ", sql).lower()
    found = [what for what, pattern in RED_SQL if re.search(pattern, sql)]
    made_again = set(re.findall(r"\bcreate\s+" + POLICY, sql))
    if set(re.findall(r"\bdrop\s+" + POLICY, sql)) - made_again:
        found.append("drops a policy for good")
    # A string, a privilege list or a trigger event only names truncating.
    code = re.sub(r"'(?:[^']|'')*'", "''", sql)
    code = re.sub(r"\b(grant|revoke)\b[^;]*?\bon\b", r"\1 on", code)
    code = re.sub(r"\b(before|after)\b[^;]*?\btruncate\b[^;]*?\bon\b", "on", code)
    if re.search(r"\btruncate\b", code):
        found.append("truncates")
    return found


def red_changes(files: list[dict[str, Any]]) -> list[str]:
    found = []
    for file in files:
        name = file["filename"]
        if not name.startswith("supabase/migrations/") or file.get("status") == (
            "removed"
        ):
            continue
        patch = file.get("patch")
        if patch is None:
            if file.get("additions", 1):
                found.append(f"{name}: GitHub does not show its diff, so read it")
            continue
        added = [line[1:] for line in patch.split("\n") if line.startswith("+")]
        words = red_words("\n".join(added))
        if words:
            found.append(f"{name} {' and '.join(words)}")
    return found


def is_guarded(path: str) -> bool:
    return (
        path.startswith(GUARDED_PREFIXES)
        or path in GUARDED_FILES
        or path.rsplit("/", 1)[-1] in GUARD_TESTS
    )


def docs_only(paths: list[str]) -> bool:
    """CI's own rule, from the copy beside this script (not the pull request's)."""
    script = Path(__file__).with_name("docs-only.sh")
    said = "".join(f"{path}\n" for path in paths).encode()
    try:
        run(["sh", str(script)], script.parent, 20, said)
    except FlowError:
        return False
    return True


def changed_files(root: Path, number: int) -> list[dict[str, Any]]:
    files: list[dict[str, Any]] = []
    for page in range(1, 31):  # GitHub lists at most 3000
        found = gh(root, f"{REPO_API}/pulls/{number}/files?per_page=100&page={page}")
        files += found
        if len(found) < 100:
            return files
    raise FlowError("more than 3000 changed files")


def land(root: Path, number: int, coordinator_read: str) -> tuple[bool, list[str]]:
    """Whether pull request `number` may be merged, and what to print. Reads only."""
    try:
        pull = gh(root, f"{REPO_API}/pulls/{number}")
    except FlowError as error:
        return False, [f"pull request #{number}: NOT READY", f"- {error}"]
    head, base = pull["head"], pull["base"]
    branch, sha = head["ref"], head["sha"]
    reasons: list[str] = []
    notes: list[str] = []
    if pull["state"] != "open":
        reasons.append("the pull request is not open")
    if pull["draft"]:
        reasons.append("it is a draft")
    if base["ref"] != "main":
        reasons.append(f"its base is {base['ref']}, not main")
    if (head.get("repo") or {}).get("full_name") != base["repo"]["full_name"]:
        reasons.append("its branch is in another repository")

    tree = next((t.path for t in worktrees(root) if t.branch == branch), root)
    if git(tree, "status", "--porcelain").strip():
        reasons.append(f"uncommitted changes in {tree}")
    local = git(tree, "rev-parse", "HEAD").strip()
    if local != sha:
        reasons.append(
            f"the local head {local[:8]} in {tree} is not the pull request head "
            f"{sha[:8]}: pull or push first"
        )
    try:
        behind = gh(root, f"{REPO_API}/compare/main...{sha}")["behind_by"]
        if behind:
            reasons.append(f"behind main by {behind} commit(s): bring main in")
    except FlowError as error:
        reasons.append(f"cannot tell whether it is behind main: {error}")
    try:
        answered = gh(root, f"{REPO_API}/commits/{sha}/check-runs?per_page=100")
        runs = [
            r
            for r in answered["check_runs"]
            if r["name"] == "verify" and r["app"]["id"] == GITHUB_ACTIONS_APP
        ]
        if not runs or any(r["conclusion"] != "success" for r in runs):
            reasons.append(f"verify is not green on {sha[:8]}")
    except FlowError as error:
        reasons.append(f"cannot read the checks: {error}")

    task = task_of(branch)
    path = next(iter(sorted((tree / "tasks").glob(f"{task}-*.md"))), None)
    meta, _, body = parse(read(path)) if path else ({}, [], "")
    asked = [q for q in questions(root) if q.task == task and q.kind == "decision"]
    tiers = ["Amber" if meta.get("track") == "full" else "Green"]
    try:
        files = changed_files(root, number)
    except FlowError as error:
        files, tiers = [], ["unknown"]
        reasons.append(f"cannot list the changed files: {error}")
    paths = [f["filename"] for f in files]
    paths += [f["previous_filename"] for f in files if "previous_filename" in f]
    # The coordinator's documentation branches have no task.
    documentation = branch.startswith("docs/") and docs_only(paths)
    if task is None and not documentation:
        reasons.append(
            f"the branch {branch} names no task (task/T###-slug), and it is not a "
            "docs/ branch that changes documentation only"
        )
    elif task is None:
        pass
    elif not meta:
        reasons.append(f"{task} has no task file with a status block")
    else:
        if meta.get("status") != "done":
            reasons.append(f"the block's status is {meta.get('status')}, not done")
        if str(number) not in re.findall(r"\d+", meta.get("pr", "")):
            reasons.append(f"the block's pr does not name #{number}")
        findings = unresolved_findings(body)
        if findings:
            reasons.append(
                f"review findings without `fixed in` or `dropped`: "
                f"{', '.join(findings)}"
            )
        waiting = [q.id for q in asked if q.status == "open"]
        if waiting:
            reasons.append(f"open decision(s): {', '.join(waiting)}")
        if meta.get("track") not in ("fast", "full"):
            reasons.append("the block has no track (fast or full)")
        elif meta["track"] == "full" and not has_evidence(body):
            reasons.append("full track, and the Verification section is empty")

    red = red_changes(files)
    if red:
        tiers.append("Red")
        answers = [
            f"{q.id}: {q.meta.get('answer')}" for q in asked if q.status == "answered"
        ]
        if answers:
            notes.append(f"Red ({'; '.join(red)}). The owner answered, check that it")
            notes.append(f"is about exactly this: {'; '.join(answers)}")
        else:
            reasons.append(
                f"Red ({'; '.join(red)}): needs an answered decision of {task}"
            )
    guarded = sorted(filter(is_guarded, paths))
    if guarded:
        tiers.append("Guarded")
        read_it = len(coordinator_read) >= 7 and sha.startswith(coordinator_read)
        if not read_it:
            reasons.append(
                f"Guarded ({', '.join(guarded[:4])}{' ...' if guarded[4:] else ''}): "
                f"the coordinator reads the diff, then runs flow.py land {number} "
                f"--coordinator-read {sha}"
            )

    about = f"pull request #{number} ({task or branch}) at {sha[:8]}"
    lines = [f"{about}: tier {', '.join(tiers)}", *notes]
    if reasons:
        return False, [*lines, "NOT READY", *(f"- {reason}" for reason in reasons)]
    return True, [*lines, f"READY: merge exactly this head, {sha}"]
