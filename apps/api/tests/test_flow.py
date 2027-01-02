"""T332: `scripts/flow.py`, the status blocks, the inbox, the slot and `land`.

Each test runs the script as a command in a throw-away git repository, with a fake `gh`
first on PATH: no network, no stack. It runs under /usr/bin/python3 where that exists,
because the hooks call it with macOS's own Python (3.9).
"""

import importlib
import json
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
FLOW = REPO_ROOT / "scripts" / "flow.py"
SYSTEM_PYTHON = Path("/usr/bin/python3")
PYTHON = str(SYSTEM_PYTHON) if SYSTEM_PYTHON.exists() else sys.executable

PULLS = "repos/{owner}/{repo}/pulls"
OPEN_PULLS = f"{PULLS}?state=open&per_page=100"

PAGE = """# Task board

## Phase 3
<!-- rows: phase-3 -->

## Done
<!-- done -->
"""

# A fake `gh`: `gh api <endpoint>` answers from the JSON file in FAKE_GH_DATA.
FAKE_GH = """#!{python}
import json, os, sys
data = json.load(open(os.environ["FAKE_GH_DATA"], encoding="utf-8"))
endpoint = sys.argv[2]
if endpoint not in data:
    sys.stderr.write("gh: HTTP 404: " + endpoint + "\\n")
    sys.exit(1)
print(json.dumps(data[endpoint]))
"""


def block(task: str, **over: str) -> str:
    values = {
        "id": task,
        "title": f"The owner can try {task}",
        "group": "phase-3",
        "track": "fast",
        "tags": "",
        "depends": "",
        "touches": "",
        "status": "building",
        "lane": "",
        "branch": f"task/{task}-x",
        "pr": "",
        "done": "",
        "waits": "",
        "spend": "",
    } | over
    lines = "".join(f"{k}: {v}".rstrip() + "\n" for k, v in values.items())
    return f"---\n{lines}---\n"


def question(qid: str, **over: str) -> str:
    values = {
        "id": qid,
        "kind": "decision",
        "asked": "2026-12-01T10:00Z",
        "stops": "nothing",
        "go_after": "",
        "status": "open",
        "answered": "",
        "answer": "",
    } | over
    lines = "".join(f"{k}: {v}".rstrip() + "\n" for k, v in values.items())
    return f"---\n{lines}---\nKeep it, {qid}?\n\n**Recommendation:** keep it.\n"


class Repo:
    """A throw-away checkout of `main`, plus worktrees, plus what `gh` would say."""

    def __init__(self, tmp_path: Path) -> None:
        self.root = tmp_path / "repo"
        self.tmp = tmp_path
        self.root.mkdir()
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        (bin_dir / "gh").write_text(FAKE_GH.format(python=sys.executable), "utf-8")
        (bin_dir / "gh").chmod(0o755)
        self.gh_data = tmp_path / "gh.json"
        self.say({OPEN_PULLS: []})
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env |= {
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "FAKE_GH_DATA": str(self.gh_data),
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.com",
            "FLOW_POLL_SECONDS": "0.05",
        }
        self.git("init", "-q", "-b", "main")
        self.write("tasks/BOARD.md", PAGE)

    def say(self, answers: dict[str, Any]) -> None:
        self.gh_data.write_text(json.dumps(answers), "utf-8")

    def git(self, *args: str, cwd: Path | None = None) -> str:
        return subprocess.run(
            ["git", *args],
            cwd=cwd or self.root,
            env=self.env,
            check=True,
            capture_output=True,
            encoding="utf-8",
        ).stdout.strip()

    def write(self, path: str, text: str, cwd: Path | None = None) -> Path:
        target = (cwd or self.root) / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, "utf-8")
        return target

    def commit(self, message: str = "c", cwd: Path | None = None) -> str:
        self.git("add", "-A", cwd=cwd)
        self.git("commit", "-qm", message, cwd=cwd)
        return self.git("rev-parse", "HEAD", cwd=cwd)

    def worktree(self, name: str, branch: str) -> Path:
        path = self.tmp / name
        self.git("worktree", "add", "-q", "-b", branch, str(path))
        return path

    def run(
        self, *args: str, cwd: Path | None = None, **env: str
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [PYTHON, str(FLOW), *args],
            cwd=cwd or self.root,
            env=self.env | env,
            check=False,
            capture_output=True,
            encoding="utf-8",
            timeout=60,
        )

    def docs(self) -> Path:
        """The coordinator's worktree on a docs/ branch: where answers are written."""
        path = self.tmp / "docs-tree"
        if not path.exists():
            if not self.git("for-each-ref", "refs/heads"):
                self.commit("start")
            self.worktree("docs-tree", "docs/answers")
        return path

    def start(self, *args: str, cwd: Path | None = None) -> subprocess.Popen[str]:
        return subprocess.Popen(
            [PYTHON, str(FLOW), *args],
            cwd=cwd or self.root,
            env=self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            encoding="utf-8",
        )


@pytest.fixture
def repo(tmp_path: Path) -> Iterator[Repo]:
    yield Repo(tmp_path)


def stamp(delta: timedelta = timedelta()) -> str:
    return (datetime.now(UTC) + delta).strftime("%Y-%m-%dT%H:%MZ")


def meta_of(path: Path) -> dict[str, str]:
    head = path.read_text("utf-8").split("---\n")[1]
    fields = (line.partition(":") for line in head.splitlines())
    return {key: value.strip() for key, _, value in fields}


# check


def test_check_accepts_a_good_tree(repo: Repo) -> None:
    repo.write("tasks/T001-a.md", block("T001", spend="2026-12-28 0.42"))
    repo.write("tasks/T002-b.md", block("T002", status="blocked", waits="T001"))
    repo.write(
        "tasks/T003-c.md",
        block("T003", status="done", pr="86, 87", done="2026-12-02"),
    )
    repo.write("tasks/inbox/T001-1-a.md", question("T001-1"))
    repo.write(
        "tasks/inbox/G-1-b.md",
        question("G-1", kind="choice", go_after="2026-12-01T12:00Z"),
    )
    result = repo.run("check")
    assert (result.returncode, result.stdout) == (0, "")


def without(text: str, key: str) -> str:
    return "".join(
        line for line in text.splitlines(True) if not line.startswith(f"{key}:")
    )


