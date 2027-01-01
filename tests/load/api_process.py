"""One copy of the API for `two_copies.py` (T383): the real `create_app()` of the real
process under uvicorn, with its pools, its webhook door, its queue and its spend gate.
Two things are ours: the model is scripted (nothing can read a key or spend), and what
happened is written down, one JSON line each, in `LOAD_LOG`: each model call, and at the
end every wait for a connection of each pool.

`LOAD_PORT` is where it listens, `LOAD_TURN` a turn's model time in seconds, `low,high`.
`LOAD_JOB_ROLE` is the throwaway database's job role, which the webhook door becomes.
`LOAD_LIMITS=memory` counts the per-user limits in the process, as before T383: what
`two_copies writes` compares with."""

import asyncio
import functools
import json
import os
import random
import signal
import time
from typing import Any

import uvicorn
from aibos_api import app as application
from aibos_api.core.rate_limit_fake import MemoryLimits
from aibos_api.modules.llm import (
    Capabilities,
    LLMRequest,
    PlatformSpendGate,
    Usage,
    scripted_reply,
)
from aibos_api.modules.llm.runner import CallRunner
from aibos_api.modules.receptionist import deps
from sqlalchemy.util.queue import AsyncAdaptedQueue

LOG = open(os.environ["LOAD_LOG"], "a", buffering=1, encoding="utf-8")  # noqa: SIM115
LOW, HIGH = (float(part) for part in os.environ["LOAD_TURN"].split(","))
REPLY = {"outcome": "clarify", "text": "במה אפשר לעזור?", "choices": [], "facts": []}

gates: list[PlatformSpendGate] = []
waits: dict[str, list[float]] = {}


def note(event: str, **fields: Any) -> None:
    LOG.write(json.dumps({"at": time.time(), "event": event, **fields}) + "\n")


class ScriptedModel:
    provider = "scripted"
    capabilities = Capabilities(
        structured_output=True, tools=True, cache_hints=True, streaming=False
    )

    async def send(self, request: LLMRequest, model: str) -> Any:
        fields = {"business": str(request.business_id), "contact": ""}
        note("start", **fields)
        try:
            await asyncio.sleep(random.uniform(LOW, HIGH))
        finally:
            note("end", **fields)
        return scripted_reply(
            json.dumps(REPLY, ensure_ascii=False),
            usage=Usage(input_tokens=1000, output_tokens=100),
        )


def port(llm_settings: object, *, platform: PlatformSpendGate) -> CallRunner:
    gates.append(platform)
    return CallRunner(
        ScriptedModel(), default_model="claude-haiku-5-5", platform=platform, sinks=()
    )


def time_the_pools(app: Any) -> None:
    """Every time a connection is taken from a pool, and how long it waited for one
    when all were in use (opening a new one is not a wait)."""
    real = AsyncAdaptedQueue.get

    def engines() -> dict[str, Any]:
        door = app.state.webhook_door
        return {
            "database": app.state.engine,
            "gate": gates[0].reader._factory.kw["bind"],  # type: ignore[attr-defined]
            "webhook": door._factory.kw["bind"],
        }

    def get(self: Any, block: bool = True, timeout: float | None = None) -> Any:
        whose = next(
            n for n, e in engines().items() if e.sync_engine.pool._pool is self
        )
        began = time.perf_counter()
        try:
            return real(self, block, timeout)
        finally:
            waited = (time.perf_counter() - began) * 1000
            waits.setdefault(whose, []).append(waited if block else 0.0)

    AsyncAdaptedQueue.get = get  # type: ignore[method-assign]


def main() -> None:
    deps.build_claude_port = port  # type: ignore[assignment]
    application.DatabaseDoor = functools.partial(  # type: ignore[assignment,misc]
        application.DatabaseDoor, job_role=os.environ["LOAD_JOB_ROLE"]
    )
    memory = os.environ.get("LOAD_LIMITS") == "memory"
    app = application.create_app(
        limits=MemoryLimits(time.monotonic) if memory else None
    )
    time_the_pools(app)
    # uvicorn raises the signal again once it has stopped: ours lets the end be written.
    signal.signal(signal.SIGTERM, lambda *_: None)
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=int(os.environ["LOAD_PORT"]),
        log_level="warning",
        access_log=False,
        timeout_keep_alive=60,  # a client stays on its copy while it pauses
        timeout_graceful_shutdown=2,
    )
    for whose, found in waits.items():
        note("pool", whose=whose, waits=found)


if __name__ == "__main__":
    main()
