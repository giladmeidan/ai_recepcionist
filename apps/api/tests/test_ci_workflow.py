"""T096: CI is a matrix of legs plus one `verify` job. These tests read the workflow,
the Makefile and `scripts/verify.sh` and fail when they drift apart: a gate stage that
no leg runs, an integration group that is not in the Makefile, a `verify` job that would
accept a failed, cancelled or skipped `gate`, or a `make verify` that a variable could
shorten.

The real runs (time, a red `verify`, a docs-only run) are checked on GitHub, not here.
"""

import importlib
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

# PyYAML is in the lock through pre-commit; it ships no type stubs and no dependency may
# be added, so it is loaded without a static import.
yaml: Any = importlib.import_module("yaml")

REPO_ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ci.yml"
MAKEFILE = REPO_ROOT / "Makefile"
VERIFY_SH = REPO_ROOT / "scripts" / "verify.sh"
INTEGRATION_DIR = "tests/integration"
# The targets that need the local stack (`make up`); e2e also needs Playwright's libs.
STACK_TARGETS = {"integration", "tenant-isolation", "e2e"}

MAKE = shutil.which("make")


def workflow() -> dict[str, Any]:
    loaded = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def legs() -> list[dict[str, Any]]:
    matrix = workflow()["jobs"]["gate"]["strategy"]["matrix"]
    assert list(matrix) == ["include"], "the legs are one explicit include list"
    return list(matrix["include"])


def gate_steps() -> list[dict[str, Any]]:
    return list(workflow()["jobs"]["gate"]["steps"])


def words(leg: dict[str, Any]) -> list[str]:
    return str(leg["targets"]).split()


def targets_of(leg: dict[str, Any]) -> list[str]:
    """The make goals of a leg, without `NAME=value` arguments."""
    return [w for w in words(leg) if "=" not in w]


def group_of(leg: dict[str, Any]) -> str | None:
    found = [
        w.split("=", 1)[1] for w in words(leg) if w.startswith("INTEGRATION_GROUP=")
    ]
    assert len(found) <= 1
    return found[0] if found else None


def verify_stages() -> list[str]:
    return re.findall(
        r"^run_stage (\S+)$", VERIFY_SH.read_text(encoding="utf-8"), re.MULTILINE
    )


def makefile_groups() -> list[str]:
    found = re.search(
        r"^INTEGRATION_GROUPS\s*:?=\s*(.+)$", MAKEFILE.read_text(), re.MULTILINE
    )
    assert found is not None, "the Makefile names its groups in INTEGRATION_GROUPS"
    return found.group(1).split()


# --------------------------------------------------------------------------------------
# The legs
# --------------------------------------------------------------------------------------


def test_gate_is_a_matrix_that_does_not_stop_at_the_first_failure() -> None:
    gate = workflow()["jobs"]["gate"]
    assert gate["strategy"]["fail-fast"] is False
    assert gate["runs-on"] == "ubuntu-24.04"
    names = [leg["leg"] for leg in legs()]
    assert len(names) == len(set(names)) == 5, names


def test_the_legs_run_exactly_the_stages_of_make_verify_plus_e2e() -> None:
    """A stage missing from CI, or run twice, fails here. `integration` is the one
    target that runs in several legs (one per group, below)."""
    every = [t for leg in legs() for t in targets_of(leg)]
    assert sorted(set(every)) == sorted({*verify_stages(), "e2e"})
    repeated = {t for t in every if every.count(t) > 1}
    assert repeated == {"integration"}, repeated


def test_the_integration_legs_are_exactly_the_groups_of_the_makefile() -> None:
    groups = [group_of(leg) for leg in legs() if "integration" in targets_of(leg)]
    assert sorted(g or "" for g in groups) == sorted(makefile_groups())
    for leg in legs():
        if "integration" in targets_of(leg):
            # one group per leg, and the whole directory is never split by hand in a leg
            assert targets_of(leg) == ["integration"], leg
            assert group_of(leg) is not None, leg


