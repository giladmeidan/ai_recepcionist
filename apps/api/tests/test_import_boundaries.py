"""The import-boundary check (T016, ADR-001): import-linter contracts in pyproject.toml.

Three things are guarded here:

- the contracts match the may-import table of docs/architecture/overview.md section 3,
  option by option, and the package layout leaves no code outside every contract
  (no subprocess);
- an illegal import breaks exactly the contract it should, in every import form;
- legal imports, including indirect chains, keep every contract.

Both root packages are analysed (T023): `aibos_api` and the worker, `aibos_workers`,
which `aibos_api` never imports and which reaches no module's private `_` files
(ADR-001).

The violation and legal cases run `lint-imports` on a copy of both packages put first
on PYTHONPATH. Without PYTHONPATH the installed (editable) packages are analysed
instead and every case would pass vacuously, so the legal cases also check that the
copy's files and imports were seen.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
PYPROJECT = REPO_ROOT / "pyproject.toml"
OVERVIEW = REPO_ROOT / "docs" / "architecture" / "overview.md"
PACKAGE = REPO_ROOT / "apps" / "api" / "src" / "aibos_api"
WORKER_PACKAGE = REPO_ROOT / "apps" / "workers" / "src" / "aibos_workers"
LINT_IMPORTS = Path(sys.executable).parent / "lint-imports"

MODULES = "aibos_api.modules"
TABLE_HEADING = "## 3. Module map"
SHAPE_HINT = (
    "The parser in apps/api/tests/test_import_boundaries.py expects the section 3 "
    "table of docs/architecture/overview.md: update the parser or the table."
)
# Everything else at the top of aibos_api would sit outside every contract.
TOP_LEVEL = {"__init__.py", "app.py", "py.typed", "core", "modules"}
# Free text: not compared. Every other option a contract sets must be expected.
FREE_TEXT = {"id", "name", "broken_contract_guidance"}
ROOT = {"root_packages", "contracts"}
# The order is fixed so the config has one spelling.
ROOT_PACKAGES = ["aibos_api", "aibos_workers"]


# --------------------------------------------------------------------------------------
# The overview table and the config
# --------------------------------------------------------------------------------------


def parse_may_import_table(overview: str) -> dict[str, set[str]]:
    """Map each module of the section 3 table to the modules in its "May import" cell.

    Qualifiers such as "(read)" and "(status)" are stripped; "(none)" is the empty set.
    """
    if TABLE_HEADING not in overview:
        raise AssertionError(f"no '{TABLE_HEADING}' heading. {SHAPE_HINT}")
    section = overview.split(TABLE_HEADING, 1)[1].split("\n## ", 1)[0]
    rows = [
        line.strip() for line in section.splitlines() if line.strip().startswith("|")
    ]
    if len(rows) < 3:
        raise AssertionError(f"no table rows in section 3. {SHAPE_HINT}")
    header = [cell.strip() for cell in rows[0].strip("|").split("|")]
    if header[0] != "Module" or header[-1] != "May import":
        raise AssertionError(f"unexpected header {header}. {SHAPE_HINT}")
    table: dict[str, set[str]] = {}
    for row in rows[2:]:
        cells = [cell.strip() for cell in row.strip("|").split("|")]
        module, may_import = cells[0], cells[-1]
        if module in table:
            raise AssertionError(f"module '{module}' has two rows in section 3")
        table[module] = (
            set()
            if may_import == "(none)"
            else {
                re.sub(r"\(.*?\)", "", item).strip() for item in may_import.split(",")
            }
        )
    return table


def load_importlinter(pyproject: str) -> dict[str, Any]:
    section: dict[str, Any] = tomllib.loads(pyproject)["tool"]["importlinter"]
    return section


def expected_contracts(table: dict[str, set[str]]) -> dict[str, dict[str, Any]]:
    """Every contract the config must hold, with every option it may set."""
    names = set(table)
    expected: dict[str, dict[str, Any]] = {
        "core": {
            "type": "forbidden",
            "source_modules": ["aibos_api.core"],
            "forbidden_modules": [MODULES, "aibos_api.app"],
        },
        "modules-not-app": {
            "type": "forbidden",
            "source_modules": [MODULES],
            "forbidden_modules": ["aibos_api.app"],
        },
        "init-files": {
            "type": "forbidden",
            "source_modules": ["aibos_api", MODULES],
            "forbidden_modules": [f"{MODULES}.**"],
            "as_packages": False,
        },
        "private-modules": {"type": "private_modules"},
        # T023, ADR-001: the worker calls module services; the API never imports the
        # worker. allow_indirect_imports stays false (the default): no chain relays it.
        "api-not-workers": {
            "type": "forbidden",
            "source_modules": ["aibos_api"],
            "forbidden_modules": ["aibos_workers"],
        },
        # T201 decision 7, ADR-024: two files, not modules. `owner-path` also leaves
        # allow_indirect_imports false, so nothing relays the owner's path.
        "brain-writes": {
            "type": "protected",
            "protected_modules": [f"{MODULES}.brain.writes"],
            "allowed_importers": [f"{MODULES}.proposals"],
        },
        # T235, ADR-035: the second caller of an approval is rule C's file, and only it.
        "review-importers": {
            "type": "protected",
            "protected_modules": [f"{MODULES}.proposals.review"],
            "allowed_importers": [
                f"{MODULES}.proposals",
                f"{MODULES}.onboarding.confirm",
            ],
        },
        "owner-path": {
            "type": "forbidden",
            "source_modules": [
                f"{MODULES}.sources",
                "aibos_workers",
                f"{MODULES}.proposals.suggest",
                f"{MODULES}.onboarding.inferred",
                f"{MODULES}.onboarding.preferences",
                f"{MODULES}.onboarding.reply",
            ],
            "forbidden_modules": [
                f"{MODULES}.proposals.owner",
                f"{MODULES}.proposals.review",
                f"{MODULES}.brain.writes",
            ],
        },
        # T206 criterion 13: `suggest.py` is the one file of `proposals` that `sources`
        # and the worker use (the two files above are out of reach on their own), and
        # a router is imported by `app.py` only.
        "sources-proposals": {
            "type": "forbidden",
            "source_modules": [f"{MODULES}.sources", "aibos_workers"],
            # An allowlist (review T6): all of `proposals` but `suggest.py`.
            "forbidden_modules": [f"{MODULES}.proposals"],
            "ignore_imports": [
                f"{MODULES}.sources.** -> {MODULES}.proposals.suggest",
            ],
            "allow_indirect_imports": True,
        },
        # T307 D3: `snapshots` reads `proposals/reads.py` and no other file of it.
        "snapshots-proposals": {
            "type": "forbidden",
            "source_modules": [f"{MODULES}.snapshots"],
            "forbidden_modules": [f"{MODULES}.proposals"],
            "ignore_imports": [
                f"{MODULES}.snapshots.** -> {MODULES}.proposals.reads",
            ],
            "allow_indirect_imports": True,
        },
        # T453, ADR-038: of `billing`, three modules reach `usage.py` and no other file;
        # T458: `channels` also reaches `entitlements.py`.
        "billing-usage": {
            "type": "forbidden",
            "source_modules": [
                f"{MODULES}.channels",
                f"{MODULES}.receptionist",
                f"{MODULES}.tools",
            ],
            "forbidden_modules": [f"{MODULES}.billing"],
            "ignore_imports": [
                f"{MODULES}.channels.** -> {MODULES}.billing.usage",
                f"{MODULES}.channels.** -> {MODULES}.billing.entitlements",
                f"{MODULES}.receptionist.** -> {MODULES}.billing.usage",
                f"{MODULES}.tools.** -> {MODULES}.billing.usage",
            ],
            "allow_indirect_imports": True,
        },
        "routers": {
            "type": "protected",
            "protected_modules": sorted(
                [
                    f"{MODULES}.{name}.router"
                    for name in (
                        "brain",
                        "diary",
                        "identity",
                        "onboarding",
                        "proposals",
                        "receptionist",
                        "snapshots",
                        "sources",
                    )
                ]
                # T309: the channel's inbox routes are in a file of their own, and so
                # are the owner's own-number routes (T318) and the diary's switch
                # (T354).
                + [
                    f"{MODULES}.channels.connect_routes",
                    f"{MODULES}.channels.inbox_routes",
                    f"{MODULES}.diary.switch_routes",
                ]
            ),
            "allowed_importers": ["aibos_api.app"],
        },
    }
    for module, allowed in table.items():
        expected[f"module-{module}"] = {
            "type": "forbidden",
            "source_modules": [f"{MODULES}.{module}"],
            "forbidden_modules": [
                f"{MODULES}.{other}" for other in names - {module} - allowed
            ],
            "allow_indirect_imports": True,
        }
    return expected


def find_cycle(table: dict[str, set[str]]) -> list[str] | None:
    done: set[str] = set()

    def visit(node: str, path: list[str]) -> list[str] | None:
        if node in path:
            return path[path.index(node) :] + [node]
        if node in done:
            return None
        for target in sorted(table.get(node, set())):
            cycle = visit(target, path + [node])
            if cycle:
                return cycle
        done.add(node)
        return None

    for module in sorted(table):
        cycle = visit(module, [])
        if cycle:
            return cycle
    return None


def layout_problems(package: Path, table: dict[str, set[str]]) -> list[str]:
    problems: list[str] = []
    top = {path.name for path in package.iterdir() if path.name != "__pycache__"}
    for name in sorted(top - TOP_LEVEL):
        problems.append(f"aibos_api/{name} is outside every contract: move it")
    modules_dir = package / "modules"
    packages: set[str] = set()
    for path in sorted(modules_dir.iterdir()):
        if path.name in {"__init__.py", "__pycache__"}:
            continue
        if not path.is_dir():
            problems.append(f"modules/{path.name} is not a module package: move it")
        elif not (path / "__init__.py").exists():
            problems.append(
                f"modules/{path.name} has no __init__.py, so it is not analysed"
            )
        else:
            packages.add(path.name)
    for name in sorted(packages - set(table)):
        problems.append(
            f"package modules/{name} is not in the overview section 3 table"
        )
    for name in sorted(set(table) - packages):
        problems.append(f"table module '{name}' has no package under modules/")
    return problems


def parity_problems(overview: str, pyproject: str, package: Path) -> list[str]:
    """Every way the config, the overview table and the package tree disagree."""
    table = parse_may_import_table(overview)
    config = load_importlinter(pyproject)
    problems = layout_problems(package, table)
    for module, allowed in sorted(table.items()):
        for unknown in sorted(allowed - set(table)):
            problems.append(f"'{module}' may import '{unknown}', which is not a module")
    cycle = find_cycle(table)
    if cycle:
        problems.append(f"the may-import table has a cycle: {' -> '.join(cycle)}")

    if set(config) - ROOT:
        problems.append(
            f"unexpected [tool.importlinter] options: {sorted(set(config) - ROOT)}"
        )
    if config.get("root_packages") != ROOT_PACKAGES:
        got_roots = config.get("root_packages")
        problems.append(f"root_packages must be {ROOT_PACKAGES!r}, not {got_roots!r}")

    expected = expected_contracts(table)
    actual = {str(c.get("id")): c for c in config.get("contracts", [])}
    for cid in sorted(set(expected) - set(actual)):
        problems.append(f"contract '{cid}' is missing")
    for cid in sorted(set(actual) - set(expected)):
        problems.append(f"unexpected contract '{cid}'")
    for cid in sorted(set(expected) & set(actual)):
        want, got = expected[cid], actual[cid]
        for key in sorted(set(got) - set(want) - FREE_TEXT):
            problems.append(f"{cid}: unexpected option '{key}'")
        for key, value in want.items():
            if key == "forbidden_modules":
                have = set(got.get(key, []))
                for name in sorted(set(value) - have):
                    problems.append(f"{cid}: {name} should be forbidden but is not")
                for name in sorted(have - set(value)):
                    problems.append(
                        f"{cid}: {name} is forbidden but the table allows it"
                    )
            elif got.get(key) != value:
                problems.append(f"{cid}: {key} must be {value!r}, not {got.get(key)!r}")
    return problems


def test_config_matches_the_overview_table() -> None:
    table = parse_may_import_table(OVERVIEW.read_text())
    assert len(table) == 15, sorted(table)
    assert parity_problems(OVERVIEW.read_text(), PYPROJECT.read_text(), PACKAGE) == []
    assert len(load_importlinter(PYPROJECT.read_text())["contracts"]) == 27


# case: (what to change, an anchor found once, its replacement, the problem named).
# "file" adds the file named by the anchor to the package copy.
DRIFT: dict[str, tuple[str, str, str, str]] = {
    # AC 5
    "contract removed": (
        "pyproject",
        'id = "module-tools"',
        'id = "module-tools-renamed"',
        "contract 'module-tools' is missing",
    ),
    "brain removed from proposals' cell": (
        "overview",
        "| identity, audit, brain |",
        "| identity, audit |",
        "module-proposals: aibos_api.modules.brain should be forbidden but is not",
    ),
    "15th package": (
        "file",
        "modules/reports/__init__.py",
        "",
        "package modules/reports is not in the overview section 3 table",
    ),
    # Review fixes
    "as_packages on a module contract": (
        "pyproject",
        'source_modules = ["aibos_api.modules.tools"]',
        'source_modules = ["aibos_api.modules.tools"]\nas_packages = false',
        "module-tools: unexpected option 'as_packages'",
    ),
    "ignore_imports on core": (
        "pyproject",
        'source_modules = ["aibos_api.core"]',
        'source_modules = ["aibos_api.core"]\nignore_imports = ["x -> y"]',
        "core: unexpected option 'ignore_imports'",
    ),
    "root option": (
        "pyproject",
        'root_packages = ["aibos_api", "aibos_workers"]',
        (
            'root_packages = ["aibos_api", "aibos_workers"]\n'
            "exclude_type_checking_imports = true"
        ),
        "unexpected [tool.importlinter] options: ['exclude_type_checking_imports']",
    ),
    # T023
    "worker root dropped": (
        "pyproject",
        'root_packages = ["aibos_api", "aibos_workers"]',
        'root_packages = ["aibos_api"]',
        "root_packages must be ['aibos_api', 'aibos_workers'], not ['aibos_api']",
    ),
    "single root_package again": (
        "pyproject",
        'root_packages = ["aibos_api", "aibos_workers"]',
        'root_package = "aibos_api"',
        "unexpected [tool.importlinter] options: ['root_package']",
    ),
    "api-not-workers removed": (
        "pyproject",
        'id = "api-not-workers"',
        'id = "api-not-workers-renamed"',
        "contract 'api-not-workers' is missing",
    ),
    "indirect allowed on api-not-workers": (
        "pyproject",
        'forbidden_modules = ["aibos_workers"]',
        'forbidden_modules = ["aibos_workers"]\nallow_indirect_imports = true',
        "api-not-workers: unexpected option 'allow_indirect_imports'",
    ),
    "new top-level file": (
        "file",
        "shared.py",
        "",
        "aibos_api/shared.py is outside every contract: move it",
    ),
    "file directly in modules/": (
        "file",
        "modules/helpers.py",
        "",
        "modules/helpers.py is not a module package: move it",
    ),
    "module dir without __init__.py": (
        "file",
        "modules/reports/x.py",
        "",
        "modules/reports has no __init__.py, so it is not analysed",
    ),
    # T453: the cell of a module that may reach `usage.py` says so, or its contract
    # forbids billing; and the allowlist contract exists.
    "billing (usage) removed from tools' cell": (
        "overview",
        "| identity, audit, snapshots (read), integrations, billing (usage) |",
        "| identity, audit, snapshots (read), integrations |",
        "module-tools: aibos_api.modules.billing should be forbidden but is not",
    ),
    "billing-usage removed": (
        "pyproject",
        'id = "billing-usage"',
        'id = "billing-usage-renamed"',
        "contract 'billing-usage' is missing",
    ),
    "cycle in the table": (
        "overview",
        "`knowledge_facts` is Later (D8), not Phase 2 | identity, audit |",
        "`knowledge_facts` is Later (D8), not Phase 2 | identity, audit, proposals |",
        "the may-import table has a cycle: brain -> proposals -> brain",
    ),
}


@pytest.mark.parametrize("case", list(DRIFT))
def test_parity_check_catches_drift(case: str, tmp_path: Path) -> None:
    """Each drift, made on copies, is named. The real files stay untouched."""
    package = tmp_path / "aibos_api"
    shutil.copytree(PACKAGE, package, ignore=shutil.ignore_patterns("__pycache__"))
    texts = {"overview": OVERVIEW.read_text(), "pyproject": PYPROJECT.read_text()}
    target, anchor, replacement, expected = DRIFT[case]
    if target == "file":
        (package / anchor).parent.mkdir(parents=True, exist_ok=True)
        (package / anchor).write_text("")
    else:
        assert texts[target].count(anchor) == 1, f"anchor {anchor!r} is not unique"
        texts[target] = texts[target].replace(anchor, replacement)
    problems = parity_problems(texts["overview"], texts["pyproject"], package)
    assert expected in problems, problems


def test_parser_rejects_a_reformatted_table_and_a_duplicate_row() -> None:
    overview = OVERVIEW.read_text()
    with pytest.raises(AssertionError, match="update the parser or the table"):
        parse_may_import_table(overview.replace("| May import |", "| Imports |"))
    brain_row = next(
        line for line in overview.splitlines() if line.startswith("| brain |")
    )
    with pytest.raises(AssertionError, match="module 'brain' has two rows"):
        parse_may_import_table(overview.replace(brain_row, f"{brain_row}\n{brain_row}"))


def test_gate_runs_imports_between_typecheck_and_test() -> None:
    """AC 3: a violation must read `RESULT: fail at imports`, with this config."""
    stages = re.findall(
        r"^run_stage (\S+)$",
        (REPO_ROOT / "scripts" / "verify.sh").read_text(),
        re.MULTILINE,
    )
    assert stages.index("typecheck") < stages.index("imports") < stages.index("test")
    recipe = re.search(
        r"^imports:.*\n\t(.+)$", (REPO_ROOT / "Makefile").read_text(), re.MULTILINE
    )
    assert recipe is not None
    assert "lint-imports pyproject.toml --no-cache" in recipe.group(1)


def test_gate_runs_secrets_guard_and_tenant_isolation_in_place() -> None:
    """T023: the guard check runs right before the real scan, and tenant isolation runs
    between integration and the contract check, both as make targets."""
    stages = re.findall(
        r"^run_stage (\S+)$",
        (REPO_ROOT / "scripts" / "verify.sh").read_text(),
        re.MULTILINE,
    )
    assert stages.count("secrets-guard") == 1, stages
    assert stages.index("secrets-guard") + 1 == stages.index("secrets"), stages
    assert stages.count("tenant-isolation") == 1, stages
    assert (
        stages.index("integration")
        < stages.index("tenant-isolation")
        < stages.index("contract-check")
    ), stages
    makefile = (REPO_ROOT / "Makefile").read_text()
    guard = re.search(r"^secrets-guard:.*\n\t(.+)$", makefile, re.MULTILINE)
    assert guard is not None
    assert "sh scripts/check-secrets-guard.sh" in guard.group(1)
    # T238: the group check (exit 2 on an unknown TENANT_ISOLATION_GROUP) comes first;
    # with no group the paths are the whole directory (test_ci_workflow.py, make -n).
    isolation = re.search(
        r"^tenant-isolation:.*\n\t(@case .+)\n\t(.+)\n\t(.+)$", makefile, re.MULTILINE
    )
    assert isolation is not None
    assert isolation.groups()[1:] == (
        "$(UV_RUN) mypy tests/tenant-isolation",
        "$(UV_RUN) pytest $(TENANT_ISOLATION_PATHS) -rs",
    )


# --------------------------------------------------------------------------------------
# Running lint-imports
# --------------------------------------------------------------------------------------

SUMMARY = re.compile(r"^Contracts: (\d+) kept, (\d+) broken\.$", re.MULTILINE)
ANALYZED = re.compile(r"^Analyzed (\d+) files, (\d+) dependencies\.$", re.MULTILINE)


@dataclass(frozen=True)
class LintResult:
    returncode: int
    output: str
    kept: int | None
    broken: int | None
    files: int | None
    dependencies: int | None
    status: dict[str, str]  # contract id -> "KEPT" or "BROKEN"


def run_lint_imports(cwd: Path, config: Path, pythonpath: Path | None) -> LintResult:
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    if pythonpath is not None:
        env["PYTHONPATH"] = str(pythonpath)
    env["COLUMNS"] = "1000"  # rich wraps long contract names at 80 columns otherwise
    env["NO_COLOR"] = "1"
    completed = subprocess.run(
        [str(LINT_IMPORTS), str(config), "--no-cache", "--no-logo"],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    output = completed.stdout + completed.stderr
    status: dict[str, str] = {}
    for contract in load_importlinter(config.read_text())["contracts"]:
        found = re.findall(
            rf"^{re.escape(contract['name'])} (KEPT|BROKEN)"
            r"(?: \(\d+ ignored imports?\))?$",
            output,
            re.MULTILINE,
        )
        if found:
            status[contract["id"]] = found[0]
    summary = SUMMARY.search(output)
    analyzed = ANALYZED.search(output)
    assert not (cwd / ".import_linter_cache").exists()
    return LintResult(
        returncode=completed.returncode,
        output=output,
        kept=int(summary.group(1)) if summary else None,
        broken=int(summary.group(2)) if summary else None,
        files=int(analyzed.group(1)) if analyzed else None,
        dependencies=int(analyzed.group(2)) if analyzed else None,
        status=status,
    )


@dataclass(frozen=True)
class Tree:
    """A copy of both root packages and of the root pyproject.toml.

    `write`, `append` and `ensure` take a path inside a root package: aibos_api unless
    `package` names aibos_workers.
    """

    root: Path

    @classmethod
    def copy_to(cls, root: Path) -> Tree:
        ignore = shutil.ignore_patterns("__pycache__")
        shutil.copytree(PACKAGE, root / "src" / "aibos_api", ignore=ignore)
        shutil.copytree(WORKER_PACKAGE, root / "src" / "aibos_workers", ignore=ignore)
        shutil.copy(PYPROJECT, root / "pyproject.toml")
        return cls(root)

    @property
    def package(self) -> Path:
        return self.root / "src" / "aibos_api"

    def _path(self, relative: str, package: str) -> Path:
        assert package in ROOT_PACKAGES, package
        return self.root / "src" / package / relative

    def write(self, relative: str, text: str, package: str = "aibos_api") -> None:
        """Add a new file. Overwriting real code would change the baseline counts."""
        path = self._path(relative, package)
        assert not path.exists(), f"{relative} exists in the real tree; rename the case"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def append(self, relative: str, text: str) -> None:
        path = self._path(relative, "aibos_api")
        path.write_text(path.read_text() + text)

    def ensure(self, relative: str, package: str = "aibos_api") -> None:
        """Make an import target exist: keep the real file, or add an empty one."""
        path = self._path(relative, package)
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("")

    def python_files(self) -> int:
        """Python files in both copies: what `Analyzed N files` must count."""
        return sum(
            1
            for package in ROOT_PACKAGES
            for _ in (self.root / "src" / package).rglob("*.py")
        )

    def run(self) -> LintResult:
        return run_lint_imports(
            self.root, self.root / "pyproject.toml", self.root / "src"
        )


@pytest.fixture
def tree(tmp_path: Path) -> Tree:
    return Tree.copy_to(tmp_path)


@pytest.fixture(scope="module")
def baseline(tmp_path_factory: pytest.TempPathFactory) -> LintResult:
    """lint-imports on an unmodified copy: the counts the legal cases compare with."""
    result = Tree.copy_to(tmp_path_factory.mktemp("baseline")).run()
    assert result.returncode == 0, result.output
    return result


TABLE = parse_may_import_table(OVERVIEW.read_text())
ALL_IDS = [c["id"] for c in load_importlinter(PYPROJECT.read_text())["contracts"]]


def assert_only_broken(result: LintResult, *broken: str) -> None:
    assert result.returncode != 0, result.output
    counts = (len(ALL_IDS) - len(broken), len(broken))
    assert (result.kept, result.broken) == counts, result.output
    assert result.status == {
        cid: ("BROKEN" if cid in broken else "KEPT") for cid in ALL_IDS
    }, result.output


def real_python_files() -> int:
    return sum(
        1
        for package in (PACKAGE, WORKER_PACKAGE)
        for path in package.rglob("*.py")
        if "__pycache__" not in path.parts
    )


def test_real_tree_keeps_every_contract() -> None:
    """AC 2: the repo itself, as `make imports` sees it, the worker included (T023)."""
    result = run_lint_imports(REPO_ROOT, PYPROJECT, None)
    assert result.returncode == 0, result.output
    assert (result.kept, result.broken) == (27, 0), result.output
    assert result.status == dict.fromkeys(ALL_IDS, "KEPT"), result.output
    assert result.files == real_python_files(), result.output


IDENTITY_TO_BRAIN = {
    "import": "import aibos_api.modules.brain\n",
    "from-import": "from aibos_api.modules import brain\n",
    "relative": "from .. import brain\n",
    "in a function": "def probe() -> None:\n    import aibos_api.modules.brain\n",
    "TYPE_CHECKING": (
        "from typing import TYPE_CHECKING\n\n"
        "if TYPE_CHECKING:\n    import aibos_api.modules.brain\n"
    ),
}


@pytest.mark.parametrize("form", list(IDENTITY_TO_BRAIN))
def test_identity_importing_brain_breaks_only_its_contract(
    tree: Tree, form: str
) -> None:
    """AC 6: every import form counts."""
    tree.write("modules/identity/probe.py", IDENTITY_TO_BRAIN[form])
    result = tree.run()
    assert_only_broken(result, "module-identity")
    assert (
        "aibos_api.modules.identity.probe -> aibos_api.modules.brain" in result.output
    )


def _first_forbidden(module: str) -> str:
    return next(o for o in TABLE if o != module and o not in TABLE[module])


@pytest.mark.parametrize("module", list(TABLE))
def test_each_module_contract_is_checked(tree: Tree, module: str) -> None:
    """Every module-* contract breaks on an import its row does not allow."""
    target = _first_forbidden(module)
    tree.write(f"modules/{module}/probe.py", f"import aibos_api.modules.{target}\n")
    assert_only_broken(tree.run(), f"module-{module}")


@pytest.mark.parametrize("form", list(IDENTITY_TO_BRAIN))
def test_receptionist_importing_channels_breaks_only_its_contract(
    tree: Tree, form: str
) -> None:
    """T315 (ADR-021 decision 7): the conversation core never imports a channel, in
    every import form, so it stays channel-agnostic by contract and not by habit."""
    spelled = IDENTITY_TO_BRAIN[form].replace("brain", "channels")
    tree.write("modules/receptionist/probe.py", spelled)
    result = tree.run()
    assert_only_broken(result, "module-receptionist")
    assert (
        "aibos_api.modules.receptionist.probe -> aibos_api.modules.channels"
        in result.output
    )


def test_the_diary_may_call_the_model_but_never_the_setup(tree: Tree) -> None:
    """T351 (ADR-046): the diary reads the team's notes through `llm`. The words check
    it shares with `onboarding` lives in `core`; neither module imports the other."""
    tree.write("modules/diary/probe.py", "import aibos_api.modules.llm\n")
    tree.write("modules/onboarding/probe.py", "import aibos_api.modules.diary\n")
    tree.write("modules/diary/probe2.py", "import aibos_api.modules.onboarding\n")
    result = tree.run()
    assert_only_broken(result, "module-diary", "module-onboarding")
    assert "diary.probe2 -> aibos_api.modules.onboarding" in result.output
    assert "diary.probe -> aibos_api.modules.llm" not in result.output


def test_core_importing_a_module_breaks_only_core(tree: Tree) -> None:
    """AC 7."""
    tree.write("core/probe.py", "import aibos_api.modules.identity\n")
    assert_only_broken(tree.run(), "core")


def test_core_importing_app_breaks_only_core(tree: Tree) -> None:
    tree.write("core/probe.py", "import aibos_api.app\n")
    assert_only_broken(tree.run(), "core")


def test_module_importing_app_breaks_only_modules_not_app(tree: Tree) -> None:
    """AC 8."""
    tree.write("modules/identity/probe.py", "import aibos_api.app\n")
    assert_only_broken(tree.run(), "modules-not-app")


@pytest.mark.parametrize(
    ("init_file", "line", "probe"),
    [
        (
            "modules/__init__.py",
            "from . import brain\n",
            "from aibos_api import modules\n",
        ),
        ("__init__.py", "from aibos_api.modules import brain\n", "import aibos_api\n"),
        ("__init__.py", "import aibos_api.modules.brain.probe\n", "import aibos_api\n"),
    ],
)
def test_init_files_cannot_relay_a_module(
    tree: Tree, init_file: str, line: str, probe: str
) -> None:
    """Review #1: identity -> an __init__ file -> brain is an illegal path."""
    tree.write("modules/brain/probe.py", "")
    tree.append(init_file, line)
    tree.write("modules/identity/probe.py", probe)
    assert_only_broken(tree.run(), "init-files")


