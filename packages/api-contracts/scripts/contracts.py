"""Export the API's OpenAPI document and the TypeScript types generated from it.

    uv run --locked --all-packages python packages/api-contracts/scripts/contracts.py \
generate|check

`generate` writes `openapi.json` and `src/schema.ts` into the package. `check`
generates both into a fresh temporary directory and compares them byte for byte with
the committed files; it never writes into the package. Neither command starts a
server, runs the app's lifespan, opens a socket, or reads the repo `.env` or the
caller's environment.

The command line has no option to swap the app factory or the directory. The
functions take both as parameters so tests can call them in-process with a different
app or directory.
"""

from __future__ import annotations

import argparse
import difflib
import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any
from unittest import mock

if TYPE_CHECKING:  # the aibos_api imports happen inside the fixed environment
    from aibos_api.core.settings import Settings
    from fastapi import FastAPI

PACKAGE_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = PACKAGE_DIR.parents[1]
SPEC_FILE = "openapi.json"
TYPES_FILE = "src/schema.ts"
GENERATED_FILES = (SPEC_FILE, TYPES_FILE)

# Only placeholders, so settings validate without a stack once DATABASE_URL (T014) and
# SUPABASE_URL (T007) are required. No password, and nothing listens on port 1; the app
# built here is never started, so neither address is used.
EXPORT_ENV = {
    "DATABASE_URL": "postgresql://contract-export@127.0.0.1:1/contract_export",
    "SUPABASE_URL": "http://127.0.0.1:1",
}

# The pinned openapi-typescript of this package, run through pnpm. The input and output
# paths are appended as `<in> -o <out>`; they are absolute, because pnpm runs the tool
# inside the package folder.
GENERATOR = (
    "pnpm",
    "--config.verify-deps-before-run=error",
    "--filter",
    "@aibos/api-contracts",
    "exec",
    "openapi-typescript",
)

# What node and pnpm need to run; the caller's NODE_OPTIONS, npm_config_*, FORCE_COLOR
# and the like never reach the generator.
GENERATOR_ENV_KEYS = (
    "PATH",
    "HOME",
    "USER",
    "LOGNAME",
    "SHELL",
    "TMPDIR",
    "LANG",
    "LC_ALL",
    "PNPM_HOME",
    "XDG_CACHE_HOME",
    "XDG_CONFIG_HOME",
    "XDG_DATA_HOME",
    "XDG_STATE_HOME",
)

SETUP_HINT = (
    "Is Node 24 on the PATH and has `make setup` been run since the last merge?"
)

AppFactory = Callable[["Settings"], "FastAPI"]


class ContractError(Exception):
    """Generating the contract failed. Never reported as "in sync"."""


@contextmanager
def fixed_environment() -> Iterator[None]:
    """`os.environ` holds only `EXPORT_ENV` inside; the caller's is restored after."""
    with mock.patch.dict(os.environ, EXPORT_ENV, clear=True):
        yield


def build_app(factory: AppFactory | None = None) -> FastAPI:
    """Build the app in a fixed environment that does not depend on the caller's.

    The `aibos_api` imports, `load_settings(env_file=None)` (so the root `.env` is not
    read) and the factory all run inside `fixed_environment()`. The app's lifespan does
    not run.
    """
    with fixed_environment():
        from aibos_api.app import create_app
        from aibos_api.core.settings import load_settings

        return (factory or create_app)(load_settings(env_file=None))


HTTP_METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")


def check_operation_ids(spec: dict[str, Any]) -> None:
    """Raise `ContractError` when two operations share an `operationId`.

    FastAPI only warns about a duplicate and still builds the spec, but
    `openapi-typescript` keys `operations` by the ID, so one of the two would be lost.
    """
    users: dict[str, list[str]] = {}
    for path, item in spec.get("paths", {}).items():
        for method in HTTP_METHODS:
            operation = item.get(method)
            if operation is not None and "operationId" in operation:
                users.setdefault(operation["operationId"], []).append(
                    f"{method.upper()} {path}"
                )
    duplicates = [
        f"Duplicate operation ID {name!r}: {', '.join(where)}"
        for name, where in users.items()
        if len(where) > 1
    ]
    if duplicates:
        raise ContractError(
            "\n".join(duplicates)
            + "\nRename a handler, give a route one method, or pass operation_id=."
        )