@pytest.mark.parametrize(
    ("name", "text", "said"),
    [
        ("tasks/T001-a.md", without(block("T001"), "waits"), "missing key: waits"),
        (
            "tasks/T001-a.md",
            block("T001").replace("lane:", "owner: me\nlane:"),
            "unknown key: owner",
        ),
        ("tasks/T001-a.md", block("T001", status="doing"), "unknown status: doing"),
        ("tasks/T001-a.md", block("T001", status="blocked"), "blocked needs waits"),
        ("tasks/T001-a.md", block("T001", status="done"), "done needs pr"),
        ("tasks/T001-a.md", block("T001", group="nowhere"), "no <!-- rows: nowhere"),
        ("tasks/T001-a.md", block("T001", spend="0.42"), "spend"),
        ("tasks/T001-a.md", "# T001\n", "no status block"),
        ("tasks/T009-other.md", block("T001"), "duplicate ID T001"),
        (
            "tasks/inbox/T001-1-a.md",
            question("T001-1", go_after="2026-12-01T12:00Z"),
            "only a choice may have go_after",
        ),
        (
            "tasks/inbox/T001-1-a.md",
            question("T001-1", status="defaulted", answered=stamp(), answer="x"),
            "only a choice may be defaulted",
        ),
        ("tasks/inbox/T001-1-a.md", question("T001-1", kind="x"), "unknown kind"),
    ],
)
def test_check_fails_and_says_where(
    repo: Repo, name: str, text: str, said: str
) -> None:
    repo.write("tasks/T001-a.md", block("T001"))
    repo.write(name, text)
    result = repo.run("check")
    assert result.returncode == 1
    lines = [line for line in result.stdout.splitlines() if said in line]
    assert lines and lines[0].startswith("tasks/"), result.stdout


# board


def test_board_puts_open_rows_in_their_section_and_done_rows_in_the_done_table(
    repo: Repo,
) -> None:
    repo.write(
        "tasks/T002-b.md",
        block("T002", title="A | pipe in `a|b`", tags="ui, ai", waits="the owner"),
    )
    repo.write(
        "tasks/T001-a.md",
        block("T001", status="done", pr="86, 87", done="2026-12-02"),
    )
    out = repo.run("board", "--stdout").stdout
    phase, done = out.split("## Done")
    assert (
        "| [T002](T002-b.md) | A \\| pipe in `a\\|b` | fast | `ui` `ai` | — | — "
        "| building: the owner |" in phase
    )
    assert (
        "| [T001](T001-a.md) | The owner can try T001 "
        "| 2026-12-02, pull requests #86 and #87 |" in done
    )
    assert "T001" not in phase
    assert "<!-- rows" not in out and "<!-- done" not in out

    assert repo.run("board").returncode == 0
    generated = (repo.root / "tasks" / "BOARD.generated.md").read_text("utf-8")
    assert generated == out


# Two lanes finish and merge (acceptance criterion 2)


def test_two_finished_tasks_merge_one_after_the_other_without_a_conflict(
    repo: Repo,
) -> None:
    repo.write(".gitattributes", (REPO_ROOT / ".gitattributes").read_text("utf-8"))
    repo.write("tasks/BEFORE_PILOT.md", "# Before the pilot\n\n- old\n")
    repo.write("tasks/T001-a.md", block("T001"))
    repo.write("tasks/T002-b.md", block("T002"))
    repo.commit()
    for number, task in ((1, "T001"), (2, "T002")):
        tree = repo.worktree(task, f"task/{task}-x")
        name = "a" if number == 1 else "b"
        done = block(task, status="done", pr=str(number), done="2026-12-28")
        repo.write(f"tasks/{task}-{name}.md", done, cwd=tree)
        repo.write(f"tasks/inbox/{task}-1-q.md", question(f"{task}-1"), cwd=tree)
        repo.write(
            "tasks/BEFORE_PILOT.md",
            f"# Before the pilot\n\n- old\n- from {task}\n",
            cwd=tree,
        )
        repo.commit(task, cwd=tree)
    repo.git("merge", "--no-ff", "-qm", "one", "task/T001-x")
    repo.git("merge", "--no-ff", "-qm", "two", "task/T002-x")  # raises on a conflict
    later = (repo.root / "tasks" / "BEFORE_PILOT.md").read_text("utf-8")
    assert "- from T001" in later and "- from T002" in later
    assert repo.run("check").returncode == 0
    done_table = repo.run("board", "--stdout").stdout.split("## Done")[1]
    assert "T001" in done_table and "T002" in done_table


# inbox, ask, answer, default, wait


def test_inbox_shows_one_question_once_and_what_stops_work_first(repo: Repo) -> None:
    repo.write("tasks/inbox/G-1-a.md", question("G-1", asked="2026-11-01T00:00Z"))
    repo.write(
        "tasks/inbox/T001-1-b.md", question("T001-1", stops="T001", kind="check")
    )
    repo.write("tasks/inbox/T002-1-c.md", question("T002-1"))
    repo.commit()
    tree = repo.worktree("other", "task/T002-x")
    repo.write(
        "tasks/inbox/T002-1-c.md",
        question("T002-1", status="answered", answered=stamp(), answer="yes"),
        cwd=tree,
    )
    out = repo.run("inbox").stdout
    assert out.index("T001-1") < out.index("G-1")
    assert "T002-1" not in out
    everything = repo.run("inbox", "--all").stdout
    assert everything.count("T002-1  ") == 1 and "yes" in everything


def test_ask_writes_a_question_with_its_times(repo: Repo) -> None:
    repo.write("tasks/T001-a.md", block("T001"))
    tree = repo.worktree("lane", "task/T001-x")
    repo.write("tasks/inbox/T001-1-old.md", question("T001-1"), cwd=tree)
    before = stamp()
    on_main = repo.run(
        "ask",
        "T001",
        "--kind",
        "check",
        "--question",
        "q?",
        "--recommend",
        "r.",
        "--stops",
        "nothing",
    )
    assert on_main.returncode == 1 and "docs/ worktree" in on_main.stderr
    docs = repo.docs()
    result = repo.run(
        "ask",
        "T001",
        "--kind",
        "choice",
        "--question",
        "Add the guard?",
        "--recommend",
        "Add it.",
        "--stops",
        "nothing",
        cwd=docs,
    )
    assert result.returncode == 0, result.stderr
    [written] = (docs / "tasks" / "inbox").glob("T001-2-*.md")
    meta = meta_of(written)
    assert before <= meta["asked"] <= stamp()
    asked = datetime.strptime(meta["asked"], "%Y-%m-%dT%H:%MZ")
    go_after = datetime.strptime(meta["go_after"], "%Y-%m-%dT%H:%MZ")
    assert go_after - asked == timedelta(hours=2)
    assert "**Recommendation:** Add it." in written.read_text("utf-8")
    assert repo.run("check", cwd=docs).returncode == 0


def test_an_answer_about_a_merged_task_is_written_where_it_was_given(
    repo: Repo,
) -> None:
    repo.write("tasks/T001-a.md", block("T001", status="done", pr="1", done="x"))
    repo.write("tasks/inbox/T001-1-a.md", question("T001-1"))
    repo.commit()
    left_over = repo.worktree("old-lane", "task/T001-x")
    docs = repo.docs()
    on_main = repo.run("answer", "T001-1", "--answer", "yes")
    assert on_main.returncode == 1 and "docs/ worktree" in on_main.stderr
    result = repo.run("answer", "T001-1", "--answer", "yes", cwd=docs)
    assert result.returncode == 0, result.stderr
    assert meta_of(docs / "tasks" / "inbox" / "T001-1-a.md")["status"] == "answered"
    assert meta_of(left_over / "tasks" / "inbox" / "T001-1-a.md")["status"] == "open"


