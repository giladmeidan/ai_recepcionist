"""The files `flow.py` reads and writes (T332): the status block on each task file, the
inbox, git's worktrees and main, `check` and the generated board. Python 3.9, standard
library only.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

# ruff: noqa: SIM905 - word lists read better as one line each

UTC = timezone.utc  # noqa: UP017 - datetime.UTC needs Python 3.11; this runs on 3.9
MIN_CHOICE_HOURS = 2  # the owner's "after two hours" (2026-12-28)
GH_TIMEOUT_SECONDS = 10.0
GITHUB_ACTIONS_APP = 15368  # the app whose `verify` check counts
REPO_API = "repos/{owner}/{repo}"  # gh fills these in from the checkout

TASK_KEYS = (
    "id title group track tags depends touches status lane branch pr done waits spend"
).split()
STATUSES = "todo planned building review verifying done blocked dropped".split()
INBOX_KEYS = "id kind asked stops go_after status answered answer".split()
KINDS = "decision choice check wording".split()
# One question in two checkouts: the higher rank wins.
RANK = {"open": 0, "defaulted": 1, "dropped": 2, "answered": 3}
QUESTION_ID = re.compile(r"(T\d{3,}|G)-(\d+)")
STAMP = "%Y-%m-%dT%H:%MZ"


class FlowError(Exception):
    """Something the caller should read; the command exits 1."""


def now() -> datetime:
    return datetime.now(UTC)


def waiting_file(root: Path, number: int) -> Path:
    """The note that pull request `number` waits for the coordinator's read."""
    return common_dir(root) / "flow" / f"waits-{number}.json"


def due_at(meta: dict[str, str]) -> datetime | None:
    """When a choice goes ahead: go_after, and never sooner than two hours."""
    go_after = parse_stamp(meta.get("go_after", ""))
    asked = parse_stamp(meta.get("asked", ""))
    if go_after is None or asked is None:
        return None
    return max(go_after, asked + timedelta(hours=MIN_CHOICE_HOURS))


def parse_stamp(text: str) -> datetime | None:
    try:
        return datetime.strptime(text, STAMP).replace(tzinfo=UTC)
    except ValueError:
        return None


def parse_date(text: str) -> date | None:
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def one_line(text: str, limit: int = 0) -> str:
    text = " ".join(text.split())
    return text[: limit - 3] + "..." if limit and len(text) > limit else text


