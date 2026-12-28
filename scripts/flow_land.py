"""`flow.py land` (T332): may this pull request be merged? Never merges; the only thing
it writes is the note that a Guarded change waits for the coordinator's read."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path
from shlex import quote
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
    waiting_file,
    worktrees,
    write_file,
)

GUARDED_PREFIXES = (".github/", "scripts/", ".gitleaks", ".claude/", "docs/process/")
GUARDED_FILES = ("Makefile", ".pre-commit-config.yaml")
GUARDED_NAMES = (  # wherever they are: the rules, the settings and the guards' tests
    "CLAUDE.md",
    "pyproject.toml",
    "conftest.py",
    "test_ci_workflow.py",
    "test_docs_only.py",
)
OWNERS_FILE = "docs/product/product_plan.md"  # only the owner changes it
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
    # `public` as a grantee, not as the schema of a `public.table`
    ("grants to anon or public", r"\bgrant\b[^;]*\bto\b[^;]*\b(anon|public)\b(?!\.)"),
)
POLICY = r'\bpolicy\s+(?:if\s+exists\s+)?("[^"]+"|\w+)\s+on\s+(?:public\.)?([\w."]+)'
# What `land` reads in a task file (tasks/TEMPLATE.md says the form). Anything it
# cannot read is a reason not to land.
SEPARATOR = re.compile(r"\|[\s:|-]*-[\s:|-]*")
GRADE = re.compile(
    r"[\W_]*(blocker|major|minor|nit|note|info|should fix)\b", re.IGNORECASE
)
GRAVE = re.compile(r"\b(blockers?|majors?)\b", re.IGNORECASE)
FIXED = re.compile(
    r"fixed in `?[0-9a-f]{7,40}`?(?:(?:,| and) `?[0-9a-f]{7,40}`?)*\.?", re.IGNORECASE
)
DROPPED = re.compile(r"dropped \((T\d{3,}-\d+)\)\.?", re.IGNORECASE)
COUNTS = re.compile(
    r"\b(\d+|no) (blockers?|majors?|minors?|nits?|notes?)"
    r"((,| and| or) (blockers?|majors?|minors?|nits?)\b)*",
    re.IGNORECASE,
)
NUMBERS = r"\d+(?:(?:\s*(?:,|&|and|to)\s*|[-–])\d+)*"
ENTRY = re.compile(
    rf"[\s>#*_-]*(?:AC|Criterion|Criteria)\s*#?\s*({NUMBERS})", re.IGNORECASE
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


def section(text: str, heading: str) -> list[str] | None:
    """The lines under every `## ` heading that matches, ignoring headings inside code
    and comments that start a line. None when there is no such heading."""
    lines = text.split("\n")
    fences = sum(line.lstrip().startswith("```") for line in lines) % 2 == 0
    inside, fenced, seen, found = False, False, False, []
    for line in lines:
        if fences and line.lstrip().startswith("```"):
            fenced = not fenced
        elif not fenced and line.startswith("## "):
            inside = bool(re.search(heading, line[3:].strip(), re.IGNORECASE))
            seen |= inside
            continue
        if inside:
            found.append(line)
    if not seen:
        return None
    comment = r"^[ \t]*<!--.*?-->"
    text = re.sub(comment, "", "\n".join(found), flags=re.DOTALL | re.MULTILINE)
    return text.split("\n")


def only_counts(line: str) -> bool:
    """`1 blocker, 7 majors`: a count, not a finding."""
    rest, counted = COUNTS.subn(" ", line)
    rest = re.sub(r"\b(counts?|findings?|total|and)\b", " ", rest, flags=re.IGNORECASE)
    return counted > 0 and not re.search(r"[^\W_]", rest)


def is_header(lines: list[str], index: int) -> bool:
    after = lines[index + 1].strip() if index + 1 < len(lines) else ""
    return bool(SEPARATOR.fullmatch(after))


def closed(status: str, on_branch: Callable[[str], bool], answered: set[str]) -> bool:
    """`fixed in <commits of the branch>` or `dropped (<the owner's answer>)`."""
    status = status.strip("*_ ")
    if FIXED.fullmatch(status):
        named = re.findall(r"\b[0-9a-f]{7,40}\b", status, re.IGNORECASE)
        return all(map(on_branch, named))
    dropped = DROPPED.fullmatch(status)
    return dropped is not None and dropped.group(1) in answered


def review_problems(
    body: str, on_branch: Callable[[str], bool], answered: set[str]
) -> list[str]:
    lines = section(body, r"\breview\b")
    if lines is None:
        return ["there is no Review section in the task file"]
    still_open, ungraded, loose = [], [], []
    header: list[str] | None = None  # outlives a blank line: it must not hide rows
    graded = False
    for index, line in enumerate(lines):
        row = line.strip()
        if line.startswith("#"):
            header = None
        if row.startswith("|"):
            if SEPARATOR.fullmatch(row):
                continue
            cells = table_cells(row)
            if is_header(lines, index):
                names = [cell.strip("*_ ").lower() for cell in cells]
                header = names if {"severity", "status"} <= set(names) else None
                if header:
                    continue
            elif header:
                if not any(cells):
                    continue
                values = dict(zip(header, cells))  # noqa: B905 (3.9 has no strict=)
                name = one_line(cells[0], 30) or "an unnamed row"
                severity = values.get("severity", "")
                if not GRADE.match(severity):
                    ungraded.append(name)
                    continue
                graded = True
                grave = GRAVE.search(severity)
                status = values.get("status", "")
                if grave and not closed(status, on_branch, answered):
                    still_open.append(f"{name} ({grave.group(1).lower()})")
                continue
        verdict = line.lstrip(" *_#>").lower().startswith("verdict")
        if GRAVE.search(line) and not verdict and not only_counts(line):
            loose.append(f"'{one_line(line, 60)}'")
    reasons = []
    if still_open:
        reasons.append(
            "review findings not closed (`fixed in <a commit of this branch>` or "
            f"`dropped (<answered decision of this task>)`): {', '.join(still_open)}"
        )
    if ungraded:
        reasons.append(
            "review rows whose severity is not blocker, major, minor, nit or note: "
            + ", ".join(ungraded)
        )
    if loose:
        reasons.append(
            "Review lines outside a Severity and Status table name a blocker or "
            f"major: {'; '.join(loose[:4])}"
        )
    if not graded and "No findings." not in (line.strip() for line in lines):
        reasons.append(
            "the Review section has no graded row and no line `No findings.`"
        )
    return reasons


def criteria(body: str) -> set[int]:
    """The numbers of the brief's acceptance criteria."""
    found, inside = set(), False
    for line in body.split("\n"):
        if line.startswith("#"):
            title = re.match(r"#{2,4}\s+Acceptance criteria", line, re.IGNORECASE)
            inside = title is not None
            continue
        number = re.match(r" ?(\d+)[.)](\s|$)", line)
        if inside and number:
            found.add(int(number.group(1)))
    return found