def test_answer_writes_the_copy_on_the_tasks_branch_once(repo: Repo) -> None:
    repo.write("tasks/inbox/T001-1-a.md", question("T001-1"))
    repo.commit()
    tree = repo.worktree("lane", "task/T001-x")
    result = repo.run("answer", "T001-1", "--answer", "Yes,\nkeep it")
    assert result.returncode == 0, result.stderr
    written = tree / "tasks" / "inbox" / "T001-1-a.md"
    assert Path(result.stdout.strip()).resolve() == written.resolve()
    meta = meta_of(written)
    assert (meta["status"], meta["answer"]) == ("answered", "Yes, keep it")
    assert meta["answered"]
    again = repo.run("answer", "T001-1", "--answer", "no")
    assert again.returncode == 1 and "not open" in again.stderr


def test_default_only_takes_a_choice_after_its_time(repo: Repo) -> None:
    soon = stamp(timedelta(hours=1))
    repo.write(
        "tasks/inbox/T001-1-a.md", question("T001-1", kind="choice", go_after=soon)
    )
    repo.write("tasks/inbox/T001-2-b.md", question("T001-2"))
    docs = repo.docs()
    early = repo.run("default", "T001-1", cwd=docs)
    assert early.returncode == 1 and soon in early.stderr
    other = repo.run("default", "T001-2", cwd=docs)
    assert other.returncode == 1 and "only a choice" in other.stderr

    past = stamp(timedelta(minutes=-1))
    path = repo.write(
        "tasks/inbox/T001-1-a.md",
        question("T001-1", kind="choice", go_after=past),
        cwd=docs,
    )
    (repo.root / "tasks" / "inbox" / "T001-1-a.md").unlink()
    assert repo.run("default", "T001-1", cwd=docs).returncode == 0
    meta = meta_of(path)
    assert (meta["status"], meta["answer"]) == ("defaulted", "keep it.")
    assert repo.run("check", cwd=docs).returncode == 0

    # it stays in the inbox for a week, and the owner may still say no
    listed = repo.run("inbox").stdout
    assert "T001-1  " in listed and "went ahead" in listed
    assert repo.run("answer", "T001-1", "--answer", "undo", cwd=docs).returncode == 0
    assert meta_of(path)["status"] == "answered"
    assert "T001-1  " not in repo.run("inbox").stdout


def test_a_choice_that_went_ahead_long_ago_leaves_the_inbox(repo: Repo) -> None:
    old = question(
        "T001-1",
        kind="choice",
        go_after="2026-01-01T12:00Z",
        asked="2026-01-01T10:00Z",
        status="defaulted",
        answered="2026-01-01T12:00Z",
        answer="kept",
    )
    repo.write("tasks/inbox/T001-1-a.md", old)
    assert "T001-1" not in repo.run("inbox").stdout


def test_a_decision_in_any_checkout_stays_a_decision(repo: Repo) -> None:
    repo.write("tasks/inbox/T001-1-a.md", question("T001-1"))
    repo.commit()
    tree = repo.worktree("lane", "task/T001-x")
    past = stamp(timedelta(minutes=-1))
    for over in ({"kind": "choice", "go_after": past}, {"kind": "check"}):
        repo.write("tasks/inbox/T001-1-a.md", question("T001-1", **over), cwd=tree)
        assert "T001-1  decision" in repo.run("inbox").stdout, over
        refused = repo.run("default", "T001-1", cwd=tree)
        assert refused.returncode == 1 and "only a choice" in refused.stderr
    done = question(
        "T001-1",
        kind="choice",
        go_after=past,
        status="defaulted",
        answered=stamp(),
        answer="went",
    )
    repo.write("tasks/inbox/T001-1-a.md", done, cwd=tree)
    assert "T001-1  decision" in repo.run("inbox").stdout  # still open


def test_nothing_makes_a_choice_go_ahead_sooner_than_two_hours(repo: Repo) -> None:
    short = question(
        "T001-1", kind="choice", asked=stamp(), go_after=stamp(timedelta(minutes=15))
    )
    repo.write("tasks/inbox/T001-1-a.md", short)
    said = repo.run("check")
    assert said.returncode == 1 and "two hours" in said.stdout
    docs = repo.docs()
    repo.write("tasks/inbox/T001-1-a.md", short.replace("15", "15"), cwd=docs)
    early = question(
        "T001-1", kind="choice", asked=stamp(), go_after=stamp(timedelta(minutes=-1))
    )
    repo.write("tasks/inbox/T001-1-a.md", early, cwd=docs)
    repo.write("tasks/inbox/T001-1-a.md", early)
    refused = repo.run("default", "T001-1", cwd=docs)
    assert refused.returncode == 1 and "not before" in refused.stderr

    asked = repo.run(
        "ask", "T002", "--kind", "choice", "--question", "q?", "--recommend", "r.",
        "--stops", "T002", cwd=docs, FLOW_CHOICE_WAIT_HOURS="0.25",
    )  # fmt: skip
    assert asked.returncode == 0, asked.stderr
    [written] = (docs / "tasks" / "inbox").glob("T002-1-*.md")
    meta = meta_of(written)
    between = datetime.strptime(meta["go_after"], "%Y-%m-%dT%H:%MZ")
    assert between - datetime.strptime(meta["asked"], "%Y-%m-%dT%H:%MZ") == timedelta(
        hours=2
    )


def test_wait_returns_when_the_question_is_answered(repo: Repo) -> None:
    repo.write("tasks/inbox/T001-1-a.md", question("T001-1"))
    docs = repo.docs()
    waiting = repo.start("wait", "T001-1")
    time.sleep(0.3)
    assert waiting.poll() is None
    repo.run("answer", "T001-1", "--answer", "do it", cwd=docs)
    out, _ = waiting.communicate(timeout=20)
    assert waiting.returncode == 0 and "do it" in out


def test_wait_returns_at_go_after_and_refuses_an_unknown_id(repo: Repo) -> None:
    past = stamp(timedelta(minutes=-1))
    repo.write(
        "tasks/inbox/T001-1-a.md", question("T001-1", kind="choice", go_after=past)
    )
    result = repo.run("wait", "T001-1")
    assert result.returncode == 0 and "recommendation" in result.stdout
    assert repo.run("wait", "T001-9").returncode == 1


# the slot


def test_two_takes_at_once_have_one_winner_and_only_the_holder_releases(
    repo: Repo,
) -> None:
    repo.commit()
    tree = repo.worktree("lane", "task/T001-x")
    takers = [
        repo.start("slot", "take", "migration", "--task", f"T00{n}")
        for n in range(1, 9)
    ]
    results = [(t.communicate(timeout=30), t.returncode) for t in takers]
    winners = [n for n, (_, code) in enumerate(results, 1) if code == 0]
    assert len(winners) == 1, results
    holder = f"T00{winners[0]}"
    for (out, err), code in results:
        assert code == 0 or (code == 1 and holder in out + err)

    # every worktree sees the same holder, and only the holder releases it
    assert holder in repo.run("slot", "show", "migration", cwd=tree).stdout
    refused = repo.run("slot", "release", "migration", "--task", "T099", cwd=tree)
    assert refused.returncode == 1 and holder in refused.stderr
    waiting = repo.start("wait", "slot")
    time.sleep(0.3)
    assert waiting.poll() is None
    assert (
        repo.run("slot", "release", "migration", "--task", holder, cwd=tree).returncode
        == 0
    )
    waiting.communicate(timeout=20)
    assert waiting.returncode == 0
    assert "free" in repo.run("slot", "show", "migration").stdout


