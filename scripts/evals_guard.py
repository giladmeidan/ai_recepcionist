"""The guard of the real-model evals on GitHub (T339, `.github/workflows/evals.yml`).

    evals_guard.py check    may this run start? Exit 1 with one plain reason if not
    evals_guard.py count    what the last seven days have booked (reads GitHub only)
    evals_guard.py report   one notice: how the paid step ended and what it cost

Everything comes in through the environment (EVAL_SET, EVAL_AGENT, EVAL_CASE,
EVAL_BUDGET_USD, EVAL_OUTCOME, GITHUB_REF, GITHUB_REPOSITORY, GITHUB_SHA). The log is
public, so a refused value is never printed.

`check` is not what keeps a branch from the key: a branch can edit it away. The GitHub
environment `evals` does that. `check` says why in plain words and keeps the money rule.

THE MONEY RULE. The budgets of every attempt whose paid step started in the last seven
days, plus this run's, may be 8.00 USD at most. It books budgets, not real cost, and
counts whatever it cannot read on the side of more. Runs deleted on GitHub are not seen.

Standard library only; GitHub is read with `gh api`.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

# evals.yml uses these three as written here (test_ci_workflow.py): the count finds the
# paid step by its name and reads the budget from the run's name.
GUARD_JOB = "guard"  # the one job that cannot spend
PAID_STEP = "Real-model evals (the paid step)"
RUN_NAME = "evals {set} agent {agent} budget {budget} USD"

# The choices of `run_evals.py --set` (test_ci_workflow.py keeps the two equal).
SETS = (
    "receptionist",
    "interview",
    "documents",
    "websites",
    "conflicts",
    "preferences",
    "diary-notes",
    "gift",
    "booking",
    "whatsapp",
    "keepable",
    "diary",
    "probes",
    "conversation",
    "all",
)
AGENTS = ("v1", "v2")
SETS_WITH_V2 = ("interview", "conversation")
BUDGETS = ("0.25", "0.50", "1.00")
CASE_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,79}")

WEEK_CAP = Decimal("8.00")
WEEK = timedelta(days=7)
# A run keeps its `created_at` and can be re-run for 30 days; 30 + 7, and one to spare.
LOOK_BACK = timedelta(days=38)
UNREADABLE_BUDGET = Decimal("1.00")
RESULTS_DIR = Path(__file__).resolve().parents[1] / "eval-results"

Gh = Callable[[str], Any]
# (run id, attempt, budget, when the paid step started)
Booking = tuple[int, int, Decimal, datetime]


class Refused(Exception):
    """Why the run may not start. Plain words, nothing a person typed."""


def input_problem(env: Mapping[str, str]) -> str | None:
    """What is wrong with the run's inputs, or None."""
    case = env.get("EVAL_CASE", "")
    if env.get("EVAL_SET") not in SETS:
        return "The set is not one of the known sets."
    if env.get("EVAL_AGENT") not in AGENTS:
        return "The agent must be v1 or v2."
    if env.get("EVAL_BUDGET_USD") not in BUDGETS:
        return f"The budget must be one of {', '.join(BUDGETS)}."
    if case and not CASE_ID.fullmatch(case):
        return "The case must be a case id: small letters, digits and hyphens."
    if case and env["EVAL_SET"] == "all":
        return "A case cannot be named with the set all."
    if env["EVAL_AGENT"] == "v2" and env["EVAL_SET"] not in SETS_WITH_V2:
        return f"Agent v2 works only with the sets {' and '.join(SETS_WITH_V2)}."
    return None


# --- the count ------------------------------------------------------------------------


def gh_api(path: str) -> Any:
    done = subprocess.run(
        ["gh", "api", path],
        stdout=subprocess.PIPE,  # its own error line goes to the log
        text=True,
        timeout=60,
        check=False,
    )
    if done.returncode != 0:
        raise Refused("gh api failed, so the run is refused.")
    return json.loads(done.stdout)


def listed(gh: Gh, path: str, key: str) -> list[Any]:
    """Every page of one of GitHub's lists; refuses one shorter than it says it is."""
    items: list[Any] = []
    page = 1
    joiner = "&" if "?" in path else "?"
    while True:
        answer = gh(f"{path}{joiner}per_page=100&page={page}")
        got = answer[key]
        items += got
        if len(items) >= answer["total_count"]:
            return items
        if not got:
            raise Refused("GitHub's list is incomplete, so the run is refused.")
        page += 1


def paid_start(job: Any) -> str | None:
    """When this attempt of the job started the paid step, or None if it never did."""
    for step in job.get("steps") or []:
        if step["name"] == PAID_STEP:
            # a skipped step has a `started_at` too: the status and conclusion decide
            if step["status"] in ("queued", "pending"):
                return None
            if step["conclusion"] == "skipped":
                return None
            return str(step.get("started_at") or job["started_at"])
    # Any job but the guard that ended on a runner and lists no paid step: it may have
    # run it. Not by name: a matrix, say, would rename the job and book nothing.
    if job["name"] != GUARD_JOB and job["status"] == "completed" and job["runner_id"]:
        return str(job["started_at"])
    return None


