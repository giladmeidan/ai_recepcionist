"""The state of the work, read from plain files (T332, dev process v3).

check                              every status block and inbox file, exit 1 if wrong
board [--stdout]                   tasks/BOARD.generated.md from BOARD.md and the blocks
flow                               one line per lane, then the slot, spend and inbox
inbox [--all]                      what waits for the owner, what stops work first
ask <T###|G> --kind --question --recommend --stops
answer <id> --answer "..."         the owner's words
default <id>                       a choice goes ahead on the recommendation
wait <id> | wait slot | wait second   returns when there is something to do
slot take|release|show migration|second [--task T###]
land <pr> [--coordinator-read SHA] [--owner-said ID]   never merges
quiet --cwd P | brief --cwd P      for the hooks; they never fail

Standard library only and Python 3.9, because the hooks run it with macOS's
/usr/bin/python3. GitHub is read with `gh api` (REST): cloud machines block the
GraphQL that `gh pr` uses.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
import tempfile
import time
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import stacks
from flow_files import (
    GITHUB_ACTIONS_APP,
    INBOX_KEYS,
    KINDS,
    MIN_CHOICE_HOURS,
    QUESTION_ID,
    REPO_API,
    STAMP,
    FlowError,
    Question,
    Worktree,
    block_of,
    blocks,
    check_tree,
    common_dir,
    due_at,
    front_matter,
    gh,
    git,
    main_refs,
    now,
    one_line,
    open_first,
    parse_stamp,
    question_copies,
    questions,
    read,
    ref_files,
    render_board,
    repo_root,
    settled,
    spend_entries,
    task_files,
    task_of,
    worktrees,
    write_file,
)
from flow_land import land


def setting(name: str, default: float, low: float, high: float) -> float:
    """A limit the environment may change inside [low, high]; else the default."""
    raw = os.environ.get(name, "")
    if not raw:
        return default
    try:
        if low <= float(raw) <= high:
            return float(raw)
    except ValueError:
        pass
    print(
        f"flow: {name}={raw!r} is not between {low} and {high}; using {default}",
        file=sys.stderr,
    )
    return default


CHOICE_WAIT_HOURS = setting("FLOW_CHOICE_WAIT_HOURS", 2, MIN_CHOICE_HOURS, 72)
OVERRULE_DAYS = setting("FLOW_OVERRULE_DAYS", 7, 1, 90)
QUIET_MINUTES = setting("FLOW_QUIET_MINUTES", 60, 5, 1440)
WEEKLY_BUDGET_USD = setting("FLOW_WEEKLY_BUDGET_USD", 8, 0, 50)
MONTHLY_BUDGET_USD = setting("FLOW_MONTHLY_BUDGET_USD", 10, 0, 100)
POLL_SECONDS = setting("FLOW_POLL_SECONDS", 30, 0.05, 600)
IN_FLIGHT = ("planned", "building", "review", "verifying")
# migration: the main local stack. second: the second one, for tests (T391).
SLOTS = ("migration", "second")


def age(seconds: float) -> str:
    minutes = max(0, int(seconds // 60))
    if minutes < 60:
        return f"{minutes}m"
    return f"{minutes // 60}h" if minutes < 2880 else f"{minutes // 1440}d"


def recent(stamp: str) -> bool:
    when = parse_stamp(stamp)
    return when is not None and now() - when <= timedelta(days=OVERRULE_DAYS)


def inbox_lines(root: Path, everything: bool) -> list[str]:
    lines = []
    for q in sorted(questions(root), key=open_first):
        went = q.status == "defaulted" and recent(q.meta.get("answered", ""))
        if q.status != "open" and not went and not everything:
            continue
        head = f"{q.id}  {q.kind}"
        asked = parse_stamp(q.meta.get("asked", ""))
        if asked:
            head += f"  asked {age((now() - asked).total_seconds())} ago"
        head += f"  stops: {q.meta.get('stops', '')}"
        if went:
            head += (
                f"  [went ahead: {q.meta.get('answer', '')}] to overrule: flow.py "
                f'answer {q.id} --answer "..."'
            )
        elif q.status != "open":
            head += f"  [{q.status}: {q.meta.get('answer', '')}]"
        elif q.kind == "choice":
            head += f"  goes ahead at {q.meta.get('go_after', '')}"
        where = q.tree.path / "tasks" / "inbox" / q.name if q.tree else "on main"
        lines += [head, f"    {q.text}"]
        lines += [f"    Recommendation: {q.recommendation}", f"    {where}"]
    return lines or ["inbox: nothing waits for you"]


def ask(
    root: Path, task: str, kind: str, question: str, recommend: str, stops: str
) -> Path:
    if not re.fullmatch(r"T\d{3,}|G", task):
        raise FlowError("the task is T### or G")
    question, recommend = one_line(question), one_line(recommend)
    if not question or not recommend:
        raise FlowError("--question and --recommend must say something")
    used = [
        int(match.group(2))
        for match in map(QUESTION_ID.fullmatch, question_copies(root))
        if match and match.group(1) == task
    ]
    not_on_main(root)
    number = max(used, default=0) + 1
    taken = common_dir(root) / "flow" / "ids"
    taken.mkdir(parents=True, exist_ok=True)
    while True:  # two sessions asking at once get two numbers
        try:
            (taken / f"{task}-{number}").touch(exist_ok=False)
            break
        except FileExistsError:
            number += 1
    asked = now().replace(second=0, microsecond=0)
    later = asked + timedelta(hours=CHOICE_WAIT_HOURS)
    meta = {
        "id": f"{task}-{number}",
        "kind": kind,
        "asked": asked.strftime(STAMP),
        "stops": one_line(stops) or "nothing",
        "go_after": later.strftime(STAMP) if kind == "choice" else "",
        "status": "open",
    }
    slug = "-".join(re.findall(r"[a-z0-9]+", question.lower())[:5]) or "question"
    path = root / "tasks" / "inbox" / f"{meta['id']}-{slug[:40]}.md"
    body = f"{question}\n\n**Recommendation:** {recommend}\n"
    write_file(path, front_matter(meta, INBOX_KEYS) + body)
    return path


def not_on_main(tree: Path) -> Path:
    if git(tree, "branch", "--show-current").strip() == "main":
        raise FlowError(
            f"{tree} is on main, where nothing is written: run it from a docs/ worktree"
        )
    return tree


def settle(
    root: Path, qid: str, status: str, words: str, was: tuple[str, ...] = ("open",)
) -> Path:
    """Close a question on its task's own branch while that task is not done on main,
    else in the caller's checkout."""
    copies = question_copies(root).get(qid)
    if not copies:
        raise FlowError(f"no question {qid}")
    question = settled(copies)
    if question.status not in was:
        raise FlowError(f"{qid} is not open: it is {question.status}")
    if status == "defaulted":
        if question.kind != "choice":
            raise FlowError(
                f"{qid} is a {question.kind}: only a choice may be defaulted"
            )
        due = due_at(question.meta)
        if due is None or now() < due:
            said = due.strftime(STAMP) if due else question.meta.get("go_after")
            raise FlowError(f"{qid} goes ahead at {said}, not before")
        words = question.recommendation
    here = root.resolve()
    held_by = [c.tree.path for c in copies if c.tree is not None]
    lanes_own = [
        c.tree.path
        for c in copies
        if c.tree is not None and task_of(c.tree.branch) == question.task
    ]
    if main_blocks(root).get(question.task, {}).get("status") == "done":
        lanes_own = []
    tree = next(iter(sorted(lanes_own, key=lambda p: p.resolve() != here)), root)
    on_main = any(c.tree is None for c in copies)
    if on_main and here == tree.resolve() and here not in map(Path.resolve, held_by):
        raise FlowError(f"{qid} is only on main: bring main into this checkout first")
    path = not_on_main(tree) / "tasks" / "inbox" / question.name
    meta = question.meta | {
        "status": status,
        "answered": now().strftime(STAMP),
        "answer": one_line(words),
    }
    write_file(path, front_matter(meta, INBOX_KEYS) + question.body)
    return path