def test_only_the_legs_that_need_the_stack_or_a_browser_start_them() -> None:
    for leg in legs():
        needs_stack = bool(STACK_TARGETS & set(targets_of(leg)))
        assert leg["stack"] is needs_stack, leg
        assert leg["browser"] is ("e2e" in targets_of(leg)), leg


def test_the_steps_that_start_the_stack_or_a_browser_are_gated() -> None:
    steps = gate_steps()
    by_run = {s["run"]: s for s in steps if "run" in s}
    up = by_run["make up"]["if"]
    assert "matrix.stack" in up and "docs_only != 'true'" in up
    libs = next(s for s in steps if "playwright install-deps" in s.get("run", ""))
    assert "matrix.browser" in libs["if"] and "docs_only != 'true'" in libs["if"]
    setup = by_run["make setup"]["if"]
    assert "docs_only != 'true'" in setup
    targets = next(s for s in steps if s.get("run") == "make $TARGETS")
    assert "docs_only != 'true'" in targets["if"]
    assert targets["env"] == {"TARGETS": "${{ matrix.targets }}"}


def test_a_docs_only_run_scans_for_secrets_once_and_starts_nothing() -> None:
    scan = next(s for s in gate_steps() if s.get("run") == "make secrets")
    assert "docs_only == 'true'" in scan["if"]
    assert "matrix.leg == 'checks'" in scan["if"], "one leg scans, not five"
    for step in gate_steps():
        run = step.get("run", "")
        if run in ("make up", "make setup", "make $TARGETS") or "playwright" in run:
            assert "docs_only != 'true'" in step["if"], step
    # the Node, pnpm and uv installs are for the stages, so they skip as well
    for step in gate_steps():
        if step.get("uses", "").startswith(
            ("actions/setup-node", "astral-sh/setup-uv")
        ):
            assert "docs_only != 'true'" in step["if"], step


# --------------------------------------------------------------------------------------
# The `verify` job
# --------------------------------------------------------------------------------------


def verify_step() -> dict[str, Any]:
    job = workflow()["jobs"]["verify"]
    assert job.get("name", "verify") == "verify"
    assert job["needs"] in ("gate", ["gate"])
    assert "always()" in str(job["if"]), "a skipped required check counts as passed"
    assert len(job["steps"]) == 1
    assert "actions/checkout" not in str(job["steps"])
    return dict(job["steps"][0])


@pytest.mark.parametrize(
    ("result", "passes"),
    [
        ("success", True),
        ("failure", False),
        ("cancelled", False),
        ("skipped", False),
        ("", False),
    ],
)
def test_verify_passes_only_when_every_gate_leg_succeeded(
    result: str, passes: bool
) -> None:
    step = verify_step()
    (name,) = step["env"]
    assert "needs.gate.result" in step["env"][name]
    done = subprocess.run(
        ["bash", "-eo", "pipefail", "-c", step["run"]],
        env={"PATH": os.environ["PATH"], name: result},
        capture_output=True,
        text=True,
        check=False,
    )
    assert (done.returncode == 0) is passes, (done.stdout, done.stderr)


# --------------------------------------------------------------------------------------
# What stays true of the workflow (T005, T013)
# --------------------------------------------------------------------------------------


def test_the_workflow_keeps_its_pins_and_least_privilege() -> None:
    wf = workflow()
    assert wf["permissions"] == {"contents": "read"}
    for name, job in wf["jobs"].items():
        assert job["runs-on"] == "ubuntu-24.04", name
        assert "permissions" not in job, name
        for step in job["steps"]:
            if "uses" in step:
                assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", step["uses"]), step
    checkout = next(
        s for s in gate_steps() if s.get("uses", "").startswith("actions/checkout@")
    )
    assert checkout["with"]["fetch-depth"] == 0
    assert checkout["with"]["persist-credentials"] is False
    assert "secrets." not in WORKFLOW.read_text(encoding="utf-8")


def test_no_expression_is_expanded_inline_in_a_run_script() -> None:
    """Matrix values, SHAs and everything else reach a script through `env` only."""
    for name, job in workflow()["jobs"].items():
        for step in job["steps"]:
            assert "${{" not in step.get("run", ""), (name, step)