def numbers_of(spec: str) -> set[int]:
    """`1, 2 and 4-6` as numbers."""
    found: set[int] = set()
    for part in re.split(r"\s*(?:,|&|and)\s*", spec):
        ends = [int(number) for number in re.findall(r"\d+", part)]
        if len(ends) > 1 and 0 < ends[-1] - ends[0] < 100:
            ends = list(range(ends[0], ends[-1] + 1))
        found.update(ends)
    return found


def covered(lines: list[str]) -> set[int]:
    """The criteria with an entry: `AC 3: ...`, `Criterion 3: ...`, or a table row
    under an `AC` or `Criterion` column."""
    found: set[int] = set()
    by_number = False
    for index, line in enumerate(lines):
        row = line.strip()
        if row.startswith("|"):
            cell = table_cells(row)[0]
            if is_header(lines, index):
                by_number = cell.strip("*_ ").lower() in ("ac", "criterion")
                continue
            bare = re.match(r"[\W_]*(\d+)", cell) if by_number else None
            entry = bare or ENTRY.match(cell)
        else:
            by_number = by_number and not row
            entry = ENTRY.match(line)
        if entry:
            found |= numbers_of(entry.group(1))
    return found


def verification_problems(body: str, answered: set[str]) -> list[str]:
    lines = section(body, r"^verification") or []
    wanted = criteria(body)
    if not wanted:
        return ["full track, and the brief has no numbered `Acceptance criteria`"]
    reasons = []
    missing = sorted(wanted - covered(lines))
    if missing:
        reasons.append(
            "full track: Verification has no entry for criterion "
            f"{', '.join(map(str, missing))} (`AC 3: ...`, or a table row under an "
            "`AC` column)"
        )
    unproved = [
        f"'{one_line(line, 60)}'"
        for line in lines
        if re.search(r"\b(not run|unverified)\b", line, re.IGNORECASE)
    ]
    if unproved:
        reasons.append(
            f"full track: Verification says it was not done: {'; '.join(unproved[:3])}"
        )
    # A missed mark merges only on the owner's yes, named on the line itself.
    missed = [
        f"'{one_line(line, 60)}'"
        for line in lines
        if re.search(r"\bnot met\b", line, re.IGNORECASE)
        and not answered & set(re.findall(r"T\d{3,}-\d+", line))
    ]
    if missed:
        reasons.append(
            "full track: a criterion is not met, and the line names no answered "
            f"decision of this task: {'; '.join(missed[:3])}"
        )
    return reasons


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
        if OWNERS_FILE in (name, file.get("previous_filename")):
            found.append(f"{OWNERS_FILE} changes, which only the owner does")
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
        or path.rsplit("/", 1)[-1] in GUARDED_NAMES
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