def test_private_module_of_another_module_breaks_only_private_modules(
    tree: Tree,
) -> None:
    """AC 9: proposals may import brain, but not brain's private files."""
    tree.ensure("modules/brain/_private.py")
    tree.write(
        "modules/proposals/probe.py", "import aibos_api.modules.brain._private\n"
    )
    result = tree.run()
    assert_only_broken(result, "private-modules")
    assert result.status["module-proposals"] == "KEPT"
    assert (
        "aibos_api.modules.proposals.probe -> aibos_api.modules.brain._private"
        in result.output
    )


API_TO_WORKERS = {
    "import": "import aibos_workers\n",
    "from-import": "from aibos_workers import worker\n",
    "in a function": "def probe() -> None:\n    import aibos_workers.worker\n",
    "TYPE_CHECKING": (
        "from typing import TYPE_CHECKING\n\n"
        "if TYPE_CHECKING:\n    import aibos_workers\n"
    ),
}


@pytest.mark.parametrize("form", list(API_TO_WORKERS))
def test_api_importing_the_worker_breaks_only_api_not_workers(
    tree: Tree, form: str
) -> None:
    """T023: aibos_api never imports aibos_workers (ADR-001), in every import form.
    Since T206 the worker module reaches a module (`sources.extract`), so `core`
    importing `aibos_workers.worker` reaches a module too, and `core`'s own contract
    (indirect imports count) says so as well; the bare package reaches nothing."""
    tree.write("core/probe.py", API_TO_WORKERS[form])
    result = tree.run()
    if form in ("import", "TYPE_CHECKING"):
        assert_only_broken(result, "api-not-workers")
    else:
        assert_only_broken(result, "core", "api-not-workers")
    assert "aibos_api.core.probe -> aibos_workers" in result.output, result.output


