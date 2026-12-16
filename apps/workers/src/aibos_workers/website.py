"""The job `sources.read_website` in the worker (T207, ADR-027): reads an owner's
website into suggestions. This file only binds it: everything that decides is
`aibos_api.modules.sources.website_job`, which the fake fetcher, the fake queue and a
throwaway database test without a process.

The fetch port is the GUARDED adapter, built per attempt by `guarded_fetcher()`, which
has no parameter that widens its rule (`core/fetch.py`). The one exception is the demo:
on a local stack that asked for it, `enable_demo_sites` (at the worker's start)
makes the port a `DemoSiteFetcher` around the guarded one, which answers the
invented `.example` sites from files and hands every other URL, each hop of a
redirect included, to the guarded adapter (`demo_sites.py`, ADR-027 decision 4).
The model port is the process's one (`aibos_workers.extract.process_llm`), shared
with the document job and its budget.
"""

from collections.abc import Callable

from aibos_api.core.fetch import FetchPort, FetchResponse, guarded_fetcher
from aibos_api.core.jobs.port import JobContext
from aibos_api.core.settings import Settings
from aibos_api.modules.sources.jobs import READ_WEBSITE, ReadWebsitePayload
from aibos_api.modules.sources.website_job import read_website_source

from aibos_workers.demo_sites import (
    DemoSiteFetcher,
    check_demo_setting,
    load_demo_sites,
)
from aibos_workers.extract import process_cap, process_llm

__all__ = [
    "READ_WEBSITE",
    "enable_demo_sites",
    "fetcher_factory",
    "handle_read_website",
]

# The table of the demo sites when the process was started with them on; else None.
_demo_pages: dict[str, FetchResponse] | None = None


def enable_demo_sites(settings: Settings) -> None:
    """Called once, before the worker serves. Raises `DemoSitesRefused` (the worker does
    not start) when the setting is on and `APP_ENV` is not explicitly `local`."""
    global _demo_pages
    _demo_pages = load_demo_sites() if check_demo_setting(settings) else None


def fetcher_factory() -> Callable[[], FetchPort]:
    """What a reading builds its port with: the guarded adapter itself, or the demo's
    around a new one."""
    pages = _demo_pages
    if pages is None:
        return guarded_fetcher
    return lambda: DemoSiteFetcher(guarded_fetcher(), pages)


async def handle_read_website(context: JobContext, payload: ReadWebsitePayload) -> None:
    await read_website_source(
        context,
        payload,
        llm=process_llm(),
        fetcher=fetcher_factory(),
        cap=process_cap(),
    )
