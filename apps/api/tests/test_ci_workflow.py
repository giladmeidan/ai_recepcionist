"""T096: CI is a matrix of legs plus one `verify` job. These tests read the workflow,
the Makefile and `scripts/verify.sh` and fail when they drift apart: a gate stage that
no leg runs, an integration or tenant-isolation group that is not in the Makefile, a
`verify` job that would accept a failed, cancelled or skipped `gate`, or a
`make verify` that a variable could shorten. T241 adds the Docker image cache: the
pull request legs only restore it, the writer workflow on main is the only one that
saves, and `scripts/ci-images.sh load` never fails a leg. T339 adds `evals.yml`, the
hand-started real-model evals: the one workflow with a secret, and what holds it.

The real runs (time, a red `verify`, a docs-only run) are checked on GitHub, not here.
"""

import ast
import importlib
import importlib.util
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
IMAGES_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ci-images.yml"
EVALS_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "evals.yml"
WORKFLOWS = REPO_ROOT / ".github" / "workflows"
# Every workflow file and its exact triggers. `pull_request_target`, `workflow_run` and
# `schedule` run with the ref of main, so the environment of the key would let them in.
TRIGGERS = {
    "ci.yml": {"pull_request", "workflow_dispatch"},
    "ci-images.yml": {"push", "workflow_dispatch", "schedule"},
    "evals.yml": {"workflow_dispatch"},
}
# What every check below runs over: a file cannot be listed there and missed here.
EVERY_WORKFLOW = [WORKFLOWS / name for name in TRIGGERS]
_spec = importlib.util.spec_from_file_location(
    "evals_guard", REPO_ROOT / "scripts" / "evals_guard.py"
)
assert _spec is not None and _spec.loader is not None
guard: Any = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(guard)
CI_IMAGES = REPO_ROOT / "scripts" / "ci-images.sh"
STORAGE_IMAGES = REPO_ROOT / "scripts" / "storage-images.txt"
MAKEFILE = REPO_ROOT / "Makefile"
VERIFY_SH = REPO_ROOT / "scripts" / "verify.sh"
INTEGRATION_DIR = "tests/integration"
TENANT_ISOLATION_DIR = "tests/tenant-isolation"
# The make variable that selects a group, per target (T096, T238).
GROUP_VARIABLE = {
    "integration": "INTEGRATION_GROUP",
    "tenant-isolation": "TENANT_ISOLATION_GROUP",
}
# The targets that need the local stack (`make up`); e2e also needs Playwright's libs.
STACK_TARGETS = {"integration", "tenant-isolation", "e2e"}

MAKE = shutil.which("make")


def workflow(path: Path = WORKFLOW) -> dict[str, Any]:
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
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


def test_a_leg_may_set_no_make_variable_but_the_group_of_its_one_target() -> None:
    """`E2E_ARGS=-gx` after a target would filter the gate."""
    for leg in legs():
        for word in words(leg):
            if "=" in word:
                target = targets_of(leg)
                assert len(target) == 1, leg
                assert word.startswith(f"{GROUP_VARIABLE[target[0]]}="), leg


def targets_of(leg: dict[str, Any]) -> list[str]:
    """The make goals of a leg, without `NAME=value` arguments."""
    return [w for w in words(leg) if "=" not in w]


def group_of(leg: dict[str, Any], target: str = "integration") -> str | None:
    prefix = f"{GROUP_VARIABLE[target]}="
    found = [w.split("=", 1)[1] for w in words(leg) if w.startswith(prefix)]
    assert len(found) <= 1
    return found[0] if found else None


def verify_stages() -> list[str]:
    return re.findall(
        r"^run_stage (\S+)$", VERIFY_SH.read_text(encoding="utf-8"), re.MULTILINE
    )


def makefile_groups(target: str = "integration") -> list[str]:
    name = GROUP_VARIABLE[target] + "S"
    found = re.search(rf"^{name}\s*:?=\s*(.+)$", MAKEFILE.read_text(), re.MULTILINE)
    assert found is not None, f"the Makefile names its groups in {name}"
    return found.group(1).split()


# --------------------------------------------------------------------------------------
# The legs
# --------------------------------------------------------------------------------------


def test_gate_is_a_matrix_that_does_not_stop_at_the_first_failure() -> None:
    gate = workflow()["jobs"]["gate"]
    assert gate["strategy"]["fail-fast"] is False
    assert gate["runs-on"] == "ubuntu-24.04"
    names = [leg["leg"] for leg in legs()]
    assert names and len(names) == len(set(names)), names


def test_the_legs_run_exactly_the_stages_of_make_verify_plus_e2e() -> None:
    """A stage missing from CI, or run twice, fails here. `integration` is the one
    two targets that run in several legs (one per group, below)."""
    every = [t for leg in legs() for t in targets_of(leg)]
    assert sorted(set(every)) == sorted({*verify_stages(), "e2e"})
    repeated = {t for t in every if every.count(t) > 1}
    assert repeated == {"integration", "tenant-isolation"}, repeated


@pytest.mark.parametrize("target", ["integration", "tenant-isolation"])
def test_the_legs_of_a_target_are_exactly_the_groups_of_the_makefile(
    target: str,
) -> None:
    groups = [group_of(leg, target) for leg in legs() if target in targets_of(leg)]
    assert sorted(g or "" for g in groups) == sorted(makefile_groups(target))
    for leg in legs():
        if target in targets_of(leg):
            # one group per leg, and the whole directory is never split by hand in a leg
            assert targets_of(leg) == [target], leg
            assert group_of(leg, target) is not None, leg


def test_only_the_legs_that_need_the_stack_or_a_browser_start_them() -> None:
    for leg in legs():
        needs_stack = bool(STACK_TARGETS & set(targets_of(leg)))
        assert leg["stack"] is needs_stack, leg
        assert leg["browser"] is ("e2e" in targets_of(leg)), leg