def test_module_importing_the_worker_breaks_only_api_not_workers(tree: Tree) -> None:
    """T023: a module is part of aibos_api, so it may not import the worker either."""
    tree.write("modules/identity/probe.py", "import aibos_workers\n")
    result = tree.run()
    assert_only_broken(result, "api-not-workers")
    assert "aibos_api.modules.identity.probe -> aibos_workers" in result.output


def test_worker_importing_a_private_module_breaks_only_private_modules(
    tree: Tree,
) -> None:
    """T023: the worker calls a module's service, never its private `_` files."""
    tree.ensure("modules/brain/_private.py")
    tree.write("probe.py", "import aibos_api.modules.brain._private\n", "aibos_workers")
    result = tree.run()
    assert_only_broken(result, "private-modules")
    assert "aibos_workers.probe -> aibos_api.modules.brain._private" in result.output


OWNER = "import aibos_api.modules.proposals.owner\n"
REVIEW = "import aibos_api.modules.proposals.review\n"
WRITES = "import aibos_api.modules.brain.writes\n"
SUGGEST = "import aibos_api.modules.proposals.suggest\n"
ONBOARDING_PROBE = "import aibos_api.modules.onboarding.probe\n"
CONFIRM = "import aibos_api.modules.onboarding.confirm\n"
# T201 criterion 8. case: (what is planted, by package and file; the contracts it
# breaks). `suggest.py` is the one file of `proposals` that `sources` and the worker may
# use, so it may not import the others either.
PLANTED_WRITES: dict[str, tuple[list[tuple[str, str, str]], tuple[str, ...]]] = {
    "sources imports owner": (
        [("aibos_api", "modules/sources/probe.py", OWNER)],
        ("owner-path", "sources-proposals"),
    ),
    "the worker imports owner": (
        [("aibos_workers", "probe.py", OWNER)],
        ("owner-path", "sources-proposals"),
    ),
    "sources imports review": (
        [("aibos_api", "modules/sources/probe.py", REVIEW)],
        ("owner-path", "review-importers", "sources-proposals"),
    ),
    "the worker imports review": (
        [("aibos_workers", "probe.py", REVIEW)],
        ("owner-path", "review-importers", "sources-proposals"),
    ),
    "suggest imports review": (
        [("aibos_api", "modules/proposals/suggest.py", REVIEW)],
        ("owner-path",),
    ),
    "sources imports writes": (
        [("aibos_api", "modules/sources/probe.py", WRITES)],
        ("brain-writes", "owner-path"),
    ),
    "the worker imports writes": (
        [("aibos_workers", "probe.py", WRITES)],
        ("brain-writes", "owner-path"),
    ),
    "sources reaches owner through suggest": (
        [
            ("aibos_api", "modules/proposals/suggest.py", OWNER),
            ("aibos_api", "modules/sources/probe.py", SUGGEST),
        ],
        ("owner-path",),
    ),
    "the worker reaches writes through suggest": (
        [
            ("aibos_api", "modules/proposals/suggest.py", WRITES),
            ("aibos_workers", "probe.py", SUGGEST),
        ],
        ("owner-path", "sources-proposals"),
    ),
    "snapshots imports writes": (
        [("aibos_api", "modules/snapshots/probe.py", WRITES)],
        ("brain-writes",),
    ),
    # T203 decision 1: where an inferred interview fact goes cannot reach the owner's
    # path, an approval or the Brain's write file, directly or through another file.
    "inferred imports owner": (
        [("aibos_api", "modules/onboarding/inferred.py", OWNER)],
        ("owner-path",),
    ),
    "inferred imports review": (
        [("aibos_api", "modules/onboarding/inferred.py", REVIEW)],
        ("owner-path", "review-importers"),
    ),
    "inferred imports writes": (
        [("aibos_api", "modules/onboarding/inferred.py", WRITES)],
        ("brain-writes", "owner-path"),
    ),
    "inferred reaches owner through another onboarding file": (
        [
            ("aibos_api", "modules/onboarding/probe.py", OWNER),
            ("aibos_api", "modules/onboarding/inferred.py", ONBOARDING_PROBE),
        ],
        ("owner-path",),
    ),
    # T211: the file that infers the receptionist's preferences is such a file too.
    "preferences imports owner": (
        [("aibos_api", "modules/onboarding/preferences.py", OWNER)],
        ("owner-path",),
    ),
    "preferences imports review": (
        [("aibos_api", "modules/onboarding/preferences.py", REVIEW)],
        ("owner-path", "review-importers"),
    ),
    "preferences imports writes": (
        [("aibos_api", "modules/onboarding/preferences.py", WRITES)],
        ("brain-writes", "owner-path"),
    ),
    "preferences reaches owner through another onboarding file": (
        [
            ("aibos_api", "modules/onboarding/probe.py", OWNER),
            ("aibos_api", "modules/onboarding/preferences.py", ONBOARDING_PROBE),
        ],
        ("owner-path",),
    ),
    # T233: the v2 reply stage holds model output and has no write path: it cannot reach
    # the owner's path, an approval or the Brain's write file, directly or through
    # another file of onboarding (`context.py` is the one it reads).
    "reply imports owner": (
        [("aibos_api", "modules/onboarding/reply.py", OWNER)],
        ("owner-path",),
    ),
    "reply imports review": (
        [("aibos_api", "modules/onboarding/reply.py", REVIEW)],
        ("owner-path", "review-importers"),
    ),
    "reply imports writes": (
        [("aibos_api", "modules/onboarding/reply.py", WRITES)],
        ("brain-writes", "owner-path"),
    ),
    "reply reaches owner through another onboarding file": (
        [
            ("aibos_api", "modules/onboarding/probe.py", OWNER),
            ("aibos_api", "modules/onboarding/reply.py", ONBOARDING_PROBE),
        ],
        ("owner-path",),
    ),
    # T235: rule C is the one onboarding file that approves, so the reply stage cannot
    # import it (it would reach `review` through it), and no other onboarding file may
    # import `review` at all.
    "reply imports confirm": (
        [("aibos_api", "modules/onboarding/reply.py", CONFIRM)],
        ("owner-path",),
    ),
    "a new onboarding file imports review": (
        [("aibos_api", "modules/onboarding/probe.py", REVIEW)],
        ("review-importers",),
    ),
    "agent imports review": (
        [("aibos_api", "modules/onboarding/agent.py", REVIEW)],
        ("review-importers",),
    ),
    # The way round that would give it to every reader of the Brain.
    "brain.service imports writes": (
        [("aibos_api", "modules/brain/service.py", WRITES)],
        ("brain-writes", "owner-path"),
    ),
}


