"""A handler module reaches the database only through the session it is given (T033).

`JobContext.session` is the one door: a handler that built its own engine or session,
or imported the queue library or the driver, would run outside the business scope.
This walks the modules of `aibos_workers` (all but `worker.py`, which wires the queue)
and fails on any import of the database and queue machinery, in every import form.

It cannot see SQL a handler writes on the session it is given (ADR-018 Decision 5, the
residual): it makes the other routes visible, nothing more.
"""

import ast
from pathlib import Path

import aibos_workers
import pytest

FORBIDDEN_MODULES = (
    "aibos_api.core.db",
    "aibos_api.core.jobs.business",
    "aibos_api.core.jobs.procrastinate_adapter",
    "procrastinate",
    "psycopg",
)
FORBIDDEN_NAMES = frozenset(
    {
        "session_scope",
        "create_engine",
        "create_session_factory",
        "get_session",
        "business_scope",
        "apply_job_business",
        "create_async_engine",
        "async_sessionmaker",
    }
)
EXEMPT = frozenset({"worker.py"})


def _is_forbidden_module(name: str) -> bool:
    return any(name == bad or name.startswith(f"{bad}.") for bad in FORBIDDEN_MODULES)


def forbidden_imports(directory: Path, exempt: frozenset[str] = EXEMPT) -> list[str]:
    """`file:line: what` for each forbidden import or use under `directory`."""
    found: list[str] = []
    for path in sorted(directory.rglob("*.py")):
        if path.name in exempt:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            for what in _violations(node):
                found.append(f"{path.name}:{node.lineno}: {what}")  # type: ignore[attr-defined]
    return found


def _violations(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Import):
        return [a.name for a in node.names if _is_forbidden_module(a.name)]
    if isinstance(node, ast.ImportFrom):
        base = node.module or ""
        if node.level:  # a relative import cannot name a forbidden package
            return []
        found = [base] if _is_forbidden_module(base) else []
        for alias in node.names:
            if alias.name in FORBIDDEN_NAMES:
                found.append(alias.name)
            elif _is_forbidden_module(f"{base}.{alias.name}"):
                found.append(f"{base}.{alias.name}")  # `from aibos_api.core import db`
        return found
    if isinstance(node, ast.Attribute) and node.attr in FORBIDDEN_NAMES:
        return [node.attr]  # `sa.create_async_engine(...)` after `import ... as sa`
    return []


PLANTED = {
    "import_driver.py": "import psycopg\n",
    "import_driver_as.py": "import psycopg as pg\n",
    "from_driver.py": "from psycopg.rows import dict_row\n",
    "import_queue_library.py": "import procrastinate\n",
    "from_queue_library.py": "from procrastinate import App\n",
    "import_db.py": "import aibos_api.core.db\n",
    "import_db_as.py": "import aibos_api.core.db as database\n",
    "from_db.py": "from aibos_api.core.db import SessionFactory\n",
    "from_core_import_db.py": "from aibos_api.core import db\n",
    "from_db_star.py": "from aibos_api.core.db import *\n",
    "from_business.py": "from aibos_api.core.jobs import business\n",
    "from_business_names.py": "from aibos_api.core.jobs.business import X\n",
    "from_adapter.py": "from aibos_api.core.jobs.procrastinate_adapter import X\n",
    "name_session_scope.py": "from anywhere import session_scope\n",
    "name_create_engine.py": "from anywhere import create_engine as make\n",
    "name_factory.py": "from anywhere import create_session_factory\n",
    "name_get_session.py": "from anywhere import get_session\n",
    "name_business_scope.py": "from anywhere import business_scope\n",
    "name_apply.py": "from anywhere import apply_job_business\n",
    "name_async_engine.py": "from sqlalchemy.ext.asyncio import create_async_engine\n",
    "name_sessionmaker.py": "from sqlalchemy.orm import async_sessionmaker as m\n",
    "attribute_use.py": (
        "import sqlalchemy.ext.asyncio as sa\n\nENGINE = sa.create_async_engine('x')\n"
    ),
}

CLEAN = (
    "from aibos_api.core.jobs.port import JobContext, JobDefinition\n"
    "from pydantic import BaseModel\n"
    "from sqlalchemy import text\n"
    "from sqlalchemy.ext.asyncio import AsyncSession\n"
)


@pytest.mark.parametrize(("name", "source"), PLANTED.items(), ids=PLANTED.keys())
def test_the_walker_catches_every_import_form(
    tmp_path: Path, name: str, source: str
) -> None:
    (tmp_path / name).write_text(source, encoding="utf-8")
    found = forbidden_imports(tmp_path)
    assert found
    assert all(line.startswith(f"{name}:") for line in found)


def test_the_walker_passes_a_clean_module_and_skips_the_exempt_one(
    tmp_path: Path,
) -> None:
    (tmp_path / "clean.py").write_text(CLEAN, encoding="utf-8")
    (tmp_path / "worker.py").write_text("import psycopg\n", encoding="utf-8")
    assert forbidden_imports(tmp_path) == []


def test_the_walker_reaches_modules_in_subpackages(tmp_path: Path) -> None:
    package = tmp_path / "jobs"
    package.mkdir()
    (package / "crawl.py").write_text("import psycopg\n", encoding="utf-8")
    assert forbidden_imports(tmp_path) == ["crawl.py:1: psycopg"]


def test_no_handler_module_of_aibos_workers_reaches_the_database_itself() -> None:
    package = Path(aibos_workers.__file__).resolve().parent
    assert (package / "sample.py").exists() and (package / "worker.py").exists()
    assert forbidden_imports(package) == []
