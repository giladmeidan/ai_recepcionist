"""T339: `scripts/evals_guard.py`, the guard of the evals that run on GitHub. It decides
whether a run that costs money may start and writes the one line that says what it cost.
The answers of GitHub are recorded here in the shape the runs and jobs endpoints give;
the clock is fixed; nothing goes to the network.
"""

import importlib.util
import inspect
import json
import os
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

# PyYAML is in the lock through pre-commit; it ships no type stubs.
yaml: Any = importlib.import_module("yaml")

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = REPO_ROOT / "scripts" / "evals_guard.py"
_spec = importlib.util.spec_from_file_location("evals_guard", SCRIPT)
assert _spec is not None and _spec.loader is not None
guard: Any = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(guard)

NOW = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)
REPOSITORY = "someone/somewhere"
SHA = "0123456789abcdef0123456789abcdef01234567"


def env(**changes: str) -> dict[str, str]:
    base = {
        "GITHUB_REF": "refs/heads/main",
        "GITHUB_REPOSITORY": REPOSITORY,
        "GITHUB_SHA": SHA,
        "EVAL_SET": "receptionist",
        "EVAL_AGENT": "v1",
        "EVAL_CASE": "",
        "EVAL_BUDGET_USD": "0.25",
    }
    return {**base, **changes}


# --------------------------------------------------------------------------------------
# GitHub's answers
# --------------------------------------------------------------------------------------


def ago(**how_long: float) -> str:
    return (NOW - timedelta(**how_long)).strftime("%Y-%m-%dT%H:%M:%SZ")


def paid_step(
    conclusion: str | None = "success",
    status: str = "completed",
    started_at: str | None = None,
) -> dict[str, Any]:
    return {
        "name": guard.PAID_STEP,
        "status": status,
        "conclusion": conclusion,
        "started_at": ago(days=1) if started_at is None else started_at,
    }


def job(
    *steps: dict[str, Any],
    name: str = "evals",
    status: str = "completed",
    conclusion: str | None = "success",
    runner_id: int | None = 1000001,
    started_at: str | None = None,
    attempt: int = 1,
) -> dict[str, Any]:
    return {
        "name": name,
        "run_attempt": attempt,
        "status": status,
        "conclusion": conclusion,
        "runner_id": runner_id,
        "started_at": ago(days=1) if started_at is None else started_at,
        "steps": [
            {"name": "make up", "status": "completed", "conclusion": "success"},
            *steps,
        ],
    }


def title(budget: str, name: str = "receptionist") -> str:
    return str(guard.RUN_NAME.format(set=name, agent="v1", budget=budget))


class GitHub:
    """Stands in for `gh api`: the runs of the workflow and each run's jobs, in pages of
    `per_page` items whatever the caller asks, as a server may."""

    def __init__(
        self,
        runs: list[tuple[str, list[dict[str, Any]]]],
        per_page: int = 100,
        missing: int = 0,
    ) -> None:
        self.runs = [
            {"id": number, "display_title": name}
            for number, (name, _) in enumerate(runs, start=1)
        ]
        self.jobs = {number: jobs for number, (_, jobs) in enumerate(runs, start=1)}
        self.per_page = per_page
        self.missing = missing  # items the total counts and no page holds
        self.asked: list[str] = []

    def __call__(self, path: str) -> Any:
        self.asked.append(path)
        parts = urlsplit(path)
        page = int(parse_qs(parts.query)["page"][0])
        if parts.path.endswith("/jobs"):
            key, items = "jobs", self.jobs[int(parts.path.split("/")[-2])]
        else:
            key, items = "workflow_runs", self.runs
        first = (page - 1) * self.per_page
        return {
            "total_count": len(items) + self.missing,
            key: items[first : first + self.per_page],
        }


def spent(*budgets: str) -> GitHub:
    """One run a budget, each with a paid step that ran yesterday."""
    return GitHub([(title(budget), [job(paid_step())]) for budget in budgets])


def total(github: GitHub) -> Decimal:
    found = guard.booked(github, REPOSITORY, NOW)
    return sum((budget for _, _, budget, _ in found), Decimal(0))


def check(
    capsys: pytest.CaptureFixture[str],
    github: Callable[[str], Any],
    **changes: str,
) -> tuple[int, str]:
    code = guard.main(["check"], env=env(**changes), gh=github, now=NOW)
    out = capsys.readouterr()
    return code, out.out + out.err


def never(path: str) -> Any:
    raise AssertionError(f"GitHub was asked about a run that was refused: {path}")


