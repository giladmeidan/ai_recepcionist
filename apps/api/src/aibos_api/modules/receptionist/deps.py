"""The model a request may use, and where the process gets it (T105 decision 11).

ONE CLIENT PER PROCESS, BOUNDED BY THE PLATFORM CAP (T323, ADR-039): no budget in
memory; before each call the port reads the platform's spend from `llm_calls`. Only
`create_app()` called with no arguments, the real process (`uvicorn --factory`), builds
the Claude port, from the root `.env`.
An app given settings (every test, every script) gets the `llm` it is handed, or none.
A route that needs the model takes `LLMDep`: with none wired, the answer is 503
`model_unavailable` before anything is stored, and the same when the process has no
key. So no test can spend.
"""

from typing import Annotated

from fastapi import Depends, Request

from aibos_api.core.errors import AppError, ErrorCode
from aibos_api.core.settings import Settings
from aibos_api.modules.llm import (
    LLMConfigurationError,
    LLMSettings,
    SinkBinder,
    build_claude_port,
    build_platform_gate,
)


def process_llm(
    settings: Settings, llm_settings: LLMSettings | None = None
) -> SinkBinder | None:
    """The real process's port, or None when the settings hold no key. `llm_settings`
    is for tests of this function; the process passes none and the root `.env` is read.
    Raises `ValueError` naming `LLM_PLATFORM_DAILY_CAP_USD` when the cap is not set
    outside an explicit `APP_ENV=local`, key or no key: the API does not start."""
    gate = build_platform_gate(
        settings, connections=settings.api_spend_gate_connections
    )
    try:
        return build_claude_port(llm_settings, platform=gate)
    except LLMConfigurationError:  # no key: no model, and routes say 503
        return None


async def get_llm(request: Request) -> SinkBinder:
    llm: SinkBinder | None = getattr(request.app.state, "llm", None)
    if llm is None:
        raise AppError(
            ErrorCode.MODEL_UNAVAILABLE,
            503,
            "The receptionist's model is not available.",
        )
    return llm


LLMDep = Annotated[SinkBinder, Depends(get_llm)]