def answer(root: Path, qid: str, words: str) -> Path:
    """The owner's words; also over a choice that already went ahead."""
    if not words.strip():
        raise FlowError("--answer is empty")
    return settle(root, qid, "answered", words, ("open", "defaulted"))


def default(root: Path, qid: str) -> Path:
    return settle(root, qid, "defaulted", "")


def slot_file(root: Path, name: str) -> Path:
    return common_dir(root) / "flow" / f"slot-{name}.json"


def holder(root: Path, name: str) -> dict[str, str] | None:
    try:
        found: dict[str, str] = json.loads(read(slot_file(root, name)))
    except FileNotFoundError:
        return None
    except ValueError:
        found = {}
    return {"task": "unknown", "since": "?", "tree": "?"} | found


def held(root: Path, name: str) -> str:
    who = holder(root, name)
    if who is None:
        return "free"
    said = f"held by {who['task']} since {who['since']} ({who['tree']})"
    if gone(who):
        said += (
            "; its worktree is gone: the coordinator runs flow.py slot release "
            f"{name} --task {who['task']}"
        )
    return said


def gone(who: dict[str, str]) -> bool:
    return who["tree"] != "?" and not Path(who["tree"]).is_dir()


def take_slot(root: Path, name: str, task: str) -> None:
    path = slot_file(root, name)
    since = now().strftime(STAMP)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".slot-")
    with os.fdopen(handle, "w", encoding="utf-8") as stream:
        json.dump({"task": task, "since": since, "tree": str(root)}, stream)
    try:
        os.link(temporary, path)  # atomic, and fails when the slot is held
    except FileExistsError:
        raise FlowError(f"the {name} slot is {held(root, name)}") from None
    finally:
        os.unlink(temporary)