def test_a_slot_whose_worktree_is_gone_is_marked_and_not_waited_for(
    repo: Repo,
) -> None:
    repo.commit()
    tree = repo.worktree("lane", "task/T001-x")
    repo.run("slot", "take", "migration", "--task", "T001", cwd=tree)
    repo.git("worktree", "remove", "--force", str(tree))
    shown = repo.run("slot", "show", "migration").stdout
    assert "worktree is gone" in shown and "release migration --task T001" in shown
    waited = repo.run("wait", "slot")
    assert waited.returncode == 1 and "worktree is gone" in waited.stderr


def test_the_second_stack_has_a_slot_of_its_own(repo: Repo) -> None:
    repo.commit()
    repo.run("slot", "take", "migration", "--task", "T001")
    assert "is free" in repo.run("wait", "second").stdout
    repo.run("slot", "take", "second", "--task", "T002")
    assert "T002" in repo.run("slot", "show", "second").stdout
    waiting = repo.start("wait", "second")
    time.sleep(0.3)
    assert waiting.poll() is None
    repo.run("slot", "release", "second", "--task", "T002")
    waiting.communicate(timeout=20)
    assert waiting.returncode == 0
    assert "T001" in repo.run("slot", "show", "migration").stdout


def test_the_migration_slot_is_refused_on_the_second_stack(repo: Repo) -> None:
    repo.commit()
    tree = repo.worktree("lane", "task/T001-x")
    (tree / ".env").write_text("AIBOS_STACK=second\n")
    take = ("slot", "take", "migration", "--task", "T001")
    refused = repo.run(*take, cwd=tree)
    assert refused.returncode == 1 and "make up STACK=main" in refused.stderr
    (tree / ".env").write_text("AIBOS_STACK=main\n")
    assert repo.run(*take, cwd=tree).returncode == 0


# quiet and brief (what the hooks of T333 call)


def quiet(repo: Repo, cwd: Path) -> dict[str, Any]:
    result = repo.run("quiet", "--cwd", str(cwd))
    assert result.returncode == 0, result.stderr
    said = json.loads(result.stdout)
    assert isinstance(said, dict)
    return said


@pytest.mark.parametrize("status", ["planned", "building", "review", "verifying"])
def test_quiet_is_not_ok_for_unfinished_work_with_no_question(
    repo: Repo, status: str
) -> None:
    repo.write("tasks/T001-a.md", block("T001", status=status))
    repo.commit()
    tree = repo.worktree("lane", "task/T001-x")
    said = quiet(repo, tree)
    assert (said["ok"], said["task"], said["status"]) == (False, "T001", status)
    assert "set status: blocked and say so in waits" in said["reason"]

    # none of these holds anything: a check, a wording, a question that stops
    # nothing, and a choice that may already go ahead
    past = stamp(timedelta(minutes=-1))
    for number, over in enumerate(
        (
            {"kind": "check", "stops": "T001"},
            {"kind": "wording", "stops": "T001"},
            {"kind": "decision", "stops": "nothing"},
            {"kind": "choice", "stops": "T001", "go_after": past},
        ),
        1,
    ):
        path = f"tasks/inbox/T001-{number}-q.md"
        repo.write(path, question(f"T001-{number}", **over), cwd=tree)
        assert quiet(repo, tree)["ok"] is False, over
    later = stamp(timedelta(hours=1))
    for number, over in (
        (8, {"kind": "choice", "stops": "T001", "go_after": later}),
        (9, {"kind": "decision", "stops": "T001"}),
    ):
        path = f"tasks/inbox/T001-{number}-q.md"
        asked = repo.write(path, question(f"T001-{number}", **over), cwd=tree)
        assert quiet(repo, tree) == {"ok": True}, over
        asked.unlink()


def test_quiet_holds_a_todo_task_only_once_its_branch_has_work(repo: Repo) -> None:
    repo.write("tasks/T001-a.md", block("T001", status="todo"))
    repo.commit()
    tree = repo.worktree("lane", "task/T001-x")
    assert quiet(repo, tree) == {"ok": True}
    repo.write("apps/a.py", "a = 1\n", cwd=tree)
    assert quiet(repo, tree)["ok"] is False  # uncommitted
    repo.commit(cwd=tree)
    assert quiet(repo, tree)["ok"] is False  # committed, not on main


def test_quiet_is_not_ok_for_a_finished_task_that_is_not_on_main(repo: Repo) -> None:
    repo.write("tasks/T001-a.md", block("T001", status="review"))
    repo.commit()
    tree = repo.worktree("lane", "task/T001-x")
    finished = block("T001", status="done", pr="5", done="2026-12-28")
    repo.write("tasks/T001-a.md", finished, cwd=tree)
    repo.commit(cwd=tree)
    said = quiet(repo, tree)
    assert (said["ok"], said["status"]) == (False, "done")
    assert said["reason"] == (
        "T001 is finished but not on main: land it (the land skill), or start its "
        "CI wait in the background. If it is merged already, run git fetch. If the "
        "owner asked you to pause, set status: blocked and say so in waits."
    )
    later = stamp(timedelta(hours=1))
    choice = question("T001-1", kind="choice", go_after=later, stops="T001")
    asked = repo.write("tasks/inbox/T001-1-q.md", choice, cwd=tree)
    assert quiet(repo, tree) == {"ok": True}
    asked.unlink()
    repo.git("merge", "-q", "task/T001-x")  # landed
    assert quiet(repo, tree) == {"ok": True}


def test_quiet_is_ok_when_there_is_nothing_to_hold(repo: Repo) -> None:
    repo.write("tasks/T001-a.md", block("T001", status="done", pr="1", done="x"))
    repo.write("tasks/T002-b.md", "# no block here\n")
    repo.commit()
    assert quiet(repo, repo.root) == {"ok": True}  # main
    assert quiet(repo, repo.worktree("a", "task/T001-x")) == {"ok": True}  # done
    assert quiet(repo, repo.worktree("b", "task/T002-x")) == {"ok": True}  # no block
    assert quiet(repo, repo.tmp) == {"ok": True}  # not a repository
    assert quiet(repo, repo.tmp / "missing") == {"ok": True}


def test_brief_is_short_fast_and_needs_no_gh(repo: Repo) -> None:
    for n in range(1, 60):
        repo.write(f"tasks/inbox/T{n:03}-1-q.md", question(f"T{n:03}-1"))
    repo.write("tasks/T001-a.md", block("T001", waits="x"))
    repo.commit()
    tree = repo.worktree("lane", "task/T001-x")
    repo.say({})  # gh fails
    repo.run("slot", "take", "migration", "--task", "T001")
    started = time.monotonic()
    result = repo.run("brief", "--cwd", str(tree))
    assert time.monotonic() - started < 5
    assert result.returncode == 0
    lines = result.stdout.splitlines()
    assert 0 < len(lines) <= 40
    assert "T001" in result.stdout and "T001-1" in result.stdout
    assert "held by T001" in result.stdout
    assert repo.run("brief", "--cwd", str(repo.tmp / "missing")).returncode == 0


