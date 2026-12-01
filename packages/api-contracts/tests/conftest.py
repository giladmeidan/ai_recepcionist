"""Fixtures for the contract tests.

`create_app` reconfigures root logging, and these tests run in the same pytest session
as `apps/api/tests`, so every test here leaves the logging state as it found it.
"""

import importlib.util
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType

import pytest

PACKAGE_DIR = Path(__file__).resolve().parents[1]
_LOGGERS = (
    "",
    "uvicorn",
    "uvicorn.error",
    "uvicorn.access",
    "httpx",
    "httpcore",
    "httpx2",
    "httpcore2",
    "anthropic",
)


@contextmanager
def preserved_logging() -> Iterator[None]:
    saved = [
        (log, log.level, list(log.handlers), log.propagate, log.disabled)
        for log in map(logging.getLogger, _LOGGERS)
    ]
    try:
        yield
    finally:
        for log, level, handlers, propagate, disabled in saved:
            log.setLevel(level)
            log.handlers[:] = handlers
            log.propagate = propagate
            log.disabled = disabled


@pytest.fixture(autouse=True)
def restore_logging() -> Iterator[None]:
    with preserved_logging():
        yield


@pytest.fixture(scope="session")
def contracts() -> ModuleType:
    """The entry point script, loaded by path (its folder is not a package)."""
    path = PACKAGE_DIR / "scripts" / "contracts.py"
    spec = importlib.util.spec_from_file_location("contracts_script", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="session")
def baseline(contracts: ModuleType, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Both files, freshly generated from the real app.

    The tests start from this, not from the committed files: they must pass when a
    committed file has drifted, so that `make verify` reaches `contract-check` and fails
    there, with the diff.
    """
    folder = tmp_path_factory.mktemp("baseline")
    # Session fixtures are set up before the function-scoped `restore_logging` saves
    # anything, so the app this builds must not leak its logging changes.
    with preserved_logging():
        contracts.generate(folder)
    return folder


@pytest.fixture
def committed_copy(baseline: Path, tmp_path: Path) -> Path:
    """A temporary copy of `openapi.json` and `src/schema.ts` that a test may damage."""
    copy = tmp_path / "package"
    for name in ("openapi.json", "src/schema.ts"):
        target = copy / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((baseline / name).read_bytes())
    return copy
