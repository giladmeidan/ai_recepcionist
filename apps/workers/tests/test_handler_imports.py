"""A handler module reaches the database only through the session it is given (T033).

`JobContext.session` is the one door: a handler that built its own engine or session,
or imported the queue library or the driver, would run outside the business scope.
This walks the modules of `aibos_workers` (all but the top-level `worker.py`, which
wires the queue) and fails on any import or use of the database, queue and identity
machinery, and on every absolute `import *` (a star import hides which names arrive).

What it cannot see, and nobody should read it as covering (ADR-018 Decision 5, the
residual): SQL a handler writes on the session it is given, and dynamic tricks such as
`getattr(module, "create_engine")`, a name assembled from strings, or a reach through
`context.session.bind`. It makes the plain routes visible, nothing more.
"""

import ast
from pathlib import Path

import aibos_workers
import pytest

FORBIDDEN_MODULES = (
    "aibos_api.core.db",
    "aibos_api.core.jobs.business",
    "aibos_api.core.jobs.procrastinate_adapter",
    "aibos_api.modules.identity",  # a handler must not become a user
    "procrastinate",
    "psycopg",
    "psycopg_pool",
    "psycopg2",
    "asyncpg",
    "importlib",
)
FORBIDDEN_NAMES = frozenset(
    {
        "session_scope",
        "create_engine",
        "create_session_factory",
        "get_session",
        "business_scope",
        "open_business_scope",  # T034: only worker.py builds the database door
        "apply_job_business",
        "create_async_engine",
        "async_sessionmaker",
        "sessionmaker",
        "AsyncSession",
        "Session",
        "apply_user_context",
        "user_session_scope",
        "UserContext",
        "__import__",
        # T034: the queue, its connector and the settings loader belong to worker.py.
        "ProcrastinateJobQueue",
        "PsycopgConnector",
        "load_settings",
    }
)
# By path relative to the package root: only the top-level `worker.py` wires the queue.
EXEMPT = frozenset({"worker.py"})