FULL_RUN = "steps.changes.outputs.docs_only != 'true'"
DOCS_ONLY = "steps.changes.outputs.docs_only == 'true'"
# Every step of the `gate` job and the exact `if` it must have (None: no `if`). Exact,
# not "contains": an `&&` added to a condition can turn four legs into no-ops.
GATE_STEP_IF: dict[str, str | None] = {
    "Check out (full history, for the gitleaks scan)": None,
    "Docs-only change?": None,
    "Reserve the stack's ports": f"{FULL_RUN} && matrix.stack",
    "Set up Node (version from .nvmrc)": FULL_RUN,
    "Install pnpm (version from package.json packageManager)": FULL_RUN,
    "Set up uv": FULL_RUN,
    # a docs-only run needs gitleaks only in the leg that scans
    "Install gitleaks (SHA-256 checked)": f"{FULL_RUN} || matrix.leg == 'checks'",
    "make setup": FULL_RUN,
    "Install Playwright's Linux libraries": f"{FULL_RUN} && matrix.browser",
    # T241: the image cache, read only, in exactly the legs that run `make up`
    "Supabase images cache key": f"{FULL_RUN} && matrix.stack",
    "Restore the Supabase images (read only; main writes them)": (
        f"{FULL_RUN} && matrix.stack"
    ),
    "Load the Supabase images": f"{FULL_RUN} && matrix.stack",
    "make up": f"{FULL_RUN} && matrix.stack",
    "make (the leg's targets)": FULL_RUN,
    "make secrets (docs-only pull requests)": f"{DOCS_ONLY} && matrix.leg == 'checks'",
    # T332: `make lint` checks the status blocks on a full run; this covers the rest
    "flow check (docs-only pull requests)": f"{DOCS_ONLY} && matrix.leg == 'checks'",
    "Diagnostics (on failure or cancel)": "failure() || cancelled()",
    # T393: prints nothing in a leg with no browser test
    "The page of a failed browser test": "failure() || cancelled()",
}


def test_every_gate_step_has_exactly_the_condition_it_is_meant_to_have() -> None:
    steps = gate_steps()
    assert [s["name"] for s in steps] == list(GATE_STEP_IF), "a step was added or moved"
    for step in steps:
        assert step.get("if") == GATE_STEP_IF[step["name"]], step["name"]


def steps_that_run(leg: dict[str, Any], docs_only: bool) -> list[str]:
    """The gate steps that start for a leg, from their `if` (not the failure one)."""
    context = {
        "docs": "true" if docs_only else "false",
        "m_leg": leg["leg"],
        "m_stack": leg["stack"],
        "m_browser": leg["browser"],
    }
    ran = []
    for step in gate_steps():
        condition = step.get("if")
        if condition == "failure() || cancelled()":
            continue
        python = (
            str(condition or "True")
            .replace("steps.changes.outputs.docs_only", "docs")
            .replace("matrix.", "m_")
            .replace("&&", " and ")
            .replace("||", " or ")
        )
        if eval(python, {"__builtins__": {}}, context):
            ran.append(step["name"])
    return ran


def test_a_docs_only_run_scans_once_installs_gitleaks_once_and_starts_nothing() -> None:
    always = [
        "Check out (full history, for the gitleaks scan)",
        "Docs-only change?",
    ]
    for leg in legs():
        ran = steps_that_run(leg, docs_only=True)
        if leg["leg"] == "checks":
            assert ran == [
                *always,
                "Install gitleaks (SHA-256 checked)",
                "make secrets (docs-only pull requests)",
                "flow check (docs-only pull requests)",
            ]
        else:
            assert ran == always, leg["leg"]


def test_a_full_run_installs_gitleaks_and_runs_the_stages_in_every_leg() -> None:
    for leg in legs():
        ran = steps_that_run(leg, docs_only=False)
        assert "Install gitleaks (SHA-256 checked)" in ran
        assert "make secrets (docs-only pull requests)" not in ran
        assert "make setup" in ran and "make (the leg's targets)" in ran
        assert ("make up" in ran) is leg["stack"]
        assert ("Reserve the stack's ports" in ran) is leg["stack"]
        assert ("Load the Supabase images" in ran) is leg["stack"]
        assert ("Install Playwright's Linux libraries" in ran) is leg["browser"]


@pytest.mark.parametrize("path", EVERY_WORKFLOW, ids=lambda p: p.name)
def test_the_stacks_ports_are_reserved_before_anything_can_take_them(
    path: Path,
) -> None:
    """T335: Linux gives outgoing connections any port from 32768 to 60999, and one that
    has a port of the stack makes `make up` fail with "address already in use"."""
    job = next(j for j in workflow(path)["jobs"].values() if len(j["steps"]) > 5)
    steps = {step["name"]: step for step in job["steps"]}
    names = list(steps)
    reserve = steps["Reserve the stack's ports"]
    assert names.index(reserve["name"]) < names.index(
        "Set up Node (version from .nvmrc)"
    )
    if path != WORKFLOW:  # GATE_STEP_IF holds the condition in ci.yml
        assert "if" not in reserve
    # Exact, so that a line commented out or another setting is seen.
    read, write, _ = reserve["run"].strip().split("\n")
    assert read == "reserved=$(cat /proc/sys/net/ipv4/ip_local_reserved_ports)"
    setting = (
        r'sudo sysctl -w "net\.ipv4\.ip_local_reserved_ports='
        r'\$\{reserved:\+\$reserved,\}(\d+)-(\d+)"'
    )
    found = re.fullmatch(setting, write)
    assert found, write
    first, last = found.groups()
    config = (REPO_ROOT / "supabase" / "config.jsonc").read_text(encoding="utf-8")
    ports = {int(p) for p in re.findall(r'(?m)^\s*"(?:\w+_)?port": (\d+)', config)}
    given_out = {port for port in ports if 32768 <= port <= 60999}
    assert {54321, 54322, 54324} <= given_out
    assert given_out <= set(range(int(first), int(last) + 1))