# flow


def pull(number: int, branch: str, sha: str, **over: Any) -> dict[str, Any]:
    name = {"full_name": "o/r"}
    return {
        "number": number,
        "state": "open",
        "draft": False,
        "merged": False,
        "title": f"PR {number}",
        "updated_at": "2026-12-01T00:00:00Z",
        "base": {"ref": "main", "repo": name},
        "head": {"ref": branch, "sha": sha, "repo": name},
    } | over


def check_runs(conclusion: str | None = "success", app: int = 15368) -> dict[str, Any]:
    status = "completed" if conclusion else "in_progress"
    return {
        "check_runs": [
            {
                "name": "verify",
                "status": status,
                "conclusion": conclusion,
                "app": {"id": app},
            }
        ]
    }


def fork_head(branch: str) -> dict[str, Any]:
    return {"ref": branch, "sha": "f" * 40, "repo": {"full_name": "someone/r"}}


def checks_of(sha: str) -> str:
    return f"repos/{{owner}}/{{repo}}/commits/{sha}/check-runs?per_page=100"


def test_flow_shows_each_lane_and_marks_ready_and_quiet(repo: Repo) -> None:
    today = datetime.now(UTC).date().isoformat()
    repo.write("tasks/T001-a.md", block("T001", spend=f"{today} 0.40"))
    repo.write("tasks/T002-b.md", block("T002", waits="the owner"))
    repo.commit()
    ready = repo.worktree("one", "task/T001-x")
    sha = repo.git("rev-parse", "HEAD", cwd=ready)
    repo.write(
        "tasks/T001-a.md",
        block("T001", spend=f"{today} 0.40; {today} 0.20", status="review"),
        cwd=ready,
    )
    stale = repo.worktree("two", "task/T002-x")
    long_ago = {"GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z"}
    subprocess.run(
        ["git", "commit", "--allow-empty", "-qm", "old", "--date=2026-01-01T00:00:00Z"],
        cwd=stale,
        env=repo.env | long_ago,
        check=True,
    )
    repo.write("tasks/inbox/T002-1-q.md", question("T002-1"), cwd=stale)
    shutil.rmtree(repo.root / ".git" / "worktrees" / "two" / "logs")
    for path in (stale / "tasks").rglob("*"):
        os.utime(path, (0, 0))
    repo.say(
        {
            OPEN_PULLS: [
                pull(7, "task/T001-x", sha),
                pull(8, "task/T003-y", "b" * 40),
                pull(9, "task/T004-z", sha, draft=True),
                pull(10, "task/T001-x", "f" * 40, head=fork_head("task/T001-x")),
                pull(11, "task/T005-w", "f" * 40, head=fork_head("task/T005-w")),
            ],
            checks_of(sha): check_runs(),
            checks_of("b" * 40): check_runs("failure"),
        }
    )
    repo.run("slot", "take", "migration", "--task", "T002")
    result = repo.run("flow")
    assert result.returncode == 0, result.stderr
    lines = {line.split()[0]: line for line in result.stdout.splitlines() if line}
    assert "review" in lines["T001"] and "#7" in lines["T001"]
    assert "green" in lines["T001"] and "READY" in lines["T001"]
    assert "QUIET" not in lines["T001"]
    assert "QUIET" in lines["T002"] and "the owner" in lines["T002"]
    assert "T002-1" in lines["T002"]
    assert "red" in lines["T003"] and "#8" in lines["T003"]  # no worktree
    assert "#9 draft" in lines["T004"] and "green" in lines["T004"]
    assert "READY" not in lines["T004"]
    assert "#10" not in result.stdout and "T005" not in lines  # forks
    assert "held by T002" in result.stdout
    assert "0.60 of 8.00" in result.stdout  # counted once across worktrees
    assert "1 decision" in result.stdout


def test_flow_and_inbox_still_answer_when_gh_fails(repo: Repo) -> None:
    repo.write("tasks/T001-a.md", block("T001"))
    repo.write("tasks/inbox/T001-1-q.md", question("T001-1"))
    repo.commit()
    repo.worktree("one", "task/T001-x")
    repo.say({})
    result = repo.run("flow")
    assert result.returncode == 0
    assert "T001" in result.stdout and "gh failed" in result.stdout
    assert "T001-1" in repo.run("inbox").stdout


# land (reads only)

BRIEF = """
## Brief

### Acceptance criteria
1. It adds.
2. It refuses.
   1. a sub-point, not a criterion

### Tests
"""

HEADER = """| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
"""

REVIEW = (
    """
## Review — one round

### Code — `reviewer`

"""
    + HEADER
    + """| R1 | major | `a.py` | `x | y` breaks | run it | fixed in {fix} |
| R2 | **blocker** | `b.py` | a major slip | run it | dropped (T001-9) |
| R3 | minor | `c.py` | small | run it | |

Counts: 1 blocker, 1 major, 1 minor.
Verdict: ready after the fix pass (1 blocker, 1 major).
"""
)

VERIFICATION = """
## Verification — written by `verifier` (full track only)

Criterion 1: `make test`, 3 passed.
**AC 2: met.** `make lint` clean.
"""

VERIFIED = BRIEF + REVIEW + VERIFICATION


class Landing:
    """A branch whose pull request #5 is ready, until a test breaks one thing."""

    def __init__(self, repo: Repo) -> None:
        self.repo = repo
        repo.write("apps/a.py", "a = 1\n")
        repo.commit()
        self.fix = repo.git("rev-parse", "--short=8", "HEAD")
        dropped = question("T001-9", status="answered", answered=stamp(), answer="ok")
        repo.write("tasks/inbox/T001-9-dropped.md", dropped)
        self.tree = repo.worktree("lane", "task/T001-x")
        self.task()
        self.sha = repo.commit("work", cwd=self.tree)
        self.pr = pull(5, "task/T001-x", self.sha)
        self.behind = 0
        self.checks = check_runs()
        self.files: list[dict[str, Any]] = [{"filename": "apps/a.py"}]

    def task(self, rest: str = VERIFIED, **over: str) -> None:
        values = {"track": "full", "status": "done", "pr": "5", "done": "2026-12-28"}
        values |= over
        rest = rest.replace("{fix}", self.fix)
        self.repo.write("tasks/T001-a.md", block("T001", **values) + rest, self.tree)

    def recommit(self) -> None:
        self.sha = self.repo.commit("change", cwd=self.tree)
        self.pr["head"]["sha"] = self.sha

    def run(self, *args: str) -> subprocess.CompletedProcess[str]:
        compare = f"repos/{{owner}}/{{repo}}/compare/main...{self.sha}"
        self.repo.say(
            {
                f"{PULLS}/5": self.pr,
                compare: {"behind_by": self.behind},
                checks_of(self.sha): self.checks,
                f"{PULLS}/5/files?per_page=100&page=1": self.files,
            }
        )
        return self.repo.run("land", "5", *args)