def _dotted(node: ast.AST) -> str | None:
    """`a.b.c` for an attribute chain that starts at a plain name, else None."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        return ".".join([node.id, *reversed(parts)])
    return None


def _is_forbidden_module(name: str) -> bool:
    return any(name == bad or name.startswith(f"{bad}.") for bad in FORBIDDEN_MODULES)


def forbidden_imports(directory: Path, exempt: frozenset[str] = EXEMPT) -> list[str]:
    """`path:line: what` for each forbidden import or use under `directory`."""
    found: list[str] = []
    for path in sorted(directory.rglob("*.py")):
        relative = path.relative_to(directory).as_posix()
        if relative in exempt:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            for what in _violations(node):
                found.append(f"{relative}:{node.lineno}: {what}")  # type: ignore[attr-defined]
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
            if alias.name == "*":
                found.append(f"{base}.* (a star import hides the names)")
            elif alias.name in FORBIDDEN_NAMES:
                found.append(alias.name)
            elif _is_forbidden_module(f"{base}.{alias.name}"):
                found.append(f"{base}.{alias.name}")  # `from aibos_api.core import db`
        return found
    if isinstance(node, ast.Attribute):
        found = [node.attr] if node.attr in FORBIDDEN_NAMES else []
        # `sa.create_async_engine(...)` after `import ... as sa`; and a chain that names
        # a forbidden module or the worker module without an import of its own:
        # `aibos_api.core.jobs.procrastinate_adapter.psycopg` after
        # `import aibos_api.core.jobs`, or `aibos_workers.worker` after
        # `import aibos_workers`.
        chain = _dotted(node)
        if chain in FORBIDDEN_MODULES or chain == "aibos_workers.worker":
            found.append(chain)
        return found
    if isinstance(node, ast.Name) and node.id in FORBIDDEN_NAMES:
        return [node.id]  # a name that arrived by any route, `import *` included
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
    "name_open_business_scope.py": (
        "from aibos_workers.worker import open_business_scope\n"
    ),
    "name_open_business_scope_attribute.py": (
        "import aibos_workers.worker as w\n\nSCOPE = w.open_business_scope\n"
    ),
    "name_async_engine.py": "from sqlalchemy.ext.asyncio import create_async_engine\n",
    "name_sessionmaker.py": "from sqlalchemy.orm import async_sessionmaker as m\n",
    "star_unlisted_module.py": (
        "from sqlalchemy.ext.asyncio import *\nENGINE = create_async_engine('x')\n"
    ),
    "star_sqlalchemy.py": "from sqlalchemy import *\nENGINE = create_engine('x')\n",
    "star_any_module.py": "from anywhere import *\n",
    "bare_name.py": "ENGINE = create_engine('x')\n",
    "sub/worker.py": "import psycopg\n",
    "sub/deeper/worker.py": "from aibos_api.core.db import session_scope\n",
    "identity_module.py": "from aibos_api.modules import identity\n",
    "identity_service.py": "from aibos_api.modules.identity.service import X\n",
    "identity_import_as.py": "import aibos_api.modules.identity.service as svc\n",
    "identity_names.py": "from anywhere import apply_user_context, UserContext\n",
    "identity_user_scope.py": "from anywhere import user_session_scope\n",
    "driver_pool.py": "import psycopg_pool\n",
    "driver_psycopg2.py": "import psycopg2\n",
    "driver_asyncpg.py": "import asyncpg\n",
    "dynamic_importlib.py": "import importlib\n",
    "dynamic_importlib_from.py": "from importlib import import_module\n",
    "dynamic_dunder.py": "DRIVER = __import__('psycopg')\n",
    "sessionmaker_import.py": "from sqlalchemy.orm import sessionmaker\n",
    "async_session_import.py": "from sqlalchemy.ext.asyncio import AsyncSession\n",
    "orm_session_import.py": "from sqlalchemy.orm import Session\n",
    "session_attribute.py": (
        "import sqlalchemy.orm as orm\n\nSESSION = orm.Session(None)\n"
    ),
    "chain_to_the_adapter.py": (
        "import aibos_api.core.jobs\n\n"
        "DRIVER = aibos_api.core.jobs.procrastinate_adapter.psycopg\n"
    ),
    "chain_to_the_worker_module.py": (
        "import aibos_workers\n\nRUN = aibos_workers.worker.run\n"
    ),
    "chain_to_the_queue_class.py": (
        "import aibos_workers\n\nQ = aibos_workers.worker.ProcrastinateJobQueue\n"
    ),
    "name_queue_class.py": "from anywhere import ProcrastinateJobQueue\n",
    "name_connector.py": "from anywhere import PsycopgConnector\n",
    "name_load_settings.py": "from anywhere import load_settings\n",
    "attribute_use.py": (
        "import sqlalchemy.ext.asyncio as sa\n\nENGINE = sa.create_async_engine('x')\n"
    ),
}

CLEAN = (
    "from aibos_api.core.jobs.port import JobContext, JobDefinition\n"
    "from pydantic import BaseModel\n"
    "from sqlalchemy import text\n"
    "\n"
    "\n"
    "async def handle(context: JobContext) -> None:\n"
    "    await context.session.execute(text('select 1'))\n"
)


@pytest.mark.parametrize(("name", "source"), PLANTED.items(), ids=PLANTED.keys())
def test_the_walker_catches_every_import_form(
    tmp_path: Path, name: str, source: str
) -> None:
    (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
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
    assert forbidden_imports(tmp_path) == ["jobs/crawl.py:1: psycopg"]


def test_no_handler_module_of_aibos_workers_reaches_the_database_itself() -> None:
    package = Path(aibos_workers.__file__).resolve().parent
    assert (package / "sample.py").exists() and (package / "worker.py").exists()
    assert forbidden_imports(package) == []