# --------------------------------------------------------------------------------------
# The integration groups in the Makefile
# --------------------------------------------------------------------------------------


def make_n(*args: str, env_group: str | None = None) -> str:
    """`make -n integration ...`: the recipe lines, nothing runs."""
    assert MAKE is not None
    env = {k: v for k, v in os.environ.items() if k != "INTEGRATION_GROUP"}
    if env_group is not None:
        env["INTEGRATION_GROUP"] = env_group
    done = subprocess.run(
        [MAKE, "-n", "integration", *args],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout


def collect(recipe: str) -> set[str]:
    """The test ids pytest collects for the pytest line of a `make -n` recipe."""
    line = next(ln for ln in recipe.splitlines() if " pytest " in ln)
    args = shlex.split(line.split(" pytest ", 1)[1])
    assert args, "a pytest call with no path would run the unit tests and pass"
    done = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "--collect-only",
            "-q",
            "-p",
            "no:cacheprovider",
        ]
        + args,
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    ids = {ln for ln in done.stdout.splitlines() if "::" in ln}
    assert ids
    return ids


def test_the_groups_collect_exactly_the_tests_of_make_integration_none_twice() -> None:
    everything = collect(make_n())
    per_group = {
        g: collect(make_n(f"INTEGRATION_GROUP={g}")) for g in makefile_groups()
    }
    assert set().union(*per_group.values()) == everything
    assert sum(len(ids) for ids in per_group.values()) == len(everything)
    assert all(per_group.values())
    # a new test file lands in `rest` without anyone editing a list
    assert {i.split("::")[0] for i in per_group["rest"]}.isdisjoint(
        {i.split("::")[0] for g in ("worker", "timeouts") for i in per_group[g]}
    )


def test_the_named_files_exist_so_a_rename_cannot_empty_a_group() -> None:
    recipe = " ".join(make_n(f"INTEGRATION_GROUP={g}") for g in ("worker", "timeouts"))
    named = set(re.findall(rf"{INTEGRATION_DIR}/test_\w+\.py", recipe))
    assert len(named) == 6, named
    for path in named:
        assert (REPO_ROOT / path).is_file(), path


def test_an_unknown_group_fails_before_any_test_runs() -> None:
    assert MAKE is not None
    done = subprocess.run(
        [MAKE, "integration", "INTEGRATION_GROUP=nonsense"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode != 0
    assert "nonsense" in done.stderr
    assert "pytest" not in done.stdout and "mypy" not in done.stdout


def test_the_environment_alone_never_selects_a_group() -> None:
    assert make_n(env_group="worker") == make_n()


# --------------------------------------------------------------------------------------
# `make verify` is always the whole gate
# --------------------------------------------------------------------------------------


@pytest.fixture
def stub_make(tmp_path: Path) -> Path:
    """Stands in for $(MAKE) in verify.sh: records each stage and, for the integration
    stage, prints what the real `make integration` would run from this environment."""
    assert MAKE is not None
    stub = tmp_path / "stub-make"
    stub.write_text(
        "#!/bin/sh\n"
        "for stage; do :; done\n"
        'echo "STAGE $stage"\n'
        f'[ "$stage" = integration ] && exec {shlex.quote(MAKE)} -n integration\n'
        "exit 0\n",
        encoding="utf-8",
    )
    stub.chmod(0o755)
    return stub


@pytest.mark.parametrize("group", ["", "worker", "nonsense"])
def test_make_verify_runs_every_stage_in_full_whatever_the_group_variable_says(
    stub_make: Path, group: str
) -> None:
    assert MAKE is not None
    args = [f"INTEGRATION_GROUP={group}"] if group else []
    done = subprocess.run(
        [MAKE, "verify", f"MAKE={stub_make}", *args],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    ran = re.findall(r"^STAGE (\S+)$", done.stdout, re.MULTILINE)
    assert ran == verify_stages()
    assert "RESULT: pass" in done.stdout
    pytest_line = next(ln for ln in done.stdout.splitlines() if " pytest " in ln)
    assert pytest_line.split(" pytest ", 1)[1].split() == [INTEGRATION_DIR]