@pytest.fixture
def landing(repo: Repo) -> Landing:
    return Landing(repo)


def test_land_says_ready_and_the_tier_and_changes_nothing(landing: Landing) -> None:
    before = landing.repo.git("for-each-ref")
    result = landing.run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Amber" in result.stdout and "READY" in result.stdout
    assert "NOT READY" not in result.stdout
    assert landing.repo.git("for-each-ref") == before
    landing.task(track="fast")
    landing.recommit()
    assert "Green" in landing.run().stdout


def not_open(land: Landing) -> None:
    land.pr["state"] = "closed"


def draft(land: Landing) -> None:
    land.pr["draft"] = True


def other_base(land: Landing) -> None:
    land.pr["base"]["ref"] = "dev"


def fork(land: Landing) -> None:
    land.pr["head"]["repo"] = {"full_name": "someone/r"}


def dirty(land: Landing) -> None:
    land.repo.write("apps/a.py", "a = 2\n", cwd=land.tree)


def other_head(land: Landing) -> None:
    land.pr["head"]["sha"] = "c" * 40
    land.sha = "c" * 40


def behind(land: Landing) -> None:
    land.behind = 2


def red_ci(land: Landing) -> None:
    land.checks = check_runs("failure")


def other_app(land: Landing) -> None:
    land.checks = check_runs(app=1)


def not_done(land: Landing) -> None:
    land.task(status="review")
    land.recommit()


def other_number(land: Landing) -> None:
    land.task(pr="4")
    land.recommit()


def open_major(land: Landing) -> None:
    land.task(VERIFIED.replace("fixed in {fix}", "not fixed: later"))
    land.recommit()


def no_status_column(land: Landing) -> None:
    table = "\n## Review\n\n| Severity | What |\n|---|---|\n| blocker | wrong |\n"
    land.task(table + VERIFIED)
    land.recommit()


def open_decision(land: Landing) -> None:
    land.repo.write("tasks/inbox/T001-1-q.md", question("T001-1"))


def no_verification(land: Landing) -> None:
    placeholder = "Per acceptance criterion: the command or steps, and the output "
    head = BRIEF + REVIEW + "\n## Verification\n\n" + placeholder
    land.task(head + "lines that prove it.\n\n---\n")
    land.recommit()


@pytest.mark.parametrize(
    ("breaks", "said"),
    [
        (not_open, "not open"),
        (draft, "draft"),
        (other_base, "base is dev"),
        (fork, "another repository"),
        (dirty, "uncommitted"),
        (other_head, "local head"),
        (behind, "behind main"),
        (red_ci, "verify is not green"),
        (other_app, "verify is not green"),
        (not_done, "status is review"),
        (other_number, "does not name #5"),
        (open_major, "R1"),
        (no_status_column, "blocker"),
        (open_decision, "T001-1"),
        (no_verification, "Verification"),
    ],
)
def test_land_says_not_ready_and_why(landing: Landing, breaks: Any, said: str) -> None:
    breaks(landing)
    result = landing.run()
    assert result.returncode == 1, result.stdout
    reasons = [line for line in result.stdout.splitlines() if line.startswith("- ")]
    assert len(reasons) == 1 and said in reasons[0], result.stdout


def reasons_for(landing: Landing, rest: str) -> str:
    landing.task(rest)
    landing.recommit()
    result = landing.run()
    reasons = [line for line in result.stdout.splitlines() if line.startswith("- ")]
    assert (result.returncode == 0) is (not reasons), result.stdout
    return "\n".join(reasons)


def one_row(status: str, severity: str = "blocker") -> str:
    return "\n## Review\n\n" + HEADER + f"| R1 | {severity} | a | b | c | {status} |\n"


@pytest.mark.parametrize(
    ("review", "said"),
    [
        ("", "no Review section"),
        ("\n## Review\n\n" + HEADER + "| | | | | | |\n", "No findings."),
        ("\n## Review\n\n- **blocker** `a.py` leaks\n", "a.py"),
        ("\n## Review\n\nNo findings.\n\n- **blocker** leaks\n", "leaks"),
        ("\n## Review\n\nNo findings.\n\n**Majors**\n", "Majors"),
        ("\n## Review\n\nNo findings.\n\n### Blockers\n", "Blockers"),
        ("\n## Review\n\n**Blocker**: none.\nNo findings.\n", "none"),
        (
            REVIEW
            + "\n## Security review\n\n"
            + HEADER
            + "| S1 | blocker | a | b | c | |\n",
            "S1",
        ),
        (REVIEW.replace("| R3 |", "\n| R4 | blocker | a | b | c | |\n| R3 |"), "R4"),
        (one_row("fixed in part, the leak is still there"), "R1"),
        (one_row("fixed in <commit>"), "R1"),
        (one_row("fixed in deadbeef1"), "R1"),
        (one_row("fixed in {fix} (not the second half)"), "R1"),
        (one_row("dropped"), "R1"),
        (one_row("dropped (T001-7)"), "R1"),
        (one_row("fixed in {fix}", "Sev unknown"), "R1"),
        (one_row("", ""), "R1"),
    ],
)
def test_land_refuses_a_review_it_cannot_read(
    landing: Landing, review: str, said: str
) -> None:
    assert said in reasons_for(landing, BRIEF + review + VERIFICATION)


@pytest.mark.parametrize(
    "review",
    [
        "\n## Review\n\nNo findings.\n\nVerdict: ready, no blocker or major.\n",
        "\n## Review\n\nNo findings.\n0 blockers, 0 majors, 0 minors.\n",
        one_row("fixed in `{fix}`."),
        one_row("", "minor"),
    ],
)
def test_land_accepts_a_review_in_the_form_it_reads(
    landing: Landing, review: str
) -> None:
    assert reasons_for(landing, BRIEF + review + VERIFICATION) == ""


@pytest.mark.parametrize(
    ("verification", "said"),
    [
        ("Criterion 1: seen.\n", "criterion 2"),
        ("### By hand\n\nAll of it works.\n", "criterion 1, 2"),
        ("AC 1: seen.\nAC 2: not run yet.\n", "not run"),
        ("AC1: seen.\nAC2: 96%, the 98% mark is not met.\n", "not met"),
        ("AC1: seen.\nAC2: NOT MET (T001-7).\n", "NOT MET"),
        ("AC1: seen.\nAC2: 96%, not met, accepted by the owner (T001-9).\n", ""),
        ("AC1: seen.\nAC2: met.\n", ""),
        (
            "| AC | Result |\n|---|---|\n| 1 | pass |\n| 2 | UNVERIFIED |\n",
            "UNVERIFIED",
        ),
        ("1. a numbered step.\n2) another.\n", "criterion 1, 2"),
        ("| # | What |\n|---|---|\n| 1 | x |\n| 2 | y |\n", "criterion 1, 2"),
        ("| AC | Result |\n|---|---|\n| 1 | pass |\n| 2 | pass |\n", ""),
        ("**AC 1, 2: met.** `make test`.\n", ""),
        ("### AC 1 to 2\n\nseen.\n", ""),
    ],
)
def test_full_track_needs_an_entry_for_every_criterion(
    landing: Landing, verification: str, said: str
) -> None:
    found = reasons_for(
        landing, BRIEF + REVIEW + "\n## Verification\n\n" + verification
    )
    assert (said in found) if said else (found == ""), found