def on_main_stack(start: Path) -> None:
    """The migration slot is the main stack's: on the second one (T391) the migration
    and the whole suite would pass there, and the main database would get neither."""
    top = next((p for p in (start, *start.parents) if (p / ".git").exists()), start)
    if stacks.chosen(top) != stacks.MAIN:
        raise FlowError(
            f"this worktree uses the {stacks.chosen(top)} stack; a migration goes to "
            "the main one. Run: make up STACK=main, then take the slot"
        )


def release_slot(root: Path, name: str, task: str) -> None:
    who = holder(root, name)
    if who is None:
        return
    if who["task"] != task:
        raise FlowError(f"the {name} slot is {held(root, name)}, not yours to release")
    slot_file(root, name).unlink()


def wait_for(root: Path, target: str) -> str:
    seen = False
    while True:
        pause = POLL_SECONDS
        if target in ("slot", "second"):
            name = "migration" if target == "slot" else target
            who = holder(root, name)
            if who is None:
                return f"the {name} slot is free"
            if gone(who):
                raise FlowError(f"the {name} slot is {held(root, name)}")
        else:
            copies = question_copies(root).get(target)
            if not copies and not seen:
                raise FlowError(f"no question {target}")
            if copies:
                seen = True
                question = settled(copies)
                if question.status != "open":
                    said = question.meta.get("answer", "")
                    return f"{target} {question.status}: {said}"
                due = due_at(question.meta)
                if question.kind == "choice" and due:
                    left = (due - now()).total_seconds()
                    if left <= 0:
                        return (
                            f"{target}: no answer by {due.strftime(STAMP)}; go "
                            f"ahead on the recommendation: {question.recommendation} "
                            f"(record it: flow.py default {target})"
                        )
                    pause = min(pause, left)
        time.sleep(pause)