def test_the_leg_step_runs_the_targets_of_the_matrix_through_env() -> None:
    targets = next(s for s in gate_steps() if s["name"] == "make (the leg's targets)")
    assert targets["run"] == "make $TARGETS"
    assert targets["env"] == {"TARGETS": "${{ matrix.targets }}"}
    runs = {s["name"]: s["run"] for s in gate_steps() if "run" in s}
    assert runs["make up"] == "make up"
    assert runs["make setup"] == "make setup"
    assert runs["make secrets (docs-only pull requests)"] == "make secrets"
    assert runs["flow check (docs-only pull requests)"] == (
        "python3 scripts/flow.py check"
    )
    assert "playwright install-deps" in runs["Install Playwright's Linux libraries"]


@pytest.mark.parametrize("path", EVERY_WORKFLOW, ids=lambda p: p.name)
def test_nothing_in_the_workflow_may_let_a_failure_pass(path: Path) -> None:
    for name, job in workflow(path)["jobs"].items():
        assert "continue-on-error" not in job, name
        for step in job["steps"]:
            assert "continue-on-error" not in step, (name, step.get("name"))


# --------------------------------------------------------------------------------------
# The `verify` job
# --------------------------------------------------------------------------------------


def verify_step() -> dict[str, Any]:
    job = workflow()["jobs"]["verify"]
    assert job.get("name", "verify") == "verify"
    assert job["needs"] in ("gate", ["gate"])
    # exactly `always()`: any `&&` makes the job skip when a leg fails, and a skipped
    # required check counts as passed
    assert job["if"] == "always()"
    assert len(job["steps"]) == 1
    assert "if" not in job["steps"][0], "the result check must always run"
    return dict(job["steps"][0])


def test_the_verify_job_always_runs_and_its_check_has_no_condition() -> None:
    verify_step()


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


@pytest.mark.parametrize("path", EVERY_WORKFLOW, ids=lambda p: p.name)
def test_the_workflow_keeps_its_pins_and_least_privilege(path: Path) -> None:
    wf = workflow(path)
    assert wf["permissions"] == {"contents": "read"}
    for name, job in wf["jobs"].items():
        assert job["runs-on"] == "ubuntu-24.04", name
        if path == EVALS_WORKFLOW:  # `actions: read` lists the runs of the count
            assert job["permissions"] == {"contents": "read", "actions": "read"}, name
        else:
            assert "permissions" not in job, name
        assert "cache-mode" not in job, name
        for step in job["steps"]:
            if "uses" in step:
                assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", step["uses"]), step
    steps = [s for job in wf["jobs"].values() for s in job["steps"]]
    checkout = next(
        s for s in steps if s.get("uses", "").startswith("actions/checkout@")
    )
    for step in steps:
        if step.get("uses", "").startswith("actions/checkout@"):
            assert step["with"]["persist-credentials"] is False
    if path == WORKFLOW:
        assert checkout["with"]["fetch-depth"] == 0
        assert checkout["timeout-minutes"] == 5  # takes 10 s; one hung for 22 minutes
    if path != EVALS_WORKFLOW:  # its one secret is held by the test of T339 below
        assert "secrets." not in path.read_text(encoding="utf-8")


@pytest.mark.parametrize("path", EVERY_WORKFLOW, ids=lambda p: p.name)
def test_no_expression_is_expanded_inline_in_a_run_script(path: Path) -> None:
    """Matrix values, SHAs and everything else reach a script through `env` only."""
    for name, job in workflow(path)["jobs"].items():
        for step in job["steps"]:
            assert "${{" not in step.get("run", ""), (name, step)


# --------------------------------------------------------------------------------------
# The Docker image cache (T241): written on main only, read by the pull request legs
# --------------------------------------------------------------------------------------

CACHE_PATH = "${{ runner.temp }}/supabase-images"
KEY_RUN = 'sh scripts/ci-images.sh key >> "$GITHUB_OUTPUT"'


def triggers(path: Path) -> dict[str, Any]:
    wf: dict[Any, Any] = workflow(path)
    # PyYAML reads the bare key `on` as the boolean True
    found = wf.get("on", wf.get(True))
    assert isinstance(found, dict)
    return found


def cache_steps(path: Path) -> list[dict[str, Any]]:
    return [
        s
        for job in workflow(path)["jobs"].values()
        for s in job["steps"]
        if str(s.get("uses", "")).startswith("actions/cache")
    ]


def test_the_pull_request_workflow_only_reads_the_cache() -> None:
    """A save in a pull_request run is scoped to its merge ref: no other pull request
    could restore it. The platform refuses one too (`cache-mode: read`)."""
    assert workflow()["cache-mode"] == "read"
    (restore,) = cache_steps(WORKFLOW)
    assert restore["uses"].startswith("actions/cache/restore@")
    assert restore["with"] == {
        "path": CACHE_PATH,
        "key": "${{ steps.images-key.outputs.key }}",
        "restore-keys": "${{ steps.images-key.outputs.prefix }}",
    }
    by_name = {s["name"]: s for s in gate_steps()}
    assert by_name["Supabase images cache key"]["run"] == KEY_RUN
    load = by_name["Load the Supabase images"]
    assert load["run"] == 'sh scripts/ci-images.sh load "$IMAGES_DIR"'
    assert load["env"]["IMAGES_DIR"] == CACHE_PATH
    names = [s["name"] for s in gate_steps()]
    assert names.index("Load the Supabase images") + 1 == names.index("make up")