@pytest.mark.parametrize("case", list(PLANTED_WRITES))
def test_the_owners_path_and_the_brains_write_file_are_out_of_reach(
    tree: Tree, case: str
) -> None:
    files, broken = PLANTED_WRITES[case]
    for package, relative, line in files:
        tree.ensure(relative, package)
        path = tree.root / "src" / package / relative
        path.write_text(path.read_text() + line)
    assert_only_broken(tree.run(), *broken)


BILLING_USAGE = "import aibos_api.modules.billing.usage\n"
BILLING_PACKAGE = "import aibos_api.modules.billing\n"
BILLING_ENTITLEMENTS = "import aibos_api.modules.billing.entitlements\n"
ENTRIES = "import aibos_api.modules.proposals.entries\n"
RULES = "import aibos_api.modules.proposals.rules\n"
SCHEMAS = "import aibos_api.modules.proposals.schemas\n"
# T206 criterion 13. Of `proposals`, `sources` and the worker use `suggest.py` only; a
# router is imported by `app.py` only. Each planted import breaks its own contract.
PLANTED_REACH: dict[str, tuple[list[tuple[str, str, str]], tuple[str, ...]]] = {
    "sources imports proposals.entries": (
        [("aibos_api", "modules/sources/probe.py", ENTRIES)],
        ("sources-proposals",),
    ),
    "sources imports proposals.rules": (
        [("aibos_api", "modules/sources/probe.py", RULES)],
        ("sources-proposals",),
    ),
    "the worker imports proposals.schemas": (
        [("aibos_workers", "probe.py", SCHEMAS)],
        ("sources-proposals",),
    ),
    "the worker imports proposals.rules": (
        [("aibos_workers", "probe.py", RULES)],
        ("sources-proposals",),
    ),
    # Review T6: a file added to `proposals` later is closed to them without a contract
    # being edited (the contract is an allowlist, not a list of three files).
    "sources imports a new file of proposals": (
        [
            ("aibos_api", "modules/proposals/extra.py", ""),
            (
                "aibos_api",
                "modules/sources/probe.py",
                "import aibos_api.modules.proposals.extra\n",
            ),
        ],
        ("sources-proposals",),
    ),
    "the worker imports the proposals package": (
        [("aibos_workers", "probe.py", "import aibos_api.modules.proposals\n")],
        ("sources-proposals",),
    ),
    "sources imports proposals.suggest": (  # the one allowed file
        [("aibos_api", "modules/sources/probe.py", SUGGEST)],
        (),
    ),
    "a module imports proposals.rules": (  # others may: only sources and the worker not
        [("aibos_api", "modules/onboarding/probe.py", RULES)],
        (),
    ),
    "sources imports its own router": (
        [
            (
                "aibos_api",
                "modules/sources/probe.py",
                "import aibos_api.modules.sources.router\n",
            )
        ],
        ("routers",),
    ),
    "the worker imports a router": (
        [
            (
                "aibos_workers",
                "probe.py",
                "import aibos_api.modules.brain.router\n",
            )
        ],
        ("routers",),
    ),
    "a module imports another's router": (
        [
            (
                "aibos_api",
                "modules/onboarding/probe.py",
                "import aibos_api.modules.proposals.router\n",
            )
        ],
        ("routers",),
    ),
    # T307 D3 (criterion 9): of `proposals`, `snapshots` reads `reads.py` only.
    "snapshots imports proposals.review": (
        [("aibos_api", "modules/snapshots/probe.py", REVIEW)],
        ("review-importers", "snapshots-proposals"),
    ),
    "snapshots imports proposals.owner": (
        [("aibos_api", "modules/snapshots/probe.py", OWNER)],
        ("snapshots-proposals",),
    ),
    "snapshots imports proposals.rules": (
        [("aibos_api", "modules/snapshots/probe.py", RULES)],
        ("snapshots-proposals",),
    ),
    "snapshots imports a new file of proposals": (
        [
            ("aibos_api", "modules/proposals/extra.py", ""),
            (
                "aibos_api",
                "modules/snapshots/probe.py",
                "import aibos_api.modules.proposals.extra\n",
            ),
        ],
        ("snapshots-proposals",),
    ),
    "snapshots imports proposals.reads": (  # the one allowed file
        [
            (
                "aibos_api",
                "modules/snapshots/probe.py",
                "import aibos_api.modules.proposals.reads\n",
            )
        ],
        (),
    ),
    # `reads.py` is what the worker reaches through `snapshots`: if it ever imported
    # the owner's path, `owner-path` says so.
    "the worker reaches owner through snapshots and reads": (
        [
            ("aibos_api", "modules/proposals/reads.py", OWNER),
            (
                "aibos_workers",
                "probe.py",
                "import aibos_api.modules.snapshots.service\n",
            ),
        ],
        ("owner-path",),
    ),
    # T453 (ADR-038): of `billing`, `channels`, `receptionist` and `tools` reach
    # `usage.py` and no other file, an allowlist like `sources-proposals`: a file added
    # to billing later is closed to them until a contract says otherwise.
    "tools imports billing.subscriptions": (
        [
            (
                "aibos_api",
                "modules/tools/probe.py",
                "import aibos_api.modules.billing.subscriptions\n",
            )
        ],
        ("billing-usage",),
    ),
    "receptionist imports the billing package": (
        [("aibos_api", "modules/receptionist/probe.py", BILLING_PACKAGE)],
        ("billing-usage",),
    ),
    "channels imports billing.rating": (
        [
            (
                "aibos_api",
                "modules/channels/probe.py",
                "from aibos_api.modules.billing import rating\n",
            )
        ],
        ("billing-usage",),
    ),
    "channels imports a new file of billing": (
        [
            ("aibos_api", "modules/billing/extra.py", ""),
            (
                "aibos_api",
                "modules/channels/probe.py",
                "import aibos_api.modules.billing.extra\n",
            ),
        ],
        ("billing-usage",),
    ),
    "tools imports billing.usage": (  # the one allowed file, for each of the three
        [("aibos_api", "modules/tools/probe.py", BILLING_USAGE)],
        (),
    ),
    "receptionist imports billing.usage": (
        [("aibos_api", "modules/receptionist/probe.py", BILLING_USAGE)],
        (),
    ),
    "channels imports billing.usage": (
        [("aibos_api", "modules/channels/probe.py", BILLING_USAGE)],
        (),
    ),
    # T458: `channels` alone may ask what the plan would limit; the core and the tools
    # stay free of it (invariant 15).
    "channels imports billing.entitlements": (
        [("aibos_api", "modules/channels/probe.py", BILLING_ENTITLEMENTS)],
        (),
    ),
    "receptionist imports billing.entitlements": (
        [("aibos_api", "modules/receptionist/probe.py", BILLING_ENTITLEMENTS)],
        ("billing-usage",),
    ),
    "tools imports billing.entitlements": (
        [("aibos_api", "modules/tools/probe.py", BILLING_ENTITLEMENTS)],
        ("billing-usage",),
    ),
    # The others are not given billing at all: the table's cell has no `billing`.
    "brain imports billing.usage": (
        [("aibos_api", "modules/brain/probe.py", BILLING_USAGE)],
        ("module-brain",),
    ),
    "billing imports tools": (  # billing imports only identity and audit
        [("aibos_api", "modules/billing/probe.py", "import aibos_api.modules.tools\n")],
        ("module-billing",),
    ),
    "app imports a router": (  # the one importer that may
        [("aibos_api", "app.py", "import aibos_api.modules.sources.router\n")],
        (),
    ),
    # T235: the two legal importers of `review` keep every contract.
    "a new proposals file imports review": (
        [("aibos_api", "modules/proposals/probe.py", REVIEW)],
        (),
    ),
    "confirm imports review": (
        [("aibos_api", "modules/onboarding/confirm.py", REVIEW)],
        (),
    ),
}