def test_full_track_without_numbered_criteria_is_not_ready(landing: Landing) -> None:
    assert "Acceptance criteria" in reasons_for(landing, REVIEW + VERIFICATION)


def test_the_template_as_it_is_does_not_land(landing: Landing) -> None:
    template = (REPO_ROOT / "tasks" / "TEMPLATE.md").read_text("utf-8")
    found = reasons_for(landing, "\n" + template.split("---\n", 2)[2])
    assert "No findings." in found and "blocker or major" not in found


# A finished Guarded task waits for the coordinator without being nagged


def test_a_task_waiting_for_the_coordinators_read_is_quiet_until_it_moves(
    landing: Landing,
) -> None:
    repo = landing.repo
    landing.files = [{"filename": "scripts/x.sh"}]
    assert quiet(repo, landing.tree)["ok"] is False
    assert landing.run().returncode == 1  # Guarded is all that is left

    assert quiet(repo, landing.tree) == {"ok": True}
    assert "coordinator reads #5" in repo.run("flow").stdout
    on_main = repo.run("brief", "--cwd", str(repo.root)).stdout
    assert "#5" in on_main and "your read" in on_main
    other = repo.run("brief", "--cwd", str(landing.tree)).stdout
    assert "your read" not in other

    repo.write("apps/a.py", "a = 3\n", cwd=landing.tree)
    repo.commit(cwd=landing.tree)  # the head moved: the read is not of this
    assert quiet(repo, landing.tree)["ok"] is False
    assert "coordinator reads" not in repo.run("flow").stdout


def test_the_marker_goes_once_the_read_is_done_or_more_is_wrong(
    landing: Landing,
) -> None:
    repo = landing.repo
    landing.files = [{"filename": "scripts/x.sh"}]
    landing.run()
    assert landing.run("--coordinator-read", landing.sha).returncode == 0
    assert quiet(repo, landing.tree)["ok"] is False  # read: now land it
    landing.run()
    landing.behind = 1
    assert landing.run().returncode == 1
    assert quiet(repo, landing.tree)["ok"] is False


def test_a_branch_with_no_checkout_here_is_the_one_reason(landing: Landing) -> None:
    """A branch built on a cloud machine. The script read main in its place, and gave
    main's state as the pull request's: "the block's status is planned" (#188)."""
    landing.repo.git("worktree", "remove", "--force", str(landing.tree))
    result = landing.run()
    assert result.returncode == 1
    first, verdict, *reasons = result.stdout.splitlines()
    assert "#5" in first and verdict == "NOT READY"
    assert len(reasons) == 1, reasons
    assert "no checkout of task/T001-x" in reasons[0]
    landing.pr["draft"] = True  # what GitHub alone can say is still said
    assert "it is a draft" in landing.run().stdout


def test_the_printed_command_makes_the_checkout_that_is_read(landing: Landing) -> None:
    """On a computer that never had the branch, from a folder that is not the main one,
    and in a clone that fetches main only."""
    repo = landing.repo
    origin, other = repo.tmp / "origin.git", repo.worktree("other", "task/T002-y")
    repo.git("clone", "-q", "--bare", str(repo.root), str(origin))
    repo.git("remote", "add", "-t", "main", "origin", str(origin))
    repo.git("worktree", "remove", "--force", str(landing.tree))
    repo.git("branch", "-D", "task/T001-x")
    command = landing.run().stdout.strip().rsplit(": ", 1)[-1]
    assert command.startswith("git fetch origin ")
    subprocess.run(
        ["sh", "-c", command], cwd=other, env=repo.env, check=True, capture_output=True
    )
    result = landing.run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert (repo.root / ".claude/worktrees/T001-x/tasks/T001-a.md").is_file()


def test_the_command_for_a_checkout_quotes_the_branch(landing: Landing) -> None:
    """The name comes from GitHub, and an agent runs the line it is given."""
    landing.pr["head"]["ref"] = "task/T001-x;id"
    said = landing.run().stdout
    assert "'task/T001-x;id:task/T001-x;id' && git worktree add " in said
    assert said.endswith("/.claude/worktrees/T001-x;id' 'task/T001-x;id'\n")


def test_no_command_for_a_branch_of_another_repository(landing: Landing) -> None:
    landing.repo.git("worktree", "remove", "--force", str(landing.tree))
    fork(landing)
    said = landing.run().stdout
    assert "another repository" in said and "git worktree add" not in said


def test_a_branch_checked_out_twice_is_read_from_the_first(landing: Landing) -> None:
    second = str(landing.repo.tmp / "second")
    landing.repo.git("worktree", "add", "-q", "--force", second, "task/T001-x")
    dirty(landing)
    result = landing.run()
    assert result.returncode == 1 and "uncommitted" in result.stdout


def test_no_checkout_takes_back_the_note_that_it_waits(landing: Landing) -> None:
    """The note names a commit to read. Kept, it would ask for a read of an old one."""
    landing.files = [{"filename": "scripts/x.py"}]
    assert "the coordinator reads the diff" in landing.run().stdout
    note = landing.repo.root / ".git" / "flow" / "waits-5.json"
    assert note.is_file()
    landing.repo.git("worktree", "remove", "--force", str(landing.tree))
    assert "no checkout" in landing.run().stdout
    assert not note.exists()


def test_a_checkout_at_the_head_with_no_branch_is_read(landing: Landing) -> None:
    landing.repo.git("worktree", "remove", "--force", str(landing.tree))
    landing.repo.git("checkout", "--quiet", "--detach", landing.sha)
    said = landing.run().stdout
    assert "no checkout" not in said
    assert "tier Amber" in said  # the full track: its own task file was read


def test_land_is_not_ready_when_github_cannot_be_read(landing: Landing) -> None:
    landing.repo.say({})
    result = landing.repo.run("land", "5")
    assert result.returncode == 1 and "gh failed" in result.stdout


@pytest.mark.parametrize(
    "path",
    [
        ".github/workflows/ci.yml",
        "Makefile",
        "scripts/verify.sh",
        ".gitleaks.toml",
        ".pre-commit-config.yaml",
        ".claude/settings.json",
        ".claude/agents/builder.md",
        ".claude/skills/land/SKILL.md",
        "docs/process/workflow.md",
        "apps/api/tests/test_ci_workflow.py",
        "apps/api/tests/test_docs_only.py",
        "CLAUDE.md",
        ".claude/rules/database.md",
        "pyproject.toml",
        "tests/tenant-isolation/conftest.py",
    ],
)
def test_a_guarded_change_needs_the_coordinators_read_of_this_head(
    landing: Landing, path: str
) -> None:
    landing.files = [{"filename": path}]
    result = landing.run()
    assert result.returncode == 1 and "Guarded" in result.stdout
    assert f"--coordinator-read {landing.sha}" in result.stdout
    assert landing.run("--coordinator-read", "d" * 40).returncode == 1
    assert landing.run("--coordinator-read", landing.sha).returncode == 0