# --------------------------------------------------------------------------------------
# What `check` refuses before it asks GitHub anything
# --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "ref", ["refs/heads/x", "refs/tags/main", "refs/pull/1/merge", ""]
)
def test_only_the_ref_of_main_may_run(
    ref: str, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = check(capsys, never, GITHUB_REF=ref)
    assert code != 0
    assert "only from main" in out


@pytest.mark.parametrize(
    "case", ["a b", "x;id", "$(id)", "-x", "a\n::error::x", "Known", "a" * 81]
)
def test_a_case_that_is_not_an_id_is_refused_and_never_printed(
    case: str, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = check(capsys, never, EVAL_CASE=case)
    assert code != 0
    assert "case" in out
    assert case not in out


@pytest.mark.parametrize(
    ("changes", "said"),
    [
        ({"EVAL_SET": "all", "EVAL_CASE": "known-fixed-price"}, "all"),
        ({"EVAL_SET": "whatsapp", "EVAL_AGENT": "v2"}, "v2"),
        ({"EVAL_SET": "everything"}, "set"),
        ({"EVAL_AGENT": "v3"}, "agent"),
        ({"EVAL_BUDGET_USD": "2.00"}, "budget"),
        ({"EVAL_BUDGET_USD": ""}, "budget"),
    ],
)
def test_inputs_that_do_not_go_together_are_refused(
    changes: dict[str, str], said: str, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = check(capsys, never, **changes)
    assert code != 0
    assert said in out


def case_ids() -> list[str]:
    found: list[str] = []
    for path in sorted((REPO_ROOT / "packages" / "eval-datasets").glob("*.yaml")):
        items = yaml.safe_load(path.read_text(encoding="utf-8"))
        if isinstance(items, list):  # asks.he.yaml holds phrases, not cases
            found += [item["id"] for item in items]
    return found


def test_an_empty_case_and_every_case_id_of_the_datasets_pass() -> None:
    ids = case_ids()
    assert len(ids) > 300 and "known-fixed-price" in ids
    for case in ["", *ids]:
        assert guard.input_problem(env(EVAL_CASE=case)) is None, case


@pytest.mark.parametrize("name", ["interview", "conversation"])
def test_v2_passes_with_the_two_sets_that_have_it(name: str) -> None:
    assert guard.input_problem(env(EVAL_SET=name, EVAL_AGENT="v2")) is None


def test_the_script_run_as_a_command_exits_not_0_when_it_refuses() -> None:
    done = subprocess.run(
        [sys.executable, str(SCRIPT), "check"],
        env={"PATH": os.environ["PATH"], **env(GITHUB_REF="refs/heads/x")},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 1, done.stderr
    assert done.stdout.startswith("::error::")


# --------------------------------------------------------------------------------------
# The seven-day count
# --------------------------------------------------------------------------------------

FOUR_75 = ("1.00", "1.00", "1.00", "1.00", "0.50", "0.25")


@pytest.mark.parametrize(("budget", "passes"), [("0.25", True), ("0.50", False)])
def test_seven_days_may_book_5_00_and_no_more(
    budget: str, passes: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = check(capsys, spent(*FOUR_75), EVAL_BUDGET_USD=budget)
    assert (code == 0) is passes, out
    assert "4.75" in out and "5.00" in out


def test_it_asks_for_the_runs_of_38_days_and_the_jobs_of_every_attempt() -> None:
    github = spent("0.25")
    total(github)
    runs, jobs = github.asked
    assert runs.startswith(
        f"repos/{REPOSITORY}/actions/workflows/evals.yml/runs?created=%3E%3D2026-11-20&"
    )
    assert jobs.startswith(f"repos/{REPOSITORY}/actions/runs/1/jobs?filter=all&")


@pytest.mark.parametrize(
    ("step", "counted"),
    [
        (paid_step("success"), "0.50"),
        (paid_step("failure"), "0.50"),
        (paid_step("cancelled"), "0.50"),
        (paid_step(None, status="in_progress"), "0.50"),
        (paid_step("skipped"), "0"),  # a skipped step also has a started_at
        (paid_step(None, status="queued"), "0"),
        (paid_step(None, status="pending"), "0"),
    ],
)
def test_a_paid_step_counts_unless_it_never_started(
    step: dict[str, Any], counted: str
) -> None:
    assert total(GitHub([(title("0.50"), [job(step)])])) == Decimal(counted)


@pytest.mark.parametrize(
    ("attempts", "counted"),
    [
        # a runner was there and the list holds no paid step: it may have run
        (job(conclusion="failure"), "0.50"),
        # refused by the environment: no runner, no step
        (job(conclusion="failure", runner_id=0), "0"),
        (job(conclusion="skipped", runner_id=None), "0"),
        # this run's own job before its paid step is listed
        (job(status="in_progress", conclusion=None), "0"),
        # the guard spends nothing; any other job may be the paid one under a new name
        (job(name="guard"), "0"),
        (job(name="evals (whatsapp)", conclusion="failure"), "0.50"),
        (job(paid_step(), name="evals (whatsapp)"), "0.50"),
        (job(paid_step(), name="guard"), "0.50"),
    ],
)
def test_a_job_without_the_paid_step_counts_only_when_it_ended_on_a_runner(
    attempts: dict[str, Any], counted: str
) -> None:
    assert total(GitHub([(title("0.50"), [attempts])])) == Decimal(counted)


def test_a_re_run_counts_again() -> None:
    both = [job(paid_step("failure")), job(paid_step(), attempt=2)]
    assert total(GitHub([(title("1.00"), both)])) == Decimal("2.00")


def test_a_re_run_of_a_20_day_old_run_counts_by_its_own_start() -> None:
    first = job(paid_step(started_at=ago(days=20)), started_at=ago(days=20))
    again = job(paid_step(started_at=ago(days=1)), attempt=2)
    assert total(GitHub([(title("1.00"), [first, again])])) == Decimal("1.00")


@pytest.mark.parametrize(
    ("started", "counted"),
    [
        (ago(days=8), "0"),
        (ago(days=7, seconds=1), "0"),
        (ago(days=7), "0.25"),
        (ago(days=6, hours=23), "0.25"),
    ],
)
def test_only_what_started_in_the_last_seven_days_counts(
    started: str, counted: str
) -> None:
    run = (title("0.25"), [job(paid_step(started_at=started))])
    assert total(GitHub([run])) == Decimal(counted)


@pytest.mark.parametrize(
    "name",
    ["CI", "evals  agent  budget  USD", title("5.00"), title("0.25") + " more"],
)
def test_a_run_name_with_no_readable_budget_counts_1_00(name: str) -> None:
    assert total(GitHub([(name, [job(paid_step())])])) == Decimal("1.00")


def test_every_page_of_the_runs_and_of_the_jobs_is_read() -> None:
    attempts = [job(paid_step(), attempt=n) for n in (1, 2, 3)]
    github = GitHub([(title("0.25"), attempts)] * 3, per_page=2)
    assert total(github) == Decimal("2.25")
    assert sum("page=2" in path for path in github.asked) == 4  # the runs, 3 x jobs


def test_a_missing_page_refuses(capsys: pytest.CaptureFixture[str]) -> None:
    github = GitHub([(title("0.25"), [job(paid_step())])], missing=1)
    code, out = check(capsys, github)
    assert code != 0
    assert "incomplete" in out


def test_an_answer_without_what_the_count_reads_refuses(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, out = check(capsys, lambda path: {"message": "Not Found"})
    assert code != 0
    assert "refused" in out


def fake_gh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, body: str) -> None:
    gh = tmp_path / "gh"
    gh.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")


@pytest.mark.parametrize(
    "body",
    ["echo 'gh: HTTP 500' >&2; exit 1", "echo 'not json'", "exit 0"],
    ids=["gh fails", "bad JSON", "no answer"],
)
def test_a_failed_answer_from_gh_refuses(
    body: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake_gh(tmp_path, monkeypatch, body)
    assert guard.main(["check"], env=env(), now=NOW) != 0
    assert capsys.readouterr().out.startswith("::error::")


def test_the_real_reader_calls_gh_api(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    log = tmp_path / "asked"
    answer = json.dumps({"total_count": 0, "workflow_runs": []})
    fake_gh(tmp_path, monkeypatch, f"echo \"$@\" >> '{log}'; echo '{answer}'")
    assert guard.main(["check"], env=env(), now=NOW) == 0, capsys.readouterr().out
    assert log.read_text().startswith(f"api repos/{REPOSITORY}/actions/workflows/")


def test_count_shows_each_attempt_from_any_branch_of_a_laptop(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """On a laptop there is no GITHUB_ anything: `gh` fills the repository in."""
    github = spent("0.25", "0.50")
    assert guard.main(["count"], env={}, gh=github, now=NOW) == 0
    out = capsys.readouterr().out
    assert github.asked[0].startswith("repos/{owner}/{repo}/actions/workflows/")
    assert "run 1 attempt 1: 0.25 USD" in out and "run 2 attempt 1: 0.50 USD" in out
    assert "0.75 USD of 5.00" in out


# --------------------------------------------------------------------------------------
# The notice
# --------------------------------------------------------------------------------------

SECRET_TEXT = "::error::model-said-this"


def results(folder: Path, *files: Any) -> Path:
    folder.mkdir()
    for number, data in enumerate(files):
        text = data if isinstance(data, str) else json.dumps(data)
        (folder / f"eval-{number}.json").write_text(text, encoding="utf-8")
    return folder


def report(
    capsys: pytest.CaptureFixture[str], folder: Path, **changes: str
) -> tuple[int, str]:
    values = env(EVAL_OUTCOME="success", **changes)
    code = guard.main(["report"], env=values, gh=never, now=NOW, folder=folder)
    return code, capsys.readouterr().out


@pytest.mark.parametrize(
    ("files", "cost"),
    [
        # the receptionist, booking and WhatsApp sets
        ([{"real_usd": "0.0100", "assumed_usd": "0.0020"}], "0.0120"),
        # the interview set
        ([{"real_usd": "0.0300"}], "0.0300"),
        # documents, websites, conflicts, preferences and conversation
        ([{"cost_usd": "0.0400"}], "0.0400"),
        # `--set all`: one file a set
        ([{"real_usd": "0.1", "assumed_usd": "0"}, {"cost_usd": "0.02"}], "0.1200"),
        # a run of free cases
        ([{"real_usd": "0", "assumed_usd": "0"}], "0.0000"),
    ],
)
def test_the_notice_sums_the_cost_and_holds_nothing_else_from_the_files(
    files: list[dict[str, str]],
    cost: str,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    said = [{**data, "attempts": [{"text": SECRET_TEXT}]} for data in files]
    said[0]["status"] = SECRET_TEXT
    code, out = report(capsys, results(tmp_path / "r", *said), EVAL_CASE="a-case")
    assert code == 0
    assert out == (
        "::notice title=Real-model evals::passed: set receptionist, agent v1, "
        f"case a-case, budget 0.25 USD, commit {SHA}, cost {cost} USD\n"
    )


@pytest.mark.parametrize(
    ("files", "outcome"),
    [
        ([], "failure"),
        (["not json"], "success"),
        (['{"real_usd": "0.01"}', "{"], "success"),
        ([{"status": "complete"}], "success"),
        ([{"real_usd": SECRET_TEXT}], "success"),
        ([{"cost_usd": "-1"}], "success"),
        (["[1]"], "success"),
        ([{"real_usd": "0.01"}], "cancelled"),
    ],
    ids=[
        "no file",
        "broken",
        "one of two broken",
        "no cost key",
        "not a number",
        "below 0",
        "not an object",
        "cancelled",
    ],
)
def test_an_unknown_cost_says_to_book_the_whole_budget(
    files: list[Any],
    outcome: str,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    values = env(EVAL_OUTCOME=outcome, EVAL_BUDGET_USD="0.50")
    folder = results(tmp_path / "r", *files)
    assert guard.main(["report"], env=values, now=NOW, folder=folder) == 0
    out = capsys.readouterr().out
    assert out.count("\n") == 1 and out.startswith("::notice title=Real-model evals::")
    assert "cost unknown: book the whole budget, 0.50 USD" in out
    assert SECRET_TEXT not in out


@pytest.mark.parametrize(
    ("outcome", "word"),
    [("success", "passed"), ("failure", "failed"), ("cancelled", "cancelled")],
)
def test_the_notice_says_how_the_paid_step_ended(
    outcome: str,
    word: str,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    folder = results(tmp_path / "r", {"cost_usd": "0.01"})
    assert guard.main(["report"], env=env(EVAL_OUTCOME=outcome), folder=folder) == 0
    assert capsys.readouterr().out.split("::")[2].startswith(f"{word}: ")


@pytest.fixture
def run_evals() -> Any:
    """`run_evals`, imported by name from `scripts/` (the eval scripts import one
    another that way)."""
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    try:
        yield importlib.import_module("run_evals")
    finally:
        sys.path.remove(str(REPO_ROOT / "scripts"))


def test_the_report_reads_what_make_eval_writes(
    run_evals: Any, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    default = inspect.signature(guard.main).parameters["folder"].default
    assert default == run_evals.RESULTS_DIR
    spent_so_far = run_evals.Report(
        model=run_evals.MODEL,
        cap=Decimal("0.25"),
        real=Decimal("0.0123"),
        assumed=Decimal("0.001"),
    )
    run_evals.write_results(spent_so_far, tmp_path)
    code, out = report(capsys, tmp_path)
    assert code == 0 and out.endswith("cost 0.0133 USD\n"), out


def test_a_missing_results_folder_is_an_unknown_cost(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = report(capsys, tmp_path / "absent")
    assert code == 0 and "cost unknown" in out


def test_the_notice_holds_only_checked_inputs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = results(tmp_path / "r", {"cost_usd": "0.01"})
    code, out = report(capsys, folder, EVAL_CASE=SECRET_TEXT)
    assert code != 0 and SECRET_TEXT not in out
    code, out = report(capsys, folder, GITHUB_SHA=SECRET_TEXT)
    assert code == 0 and "commit unknown" in out and SECRET_TEXT not in out
