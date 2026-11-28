"""The worker runner: the job table and `run` (ADR-001, ADR-016).

This calls code from `aibos_api` and holds no business logic. The runnable process
(`python -m aibos_workers`, startup checks, shutdown) is T019's.
"""

from collections.abc import Mapping
from typing import Any

from aibos_api.core.jobs.port import Binding, BusinessScope, JobDefinition, unscoped
from aibos_api.core.jobs.procrastinate_adapter import ProcrastinateJobQueue

from aibos_workers.sample import PING, handle_ping

# Keyed by job name. Each later job adds its binding here.
HANDLERS: Mapping[str, Binding[Any]] = {PING.name: Binding(PING, handle_ping)}
DEFINITIONS: tuple[JobDefinition[Any], ...] = tuple(
    b.definition for b in HANDLERS.values()
)


async def run(
    queue: ProcrastinateJobQueue,
    *,
    scope: BusinessScope = unscoped,
    wait: bool = True,
) -> None:
    """Run the jobs in `HANDLERS`; `wait=False` returns once the queue is drained.

    The default `unscoped` is a placeholder: it does not apply Row-Level Security.
    """
    await queue.run_worker(HANDLERS, scope, wait=wait)
