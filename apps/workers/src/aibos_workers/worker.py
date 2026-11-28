"""The worker process: the job table, `run` and `python -m aibos_workers` (ADR-001).

This calls code from `aibos_api` and holds no business logic. It is the one module of
`aibos_workers` that may build the database door (`open_business_scope`) and open the
queue: a static test (`test_entrypoint.py`) keeps every other module away from both.

`main` is what `python -m aibos_workers` runs. It reads settings, checks at startup that
the database is reachable, that its login cannot bypass Row-Level Security and that the
queue is installed (`ProcrastinateJobQueue.preflight`), then runs jobs until the first
SIGINT or SIGTERM (Procrastinate's handlers), waits for the running job up to
`SHUTDOWN_GRACEFUL_TIMEOUT_SECONDS`, and exits 0. Every failure is one JSON line at
ERROR, built from our own fixed text or an exception's class name (never an exception's
text, which can hold a URL), and a non-zero exit code.

Exit codes: 0 stopped or drained, 1 any startup or run failure, 130 interrupted while
starting, 2 a bad flag.
"""

import argparse
import asyncio
import logging
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from aibos_api.core.db import UnsafeDatabaseRole
from aibos_api.core.jobs.business import open_business_scope
from aibos_api.core.jobs.port import Binding, BusinessScope, JobDefinition, JobError
from aibos_api.core.jobs.procrastinate_adapter import (
    DEFAULT_SCHEMA,
    QUEUE_ROLE,
    SHUTDOWN_GRACEFUL_TIMEOUT_SECONDS,
    WORKER_CONCURRENCY,
    ProcrastinateJobQueue,
)
from aibos_api.core.logs import configure_logging
from aibos_api.core.settings import Settings, load_settings
from pydantic import ValidationError

from aibos_workers.sample import PING, PingPayload, handle_ping

__all__ = [
    "DEFINITIONS",
    "DEV_SAMPLE_BUSINESS_ID",
    "HANDLERS",
    "SHUTDOWN_GRACEFUL_TIMEOUT_SECONDS",
    "Options",
    "main",
    "run",
    "run_process",
]

logger = logging.getLogger(__name__)

# Each later job adds its binding here; the queues key the table by definition name.
HANDLERS: tuple[Binding[Any], ...] = (Binding(PING, handle_ping),)
DEFINITIONS: tuple[JobDefinition[Any], ...] = tuple(b.definition for b in HANDLERS)

# The business `--enqueue-sample` enqueues for. The sample job touches no table, so it
# need not be a `businesses` row. Written in the runbook and the README.
DEV_SAMPLE_BUSINESS_ID = UUID("34343434-3434-4343-8343-343434343434")

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_INTERRUPTED = 130  # 128 + SIGINT, a signal that arrived before the worker's own

_SAMPLE_NOTE = "make-worker"
_SAMPLE_ONLY_LOCAL = (
    "--enqueue-sample is for the local stack only: it needs APP_ENV=local."
)


class StartupRefused(JobError):
    """The process was asked for something it will not do. The message is fixed text."""


@dataclass(frozen=True)
class Options:
    """What the command line asks for. There is no flag for the schema, the queue role,
    the handlers or the timeout: production has no test seam."""

    drain: bool = False
    enqueue_sample: bool = False