@dataclass(frozen=True)
class Lane:
    task: str
    meta: dict[str, str]
    pull: dict[str, Any] | None
    tree: Worktree | None


def main_blocks(root: Path) -> dict[str, dict[str, str]]:
    for ref in main_refs(root):
        found = blocks(ref_files(root, ref, "tasks"))
        if found:
            return found
    return {}


def lanes(root: Path, pulls: list[dict[str, Any]]) -> tuple[list[Lane], list[str]]:
    """Task branches with a worktree, then open pull requests with none; and the
    names of worktrees whose task is already merged."""
    on_main, here = main_blocks(root), blocks(task_files(root))
    open_pulls = {  # the repository is public: a fork's branch name is not ours
        pull["head"]["ref"]: pull
        for pull in pulls
        if (pull["head"].get("repo") or {}).get("full_name")
        == pull["base"]["repo"]["full_name"]
    }
    found: list[Lane] = []
    finished: list[str] = []
    for tree in worktrees(root):
        task = task_of(tree.branch)
        if task is None:
            continue
        own = block_of(tree.path, task)
        merged = on_main.get(task, {})
        pull = open_pulls.pop(tree.branch, None)
        meta = own or merged or here.get(task, {})
        # An old worktree has no block; a new one may hold follow-up work.
        over = meta.get("status") == "done" and (
            own is None or merged.get("status") == "done"
        )
        if over and pull is None:
            finished.append(f"{task} ({tree.path.name})")
        else:
            found.append(Lane(task, meta, pull, tree))
    for branch, pull in open_pulls.items():
        task = task_of(branch) or f"#{pull['number']}"
        found.append(Lane(task, here.get(task) or on_main.get(task, {}), pull, None))
    return sorted(found, key=lambda lane: lane.task), finished


def last_activity(tree: Path) -> float:
    """The newest of: HEAD's last move, its commit, and any uncommitted file."""
    times = [0.0]
    for args in (
        ("log", "-1", "--format=%ct"),
        ("reflog", "-1", "--date=unix", "--format=%gd"),
    ):
        try:
            number = re.search(r"\d{6,}", git(tree, *args))
        except FlowError:
            continue
        if number:
            times.append(float(number.group()))
    changed = git(
        tree, "--no-optional-locks", "status", "--porcelain", "-z", "-uall"
    ).split("\0")
    for entry in changed:
        try:
            times.append((tree / entry[3:]).stat().st_mtime if entry[3:] else 0.0)
        except OSError:
            continue
    return max(times)


def ci_state(root: Path, sha: str) -> str:
    answered = gh(root, f"{REPO_API}/commits/{sha}/check-runs?per_page=100")
    runs = [r for r in answered["check_runs"] if r["app"]["id"] == GITHUB_ACTIONS_APP]
    bad = ("failure", "cancelled", "timed_out", "action_required", "startup_failure")
    if any(r["conclusion"] in bad for r in runs):
        return "red"
    if any(r["name"] == "verify" and r["conclusion"] == "success" for r in runs):
        return "green"
    return "running" if any(r["status"] != "completed" for r in runs) else "none"


def spent(root: Path) -> list[tuple[date, float]]:
    """Every `spend:` entry once, whichever checkouts hold the task file."""
    sources = [task_files(tree.path) for tree in worktrees(root)]
    sources += [ref_files(root, ref, "tasks") for ref in main_refs(root)]
    per_task: dict[str, Counter[tuple[date, float]]] = {}
    for files in sources:
        for task, meta in blocks(files).items():
            entries = Counter(spend_entries(meta.get("spend", "")) or [])
            per_task[task] = per_task.get(task, Counter()) | entries
    return [entry for found in per_task.values() for entry in found.elements()]