def test_the_writer_runs_only_on_trusted_triggers_of_main_and_saves_what_ci_reads() -> (
    None
):
    on = triggers(IMAGES_WORKFLOW)
    # each of these may write the default branch's scope; a pull_request, a
    # pull_request_target or a workflow_run may not be a trigger of the writer
    assert set(on) == {"push", "workflow_dispatch", "schedule"}
    assert on["push"]["branches"] == ["main"]
    assert {"scripts/storage-images.txt", "scripts/storage.sh"} <= set(
        on["push"]["paths"]
    )
    assert on["schedule"], "a weekly run keeps the entry from the 7-day eviction"
    assert set(triggers(WORKFLOW)) == {"pull_request", "workflow_dispatch"}

    (job,) = workflow(IMAGES_WORKFLOW)["jobs"].values()
    by_name = {s["name"]: s for s in job["steps"]}
    assert by_name["Supabase images cache key"]["run"] == KEY_RUN
    lookup, save = cache_steps(IMAGES_WORKFLOW)
    assert lookup["uses"].startswith("actions/cache/restore@")
    assert lookup["with"]["lookup-only"] is True
    assert save["uses"].startswith("actions/cache/save@")
    (restore,) = cache_steps(WORKFLOW)
    # one entry: the same path (part of the cache version), key and action release
    for step in (lookup, save):
        assert step["with"]["path"] == restore["with"]["path"]
        assert step["with"]["key"] == restore["with"]["key"]
        assert step["uses"].split("@")[1] == restore["uses"].split("@")[1]
    # an existing entry cannot be overwritten, so a hit ends the job before make up
    skip = "steps.lookup.outputs.cache-hit != 'true'"
    names = list(by_name)
    for name in names[names.index("make up") :]:
        if not name.startswith("Diagnostics"):
            assert by_name[name].get("if") == skip, name


# --------------------------------------------------------------------------------------
# scripts/ci-images.sh, with a fake `docker` on PATH
# --------------------------------------------------------------------------------------

FAKE_DOCKER = """#!/bin/sh
echo "$*" >> "$FAKE_LOG"
case "$1" in
  load) exit "${FAKE_LOAD_RC:-0}" ;;
  image) for i in $FAKE_PRESENT; do [ "$i" = "$3" ] && exit 0; done; exit 1 ;;
  ps) printf '%s\n' $FAKE_RUNNING ;;
  pull) case " $FAKE_NO_PULL " in *" $3 "*) echo refused >&2; exit 1 ;; esac ;;
  save) : > "$3" ;;
esac
"""


