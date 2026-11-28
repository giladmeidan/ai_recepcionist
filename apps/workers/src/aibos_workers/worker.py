"""The worker runner: the job table and `run` (ADR-001, ADR-016).

This calls code from `aibos_api` and holds no business logic. The runnable process
(`python -m aibos_workers`, startup checks, shutdown) is T019's.
"""

from typing import Any

from aibos_api.core.jobs.port import Binding, BusinessScope, JobDefinition
from aibos_api.core.jobs.procrastinate_adapter import ProcrastinateJobQueue

from aibos_workers.sample import PING, handle_ping

# Each later job adds its binding here; the queues key the table by definition name.
HANDLERS: tuple[Binding[Any], ...] = (Binding(PING, handle_ping),)
DEFINITIONS: tuple[JobDefinition[Any], ...] = tuple(b.definition for b in HANDLERS)


async def run(
    queue: ProcrastinateJobQueue,
    *,
    scope: BusinessScope,
    wait: bool = True,
) -> None:
    """Run the jobs in `HANDLERS`; `wait=False` returns once the queue is drained.

    `scope` has no default: each handler runs on the session the scope yields, in a
    transaction that carries the job's business. The process passes
    `business_scope(create_engine(settings))` (T034).
    """
    await queue.run_worker(HANDLERS, scope, wait=wait)
