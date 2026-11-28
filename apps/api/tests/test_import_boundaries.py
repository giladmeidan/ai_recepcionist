"""The import-boundary check (T016, ADR-001): import-linter contracts in pyproject.toml.

Three things are guarded here:

- the contracts match the may-import table of docs/architecture/overview.md section 3
  (no subprocess);
- an illegal import breaks exactly the contract it should, in every import form;
- legal imports, including indirect chains, keep every contract.

The violation and legal cases run `lint-imports` on a copy of `aibos_api` put first on
PYTHONPATH. Without PYTHONPATH the installed (editable) package is analysed instead and
every case would pass vacuously, so the legal cases also check that the copy's files and
imports were seen.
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
LINT_IMPORTS = Path(sys.executable).parent / "lint-imports"

MODULES = "aibos_api.modules"
TABLE_HEADING = "## 3. Module map"
SHAPE_HINT = (
    "The parser in apps/api/tests/test_import_boundaries.py expects the section 3 "
    "table of "
    "docs/architecture/overview.md: update the parser or the table."
)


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
        if may_import == "(none)":
            table[module] = set()
            continue
        names = {re.sub(r"\(.*?\)", "", item).strip() for item in may_import.split(",")}
        table[module] = names
    return table


def load_importlinter(pyproject: str) -> dict[str, Any]:
    section: dict[str, Any] = tomllib.loads(pyproject)["tool"]["importlinter"]
    return section


def module_packages(modules_dir: Path) -> set[str]:
    return {
        path.parent.name
        for path in modules_dir.glob("*/__init__.py")
        if path.parent.name != "__pycache__"
    }


def parity_problems(overview: str, pyproject: str, modules_dir: Path) -> list[str]:
    """Every way the config, the overview table and the package tree disagree."""
    table = parse_may_import_table(overview)
    config = load_importlinter(pyproject)
    contracts: list[dict[str, Any]] = config.get("contracts", [])
    by_id = {contract.get("id"): contract for contract in contracts}
    problems: list[str] = []

    if config.get("root_package") != "aibos_api" or "root_packages" in config:
        problems.append("root_package must be exactly 'aibos_api'")
    if config.get("include_external_packages"):
        problems.append("include_external_packages must stay off")
    if len(by_id) != len(contracts):
        problems.append("contract ids are not unique")

    table_names = set(table)
    packages = module_packages(modules_dir)
    contract_names = {
        str(cid).removeprefix("module-")
        for cid in by_id
        if str(cid).startswith("module-")
    }
    for name in sorted(packages - table_names):
        problems.append(
            f"package modules/{name} is not in the overview section 3 table"
        )
    for name in sorted(table_names - packages):
        problems.append(f"table module '{name}' has no package under modules/")
    for name in sorted(table_names - contract_names):
        problems.append(f"table module '{name}' has no 'module-{name}' contract")
    for name in sorted(packages - contract_names - table_names):
        problems.append(f"package modules/{name} has no 'module-{name}' contract")
    for name in sorted(contract_names - table_names):
        problems.append(f"contract 'module-{name}' has no row in the overview table")
    for module, allowed in sorted(table.items()):
        for unknown in sorted(allowed - table_names):
            problems.append(f"'{module}' may import '{unknown}', which is not a module")

    for module, allowed in sorted(table.items()):
        contract = by_id.get(f"module-{module}")
        if contract is None:
            continue
        expected = {f"{MODULES}.{other}" for other in table_names - {module} - allowed}
        actual = set(contract.get("forbidden_modules", []))
        if contract.get("type") != "forbidden":
            problems.append(f"module-{module}: type must be 'forbidden'")
        if contract.get("source_modules") != [f"{MODULES}.{module}"]:
            problems.append(
                f"module-{module}: source_modules must be ['{MODULES}.{module}']"
            )
        if contract.get("allow_indirect_imports") is not True:
            problems.append(f"module-{module}: allow_indirect_imports must be true")
        if not str(contract.get("name", "")).startswith(f"{module} "):
            problems.append(f"module-{module}: name must start with '{module} '")
        for name in sorted(expected - actual):
            problems.append(f"module-{module}: {name} should be forbidden but is not")
        for name in sorted(actual - expected):
            problems.append(
                f"module-{module}: {name} is forbidden but the table allows it"
            )

    fixed: dict[str, dict[str, Any]] = {
        "core": {
            "type": "forbidden",
            "source_modules": ["aibos_api.core"],
            "forbidden_modules": {f"{MODULES}", "aibos_api.app"},
        },
        "modules-not-app": {
            "type": "forbidden",
            "source_modules": [MODULES],
            "forbidden_modules": {"aibos_api.app"},
        },
    }
    for cid, want in fixed.items():
        contract = by_id.get(cid)
        if contract is None:
            problems.append(f"contract '{cid}' is missing")
            continue
        if contract.get("type") != want["type"]:
            problems.append(f"{cid}: type must be '{want['type']}'")
        if contract.get("source_modules") != want["source_modules"]:
            problems.append(f"{cid}: source_modules must be {want['source_modules']}")
        if set(contract.get("forbidden_modules", [])) != want["forbidden_modules"]:
            problems.append(
                f"{cid}: forbidden_modules must be {sorted(want['forbidden_modules'])}"
            )
        if contract.get("allow_indirect_imports", False) is not False:
            problems.append(f"{cid}: indirect imports must stay forbidden")
        if "ignore_imports" in contract:
            problems.append(f"{cid}: ignore_imports is not allowed")

    private = by_id.get("private-modules")
    if private is None:
        problems.append("contract 'private-modules' is missing")
    else:
        if private.get("type") != "private_modules":
            problems.append("private-modules: type must be 'private_modules'")
        extra = set(private) - {"id", "name", "type", "broken_contract_guidance"}
        if extra:
            problems.append(f"private-modules: unexpected options {sorted(extra)}")

    for contract in contracts:
        if "ignore_imports" in contract:
            problems.append(f"{contract.get('id')}: ignore_imports is not allowed")
    expected_ids = {f"module-{name}" for name in table_names} | {
        "core",
        "modules-not-app",
        "private-modules",
    }
    for cid in sorted(set(map(str, by_id)) - expected_ids):
        problems.append(f"unexpected contract '{cid}'")
    if len(contracts) != len(table_names) + 3:
        problems.append(
            f"expected {len(table_names) + 3} contracts, found {len(contracts)}"
        )
    return problems


def test_config_matches_the_overview_table() -> None:
    table = parse_may_import_table(OVERVIEW.read_text())
    assert len(table) == 12, sorted(table)
    assert module_packages(PACKAGE / "modules") == set(table)
    assert (
        parity_problems(
            OVERVIEW.read_text(), PYPROJECT.read_text(), PACKAGE / "modules"
        )
        == []
    )
    assert len(load_importlinter(PYPROJECT.read_text())["contracts"]) == 15


def test_parser_reads_qualifiers_and_none() -> None:
    table = parse_may_import_table(OVERVIEW.read_text())
    assert table["identity"] == set()
    assert table["onboarding"] == {
        "identity",
        "audit",
        "llm",
        "brain",
        "proposals",
        "sources",
    }
    assert table["simulation"] == {
        "identity",
        "audit",
        "brain",
        "snapshots",
        "receptionist",
    }


def _drop_contract(pyproject: str, cid: str) -> str:
    blocks = pyproject.split("[[tool.importlinter.contracts]]")
    kept = [block for block in blocks if f'id = "{cid}"' not in block]
    assert len(kept) == len(blocks) - 1, f"contract {cid} not found"
    return "[[tool.importlinter.contracts]]".join(kept)


def _drop_from_cell(overview: str, module: str, name: str) -> str:
    lines = overview.splitlines(keepends=True)
    for index, line in enumerate(lines):
        if line.startswith(f"| {module} |"):
            cells = line.rstrip("\n").split("|")
            items = [item.strip() for item in cells[-2].split(",")]
            assert name in items, f"{name} not in the {module} row"
            cells[-2] = " " + ", ".join(item for item in items if item != name) + " "
            lines[index] = "|".join(cells) + "\n"
            return "".join(lines)
    raise AssertionError(f"no row for {module}")


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("contract removed", "table module 'tools' has no 'module-tools' contract"),
        (
            "brain removed from proposals' cell",
            "module-proposals: aibos_api.modules.brain should be forbidden but is not",
        ),
        (
            "13th package",
            "package modules/billing is not in the overview section 3 table",
        ),
    ],
)
def test_parity_check_catches_drift(case: str, expected: str, tmp_path: Path) -> None:
    """AC 5: each drift, made on a copy, is named. The real files stay untouched."""
    overview = OVERVIEW.read_text()
    pyproject = PYPROJECT.read_text()
    modules_dir = tmp_path / "modules"
    shutil.copytree(
        PACKAGE / "modules", modules_dir, ignore=shutil.ignore_patterns("__pycache__")
    )
    if case == "contract removed":
        pyproject = _drop_contract(pyproject, "module-tools")
    elif case == "brain removed from proposals' cell":
        overview = _drop_from_cell(overview, "proposals", "brain")
    else:
        (modules_dir / "billing").mkdir()
        (modules_dir / "billing" / "__init__.py").write_text("")
    problems = parity_problems(overview, pyproject, modules_dir)
    assert expected in problems, problems
    if case == "13th package":
        assert "package modules/billing has no 'module-billing' contract" in problems


def test_parity_check_reports_a_reformatted_table() -> None:
    overview = OVERVIEW.read_text().replace("| May import |", "| Imports |")
    with pytest.raises(AssertionError, match="update the parser or the table"):
        parse_may_import_table(overview)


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
            rf"^{re.escape(contract['name'])} (KEPT|BROKEN)$", output, re.MULTILINE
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
    """A copy of aibos_api and of the root pyproject.toml under tmp_path."""

    root: Path

    @property
    def package(self) -> Path:
        return self.root / "src" / "aibos_api"

    def write(self, relative: str, text: str) -> None:
        """Add a new file. Overwriting real code would change the baseline counts."""
        path = self.package / relative
        assert not path.exists(), f"{relative} exists in the real tree; rename the case"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def ensure(self, relative: str) -> None:
        """Make an import target exist: keep the real file, or add an empty one."""
        path = self.package / relative
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("")

    def python_files(self) -> int:
        return sum(1 for _ in self.package.rglob("*.py"))

    def run(self) -> LintResult:
        return run_lint_imports(
            self.root, self.root / "pyproject.toml", self.root / "src"
        )


@pytest.fixture
def tree(tmp_path: Path) -> Tree:
    shutil.copytree(
        PACKAGE,
        tmp_path / "src" / "aibos_api",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    shutil.copy(PYPROJECT, tmp_path / "pyproject.toml")
    return Tree(tmp_path)


@pytest.fixture(scope="module")
def baseline(tmp_path_factory: pytest.TempPathFactory) -> LintResult:
    """lint-imports on an unmodified copy: the counts the legal cases compare with."""
    root = tmp_path_factory.mktemp("baseline")
    shutil.copytree(
        PACKAGE,
        root / "src" / "aibos_api",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    shutil.copy(PYPROJECT, root / "pyproject.toml")
    result = Tree(root).run()
    assert result.returncode == 0, result.output
    return result


ALL_IDS = [
    contract["id"] for contract in load_importlinter(PYPROJECT.read_text())["contracts"]
]


def assert_only_broken(result: LintResult, broken: str) -> None:
    assert result.returncode != 0, result.output
    assert (result.kept, result.broken) == (len(ALL_IDS) - 1, 1), result.output
    assert result.status == {
        cid: ("BROKEN" if cid == broken else "KEPT") for cid in ALL_IDS
    }, result.output


def test_real_tree_keeps_every_contract() -> None:
    """AC 2: the repo itself, as `make imports` sees it."""
    result = run_lint_imports(REPO_ROOT, PYPROJECT, None)
    assert result.returncode == 0, result.output
    assert (result.kept, result.broken) == (15, 0), result.output
    assert result.status == dict.fromkeys(ALL_IDS, "KEPT"), result.output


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
    assert (result.kept, result.broken) == (15, 0), result.output
    assert result.status == dict.fromkeys(ALL_IDS, "KEPT"), result.output
    assert result.files == tree.python_files(), result.output
    assert baseline.dependencies is not None
    assert result.dependencies == baseline.dependencies + new_imports, result.output
