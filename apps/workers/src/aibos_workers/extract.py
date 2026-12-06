"""The job `sources.extract` in the worker (T206, ADR-026): reads an uploaded document
into suggestions. This file only binds it: everything that decides is
`aibos_api.modules.sources.extract`, which the fake queue and a throwaway database test
without a process.

ONE CLIENT AND ONE BUDGET PER PROCESS, like the API's (`LLM_RUN_BUDGET_USD`, T105): the
Claude port is built at the first job, from the root `.env`; a process with no key has
none, and the job then fails its source with `model_unavailable`, once, with nothing
spent. Each call's `llm_calls` row is written in a side transaction of the job
(`JobContext.side_transaction`), never in the attempt's own.
"""

from aibos_api.core.jobs.port import JobContext
from aibos_api.modules.llm import LLMConfigurationError, SinkBinder, build_claude_port
from aibos_api.modules.sources.extract import extract_source
from aibos_api.modules.sources.jobs import EXTRACT, ExtractPayload

__all__ = ["EXTRACT", "handle_extract"]

_port: list[SinkBinder | None] = []


def process_llm() -> SinkBinder | None:
    """The process's port, built once; None when the root `.env` holds no key."""
    if not _port:
        try:
            _port.append(build_claude_port())
        except LLMConfigurationError:
            _port.append(None)
    return _port[0]


async def handle_extract(context: JobContext, payload: ExtractPayload) -> None:
    await extract_source(context, payload, llm=process_llm())