def render_spec(app: FastAPI) -> str:
    """The spec exactly as `app.openapi()` returns it, in a canonical form.

    `app.openapi()` builds the schema lazily, so it runs in the fixed environment too.
    Raises `ContractError` when two operations share an ID.
    """
    with fixed_environment():
        spec = app.openapi()
    check_operation_ids(spec)
    return json.dumps(spec, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def write_text(path: Path, text: str) -> None:
    """UTF-8 with LF line endings, whatever the platform."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def _generator_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if k in GENERATOR_ENV_KEYS}


def _generate_into(
    out_dir: Path, factory: AppFactory | None, generator: Sequence[str]
) -> None:
    spec_path = out_dir / SPEC_FILE
    types_path = out_dir / TYPES_FILE
    write_text(spec_path, render_spec(build_app(factory)))
    types_path.parent.mkdir(parents=True, exist_ok=True)
    command = [*generator, str(spec_path.resolve()), "-o", str(types_path.resolve())]
    try:
        done = subprocess.run(
            command,
            cwd=REPO_ROOT,
            env=_generator_env(),
            capture_output=True,
            text=True,
            check=False,
            timeout=300,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ContractError(f"cannot run {generator[0]}: {exc}. {SETUP_HINT}") from exc
    if done.returncode != 0:
        raise ContractError(
            f"{generator[0]} exited with {done.returncode}:\n"
            f"{done.stdout}{done.stderr}{SETUP_HINT}"
        )
    if not types_path.is_file():
        raise ContractError(f"{generator[0]} wrote no {TYPES_FILE}. {SETUP_HINT}")


def generate(
    out_dir: Path,
    factory: AppFactory | None = None,
    generator: Sequence[str] = GENERATOR,
) -> None:
    """Write `openapi.json` and `src/schema.ts` under `out_dir`, both or neither.

    Both files are generated in a temporary directory first and copied into `out_dir`
    only when both succeeded, so a failure leaves what is there untouched. Raises
    `ContractError` when the generator cannot run or fails.
    """
    with tempfile.TemporaryDirectory(prefix="contracts-") as tmp:
        fresh = Path(tmp)
        _generate_into(fresh, factory, generator)
        contents = {name: (fresh / name).read_bytes() for name in GENERATED_FILES}
    for name, data in contents.items():
        target = out_dir / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


def _label(path: Path) -> str:
    try:
        return path.resolve().relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return str(path)


def _diff(committed: Path, fresh: Path) -> str:
    """A unified diff of the committed file against the fresh one; "" when identical."""
    old = committed.read_bytes()
    new = fresh.read_bytes()
    if old == new:
        return ""
    lines = difflib.unified_diff(
        old.decode("utf-8", errors="replace").splitlines(keepends=True),
        new.decode("utf-8", errors="replace").splitlines(keepends=True),
        fromfile=_label(committed),
        tofile=f"{_label(committed)} (generated from the API)",
    )
    # unified_diff leaves out the line break of a last line that has none, which would
    # run that line into the next one; a missing final newline is itself a difference.
    text = "".join(
        line if line.endswith("\n") else line + "\n\\ no newline\n" for line in lines
    )
    return text or f"{_label(committed)}: bytes differ (line endings or encoding)\n"


def check(
    committed_dir: Path,
    factory: AppFactory | None = None,
    generator: Sequence[str] = GENERATOR,
) -> int:
    """0 when the committed files equal a fresh generation, 1 otherwise.

    Nothing is written into `committed_dir`.
    """
    try:
        with tempfile.TemporaryDirectory(prefix="contract-check-") as tmp:
            fresh_dir = Path(tmp)
            _generate_into(fresh_dir, factory, generator)
            problems: list[str] = []
            for name in GENERATED_FILES:
                committed = committed_dir / name
                if not committed.is_file():
                    problems.append(f"missing: {_label(committed)}\n")
                    continue
                diff = _diff(committed, fresh_dir / name)
                if diff:
                    problems.append(diff)
    except Exception as exc:  # noqa: BLE001 - any failure to generate fails the check
        print(
            f"contract-check: could not generate the contract: {exc}", file=sys.stderr
        )
        return 1
    if problems:
        print("".join(problems), end="")
        print("Contract drift. Run make contracts and commit the result.")
        return 1
    print(f"contract-check: in sync ({', '.join(GENERATED_FILES)})")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate or check the API contract files."
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser(
        "generate", help="write openapi.json and src/schema.ts in the package"
    )
    sub.add_parser(
        "check", help="fail if the committed files are stale; writes nothing"
    )
    args = parser.parse_args(argv)
    if args.command == "check":
        return check(PACKAGE_DIR)
    try:
        generate(PACKAGE_DIR)
    except Exception as exc:  # noqa: BLE001 - report it plainly, exit non-zero
        print(f"contracts: could not generate the contract: {exc}", file=sys.stderr)
        return 1
    print(f"contracts: wrote {', '.join(GENERATED_FILES)} in {_label(PACKAGE_DIR)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