@pytest.mark.parametrize("case", list(PLANTED_REACH))
def test_sources_reach_proposals_through_suggest_and_routers_only_through_app(
    tree: Tree, case: str
) -> None:
    files, broken = PLANTED_REACH[case]
    for package, relative, line in files:
        tree.ensure(relative, package)
        path = tree.root / "src" / package / relative
        path.write_text(path.read_text() + line)
    result = tree.run()
    if broken:
        assert_only_broken(result, *broken)
    else:
        assert result.returncode == 0, result.output
        assert result.status == dict.fromkeys(ALL_IDS, "KEPT"), result.output


def test_worker_importing_a_module_service_keeps_every_contract(
    tree: Tree, baseline: LintResult
) -> None:
    """T023: the legal worker import. The counts prove the worker copy was analysed."""
    tree.ensure("modules/brain/service.py")
    tree.write("probe.py", "import aibos_api.modules.brain.service\n", "aibos_workers")
    result = tree.run()
    assert result.returncode == 0, result.output
    assert (result.kept, result.broken) == (27, 0), result.output
    assert result.status == dict.fromkeys(ALL_IDS, "KEPT"), result.output
    assert result.files == tree.python_files(), result.output
    assert baseline.dependencies is not None
    assert result.dependencies == baseline.dependencies + 1, result.output