def spend_line(entries: Iterable[tuple[date, float]]) -> str:
    today = now().date()
    week = month = 0.0
    for day, usd in entries:
        week += usd if day > today - timedelta(days=7) else 0.0
        month += usd if (day.year, day.month) == (today.year, today.month) else 0.0
    over = week > WEEKLY_BUDGET_USD or month > MONTHLY_BUDGET_USD
    return (
        f"Haiku spend: last 7 days {week:.2f} of {WEEKLY_BUDGET_USD:.2f} USD, this "
        f"month {month:.2f} of {MONTHLY_BUDGET_USD:.2f} USD (as the task files "
        f"record it){'  OVER BUDGET' if over else ''}"
    )


def flow_lines(root: Path) -> list[str]:
    trouble = ""
    try:
        pulls = gh(root, f"{REPO_API}/pulls?state=open&per_page=100")
    except FlowError as error:
        pulls, trouble = [], str(error)
    found, finished = lanes(root, pulls)
    asking = [q for q in questions(root) if q.status == "open"]
    reads = waiting_reads(root)
    lines = []
    for lane in found:
        status = lane.meta.get("status", "?")
        times = [last_activity(lane.tree.path)] if lane.tree else []
        pr, ci = "no PR" if not trouble else "PR ?", "-"
        if lane.pull:
            pr = f"#{lane.pull['number']}" + (" draft" if lane.pull["draft"] else "")
            updated = parse_stamp(lane.pull["updated_at"][:16] + "Z")
            times += [updated.timestamp()] if updated else []
            try:
                ci = ci_state(root, lane.pull["head"]["sha"]) if not trouble else "?"
            except FlowError as error:
                ci, trouble = "?", str(error)
        idle = time.time() - max(times, default=time.time())
        draft = bool(lane.pull and lane.pull["draft"])
        marks = ["READY"] if ci == "green" and not draft else []
        if status not in ("done", "dropped") and idle >= QUIET_MINUTES * 60:
            marks.append("QUIET")
        waits = [one_line(lane.meta.get("waits", ""), 90)]
        note = reads.get(lane.task)
        if note and (lane.pull is None or lane.pull["head"]["sha"] == note["sha"]):
            waits.append(f"coordinator reads #{note['pr']}")
        waits += [f"{q.id} ({q.kind})" for q in asking if q.task == lane.task]
        where = lane.tree.path.name if lane.tree else "no worktree"
        lines.append(
            f"{lane.task:<6} {status:<9} {pr:<10} ci {ci:<7} {age(idle):>4}  "
            f"{' '.join(marks):<11} waits: {', '.join(filter(None, waits)) or '-'}"
            f"  [{where}]"
        )
    lines = lines or ["no lanes: no worktree on a task branch, no open pull request"]
    if trouble:
        lines.append(f"pull requests and CI unknown: {trouble}")
    if finished:
        lines.append(f"merged, worktree still there: {', '.join(finished)}")
    counts = Counter(q.kind for q in asking)
    lines += [f"{name} slot: {held(root, name)}" for name in SLOTS]
    lines.append(spend_line(spent(root)))
    lines.append(
        "inbox, open: "
        + ", ".join(f"{counts[kind]} {kind}" for kind in KINDS)
        + " (make inbox)"
    )
    return lines


def waiting_reads(root: Path) -> dict[str, dict[str, Any]]:
    """The tasks whose Guarded pull request waits for the coordinator: `land` noted
    it, the branch has not moved and the task is not done on main."""
    landed = {
        task for task, meta in main_blocks(root).items() if meta.get("status") == "done"
    }
    found = {}
    for path in (common_dir(root) / "flow").glob("waits-*.json"):
        try:
            note = json.loads(read(path))
            head = git(root, "rev-parse", f"refs/heads/{note['branch']}").strip()
            if head == note["sha"] and note["task"] not in landed:
                found[note["task"]] = note
        except (ValueError, KeyError, TypeError, FlowError, OSError):
            continue
    return found