async def run(
    queue: ProcrastinateJobQueue,
    *,
    scope: BusinessScope,
    wait: bool = True,
    install_signal_handlers: bool = False,
    shutdown_timeout: float = SHUTDOWN_GRACEFUL_TIMEOUT_SECONDS,
) -> None:
    """Run the jobs in `HANDLERS`; `wait=False` returns once the queue is drained.

    `scope` has no default: each handler runs on the session the scope yields, in a
    transaction that carries the job's business. The process gets it from
    `open_business_scope(settings)`.
    """
    await queue.run_worker(
        HANDLERS,
        scope,
        wait=wait,
        install_signal_handlers=install_signal_handlers,
        shutdown_timeout=shutdown_timeout,
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m aibos_workers",
        description="Run the job-queue worker until SIGINT or SIGTERM (Ctrl-C).",
    )
    parser.add_argument(
        "--drain",
        action="store_true",
        help="run what is queued, then exit 0 instead of waiting for more",
    )
    parser.add_argument(
        "--enqueue-sample",
        action="store_true",
        help="first enqueue one sample.ping job (local stack only, APP_ENV=local)",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """`python -m aibos_workers`: parse the flags (a bad one exits 2), run, return the
    exit code."""
    parsed = _parser().parse_args(argv)
    return run_process(
        Options(drain=parsed.drain, enqueue_sample=parsed.enqueue_sample)
    )


def run_process(
    options: Options,
    *,
    schema: str = DEFAULT_SCHEMA,
    queue_role: str = QUEUE_ROLE,
    handlers: Iterable[Binding[Any]] = HANDLERS,
    shutdown_timeout: float = SHUTDOWN_GRACEFUL_TIMEOUT_SECONDS,
) -> int:
    """Settings, logging, the run and the error mapping; returns the exit code.

    The keyword arguments are for test children (a throwaway schema, queue role and
    shutdown bound): `main` passes none of them, so the command line has no such flag.
    """
    configure_logging("INFO")
    try:
        settings = load_settings()
        configure_logging(settings.log_level)
        if options.enqueue_sample and settings.app_env != "local":
            raise StartupRefused(_SAMPLE_ONLY_LOCAL)
        asyncio.run(
            _serve(
                settings,
                options,
                schema=schema,
                queue_role=queue_role,
                handlers=tuple(handlers),
                shutdown_timeout=shutdown_timeout,
            )
        )
    except KeyboardInterrupt:
        logger.warning("interrupted while starting")
        return EXIT_INTERRUPTED
    except ValidationError as error:
        logger.error(_settings_message(error))
        return EXIT_FAILED
    except (JobError, UnsafeDatabaseRole) as error:
        # Our own messages: written to hold no URL, user or password.
        logger.error(str(error))
        return EXIT_FAILED
    except Exception as error:  # noqa: BLE001 - anything else is one line, class only
        # Anything else: its class name only, because its text can hold a URL.
        logger.error(f"the worker failed ({type(error).__name__})")
        return EXIT_FAILED
    return EXIT_OK


def _settings_message(error: ValidationError) -> str:
    """The settings validators' fixed messages, never the value that was rejected."""
    parts = []
    for item in error.errors(include_input=False, include_url=False):
        if item["type"] == "value_error":
            parts.append(str(item["msg"]).removeprefix("Value error, "))
        else:
            name = ".".join(str(part) for part in item["loc"]) or "settings"
            parts.append(f"{name} is invalid.")
    return " ".join(parts) or "the settings are invalid."


async def _serve(
    settings: Settings,
    options: Options,
    *,
    schema: str,
    queue_role: str,
    handlers: tuple[Binding[Any], ...],
    shutdown_timeout: float,
) -> None:
    """The run step: check, open, optionally enqueue the sample, run, close."""
    definitions = [binding.definition for binding in handlers]
    queue = ProcrastinateJobQueue(
        settings, definitions, schema=schema, queue_role=queue_role
    )
    await queue.preflight()
    async with open_business_scope(settings) as scope:
        try:
            if options.enqueue_sample:
                async with scope(DEV_SAMPLE_BUSINESS_ID) as session:
                    await queue.enqueue(
                        session,
                        PING,
                        business_id=DEV_SAMPLE_BUSINESS_ID,
                        payload=PingPayload(note=_SAMPLE_NOTE),
                    )
            await queue.open()
            logger.info(
                "worker started",
                extra={
                    "fields": {
                        "schema": schema,
                        "jobs": sorted(d.name for d in definitions),
                        "mode": "drain" if options.drain else "serve",
                        "concurrency": WORKER_CONCURRENCY,
                        "shutdown_timeout_seconds": shutdown_timeout,
                    }
                },
            )
            await queue.run_worker(
                handlers,
                scope,
                wait=not options.drain,
                install_signal_handlers=True,
                shutdown_timeout=shutdown_timeout,
            )
            logger.info("worker stopped")
        finally:
            await queue.close()
