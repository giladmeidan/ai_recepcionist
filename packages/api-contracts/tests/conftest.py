"""Fixtures for the contract tests.

`create_app` reconfigures root logging, and these tests run in the same pytest session
as `apps/api/tests`, so every test here leaves the logging state as it found it.
"""

import importlib.util
import logging
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest

PACKAGE_DIR = Path(__file__).resolve().parents[1]
_LOGGERS = ("", "uvicorn", "uvicorn.error", "uvicorn.access", "httpx", "httpcore")


@pytest.fixture(autouse=True)
def restore_logging() -> Iterator[None]:
    saved = [
        (log, log.level, list(log.handlers), log.propagate, log.disabled)
        for log in map(logging.getLogger, _LOGGERS)
    ]
    yield
    for log, level, handlers, propagate, disabled in saved:
        log.setLevel(level)
        log.handlers[:] = handlers
        log.propagate = propagate
        log.disabled = disabled


@pytest.fixture(scope="session")
def contracts() -> ModuleType:
    """The entry point script, loaded by path (its folder is not a package)."""
    path = PACKAGE_DIR / "scripts" / "contracts.py"
    spec = importlib.util.spec_from_file_location("contracts_script", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def committed_copy(tmp_path: Path) -> Path:
    """A temporary copy of the committed `openapi.json` and `src/schema.ts`."""
    copy = tmp_path / "package"
    for name in ("openapi.json", "src/schema.ts"):
        target = copy / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((PACKAGE_DIR / name).read_bytes())
    return copy
