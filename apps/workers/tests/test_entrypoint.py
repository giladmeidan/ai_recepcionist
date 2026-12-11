"""Who may build the worker's database door, and that `__main__.py` is one call (T034).

`open_business_scope(settings)` makes the engine and the business scope every handler
runs in; `business_scope(engine)` is what it calls. Only `core/jobs/business.py` (which
defines them) and `aibos_workers/worker.py` (the process) may import or call either, and
no other module of `aibos_workers` may import `aibos_workers.worker`: a handler module
that could reach `worker` could reach the builder through it. This is a new guard beside
`test_handler_imports.py`, whose `EXEMPT` stays `{"worker.py"}`.

Like that test it is static: it makes the plain routes visible and cannot see a name
assembled from strings.
"""

import ast
from pathlib import Path

import aibos_api
import aibos_workers
import pytest

API_SRC = Path(aibos_api.__file__).resolve().parent.parent
WORKERS_SRC = Path(aibos_workers.__file__).resolve().parent.parent
# T315 (ADR-032 decision 2): the WhatsApp webhook runs in the API process and builds the
# job principal's scope itself, in its one door file, because it has no queue job to run
# in; the lookup and the transaction it opens are the whole of its database access. A
# third allowed file, named on purpose: no handler module may follow it.
ALLOWED = frozenset(
    {
        "aibos_api/core/jobs/business.py",
        "aibos_workers/worker.py",
        "aibos_api/modules/channels/door.py",
    }
)
BUILDERS = frozenset({"open_business_scope", "business_scope"})


def scope_builder_users(roots: list[Path]) -> list[str]:
    """`path:line: name` for each import or use of a scope builder under `roots`.

    `open_business_scope` is flagged however it arrives (import, name, attribute);
    `business_scope` is flagged when it is called (name or attribute), imported, or
    named. A definition is not a use.
    """
    found: list[str] = []
    for root in roots:
        for path in sorted(root.rglob("*.py")):
            relative = path.relative_to(root).as_posix()
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                for name in _uses(node):
                    found.append(f"{relative}:{node.lineno}: {name}")  # type: ignore[attr-defined]
    return found


def _uses(node: ast.AST) -> list[str]:
    if isinstance(node, ast.ImportFrom):
        return [a.name for a in node.names if a.name in BUILDERS]
    if isinstance(node, ast.Attribute) and node.attr in BUILDERS:
        return [node.attr]
    if isinstance(node, ast.Name) and node.id in BUILDERS:
        return [node.id]
    return []


def outside_the_allowed(found: list[str]) -> list[str]:
    return [line for line in found if line.split(":", 1)[0] not in ALLOWED]


def worker_importers(package_root: Path) -> list[str]:
    """`path:line` of each module other than `__main__.py` that imports
    `aibos_workers.worker`, by any spelling (absolute, relative, as a name)."""
    found: list[str] = []
    for path in sorted(package_root.rglob("*.py")):
        relative = path.relative_to(package_root).as_posix()
        if relative in ("aibos_workers/__main__.py", "aibos_workers/worker.py"):
            continue
        package = path.relative_to(package_root).parent.parts  # the module's package
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if _imports_worker(node, package):
                found.append(f"{relative}:{node.lineno}")  # type: ignore[attr-defined]
    return found


def _imports_worker(node: ast.AST, package: tuple[str, ...]) -> bool:
    target = "aibos_workers.worker"
    if isinstance(node, ast.Import):
        return any(
            a.name == target or a.name.startswith(f"{target}.") for a in node.names
        )
    if isinstance(node, ast.Attribute):
        # `import aibos_workers` (or `.sample`), then `aibos_workers.worker.X`: the
        # attribute exists once the process has loaded the worker module.
        return (
            isinstance(node.value, ast.Name)
            and node.value.id == "aibos_workers"
            and node.attr == "worker"
        )
    if isinstance(node, ast.ImportFrom):
        if node.level:
            keep = len(package) - (node.level - 1)
            base = ".".join((*package[:keep], *([node.module] if node.module else [])))
        else:
            base = node.module or ""
        if base == target or base.startswith(f"{target}."):
            return True
        return any(f"{base}.{a.name}" == target for a in node.names)
    return False


PLANTED_BUILDER_USES = {
    "aibos_api/modules/brain/router.py": (
        "async def route(settings):\n"
        "    async with open_business_scope(settings) as scope:\n"
        "        return scope\n"
    ),
    "aibos_workers/jobs/crawl.py": (
        "from aibos_api.core.jobs.business import open_business_scope\n"
    ),
    "aibos_workers/jobs/extract.py": (
        "from aibos_api.core.jobs import business\n\n"
        "SCOPE = business.open_business_scope(None)\n"
    ),
    "aibos_api/modules/brain/service.py": "SCOPE = business_scope(ENGINE)\n",
    "aibos_api/modules/sources/service.py": (
        "from aibos_api.core.jobs import business\n\n"
        "SCOPE = business.business_scope(ENGINE)\n"
    ),
}


@pytest.mark.parametrize(
    ("name", "source"), PLANTED_BUILDER_USES.items(), ids=PLANTED_BUILDER_USES.keys()
)
def test_a_builder_use_outside_the_two_allowed_files_is_reported(
    tmp_path: Path, name: str, source: str
) -> None:
    (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / name).write_text(source, encoding="utf-8")
    reported = outside_the_allowed(scope_builder_users([tmp_path]))
    assert reported
    assert all(line.startswith(f"{name}:") for line in reported)