def names_change(text: str, number: int, files: list[dict[str, Any]]) -> bool:
    """Whether a question is about this pull request or one of its migration files."""
    if re.search(rf"(#|\bPR|\bpull request)\s*#?{number}\b", text, re.IGNORECASE):
        return True
    return any(
        file["filename"].startswith("supabase/migrations/")
        and file["filename"].rsplit("/", 1)[-1] in text
        for file in files
    )


def land(
    root: Path, number: int, coordinator_read: str, owner_said: str
) -> tuple[bool, list[str]]:
    """Whether pull request `number` may be merged, and what to print."""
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
    fork = (head.get("repo") or {}).get("full_name") != base["repo"]["full_name"]
    if fork:
        reasons.append("its branch is in another repository")

    trees = worktrees(root)
    checkout = next((t.path for t in trees if t.branch == branch), None)
    tree = checkout or root
    local = git(tree, "rev-parse", "HEAD").strip()
    if checkout is None and local != sha:
        # Built on another machine. Reading `root` instead would give main's task file
        # and main's changes as this pull request's.
        missing = f"no checkout of {branch} here, and its task file is read from one"
        if not fork:
            # git lists the main checkout first, wherever this runs.
            slug = branch.rsplit("/", 1)[-1]
            folder = trees[0].path / ".claude" / "worktrees" / slug
            missing += (
                "; make one, then run this again: "
                f"git fetch origin {quote(f'{branch}:{branch}')} && "
                f"git worktree add {quote(str(folder))} {quote(branch)}"
            )
        reasons.append(missing)
        waiting_file(root, number).unlink(missing_ok=True)
        lines = [f"pull request #{number} at {sha[:8]}", "NOT READY"]
        return False, lines + [f"- {reason}" for reason in reasons]
    if git(tree, "status", "--porcelain").strip():
        reasons.append(f"uncommitted changes in {tree}")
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
    asked = [  # a docs/ branch has no task: the coordinator's own questions are G-n
        q for q in questions(root) if q.task == (task or "G") and q.kind == "decision"
    ]
    answered = {q.id: q for q in asked if q.status == "answered"}

    def on_branch(commit: str) -> bool:
        try:
            git(tree, "merge-base", "--is-ancestor", commit, local)
        except FlowError:
            return False
        return True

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
        reasons += review_problems(body, on_branch, set(answered))
        waiting = [q.id for q in asked if q.status == "open"]
        if waiting:
            reasons.append(f"open decision(s): {', '.join(waiting)}")
        if meta.get("track") not in ("fast", "full"):
            reasons.append("the block has no track (fast or full)")
        elif meta["track"] == "full":
            reasons += verification_problems(body, set(answered))

    red = red_changes(files)
    if red:
        tiers.append("Red")
        what = f"Red ({'; '.join(red)})"
        said = answered.get(owner_said)
        if not owner_said:
            reasons.append(
                f"{what}: name the owner's answered decision about it with "
                f"--owner-said <id>; its text names #{number} or the migration file"
            )
        elif said is None:
            reasons.append(
                f"{what}: {owner_said} is not an answered decision of {task}"
            )
        elif not names_change(said.text, number, files):
            reasons.append(
                f"{what}: {owner_said} does not name #{number} or a migration file"
            )
        else:
            notes += [
                f"{what}. {said.id} asked: {said.text}",
                f"The owner said: {said.meta.get('answer')}",
                "land only if this is a yes to exactly this change",
            ]
    guarded = sorted(filter(is_guarded, paths))
    waits = False
    if guarded:
        tiers.append("Guarded")
        read_it = len(coordinator_read) >= 7 and sha.startswith(coordinator_read)
        if not read_it:
            waits = not reasons
            reasons.append(
                f"Guarded ({', '.join(guarded[:4])}{' ...' if guarded[4:] else ''}): "
                f"the coordinator reads the diff, then runs, from an updated main "
                f"checkout, flow.py land {number} --coordinator-read {sha}"
            )
    note = waiting_file(root, number)
    if waits and task:
        note.parent.mkdir(parents=True, exist_ok=True)
        said_to_wait = {"task": task, "pr": number, "branch": branch, "sha": sha}
        write_file(note, json.dumps(said_to_wait))
    elif note.exists():
        note.unlink()

    about = f"pull request #{number} ({task or branch}) at {sha[:8]}"
    lines = [f"{about}: tier {', '.join(tiers)}", *notes]
    if reasons:
        return False, [*lines, "NOT READY", *(f"- {reason}" for reason in reasons)]
    return True, [*lines, f"READY: merge exactly this head, {sha}"]