@pytest.fixture
def fake_docker(tmp_path: Path) -> dict[str, str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    docker = bin_dir / "docker"
    docker.write_text(FAKE_DOCKER, encoding="utf-8")
    docker.chmod(0o755)
    return {
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "FAKE_LOG": str(tmp_path / "docker.log"),
    }


def ci_images(
    env: dict[str, str], *args: str, cwd: Path = REPO_ROOT
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["sh", str(CI_IMAGES), *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def archive(tmp_path: Path, images: list[str]) -> Path:
    found = tmp_path / "images"
    found.mkdir()
    (found / "images.tar").write_bytes(b"layers")
    (found / "images.txt").write_text("".join(f"{i}\n" for i in images))
    return found


IMAGES = ["public.ecr.aws/supabase/postgres:17", "public.ecr.aws/supabase/kong:2"]


def test_load_says_cache_miss_and_passes_when_nothing_was_restored(
    tmp_path: Path, fake_docker: dict[str, str]
) -> None:
    done = ci_images(fake_docker, "load", str(tmp_path / "absent"))
    assert done.returncode == 0, done.stderr
    assert done.stdout.startswith("cache miss, pulling")
    assert not Path(fake_docker["FAKE_LOG"]).exists(), "docker was not called"


def test_a_failed_load_falls_through_to_the_pull(
    tmp_path: Path, fake_docker: dict[str, str]
) -> None:
    found = archive(tmp_path, IMAGES)
    done = ci_images({**fake_docker, "FAKE_LOAD_RC": "1"}, "load", str(found))
    assert done.returncode == 0, done.stderr
    assert done.stdout.startswith("cache load failed, pulling")
    assert not (found / "images.tar").exists(), "the disk is given back"


@pytest.mark.parametrize(
    ("present", "said"),
    [
        (IMAGES, "restored 2 images from cache (entry k-1)"),
        (
            IMAGES[:1],
            "restored 1 of 2 images from cache (entry k-1); make up pulls the rest",
        ),
    ],
)
def test_a_load_counts_the_images_docker_now_has(
    tmp_path: Path, fake_docker: dict[str, str], present: list[str], said: str
) -> None:
    found = archive(tmp_path, IMAGES)
    env = {**fake_docker, "FAKE_PRESENT": " ".join(present), "MATCHED_KEY": "k-1"}
    done = ci_images(env, "load", str(found))
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines()[-1] == said
    assert f"load -i {found}/images.tar" in Path(fake_docker["FAKE_LOG"]).read_text()


def test_save_takes_the_images_of_this_projects_containers(
    tmp_path: Path, fake_docker: dict[str, str]
) -> None:
    out = tmp_path / "out"
    done = ci_images(
        {**fake_docker, "FAKE_RUNNING": " ".join(IMAGES)}, "save", str(out)
    )
    assert done.returncode == 0, done.stderr
    wanted = sorted(IMAGES) + [local_tag(refs[0]) for refs in storage_images().values()]
    assert (out / "images.txt").read_text().split() == wanted
    log = Path(fake_docker["FAKE_LOG"]).read_text()
    assert "--filter label=com.supabase.cli.project=ai_recepcionist" in log
    assert f"save -o {out}/images.tar {' '.join(wanted)}" in log
    # Neither S3 server was here: each is pulled from its first source, then tagged.
    for refs in storage_images().values():
        assert f"pull -q {refs[0]}" in log
        assert f"tag {refs[0]} {local_tag(refs[0])}" in log
    nothing = ci_images(fake_docker, "save", str(tmp_path / "none"))
    assert nothing.returncode != 0
    assert "run make up first" in nothing.stderr


def storage_images() -> dict[str, list[str]]:
    """scripts/storage-images.txt: each image's name and references."""
    lines = STORAGE_IMAGES.read_text().splitlines()
    return {
        words[0]: words[1:]
        for words in (line.split() for line in lines)
        if words and words[0] != "#"
    }


def local_tag(reference: str) -> str:
    return f"aibos-storage-image:sha256-{reference.split('@sha256:')[1]}"


def test_every_storage_image_is_pinned_by_one_full_digest() -> None:
    found = storage_images()
    assert list(found) == ["local", "second"]
    for references in found.values():
        digests = set()
        for reference in references:
            match = re.fullmatch(
                r"[a-z.]+(/[a-z-]+){2}@sha256:([0-9a-f]{64})", reference
            )
            assert match, reference
            digests.add(match[2])
        assert len(digests) == 1, "the sources of one image must be the same image"


def test_save_tries_the_second_source_and_keeps_an_image_already_here(
    tmp_path: Path, fake_docker: dict[str, str]
) -> None:
    (first, other), (second,) = storage_images().values()
    env = {**fake_docker, "FAKE_RUNNING": " ".join(IMAGES)}
    done = ci_images(
        {**env, "FAKE_NO_PULL": first, "FAKE_PRESENT": second},
        "save",
        str(tmp_path / "out"),
    )
    assert done.returncode == 0, done.stderr
    log = Path(fake_docker["FAKE_LOG"]).read_text()
    assert f"pull -q {other}" in log and f"pull -q {second}" not in log
    assert f"tag {other} {local_tag(first)}" in log
    refused = ci_images(
        {**env, "FAKE_NO_PULL": f"{first} {other}"}, "save", str(tmp_path / "no")
    )
    assert (
        refused.returncode != 0 and "could not pull the local image" in refused.stderr
    )


def test_what_save_tags_is_what_make_up_finds_after_a_load(
    fake_docker: dict[str, str],
) -> None:
    """A load need not keep a digest, so `make up` then has the tag only."""
    for name, references in storage_images().items():
        # The tag and every source name one digest, so a server made from one is kept.
        script = f"""
            . scripts/storage.sh
            storage_image_present {name}
            for i in {" ".join(references)} {local_tag(references[0])}; do
                echo " $(storage_image_digest $i)"
            done
        """
        found = subprocess.run(
            ["sh", "-c", script],
            cwd=REPO_ROOT,
            env={**fake_docker, "FAKE_PRESENT": local_tag(references[0])},
            capture_output=True,
            text=True,
            check=False,
        )
        tag, *digests = found.stdout.split()
        assert tag == local_tag(references[0]), found.stderr
        assert set(digests) == {tag.split("sha256-")[1]}


def key_of(root: Path, config: str, version: str, images: str = "") -> dict[str, str]:
    (root / "supabase").mkdir(parents=True, exist_ok=True)
    (root / "supabase" / "config.jsonc").write_text(config)
    (root / "scripts").mkdir(exist_ok=True)
    (root / "scripts" / "storage-images.txt").write_text(images)
    package = root / "node_modules" / "supabase"
    package.mkdir(parents=True, exist_ok=True)
    (package / "package.json").write_text(
        f'{{\n  "name": "supabase",\n  "version": "{version}",\n}}\n'
    )
    done = ci_images({"PATH": os.environ["PATH"]}, "key", cwd=root)
    assert done.returncode == 0, done.stderr
    lines = dict(line.split("=", 1) for line in done.stdout.splitlines())
    assert set(lines) == {"key", "prefix"}
    assert lines["key"].startswith(lines["prefix"])
    return lines


def test_the_key_names_the_cli_version_and_changes_with_the_config(
    tmp_path: Path,
) -> None:
    first = key_of(tmp_path, "{}", "3.4.0")
    assert "-cli3.4.0-" in first["prefix"]
    assert key_of(tmp_path, "{}", "3.4.0") == first
    edited = key_of(tmp_path, '{"studio": {}}', "3.4.0")
    assert edited["prefix"] == first["prefix"] and edited["key"] != first["key"]
    assert key_of(tmp_path, "{}", "3.6.0")["prefix"] != first["prefix"]
    # Another S3 server image: a new entry, which still restores the Supabase images.
    other = key_of(tmp_path, "{}", "3.4.0", "local x@sha256:1\n")
    assert other["prefix"] == first["prefix"] and other["key"] != first["key"]
    (tmp_path / "node_modules" / "supabase" / "package.json").unlink()
    missing = ci_images({"PATH": os.environ["PATH"]}, "key", cwd=tmp_path)
    assert missing.returncode != 0


# --------------------------------------------------------------------------------------
# The integration groups in the Makefile
# --------------------------------------------------------------------------------------


def make_n(target: str, *args: str, env_group: str | None = None) -> str:
    """`make -n <target> ...`: the recipe lines, nothing runs."""
    assert MAKE is not None
    variable = GROUP_VARIABLE[target]
    env = {k: v for k, v in os.environ.items() if k != variable}
    if env_group is not None:
        env[variable] = env_group
    done = subprocess.run(
        [MAKE, "-n", target, *args],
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


def files_of(ids: set[str]) -> set[str]:
    return {i.split("::")[0] for i in ids}


@pytest.mark.parametrize("target", ["integration", "tenant-isolation"])
def test_the_groups_collect_exactly_the_tests_of_the_whole_target_none_twice(
    target: str,
) -> None:
    variable = GROUP_VARIABLE[target]
    everything = collect(make_n(target))
    per_group = {
        g: collect(make_n(target, f"{variable}={g}")) for g in makefile_groups(target)
    }
    assert set().union(*per_group.values()) == everything
    assert sum(len(ids) for ids in per_group.values()) == len(everything)
    assert all(per_group.values())
    # a new test file lands in `rest` without anyone editing a list
    named = [files_of(ids) for g, ids in per_group.items() if g != "rest"]
    for files in named:
        assert files.isdisjoint(files_of(per_group["rest"]))
    # the families named by globs hold a file in one group only
    for i, files in enumerate(named):
        for other in named[i + 1 :]:
            assert files.isdisjoint(other)


def test_the_named_files_exist_so_a_rename_cannot_empty_a_group() -> None:
    recipe = " ".join(
        make_n("integration", f"INTEGRATION_GROUP={g}") for g in ("worker", "timeouts")
    ) + make_n("tenant-isolation", "TENANT_ISOLATION_GROUP=matrix")
    named = set(re.findall(r"tests/[\w-]+/test_\w+\.py", recipe))
    assert named, "the recipe of a group names files"
    for path in named:
        assert (REPO_ROOT / path).is_file(), path


@pytest.mark.parametrize("target", ["integration", "tenant-isolation"])
def test_an_unknown_group_fails_before_any_test_runs(target: str) -> None:
    assert MAKE is not None
    done = subprocess.run(
        [MAKE, target, f"{GROUP_VARIABLE[target]}=nonsense"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode != 0
    assert "nonsense" in done.stderr
    assert "pytest" not in done.stdout and "mypy" not in done.stdout


@pytest.mark.parametrize("target", ["integration", "tenant-isolation"])
def test_the_environment_alone_never_selects_a_group(target: str) -> None:
    valid = {"integration": "worker", "tenant-isolation": "matrix"}[target]
    assert make_n(target, env_group=valid) == make_n(target)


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
        'case "$stage" in integration|tenant-isolation) '
        f'exec {shlex.quote(MAKE)} -n "$stage" ;; esac\n'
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
    args = (
        [f"INTEGRATION_GROUP={group}", f"TENANT_ISOLATION_GROUP={group}"]
        if group
        else []
    )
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
    pytest_lines = [ln for ln in done.stdout.splitlines() if " pytest " in ln]
    assert [ln.split(" pytest ", 1)[1].split() for ln in pytest_lines] == [
        [INTEGRATION_DIR],
        [TENANT_ISOLATION_DIR, "-rs"],
    ]


# --------------------------------------------------------------------------------------
# Which workflow may be started how, and which may hold a secret (T339)
# --------------------------------------------------------------------------------------

KEY = "${{ secrets.ANTHROPIC_API_KEY }}"
KEY_AT = ("evals.yml", f"jobs.evals.steps.{guard.PAID_STEP}.env.ANTHROPIC_API_KEY", KEY)


def workflow_files(directory: Path) -> list[Path]:
    return sorted([*directory.glob("*.yml"), *directory.glob("*.yaml")])


def secret_uses(node: Any, at: str = "") -> list[tuple[str, str]]:
    """(where, what) of every use of the `secrets` context in a workflow, in any form:
    `secrets.X`, `secrets['X']`, `toJSON(secrets)`, an `if` without the braces, and the
    `secrets:` key of a reusable workflow (`inherit`)."""
    found: list[tuple[str, str]] = []
    if isinstance(node, dict):
        for name, value in node.items():
            here = f"{at}.{name}" if at else str(name)
            bare_if = name == "if" and re.search(r"(?i)\bsecrets\b", str(value))
            if str(name).lower() == "secrets" or bare_if:
                found.append((here, str(value)))
            else:
                found += secret_uses(value, here)
    elif isinstance(node, list):
        for number, item in enumerate(node):
            name = item.get("name", number) if isinstance(item, dict) else number
            found += secret_uses(item, f"{at}.{name}")
    elif isinstance(node, str) and re.search(r"(?is)\$\{\{.*\bsecrets\b", node):
        found.append((at, node))
    return found


def assert_only_the_paid_step_has_the_key(directory: Path) -> None:
    keys, environments = [], []
    for path in workflow_files(directory):
        wf = workflow(path)
        keys += [(path.name, at, what) for at, what in secret_uses(wf)]
        environments += [
            (path.name, name, job["environment"])
            for name, job in wf["jobs"].items()
            if "environment" in job
        ]
    assert keys == [KEY_AT]
    assert environments == [("evals.yml", "evals", "evals")]


def assert_the_triggers(directory: Path) -> None:
    files = workflow_files(directory)
    assert [p.name for p in files] == sorted(TRIGGERS), "a workflow with no entry"
    for path in files:
        assert set(triggers(path)) == TRIGGERS[path.name], path.name


def test_every_workflow_has_exactly_its_triggers() -> None:
    assert_the_triggers(WORKFLOWS)


def test_only_the_paid_step_of_evals_names_the_key_or_an_environment() -> None:
    assert_only_the_paid_step_has_the_key(WORKFLOWS)


def changed_copy(tmp_path: Path, name: str, after: str, added: str) -> Path:
    """A copy of the workflows with `added` put after the line `after` of one file."""
    copy = tmp_path / "workflows"
    shutil.copytree(WORKFLOWS, copy)
    before = (copy / name).read_text(encoding="utf-8") if (copy / name).exists() else ""
    assert after in before
    (copy / name).write_text(before.replace(after, after + added, 1), encoding="utf-8")
    return copy


@pytest.mark.parametrize(
    ("name", "after", "added"),
    [
        ("evals.yml", "    environment: evals\n", f"    env:\n      K: {KEY}\n"),
        ("ci.yml", '  DO_NOT_TRACK: "1"\n', f"  K: {KEY}\n"),
        ("ci.yml", "    needs: gate\n", "    secrets: inherit\n"),
        ("ci.yml", '  DO_NOT_TRACK: "1"\n', "  K: ${{ toJSON(secrets) }}\n"),
        ("ci.yml", '  DO_NOT_TRACK: "1"\n', "  K: ${{ Secrets['K'] }}\n"),
        ("ci.yml", "    needs: gate\n", "    environment: evals\n"),
        ("ci-images.yml", "  save:\n", "    if: secrets.K != ''\n"),
    ],
    ids=["job env", "ci.yml", "inherit", "toJSON", "index", "environment", "if"],
)
def test_a_key_or_an_environment_anywhere_else_is_seen(
    tmp_path: Path, name: str, after: str, added: str
) -> None:
    copy = changed_copy(tmp_path, name, after, added)
    with pytest.raises(AssertionError):
        assert_only_the_paid_step_has_the_key(copy)


def test_a_new_trigger_or_a_new_workflow_file_is_seen(tmp_path: Path) -> None:
    more = changed_copy(
        tmp_path / "a", "evals.yml", "\non:\n", "  pull_request_target:\n"
    )
    with pytest.raises(AssertionError):
        assert_the_triggers(more)
    new = changed_copy(tmp_path / "b", "ci.yml", "", "")
    (new / "other.yaml").write_text("on:\n  push:\njobs: {}\n", encoding="utf-8")
    with pytest.raises(AssertionError):
        assert_the_triggers(new)


# --------------------------------------------------------------------------------------
# evals.yml: the real-model evals, started by hand (T339)
# --------------------------------------------------------------------------------------

# What the guard reads, from the inputs, through `env` only.
INPUT_ENV = {
    "EVAL_SET": "${{ inputs.set }}",
    "EVAL_AGENT": "${{ inputs.agent }}",
    "EVAL_CASE": "${{ inputs.case }}",
    "EVAL_BUDGET_USD": "${{ inputs.budget }}",
}
CHECK_ENV = {"GH_TOKEN": "${{ github.token }}", **INPUT_ENV}
CHECK_RUN = "python3 scripts/evals_guard.py check"
# Every step of the `evals` job, in order, and its exact `if` (None: it runs only when
# all before it passed).
EVALS_STEP_IF: dict[str, str | None] = {
    "Check out": None,
    "Reserve the stack's ports": None,
    "Set up Node (version from .nvmrc)": None,
    "Install pnpm (version from package.json packageManager)": None,
    "Set up uv": None,
    "Install gitleaks (SHA-256 checked)": None,
    "make setup": None,
    "Supabase images cache key": None,
    "Restore the Supabase images (read only; main writes them)": None,
    "Load the Supabase images": None,
    "make up": None,
    "May this run still start?": None,
    guard.PAID_STEP: None,
    "Say what it cost": "always() && steps.paid.outcome != 'skipped'",
    "Diagnostics (on failure or cancel)": "failure() || cancelled()",
}


def evals_job(name: str = "evals") -> dict[str, Any]:
    return dict(workflow(EVALS_WORKFLOW)["jobs"][name])


def evals_steps() -> dict[str, Any]:
    return {step["name"]: step for step in evals_job()["steps"]}


def test_the_guard_runs_first_and_then_the_one_job_with_the_environment() -> None:
    wf = workflow(EVALS_WORKFLOW)
    assert list(wf["jobs"]) == [guard.GUARD_JOB, "evals"]
    assert wf["cache-mode"] == "read"
    assert wf["concurrency"] == {"group": "evals", "cancel-in-progress": False}
    assert wf["env"] == {"DO_NOT_TRACK": "1"}
    first = evals_job("guard")
    # Exact keys: a `strategy`, `container`, `env` or `services` added later must be
    # read here first. A matrix, say, renames the jobs and multiplies what a run spends.
    assert set(first) == {"runs-on", "timeout-minutes", "permissions", "steps"}
    assert first["timeout-minutes"] == 5
    checkout, check = first["steps"]
    assert "if" not in checkout and "if" not in check
    assert check["run"] == CHECK_RUN and check["env"] == CHECK_ENV
    job = evals_job()
    assert set(job) == {
        "needs",
        "runs-on",
        "environment",
        "timeout-minutes",
        "permissions",
        "steps",
    }
    assert job["needs"] == "guard"
    assert job["timeout-minutes"] == 120


def test_every_evals_step_has_exactly_the_condition_it_is_meant_to_have() -> None:
    steps = evals_job()["steps"]
    assert [s["name"] for s in steps] == list(EVALS_STEP_IF)
    for step in steps:
        assert step.get("if") == EVALS_STEP_IF[step["name"]], step["name"]


def test_evals_checks_out_the_ref_it_was_started_on_and_nothing_else() -> None:
    for job in workflow(EVALS_WORKFLOW)["jobs"].values():
        checkout = job["steps"][0]
        assert checkout["uses"].startswith("actions/checkout@")
        assert checkout["with"] == {"persist-credentials": False}  # no ref, no repo
    # as in ci.yml, where one hung for 22 minutes; here the job may take 120
    assert evals_job()["steps"][0]["timeout-minutes"] == 5


def test_the_stack_steps_of_evals_are_those_of_ci() -> None:
    """So that the two cannot drift: a new pin or a changed step is made in both."""
    ci = {step["name"]: step for step in gate_steps()}
    shared = [name for name in evals_steps() if name in ci]
    assert len(shared) == 11, shared  # ports to `make up`, and Diagnostics
    for name in shared:
        ours = {k: v for k, v in evals_steps()[name].items() if k != "if"}
        theirs = {k: v for k, v in ci[name].items() if k != "if"}
        assert ours == theirs, name
    uses = {s["uses"] for s in gate_steps() if "uses" in s}
    for job in workflow(EVALS_WORKFLOW)["jobs"].values():
        assert {s["uses"] for s in job["steps"] if "uses" in s} <= uses
    (restore,) = cache_steps(EVALS_WORKFLOW)
    assert restore["uses"].startswith("actions/cache/restore@")


def test_the_second_check_the_paid_step_and_the_report_read_the_inputs_by_env() -> None:
    steps = evals_steps()
    again = steps["May this run still start?"]
    assert again["run"] == CHECK_RUN and again["env"] == CHECK_ENV
    paid = steps[guard.PAID_STEP]
    assert paid["id"] == "paid"
    assert paid["env"] == {**INPUT_ENV, "ANTHROPIC_API_KEY": KEY}
    report = steps["Say what it cost"]
    assert report["run"] == "python3 scripts/evals_guard.py report"
    assert report["env"] == {**INPUT_ENV, "EVAL_OUTCOME": "${{ steps.paid.outcome }}"}
    runs = [
        s.get("run", "")
        for job in workflow(EVALS_WORKFLOW)["jobs"].values()
        for s in job["steps"]
    ]
    assert [r for r in runs if "make eval" in r or "run_evals" in r] == [paid["run"]]


def test_the_name_of_a_run_holds_what_the_count_reads_and_not_the_case() -> None:
    assert workflow(EVALS_WORKFLOW)["run-name"] == guard.RUN_NAME.format(
        set="${{ inputs.set }}",
        agent="${{ inputs.agent }}",
        budget="${{ inputs.budget }}",
    )


def run_evals_sets() -> list[str]:
    """The `choices` of `--set` in scripts/run_evals.py, read without importing it."""
    source = (REPO_ROOT / "scripts" / "run_evals.py").read_text(encoding="utf-8")
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call) and node.args:
            first = node.args[0]
            if isinstance(first, ast.Constant) and first.value == "--set":
                (choices,) = [k.value for k in node.keywords if k.arg == "choices"]
                return list(ast.literal_eval(choices))
    raise AssertionError("run_evals.py has no --set")


def test_the_inputs_offer_the_known_sets_haiku_only_and_1_00_at_most() -> None:
    inputs = triggers(EVALS_WORKFLOW)["workflow_dispatch"]["inputs"]
    assert list(inputs) == ["set", "agent", "case", "budget"]
    assert inputs["set"]["type"] == "choice"
    assert inputs["set"]["options"] == run_evals_sets() == list(guard.SETS)
    assert inputs["agent"]["type"] == "choice"
    assert inputs["agent"]["options"] == list(guard.AGENTS)
    assert inputs["case"]["type"] == "string" and inputs["case"]["default"] == ""
    assert inputs["budget"]["type"] == "choice"
    assert (
        inputs["budget"]["options"] == list(guard.BUDGETS) == ["0.25", "0.50", "1.00"]
    )
    assert inputs["budget"]["default"] == "0.25"
    text = EVALS_WORKFLOW.read_text(encoding="utf-8")
    for flag in (
        "--model",
        "--write-baseline",
        "--owner-approved-run",
        "--runs",
        "--export",
        "EVAL_MODEL",
    ):
        assert flag not in text, flag


# The problem matchers the pinned setup-node and setup-uv register (their
# `.github/*.json` at those commits), which `stop-commands` does not stop. Read them
# again on a new pin.
MATCHERS = ("tsc", "eslint-stylish", "eslint-compact", "python")

FAKE_MAKE = """#!/bin/sh
printf '%s\\n' "$@" > "$FAKE_ARGS"
printf '%s' "$EVAL_BUDGET_USD" > "$FAKE_BUDGET"
echo "::error::x"
echo "::error::y" >&2
exit "$FAKE_RC"
"""


@pytest.mark.parametrize(("case", "code"), [("a-case", 0), ("", 1), ("a-case", 2)])
def test_what_make_eval_prints_cannot_command_the_runner(
    tmp_path: Path, case: str, code: int
) -> None:
    """The paid step's own script, as GitHub runs `shell: bash`, with a fake `make`."""
    make = tmp_path / "make"
    make.write_text(FAKE_MAKE, encoding="utf-8")
    make.chmod(0o755)
    env = {
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        "FAKE_ARGS": str(tmp_path / "args"),
        "FAKE_BUDGET": str(tmp_path / "budget"),
        "FAKE_RC": str(code),
        "EVAL_SET": "whatsapp",
        "EVAL_AGENT": "v1",
        "EVAL_CASE": case,
        "EVAL_BUDGET_USD": "0.25",
    }
    script = evals_steps()[guard.PAID_STEP]["run"]
    tokens = []
    for _ in range(2):
        done = subprocess.run(
            ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", script],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert done.returncode == code, done.stderr
        lines = done.stdout.splitlines()
        assert lines[:4] == [f"::remove-matcher owner={name}::" for name in MATCHERS]
        lines = lines[4:]
        stop = re.fullmatch(r"::stop-commands::([0-9a-f]{32})", lines[0])
        assert stop, lines
        assert lines[-1] == f"::{stop[1]}::"
        # stderr joins stdout, so no line of it can be read outside the two
        assert lines[1:-1] == ["::error::x", "::error::y"] and done.stderr == ""
        tokens.append(stop[1])
    assert tokens[0] != tokens[1]
    args = "--set whatsapp --agent v1" + (f" --case {case}" if case else "")
    assert (tmp_path / "args").read_text().splitlines() == [
        "eval",
        f"EVAL_ARGS={args}",
    ]
    assert (tmp_path / "budget").read_text() == env["EVAL_BUDGET_USD"]