def test_the_two_allowed_files_are_not_reported(tmp_path: Path) -> None:
    for name in ALLOWED:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(
            "from x import open_business_scope\nSCOPE = business_scope(E)\n",
            encoding="utf-8",
        )
    assert outside_the_allowed(scope_builder_users([tmp_path])) == []
    assert scope_builder_users([tmp_path])  # but they are seen


def test_a_definition_is_not_a_use(tmp_path: Path) -> None:
    (tmp_path / "defs.py").write_text(
        "def business_scope(engine): ...\n"
        "async def open_business_scope(settings): ...\n",
        encoding="utf-8",
    )
    assert scope_builder_users([tmp_path]) == []


def test_only_business_py_and_worker_py_use_the_scope_builders() -> None:
    found = scope_builder_users([API_SRC, WORKERS_SRC])
    assert outside_the_allowed(found) == []
    # Not vacuous: both allowed files really use them.
    assert {line.split(":", 1)[0] for line in found} == set(ALLOWED)


PLANTED_WORKER_IMPORTS = {
    "aibos_workers/jobs/a.py": "import aibos_workers.worker\n",
    "aibos_workers/jobs/b.py": "import aibos_workers.worker as w\n",
    "aibos_workers/jobs/c.py": "from aibos_workers.worker import HANDLERS\n",
    "aibos_workers/jobs/d.py": "from aibos_workers import worker\n",
    "aibos_workers/jobs/e.py": "from .. import worker\n",
    "aibos_workers/jobs/f.py": "from ..worker import HANDLERS\n",
    "aibos_workers/g.py": "from . import worker\n",
    "aibos_workers/h.py": "from .worker import run\n",
    "aibos_workers/__init__.py": "from aibos_workers import worker\n",
    "aibos_workers/jobs/i.py": (
        "import aibos_workers\n\nQ = aibos_workers.worker.ProcrastinateJobQueue\n"
    ),
    "aibos_workers/jobs/j.py": (
        "import aibos_workers.sample\n\nRUN = aibos_workers.worker.run\n"
    ),
}


@pytest.mark.parametrize(
    ("name", "source"),
    PLANTED_WORKER_IMPORTS.items(),
    ids=PLANTED_WORKER_IMPORTS.keys(),
)
def test_a_module_that_imports_the_worker_module_is_reported(
    tmp_path: Path, name: str, source: str
) -> None:
    (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / name).write_text(source, encoding="utf-8")
    assert [line.split(":")[0] for line in worker_importers(tmp_path)] == [name]


def test_the_worker_module_may_be_imported_by_main_only(tmp_path: Path) -> None:
    (tmp_path / "aibos_workers").mkdir()
    (tmp_path / "aibos_workers/__main__.py").write_text(
        "from aibos_workers.worker import main\n", encoding="utf-8"
    )
    (tmp_path / "aibos_workers/sample.py").write_text(
        "from aibos_workers.other import X\n", encoding="utf-8"
    )
    assert worker_importers(tmp_path) == []


def test_no_module_of_aibos_workers_but_main_imports_the_worker_module() -> None:
    assert worker_importers(WORKERS_SRC) == []


# `__main__.py` is one call -------------------------------------------------------

EXPECTED_MAIN_TAIL = (
    "from aibos_workers.worker import main\n"
    "\n"
    "if __name__ == '__main__':\n"
    "    raise SystemExit(main())\n"
)


def thin_entry_problem(source: str) -> str | None:
    """Why `source` is not the one-call entry point, or None when it is."""
    tree = ast.parse(source)
    body = tree.body
    if not (
        body
        and isinstance(body[0], ast.Expr)
        and isinstance(body[0].value, ast.Constant)
        and isinstance(body[0].value.value, str)
    ):
        return "the module must start with its docstring"
    rest = ast.Module(body=body[1:], type_ignores=[])
    if ast.dump(rest) != ast.dump(ast.parse(EXPECTED_MAIN_TAIL)):
        return "the module must be one import of `main` and the `__main__` call"
    return None


def test_main_py_holds_only_a_docstring_the_main_import_and_the_call() -> None:
    path = Path(aibos_workers.__file__).resolve().parent / "__main__.py"
    assert thin_entry_problem(path.read_text(encoding="utf-8")) is None


@pytest.mark.parametrize(
    "extra",
    [
        "from aibos_api.core.db import create_engine\n",
        "import psycopg\n",
        "VALUE = 1\n",
        "def helper() -> None: ...\n",
    ],
)
def test_a_main_py_with_anything_more_is_reported(extra: str) -> None:
    source = '"""Doc."""\n\n' + extra + EXPECTED_MAIN_TAIL
    assert thin_entry_problem(source) is not None


def test_a_main_py_without_a_docstring_or_with_a_changed_call_is_reported() -> None:
    assert thin_entry_problem(EXPECTED_MAIN_TAIL) is not None
    changed = '"""Doc."""\n\n' + EXPECTED_MAIN_TAIL.replace("main()", "main(['x'])")
    assert thin_entry_problem(changed) is not None