def run(
    args: list[str], cwd: Path, timeout: float, stdin: bytes | None = None
) -> bytes:
    try:
        done = subprocess.run(
            args,
            cwd=cwd,
            input=stdin,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise FlowError(f"{args[0]} failed: {error}") from error
    if done.returncode != 0:
        said = done.stderr.decode("utf-8", "replace").strip().splitlines()
        raise FlowError(f"{args[0]} failed: {said[-1] if said else done.returncode}")
    return done.stdout


def git(cwd: Path, *args: str) -> str:
    command = ["git", "-c", "core.quotepath=off", *args]
    return run(command, cwd, 20).decode("utf-8", "replace")


def gh(cwd: Path, endpoint: str) -> Any:
    output = run(["gh", "api", endpoint], cwd, GH_TIMEOUT_SECONDS)
    try:
        return json.loads(output)
    except ValueError as error:
        raise FlowError(f"gh failed: {error}") from error


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def write_file(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".flow-")
    with os.fdopen(handle, "w", encoding="utf-8") as stream:
        stream.write(text)
    os.chmod(temporary, 0o644)
    os.replace(temporary, path)


def parse(text: str) -> tuple[dict[str, str], list[str], str]:
    """The flat front matter of a file, what is wrong with its form, and the rest."""
    lines = text.split("\n")
    if lines[0].rstrip() != "---":
        return {}, ["no status block"], text
    meta: dict[str, str] = {}
    problems: list[str] = []
    for number, line in enumerate(lines[1:], 2):
        if line.rstrip() == "---":
            return meta, problems, "\n".join(lines[number:])
        key, colon, value = line.partition(":")
        if not colon or not key or key != key.strip():
            problems.append(f"line {number} is not `key: value`")
        elif key in meta:
            problems.append(f"key twice: {key}")
        else:
            meta[key] = value.strip()
    return {}, ["the status block does not end"], text


def front_matter(meta: dict[str, str], keys: list[str]) -> str:
    lines = "".join(f"{key}: {meta.get(key, '')}".rstrip() + "\n" for key in keys)
    return f"---\n{lines}---\n"


def task_files(tree: Path) -> dict[str, str]:
    return {p.name: read(p) for p in sorted((tree / "tasks").glob("T[0-9]*.md"))}


def question_files(tree: Path) -> dict[str, str]:
    paths = sorted((tree / "tasks" / "inbox").glob("*.md"))
    return {p.name: read(p) for p in paths if p.name != "README.md"}


def block_of(tree: Path, task: str) -> dict[str, str] | None:
    for path in sorted((tree / "tasks").glob(f"{task}-*.md")):
        meta = parse(read(path))[0]
        if meta:
            return meta
    return None


def blocks(files: dict[str, str]) -> dict[str, dict[str, str]]:
    found = (parse(text)[0] for text in files.values())
    return {meta["id"]: meta for meta in found if meta.get("id")}


@dataclass(frozen=True)
class Worktree:
    path: Path
    branch: str


def repo_root(cwd: Path) -> Path:
    return Path(git(cwd, "rev-parse", "--show-toplevel").strip())


def common_dir(root: Path) -> Path:
    """The git directory every worktree shares."""
    return (root / git(root, "rev-parse", "--git-common-dir").strip()).resolve()


def worktrees(root: Path) -> list[Worktree]:
    found = []
    for entry in git(root, "worktree", "list", "--porcelain").split("\n\n"):
        fields = {}
        for line in entry.splitlines():
            key, _, value = line.partition(" ")
            fields[key] = value
        path = Path(fields.get("worktree", ""))
        if "worktree" in fields and "bare" not in fields and path.is_dir():
            branch = fields.get("branch", "").replace("refs/heads/", "", 1)
            found.append(Worktree(path, branch))
    return found


def task_of(branch: str) -> str | None:
    match = re.match(r"task/(T\d{3,})(?:-|$)", branch)
    return match.group(1) if match else None


def main_refs(root: Path) -> list[str]:
    """What main is here: origin/main first, then the local branch."""
    names = ("refs/remotes/origin/main", "refs/heads/main")
    return git(root, "for-each-ref", "--format=%(refname)", *names).split()[::-1]


def ref_files(root: Path, ref: str, folder: str) -> dict[str, str]:
    """The Markdown files of `folder` as `ref` has them, read in one git process."""
    listed = git(root, "ls-tree", "--name-only", ref, f"{folder}/").splitlines()
    names = [name for name in listed if name.endswith(".md")]
    if not names:
        return {}
    asked = "".join(f"{ref}:{name}\n" for name in names).encode()
    raw = run(["git", "cat-file", "--batch"], root, 20, asked)
    files, offset = {}, 0
    for name in names:
        end = raw.index(b"\n", offset)
        header = raw[offset:end].split()
        offset = end + 1
        if header[-1] != b"missing":
            size = int(header[2])
            files[Path(name).name] = raw[offset : offset + size].decode(
                "utf-8", "replace"
            )
            offset += size + 1
    return files


def key_problems(meta: dict[str, str], keys: list[str]) -> list[str]:
    missing = [f"missing key: {key}" for key in keys if key not in meta]
    return missing + [f"unknown key: {key}" for key in meta if key not in keys]


def spend_entries(text: str) -> list[tuple[date, float]] | None:
    """`2026-12-28 0.42; 2026-12-29 0.30`, or None when it is not written so."""
    entries = []
    for part in filter(None, (piece.strip() for piece in text.split(";"))):
        match = re.fullmatch(r"(\d{4}-\d{2}-\d{2}) +(\d+(?:\.\d+)?)", part)
        day = parse_date(match.group(1)) if match else None
        if match is None or day is None:
            return None
        entries.append((day, float(match.group(2))))
    return entries


def task_problems(
    name: str, meta: dict[str, str], markers: set[str] | None
) -> list[str]:
    problems = key_problems(meta, TASK_KEYS)
    status, group = meta.get("status", ""), meta.get("group", "")
    pr, done = meta.get("pr", ""), meta.get("done", "")
    if not name.startswith(f"{meta.get('id')}-"):
        problems.append("id does not match the file name")
    if status not in STATUSES:
        problems.append(f"unknown status: {status}")
    if meta.get("track", "") not in ("", "fast", "full"):
        problems.append("track is fast, full or empty")
    if not meta.get("title"):
        problems.append("title is empty")
    if not re.fullmatch(r"[a-z0-9-]+", group):
        problems.append("group is a short name like phase-3")
    elif markers is not None and status != "done" and group not in markers:
        problems.append(f"tasks/BOARD.md has no <!-- rows: {group} --> marker")
    if status == "blocked" and not meta.get("waits"):
        problems.append("blocked needs waits")
    if status == "done" and not (pr and done):
        problems.append("done needs pr and done")
    if pr and not re.fullmatch(r"\d+(, *\d+)*", pr):
        problems.append("pr is a number, or numbers with commas")
    if done and parse_date(done) is None:
        problems.append("done is a date, YYYY-MM-DD")
    if spend_entries(meta.get("spend", "")) is None:
        problems.append("spend is `YYYY-MM-DD 0.42; YYYY-MM-DD 0.30`")
    return problems


def question_problems(name: str, meta: dict[str, str], body: str) -> list[str]:
    problems = key_problems(meta, INBOX_KEYS)
    qid, kind = meta.get("id", ""), meta.get("kind", "")
    status, go_after = meta.get("status", ""), meta.get("go_after", "")
    if not QUESTION_ID.fullmatch(qid) or not name.startswith(f"{qid}-"):
        problems.append("id is T###-n or G-n and starts the file name")
    if kind not in KINDS:
        problems.append(f"unknown kind: {kind}")
    if status not in RANK:
        problems.append(f"unknown status: {status}")
    if parse_stamp(meta.get("asked", "")) is None:
        problems.append("asked is UTC, YYYY-MM-DDTHH:MMZ")
    if go_after and kind != "choice":
        problems.append("only a choice may have go_after")
    if kind == "choice" and parse_stamp(go_after) is None:
        problems.append("a choice needs go_after, YYYY-MM-DDTHH:MMZ")
    elif kind == "choice" and due_at(meta) not in (None, parse_stamp(go_after)):
        problems.append("go_after is at least two hours after asked")
    if status == "defaulted" and kind != "choice":
        problems.append("only a choice may be defaulted")
    closed = status in ("answered", "defaulted")
    if closed and not (meta.get("answered") and meta.get("answer")):
        problems.append(f"{status} needs answered and answer")
    if not meta.get("stops"):
        problems.append("stops is empty: say what waits, or nothing")
    if not body.strip() or "**Recommendation:**" not in body:
        problems.append("needs the question and a **Recommendation:** line")
    return problems


def board_markers(root: Path) -> set[str] | None:
    page = root / "tasks" / "BOARD.md"
    if not page.exists():
        return None
    return set(re.findall(r"^<!-- rows: ([a-z0-9-]+) -->", read(page), re.MULTILINE))


def check_tree(root: Path) -> list[str]:
    found: list[str] = []
    seen: dict[str, str] = {}
    markers = board_markers(root)
    for folder, files in (
        ("tasks", task_files(root)),
        ("tasks/inbox", question_files(root)),
    ):
        for name, text in files.items():
            meta, problems, body = parse(text)
            if meta:
                if folder == "tasks":
                    problems += task_problems(name, meta, markers)
                else:
                    problems += question_problems(name, meta, body)
            qid = meta.get("id")
            if qid:
                if qid in seen:
                    problems.append(f"duplicate ID {qid}, also in {seen[qid]}")
                seen[qid] = f"{folder}/{name}"
            found += [f"{folder}/{name}: {problem}" for problem in problems]
    return found


def cell(text: str) -> str:
    return re.sub(r"(?<!\\)\|", r"\\|", text) or "—"


def pull_requests(pr: str) -> str:
    numbers = [f"#{n}" for n in re.findall(r"\d+", pr)]
    if len(numbers) < 2:
        return f"pull request {''.join(numbers)}"
    return f"pull requests {', '.join(numbers[:-1])} and {numbers[-1]}"


def open_row(link: str, meta: dict[str, str]) -> str:
    tags = meta.get("tags", "")
    if "`" not in tags:
        tags = " ".join(f"`{tag}`" for tag in re.split(r"[,\s]+", tags) if tag)
    status, waits, pr = (meta.get(key, "") for key in ("status", "waits", "pr"))
    if waits:
        status += f": {waits}"
    if pr and f"#{pr}" not in waits:
        status += f", {pull_requests(pr)}"
    cells = [link, meta.get("title", ""), meta.get("track", ""), tags]
    cells += [meta.get("depends", ""), meta.get("touches", ""), status]
    return "| " + " | ".join(cell(text) for text in cells) + " |"


def done_row(link: str, meta: dict[str, str]) -> str:
    merged = f"{meta.get('done', '')}, {pull_requests(meta.get('pr', ''))}"
    if meta.get("waits"):
        merged += f"; {meta['waits']}"
    return f"| {link} | {cell(meta.get('title', ''))} | {cell(merged)} |"


def render_board(root: Path) -> str:
    rows: dict[str, list[str]] = {}
    done: list[tuple[str, int, int, str]] = []
    unreadable = 0
    for name, text in task_files(root).items():
        meta = parse(text)[0]
        number = re.match(r"T(\d+)", meta.get("id", ""))
        if not number:
            unreadable += 1
            continue
        link = f"[{meta['id']}]({name})"
        if meta.get("status") == "done":
            first = re.search(r"\d+", meta.get("pr", ""))
            key = (meta.get("done", ""), int(first.group()) if first else 0)
            done.append((*key, int(number.group(1)), done_row(link, meta)))
        else:
            rows.setdefault(meta.get("group", ""), []).append(open_row(link, meta))

    def table(match: re.Match[str]) -> str:
        if match.group(1):
            found = rows.get(match.group(1), [])
            head = (
                "| ID | What the owner can do when it is done | Track | Tags "
                "| Depends on | Touches | Status |\n|---|---|---|---|---|---|---|"
            )
        else:
            found = [entry[3] for entry in sorted(done)]
            head = "| ID | Task | Merged |\n|---|---|---|"
        return "\n".join([head, *found]) if found else "Nothing open here."

    page = read(root / "tasks" / "BOARD.md")
    body = re.sub(
        r"^<!-- (?:rows: ([a-z0-9-]+)|done) -->$", table, page, flags=re.MULTILINE
    )
    top = "<!-- Generated by `make board` from BOARD.md and the task files. -->\n\n"
    if unreadable:
        top += f"**{unreadable} task file(s) have no readable block: run `make board`"
        top += " after `python3 scripts/flow.py check`.**\n\n"
    return top + body


@dataclass(frozen=True)
class Question:
    meta: dict[str, str]
    body: str
    name: str
    tree: Worktree | None  # None: seen only on main

    @property
    def id(self) -> str:
        return self.meta["id"]

    @property
    def task(self) -> str:
        return self.id.rsplit("-", 1)[0]

    @property
    def status(self) -> str:
        return self.meta.get("status", "")

    @property
    def kind(self) -> str:
        return self.meta.get("kind", "")

    @property
    def text(self) -> str:
        return next((line for line in self.body.split("\n") if line.strip()), "")

    @property
    def recommendation(self) -> str:
        match = re.search(
            r"^\*\*Recommendation:\*\*[ \t]*(.*)$", self.body, re.MULTILINE
        )
        return match.group(1).strip() if match else ""


def question_copies(root: Path) -> dict[str, list[Question]]:
    sources: list[tuple[Worktree | None, dict[str, str]]] = [
        (tree, question_files(tree.path)) for tree in worktrees(root)
    ]
    sources += [(None, ref_files(root, r, "tasks/inbox")) for r in main_refs(root)]
    copies: dict[str, list[Question]] = {}
    for tree, files in sources:
        for name, text in files.items():
            meta, _, body = parse(text)
            if QUESTION_ID.fullmatch(meta.get("id", "")):
                question = Question(meta, body, name, tree)
                copies.setdefault(question.id, []).append(question)
    return copies


def settled(copies: list[Question]) -> Question:
    """One question in many checkouts: the copy that is no longer open wins. A decision
    in any copy stays a decision, and a decision never goes ahead by itself."""
    decision = any(q.kind == "decision" for q in copies)

    def rank(q: Question) -> tuple[int, bool]:
        gone_ahead = decision and q.status == "defaulted"
        return (-1 if gone_ahead else RANK.get(q.status, 0), q.tree is not None)

    best = max(copies, key=rank)
    if not decision:
        return best
    meta = best.meta | {"kind": "decision", "go_after": ""}
    if meta.get("status") == "defaulted":
        meta |= {"status": "open", "answered": "", "answer": ""}
    return Question(meta, best.body, best.name, best.tree)


def questions(root: Path) -> list[Question]:
    return [settled(copies) for copies in question_copies(root).values()]


def open_first(question: Question) -> tuple[bool, bool, int, str]:
    """What stops work first, then by kind and age."""
    kind = KINDS.index(question.kind) if question.kind in KINDS else len(KINDS)
    return (
        question.status != "open",
        question.meta.get("stops") == "nothing",
        kind,
        question.meta.get("asked", ""),
    )