def test_contract_naming_a_missing_module_is_an_error(tree: Tree) -> None:
    """AC 10: llm is a source (module-llm) and a forbidden target elsewhere: no pass."""
    shutil.rmtree(tree.package / "modules" / "llm")
    result = tree.run()
    assert result.returncode != 0, result.output
    assert result.kept is None and result.status == {}, result.output
    assert "Module 'aibos_api.modules.llm' does not exist." in result.output


# case: (import targets to ensure, new files to write, internal imports they add).
# The new files are probes, so a case never replaces real code in the copy.
LEGAL: dict[str, tuple[list[str], dict[str, str], int]] = {
    "proposals imports brain.service": (
        ["modules/brain/service.py"],
        {"modules/proposals/probe.py": "import aibos_api.modules.brain.service\n"},
        1,
    ),
    "tools -> snapshots -> brain": (
        ["modules/brain/service.py"],
        {
            "modules/snapshots/probe.py": "import aibos_api.modules.brain.service\n",
            "modules/tools/probe.py": "import aibos_api.modules.snapshots.probe\n",
        },
        2,
    ),
    "brain sibling imports brain._private": (
        ["modules/brain/_private.py"],
        {"modules/brain/probe.py": "from aibos_api.modules.brain import _private\n"},
        1,
    ),
    "identity imports audit.service": (
        ["modules/audit/service.py"],
        {"modules/identity/probe.py": "import aibos_api.modules.audit.service\n"},
        1,
    ),
    "channels imports receptionist.contacts": (
        ["modules/receptionist/contacts.py"],
        {
            "modules/channels/probe.py": (
                "import aibos_api.modules.receptionist.contacts\n"
            )
        },
        1,
    ),
    "identity imports core.db": (
        [],
        {"modules/identity/probe.py": "import aibos_api.core.db\n"},
        1,
    ),
}


@pytest.mark.parametrize("case", list(LEGAL))
def test_legal_imports_keep_every_contract(
    tree: Tree, baseline: LintResult, case: str
) -> None:
    """AC 11. File and import counts prove the copy and its imports were analysed."""
    targets, files, new_imports = LEGAL[case]
    for relative in targets:
        tree.ensure(relative)
    for relative, text in files.items():
        tree.write(relative, text)
    result = tree.run()
    assert result.returncode == 0, result.output
    assert (result.kept, result.broken) == (27, 0), result.output
    assert result.status == dict.fromkeys(ALL_IDS, "KEPT"), result.output
    assert result.files == tree.python_files(), result.output
    assert baseline.dependencies is not None
    assert result.dependencies == baseline.dependencies + new_imports, result.output
