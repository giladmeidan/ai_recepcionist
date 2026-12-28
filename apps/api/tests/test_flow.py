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

    def start(self, *args: str) -> subprocess.Popen[str]:
        return subprocess.Popen(
            [PYTHON, str(FLOW), *args],
            cwd=self.root,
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
    )
    assert result.returncode == 0, result.stderr
    [written] = (repo.root / "tasks" / "inbox").glob("T001-2-*.md")
    meta = meta_of(written)
    assert before <= meta["asked"] <= stamp()
    asked = datetime.strptime(meta["asked"], "%Y-%m-%dT%H:%MZ")
    go_after = datetime.strptime(meta["go_after"], "%Y-%m-%dT%H:%MZ")
    assert go_after - asked == timedelta(hours=2)
    assert "**Recommendation:** Add it." in written.read_text("utf-8")
    assert repo.run("check").returncode == 0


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
    early = repo.run("default", "T001-1")
    assert early.returncode == 1 and soon in early.stderr
    other = repo.run("default", "T001-2")
    assert other.returncode == 1 and "only a choice" in other.stderr

    past = stamp(timedelta(minutes=-1))
    path = repo.write(
        "tasks/inbox/T001-1-a.md", question("T001-1", kind="choice", go_after=past)
    )
    assert repo.run("default", "T001-1").returncode == 0
    meta = meta_of(path)
    assert (meta["status"], meta["answer"]) == ("defaulted", "keep it.")
    assert repo.run("check").returncode == 0


def test_wait_returns_when_the_question_is_answered(repo: Repo) -> None:
    repo.write("tasks/inbox/T001-1-a.md", question("T001-1"))
    waiting = repo.start("wait", "T001-1")
    time.sleep(0.3)
    assert waiting.poll() is None
    repo.run("answer", "T001-1", "--answer", "do it")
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
    assert said["reason"]
    # a check or a wording stops nothing, and every landing creates them
    repo.write("tasks/inbox/T001-1-q.md", question("T001-1", kind="check"), cwd=tree)
    repo.write("tasks/inbox/T001-2-q.md", question("T001-2", kind="wording"), cwd=tree)
    assert quiet(repo, tree)["ok"] is False
    repo.write("tasks/inbox/T001-3-q.md", question("T001-3"), cwd=tree)
    assert quiet(repo, tree) == {"ok": True}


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
        "CI wait in the background. If it is merged already, run git fetch."
    )
    choice = question("T001-1", kind="choice", go_after=stamp())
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
    assert "held by T002" in result.stdout
    assert "0.60 of 5.00" in result.stdout  # counted once across worktrees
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

VERIFIED = """
## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| R1 | major | `a.py` | `x | y` breaks | run it | fixed in abc1234 |
| R2 | **blocker** | `b.py` | wrong | run it | dropped: cannot happen |
| R3 | minor | `c.py` | small | run it | |

## Verification — written by `verifier` (full track only)

Criterion 1: `make test`, 3 passed.
"""


class Landing:
    """A branch whose pull request #5 is ready, until a test breaks one thing."""

    def __init__(self, repo: Repo) -> None:
        self.repo = repo
        repo.write("apps/a.py", "a = 1\n")
        repo.commit()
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
    land.task(VERIFIED.replace("fixed in abc1234", "not fixed: later"))
    land.recommit()


def no_status_column(land: Landing) -> None:
    table = "\n## Review\n\n| Severity | What |\n|---|---|\n| blocker | wrong |\n"
    land.task(table + VERIFIED)
    land.recommit()


def open_decision(land: Landing) -> None:
    land.repo.write("tasks/inbox/T001-1-q.md", question("T001-1"))


def no_verification(land: Landing) -> None:
    head = VERIFIED.split("Criterion 1")[0]
    placeholder = "Per acceptance criterion: the command or steps, and the output "
    land.task(head + placeholder + "lines that prove it.\n\n---\n")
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
    if not red:
        return
    landing.repo.write(
        "tasks/inbox/T001-1-q.md",
        question("T001-1", status="answered", answered=stamp(), answer="yes"),
    )
    answered = landing.run()
    assert answered.returncode == 0, answered.stdout
    assert "Red" in answered.stdout and "T001-1: yes" in answered.stdout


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
