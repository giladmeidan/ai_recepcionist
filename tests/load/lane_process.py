"""One worker process of `worker_lanes.py` (T379): the real `run_process` with the
process's real set-up, handlers, pools and gate. Only three things are ours: the model
is scripted (nothing can read a key or spend), WhatsApp is the fake port, and what
happened is written down, one JSON line each, in `LOAD_LOG`.

It imports nothing of this repository but `aibos_api` and `aibos_workers`, and only what
both the new worker and the one before T379 have: `worker_lanes.py` also runs it on the
older code, with `PYTHONPATH`.

`LOAD_LANE` is `customers` or `background`, or `old` for the worker that knows no lane.
`LOAD_TURN` is a turn's model time in seconds, `low,high`. `LOAD_READING` is the same
for one answer about a part of a file, on a reading's first attempt; a later attempt is
answered at once. `LOAD_GATE` changes the size of the spend gate's pool."""

import asyncio
import json
import os
import random
import re
import time
from collections.abc import Callable
from dataclasses import replace
from typing import Any

import aibos_workers
from aibos_api.core.jobs.port import Binding, JobContext, JobDefinition
from aibos_api.modules.channels.fake import FakeMessaging
from aibos_api.modules.llm import (
    Capabilities,
    LLMRequest,
    PlatformSpendGate,
    Usage,
    scripted_reply,
)
from aibos_api.modules.llm.runner import CallRunner
from aibos_workers import extract, worker
from sqlalchemy.util.queue import AsyncAdaptedQueue

NAME = os.environ["LOAD_NAME"]
LANE = os.environ["LOAD_LANE"]
LOG = open(os.environ["LOAD_LOG"], "a", buffering=1, encoding="utf-8")  # noqa: SIM115


def between(variable: str) -> Callable[[], float]:
    low, high = (float(part) for part in os.environ[variable].split(","))
    return lambda: random.uniform(low, high)


TURN_SECONDS, READING_SECONDS = between("LOAD_TURN"), between("LOAD_READING")


def note(event: str, **fields: Any) -> None:
    LOG.write(
        json.dumps({"at": time.time(), "process": NAME, "event": event, **fields})
        + "\n"
    )


class ScriptedModel:
    """Answers a customer with the number of the last message it was shown, and finds
    nothing in a file."""

    provider = "scripted"
    capabilities = Capabilities(
        structured_output=True, tools=True, cache_hints=True, streaming=False
    )
    first_attempt = True  # of the reading that runs

    async def send(self, request: LLMRequest, model: str) -> Any:
        usage = Usage(input_tokens=1000, output_tokens=100)
        if request.purpose == "document_extract":
            note("part asked")
            if self.first_attempt:
                await asyncio.sleep(READING_SECONDS())
            return scripted_reply('{"facts": []}', usage=usage)
        note("turn asked", business=str(request.business_id))
        content = request.messages[-1].content
        said = (
            content
            if isinstance(content, str)
            else " ".join(getattr(block, "text", "") for block in content)
        )
        last = re.findall(r"הודעה (\d+)", said)[-1]
        await asyncio.sleep(TURN_SECONDS())
        reply = {
            "outcome": "clarify",
            "text": f"קיבלתי את הודעה {last}, תודה.",
            "choices": [],
            "facts": [],
        }
        return scripted_reply(json.dumps(reply, ensure_ascii=False), usage=usage)


def port(*, platform: PlatformSpendGate) -> CallRunner:
    return CallRunner(
        ScriptedModel(), default_model="claude-haiku-5-5", platform=platform, sinks=()
    )


def watched(binding: Binding[Any]) -> Binding[Any]:
    """The handler, and when it started and ended."""
    job: JobDefinition[Any] = binding.definition

    async def run(context: JobContext, payload: Any) -> None:
        if job.name == "sources.extract":
            ScriptedModel.first_attempt = context.attempt == 1
        fields = {
            "job": job.name,
            "id": context.job_id,
            "business": str(context.business_id),
            "contact": str(getattr(payload, "contact_id", "")),
        }
        note("start", **fields)
        try:
            await binding.handler(context, payload)
        finally:
            note("end", **fields)

    return replace(binding, handler=run)


def time_the_pools() -> None:
    """Every wait for a connection of an SQLAlchemy pool whose connections are all in
    use; opening a new one is not a wait."""
    real = AsyncAdaptedQueue.get

    def get(self: Any, block: bool = True, timeout: float | None = None) -> Any:
        gate: Any = extract.process_gate()
        pool = gate.reader._factory.kw["bind"].sync_engine.pool if gate else None
        whose = "gate" if pool is not None and pool._pool is self else "jobs"
        began = time.perf_counter()
        try:
            return real(self, block, timeout)
        finally:
            waited = (time.perf_counter() - began) * 1000
            waits.setdefault(whose, []).append(waited if block else 0.0)

    AsyncAdaptedQueue.get = get  # type: ignore[method-assign]


waits: dict[str, list[float]] = {}


def main() -> int:
    extract.build_claude_port = port  # type: ignore[assignment,attr-defined]
    fake: Any = FakeMessaging(id_prefix=f"wamid.{NAME}")
    worker.simulator_messaging = lambda settings: fake  # type: ignore[attr-defined]
    time_the_pools()
    options: dict[str, Any] = {}
    if LANE != "old":
        from aibos_api.core.jobs.port import Lane
        from aibos_workers import lanes

        options["lane"] = Lane(LANE)
        if size := os.environ.get("LOAD_GATE"):
            lanes.GATE_CONNECTIONS = int(size)
    note("code", path=os.path.dirname(aibos_workers.__file__))
    code = worker.run_process(
        worker.Options(**options),
        queue_role=os.environ["LOAD_QUEUE_ROLE"],
        job_role=os.environ["LOAD_JOB_ROLE"],
        handlers=[watched(binding) for binding in worker.HANDLERS],
    )
    for whose, found in waits.items():
        note("pool", whose=whose, waits=found)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