@pytest.mark.parametrize(
    ("added", "red"),
    [
        ("drop table public.a;", True),
        ("drop schema if exists s cascade;", True),
        ("drop materialized view v;", True),
        ("drop type t;", True),
        ("drop owned by r;", True),
        ("alter table public.a drop column b;", True),
        ("alter table public.a\n  drop if exists b;", True),  # COLUMN is optional
        ("drop policy p on public.a;", True),
        ("drop policy p on a;\ncreate policy p on public.b using (true);", True),
        (
            "drop policy if exists p on public.a;\ncreate policy p on a using (1=1);",
            False,
        ),
        ("alter table public.a drop constraint a_check;", False),
        ("alter table public.a alter column b drop not null;", False),
        ("alter table public.a alter column b drop default;", False),
        ("drop index public.i;\ndrop function f();\ndrop trigger t on a;", False),
        ("comment on table a is 'no UPDATE, DELETE or TRUNCATE is granted';", False),
        ("truncate public.a;", True),
        ("delete from public.a where true;", True),
        ("alter table public.a disable row level security;", True),
        ("grant select\n  on public.a\n  to authenticated, anon;", True),
        ("grant select on public.a to public;", True),
        ("grant select on public.a to authenticated;", False),
        ("create table b (a uuid references a (id) on delete cascade);", False),
        ("create policy p on a for delete to authenticated using (true);", False),
        ("grant select, delete, truncate on public.a to authenticated;", False),
        ("create trigger t before truncate on a execute function f();", False),
        ("-- never drop it; not granted to anon\nrevoke all on a from anon;", False),
    ],
)
def test_a_red_migration_needs_the_owners_answered_decision(
    landing: Landing, added: str, red: bool
) -> None:
    patch = "@@ -0,0 +1 @@\n" + "".join(f"+{line}\n" for line in added.split("\n"))
    landing.files = [{"filename": "supabase/migrations/1_x.sql", "patch": patch}]
    result = landing.run()
    assert (result.returncode == 1) is red, result.stdout
    assert ("Red" in result.stdout) is red


def decision(landing: Landing, number: int, text: str, **over: str) -> str:
    qid = f"T001-{number}"
    values = {"status": "answered", "answered": stamp(), "answer": "yes, do it"}
    body = question(qid, **(values | over)).replace(f"Keep it, {qid}?", text)
    landing.repo.write(f"tasks/inbox/{qid}-q.md", body)
    return qid


@pytest.mark.parametrize(
    ("file", "names"),
    [
        ("supabase/migrations/1_x.sql", "May 1_x.sql drop the table?"),
        ("supabase/migrations/1_x.sql", "May pull request #5 delete the rows?"),
        ("docs/product/product_plan.md", "May product_plan.md change as in PR 5?"),
    ],
)
def test_red_is_ready_only_on_the_owners_word_about_this_change(
    landing: Landing, file: str, names: str
) -> None:
    landing.files = [{"filename": file, "patch": "@@ @@\n+drop table public.a;\n"}]
    other = decision(landing, 1, "Should the button be blue? See #55.")
    good = decision(landing, 2, names)
    unanswered = landing.run()
    assert unanswered.returncode == 1 and "--owner-said" in unanswered.stdout
    wrong = landing.run("--owner-said", other)
    assert wrong.returncode == 1 and "does not name" in wrong.stdout
    ready = landing.run("--owner-said", good)
    assert ready.returncode == 0, ready.stdout
    assert names in ready.stdout and "yes, do it" in ready.stdout
    assert "land only if this is a yes to exactly this change" in ready.stdout


def test_owner_said_takes_only_an_answered_decision_of_this_task(
    landing: Landing,
) -> None:
    landing.files = [{"filename": "docs/product/product_plan.md"}]
    choice = decision(landing, 1, "#5?", kind="choice", go_after="2026-12-01T12:00Z")
    dropped = decision(landing, 2, "#5?", status="dropped")
    for qid in (choice, dropped, "T002-1"):
        result = landing.run("--owner-said", qid)
        assert result.returncode == 1 and "answered decision" in result.stdout, qid


def test_a_migration_whose_diff_github_does_not_show_is_red(
    landing: Landing,
) -> None:
    landing.files = [{"filename": "supabase/migrations/1_x.sql", "additions": 900}]
    result = landing.run()
    assert result.returncode == 1 and "Red" in result.stdout


@pytest.mark.parametrize(
    ("path", "ready"),
    [("docs/plan/notes.md", True), ("apps/api/src/app.py", False)],
)
def test_a_docs_branch_lands_without_a_task_when_it_changes_documentation_only(
    landing: Landing, path: str, ready: bool
) -> None:
    landing.tree = landing.repo.worktree("notes", "docs/notes")
    landing.sha = landing.repo.git("rev-parse", "HEAD", cwd=landing.tree)
    landing.pr = pull(5, "docs/notes", landing.sha)
    landing.files = [{"filename": path}]
    result = landing.run()
    assert (result.returncode == 0) is ready, result.stdout
    assert ("names no task" in result.stdout) is not ready


# Every migration `land` would call Red, and why. A new Red one is added here, with its
# reason; it needs the owner's decision anyway.
RED_MIGRATIONS = {
    # the job queue library's own functions delete finished jobs and dead workers
    "20261128164214_procrastinate_schema.sql": ["deletes rows"],
    # drops the table and the schema of a test-only spike (`rls_probe`)
    "20261129145405_drop_rls_probe_and_business_id_grant.sql": ["drops"],
    # drops the job role's read policy on the sealed tokens and grants nothing in its
    # place (a narrowing, but a policy that goes for good is shown to the owner)
    "20261218100001_worker_login_grants.sql": ["drops a policy for good"],
    # closes the old upload into Supabase's bucket (T378: documents go to the S3
    # storage); the originals there stay
    "20270101120000_direct_uploads.sql": ["drops a policy for good"],
    # T383: the new functions of the shared limits delete rows of their own new table
    # (hits that are over, a place given back); no older data is touched
    "20270101170000_shared_limits.sql": ["deletes rows"],
    # old data, by the owner's yes of 2027-01-01 (T384): only its functions delete, and
    # only once the switch is turned on, or one customer on request
    "20270101190000_retention.sql": ["deletes rows"],
    # T354: replaces T384's function that erases one customer on request with one that
    # also knows a salon that moved between Google and our diary; running the migration
    # deletes nothing
    "20270101200000_diary_switch.sql": ["deletes rows"],
    # T394: inside three functions (a waiting request that ended, and `erase_customer`
    # once more); applying it deletes nothing
    "20270102120000_diary_waitlist.sql": ["deletes rows"],
}


def test_of_the_merged_migrations_only_these_are_red() -> None:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    try:
        red_words = importlib.import_module("flow_land").red_words
    finally:
        sys.path.remove(str(REPO_ROOT / "scripts"))
    said = {
        path.name: red_words(path.read_text("utf-8"))
        for path in (REPO_ROOT / "supabase" / "migrations").glob("*.sql")
    }
    assert {name: words for name, words in said.items() if words} == RED_MIGRATIONS