def has_own_work(root: Path) -> bool:
    """Uncommitted files, or commits that main does not have."""
    if git(root, "status", "--porcelain").strip():
        return True
    mains = main_refs(root)
    ahead = ("rev-list", "--count", "HEAD", "--not", *mains)
    return bool(mains) and git(root, *ahead).strip() != "0"


def holds(question: Question) -> bool:
    """Whether the owner's answer is what the task waits for."""
    if question.status != "open" or question.kind not in ("decision", "choice"):
        return False
    if question.meta.get("stops", "").rstrip(".").lower() in ("", "nothing"):
        return False
    if question.kind == "decision":
        return True
    due = due_at(question.meta)
    return due is not None and now() < due  # after that the session goes ahead


def quiet(cwd: Path) -> dict[str, Any]:
    """May this session stop? No for unfinished or unmerged work with nothing asked."""
    root = repo_root(cwd)
    task = task_of(git(root, "rev-parse", "--abbrev-ref", "HEAD").strip())
    meta = block_of(root, task) if task else None
    status = (meta or {}).get("status", "")
    if task and (status in IN_FLIGHT or (status == "todo" and has_own_work(root))):
        reason = (
            f"{task} is {status} and nothing says why it stopped. Finish it, or put "
            f"the question in the inbox: python3 scripts/flow.py ask {task} --kind "
            "decision|choice --question ... --recommend ... --stops ..."
        )
    elif (
        task
        and status == "done"  # the land step writes it before the merge
        and main_refs(root)
        and main_blocks(root).get(task, {}).get("status") != "done"
    ):
        reason = (
            f"{task} is finished but not on main: land it (the land skill), or start "
            "its CI wait in the background. If it is merged already, run git fetch."
        )
    else:
        return {"ok": True}
    note = waiting_reads(root).get(task)
    if note and note["sha"] == git(root, "rev-parse", "HEAD").strip():
        return {"ok": True}
    if any(q.task == task and holds(q) for q in questions(root)):
        return {"ok": True}
    reason += (
        " If the owner asked you to pause, set status: blocked and say so in waits."
    )
    return {"ok": False, "task": task, "status": status, "reason": reason}


def brief(cwd: Path) -> list[str]:
    """What a new session needs first. No GitHub call: it must be quick."""
    root = repo_root(cwd)
    branch = git(root, "rev-parse", "--abbrev-ref", "HEAD").strip()
    task = task_of(branch)
    asking = sorted((q for q in questions(root) if q.status == "open"), key=open_first)
    lines = ["Where the work stands (python3 scripts/flow.py flow | inbox):"]
    meta = block_of(root, task) if task else None
    if meta:
        lines.append(
            f"This checkout: {task} {meta.get('status')} on {branch}: "
            f"{meta.get('title', '')}"
        )
        if meta.get("waits"):
            lines.append(f"  waits: {meta['waits']}")
    else:
        lines.append(f"This checkout: branch {branch}, no task block")
    if branch == "main":
        lines += [
            f"Guarded, waiting for your read: #{note['pr']} ({who}) at "
            f"{note['sha'][:8]}: flow.py land {note['pr']}"
            for who, note in sorted(waiting_reads(root).items())
        ]
    mine = [q for q in asking if q.task == task]
    lines += [f"  asked {q.id} ({q.kind}): {q.text}" for q in mine[:5]]
    decisions = [q for q in asking if q.kind == "decision" and q.task != task]
    if decisions:
        lines.append(f"Open decisions for the owner ({len(decisions)}):")
        lines += [f"  {q.id}: {q.text}" for q in decisions[:8]]
    counts = Counter(q.kind for q in asking)
    lines.append(
        "Inbox, open: " + ", ".join(f"{counts[kind]} {kind}" for kind in KINDS)
    )
    lines += [f"{name.capitalize()} slot: {held(root, name)}" for name in SLOTS]
    others = [lane for lane in lanes(root, [])[0] if lane.task != task]
    if others:
        lines.append(f"Other lanes ({len(others)}):")
    for lane in others[:12]:
        lines.append(
            f"  {lane.task} {lane.meta.get('status', '?')}: "
            f"{lane.meta.get('waits') or lane.meta.get('title', '')}"
        )
    return [line[:160] for line in lines[:40]]


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(prog="flow.py", description=__doc__)
    top.formatter_class = argparse.RawDescriptionHelpFormatter
    commands = top.add_subparsers(dest="command", required=True)
    for name in ("check", "flow"):
        commands.add_parser(name)
    commands.add_parser("board").add_argument("--stdout", action="store_true")
    commands.add_parser("inbox").add_argument("--all", action="store_true")
    asking = commands.add_parser("ask")
    asking.add_argument("task")
    asking.add_argument("--kind", required=True, choices=KINDS)
    for flag in ("--question", "--recommend", "--stops"):
        asking.add_argument(flag, required=True)
    answering = commands.add_parser("answer")
    answering.add_argument("id")
    answering.add_argument("--answer", required=True)
    commands.add_parser("default").add_argument("id")
    commands.add_parser("wait").add_argument(
        "target", help="a question id, slot or second"
    )
    slot = commands.add_parser("slot")
    slot.add_argument("action", choices=("take", "release", "show"))
    slot.add_argument("name", choices=SLOTS)
    slot.add_argument("--task")
    landing = commands.add_parser("land")
    landing.add_argument("pr", type=int)
    landing.add_argument("--coordinator-read", default="", metavar="HEAD_SHA")
    landing.add_argument("--owner-said", default="", metavar="QUESTION_ID")
    for name in ("quiet", "brief"):
        commands.add_parser(name).add_argument("--cwd", default=".")
    return top