def budget_of(run_name: str) -> Decimal:
    """The budget a run's name holds (see RUN_NAME); 1.00 when it cannot be read."""
    found = re.fullmatch(r"evals \S+ agent \S+ budget (\S+) USD", run_name)
    if found is None or found[1] not in BUDGETS:
        return UNREADABLE_BUDGET
    return Decimal(found[1])


def booked(gh: Gh, repository: str, now: datetime) -> list[Booking]:
    """Every attempt, of any run of the workflow, whose paid step started in the last
    seven days."""
    since = (now - LOOK_BACK).date().isoformat()
    runs = listed(
        gh,
        f"repos/{repository}/actions/workflows/evals.yml/runs?created=%3E%3D{since}",
        "workflow_runs",
    )
    found: list[Booking] = []
    for run in runs:
        jobs = f"repos/{repository}/actions/runs/{run['id']}/jobs?filter=all"
        for job in listed(gh, jobs, "jobs"):
            start = paid_start(job)
            if start is None:
                continue
            started = datetime.fromisoformat(start)
            if started >= now - WEEK:
                budget = budget_of(run["display_title"])
                found.append((run["id"], job["run_attempt"], budget, started))
    return found


def tally(env: Mapping[str, str], gh: Gh, now: datetime) -> Decimal:
    """Prints each booked attempt and returns their sum."""
    # On a laptop `gh` fills {owner}/{repo} in from the folder it is run in.
    repository = env.get("GITHUB_REPOSITORY") or "{owner}/{repo}"
    total = Decimal(0)
    for run, attempt, budget, started in booked(gh, repository, now):
        print(f"run {run} attempt {attempt}: {budget} USD, {started:%Y-%m-%d %H:%M}")
        total += budget
    print(f"booked in the last seven days: {total:.2f} USD of {WEEK_CAP}")
    return total


def check(env: Mapping[str, str], gh: Gh, now: datetime) -> None:
    """Raises `Refused`, or returns when the run may start."""
    if env.get("GITHUB_REF") != "refs/heads/main":
        raise Refused("This runs only from main.")
    problem = input_problem(env)
    if problem is not None:
        raise Refused(problem)
    budget = Decimal(env["EVAL_BUDGET_USD"])
    total = tally(env, gh, now)
    if total + budget > WEEK_CAP:
        raise Refused(
            f"{total:.2f} USD is booked in the last seven days; this run's {budget} "
            f"would pass {WEEK_CAP}."
        )
    print(f"this run books {budget} USD: it may start")


# --- the notice -----------------------------------------------------------------------


def cost_of(folder: Path) -> Decimal | None:
    """What the eval result files of this run add up to; None when that is not known."""
    files = list(folder.glob("*.json"))
    total = Decimal(0)
    for file in files:
        try:
            data = json.loads(file.read_text(encoding="utf-8"))
            if "real_usd" in data:
                parts = [data["real_usd"], data.get("assumed_usd", "0")]
            else:
                parts = [data["cost_usd"]]
            for part in parts:
                amount = Decimal(part)
                if not amount.is_finite() or amount < 0:
                    return None
                total += amount
        except (OSError, ValueError, KeyError, TypeError, ArithmeticError):
            return None
    return total if files else None


def notice(env: Mapping[str, str], folder: Path) -> str:
    """One line made only from checked inputs, the commit and numbers."""
    problem = input_problem(env)
    if problem is not None:
        raise Refused(problem)
    words = {"success": "passed", "failure": "failed"}
    verdict = words.get(env.get("EVAL_OUTCOME", ""), "cancelled")
    budget = env["EVAL_BUDGET_USD"]
    cost = None if verdict == "cancelled" else cost_of(folder)
    said = (
        f"cost unknown: book the whole budget, {budget} USD"
        if cost is None
        else f"cost {cost:.4f} USD"
    )
    sha = env.get("GITHUB_SHA", "")
    commit = sha if re.fullmatch(r"[0-9a-f]{40}", sha) else "unknown"
    case = env.get("EVAL_CASE", "")
    return (
        f"::notice title=Real-model evals::{verdict}: set {env['EVAL_SET']}, agent "
        f"{env['EVAL_AGENT']}, {f'case {case}' if case else 'all cases'}, budget "
        f"{budget} USD, commit {commit}, {said}"
    )


def main(
    argv: list[str],
    *,
    env: Mapping[str, str] = os.environ,
    gh: Gh = gh_api,
    now: datetime | None = None,
    folder: Path = RESULTS_DIR,
) -> int:
    now = now or datetime.now(UTC)
    try:
        if argv == ["check"]:
            check(env, gh, now)
        elif argv == ["count"]:
            tally(env, gh, now)
        elif argv == ["report"]:
            print(notice(env, folder))
        else:
            raise Refused("Say one of: check, count, report.")
    except Refused as why:
        print(f"::error::{why}")
        return 1
    except (
        OSError,
        subprocess.SubprocessError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
    ) as error:
        kind = type(error).__name__
        print(f"::error::GitHub's answer could not be read ({kind}): refused.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
