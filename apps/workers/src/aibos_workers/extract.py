"""The job `sources.extract` in the worker (T206, ADR-026): reads an uploaded document
into suggestions. This file only binds it: everything that decides is
`aibos_api.modules.sources.extract`, which the fake queue and a throwaway database test
without a process.

THE FILE STORAGE (T378) is set up at the first file that needs it, with the worker's own
key pair (read and delete), never the API's. A worker with no storage settings starts,
reads the sources whose pages are stored, and fails the others `storage_unavailable`.

ONE CLIENT PER PROCESS, bounded by the platform cap like the API's (T323, ADR-039): no
budget in memory, the platform's spend is read from `llm_calls` before each call. The
Claude port is built at the first job, from the root `.env`; a process with no key has
none, and the job then fails its source with `model_unavailable`, once, with nothing
spent. Each call's `llm_calls` row is written in a side transaction of the job
(`JobContext.side_transaction`), never in the attempt's own.
"""

from aibos_api.core.jobs.port import JobContext
from aibos_api.core.settings import Settings
from aibos_api.core.storage import StoragePort
from aibos_api.core.storage_s3 import s3_storage
from aibos_api.core.storage_settings import load_read_storage_settings
from aibos_api.modules.llm import (
    LLMConfigurationError,
    PlatformSpendGate,
    SinkBinder,
    SpendCap,
    build_claude_port,
    build_platform_gate,
)
from aibos_api.modules.sources.extract import extract_source
from aibos_api.modules.sources.jobs import EXTRACT, ExtractPayload

__all__ = [
    "EXTRACT",
    "configure_llm",
    "handle_extract",
    "process_cap",
    "process_gate",
    "process_storage",
]

_port: list[SinkBinder | None] = []
_gate: list[PlatformSpendGate] = []
_cap: list[SpendCap] = []
_storage: list[StoragePort] = []


def configure_llm(settings: Settings, *, connections: int | None = None) -> None:
    """The process's platform cap, from its settings (`worker.run_process`, once, before
    the first job). Raises `ValueError` naming `LLM_PLATFORM_DAILY_CAP_USD` when the cap
    is not set outside an explicit `APP_ENV=local`: the worker does not start. Also the
    business's cap on reading sources (T323: documents and websites are one path).
    `connections` is the most the gate's own engine may open (T379)."""
    _gate[:] = [build_platform_gate(settings, login="worker", connections=connections)]
    _cap[:] = [
        SpendCap.of(settings.sources_daily_cap_usd, settings.llm_spend_window_seconds)
    ]


def process_gate() -> PlatformSpendGate | None:
    """The process's platform gate; None when nothing configured it."""
    return _gate[0] if _gate else None


def process_cap() -> SpendCap | None:
    """The business's cap on reading sources, as the process was configured; None when
    nothing configured it (then no model is built either: `process_llm` is None)."""
    return _cap[0] if _cap else None


def process_llm() -> SinkBinder | None:
    """The process's port, built once; None when the root `.env` holds no key, or when
    nothing configured the platform cap (no cap, no model: fail closed)."""
    if not _port:
        try:
            if not _gate:
                raise LLMConfigurationError("the platform cap is not configured")
            _port.append(build_claude_port(platform=_gate[0]))
        except LLMConfigurationError:
            _port.append(None)
    return _port[0]


def process_storage() -> StoragePort:
    """The process's side of the file storage, built once. Raises
    `StorageNotConfigured` when a setting is missing or wrong."""
    if not _storage:
        _storage.append(s3_storage(load_read_storage_settings()))
    return _storage[0]


async def handle_extract(context: JobContext, payload: ExtractPayload) -> None:
    await extract_source(
        context,
        payload,
        llm=process_llm(),
        cap=process_cap(),
        storage=process_storage,
    )
