"""The job `sources.read_website` in the worker (T207, ADR-027): reads an owner's
website into suggestions. This file only binds it: everything that decides is
`aibos_api.modules.sources.website_job`, which the fake fetcher, the fake queue and a
throwaway database test without a process.

The fetch port is the GUARDED adapter, built per attempt by `guarded_fetcher()`, which
has no parameter that widens its rule (`core/fetch.py`). The model port is the
process's one (`aibos_workers.extract.process_llm`), shared with the document job and
its budget.
"""

from aibos_api.core.fetch import guarded_fetcher
from aibos_api.core.jobs.port import JobContext
from aibos_api.modules.sources.jobs import READ_WEBSITE, ReadWebsitePayload
from aibos_api.modules.sources.website_job import read_website_source

from aibos_workers.extract import process_llm

__all__ = ["READ_WEBSITE", "handle_read_website"]


async def handle_read_website(context: JobContext, payload: ReadWebsitePayload) -> None:
    await read_website_source(
        context, payload, llm=process_llm(), fetcher=guarded_fetcher
    )