def hook(command: str, cwd: Path) -> int:
    """`quiet` and `brief` fail open: our bug must never stop a session."""
    try:
        said = json.dumps(quiet(cwd)) if command == "quiet" else "\n".join(brief(cwd))
    except Exception as error:  # noqa: BLE001 - fail open, whatever it was
        print(f"flow {command} failed: {error}", file=sys.stderr)
        said = '{"ok": true}' if command == "quiet" else ""
    print(said)
    return 0


def dispatch(args: argparse.Namespace) -> int:
    if args.command in ("quiet", "brief"):
        return hook(args.command, Path(args.cwd))
    root = repo_root(Path.cwd())
    if args.command == "check":
        problems = check_tree(root)
        print("".join(f"{problem}\n" for problem in problems), end="")
        return 1 if problems else 0
    if args.command == "board":
        if args.stdout:
            print(render_board(root), end="")
        else:
            path = root / "tasks" / "BOARD.generated.md"
            write_file(path, render_board(root))
            print(path)
    elif args.command == "flow":
        print("\n".join(flow_lines(root)))
    elif args.command == "inbox":
        print("\n".join(inbox_lines(root, args.all)))
    elif args.command == "ask":
        said = (args.task, args.kind, args.question, args.recommend, args.stops)
        print(ask(root, *said))
    elif args.command == "answer":
        print(answer(root, args.id, args.answer))
    elif args.command == "default":
        print(default(root, args.id))
    elif args.command == "wait":
        print(wait_for(root, args.target))
    elif args.command == "slot":
        if args.action != "show":
            if not re.fullmatch(r"T\d{3,}", args.task or ""):
                raise FlowError("--task T### says who takes or releases")
            if args.action == "take" and args.name == "migration":
                on_main_stack(Path.cwd())
            act = take_slot if args.action == "take" else release_slot
            act(root, args.name, args.task)
        print(f"{args.name} slot: {held(root, args.name)}")
    else:
        read_sha = args.coordinator_read.lower()
        ready, lines = land(root, args.pr, read_sha, args.owner_said)
        print("\n".join(lines))
        return 0 if ready else 1
    return 0


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):  # Hebrew under any locale
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = parser().parse_args()
    try:
        return dispatch(args)
    except FlowError as error:
        print(f"flow: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
