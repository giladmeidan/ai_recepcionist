"""Which app gets a model (T105 decision 11): only the real process.

`create_app(settings)` has no model unless one is handed in; a route that needs one
answers 503 `model_unavailable` before anything is stored; the real process (no
arguments) builds one client and one budget, and builds nothing when there is no key.
No test here reads the root `.env` or a key: the loaders are replaced.
"""

import re
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path

import pytest
from aibos_api import app as app_module
from aibos_api.app import create_app
from aibos_api.core import turns as runner_module
from aibos_api.core.errors import install_error_handlers
from aibos_api.core.settings import Settings
from aibos_api.modules.llm import LLMSettings, ScriptedLLM, _claude
from aibos_api.modules.llm.runner import CallRunner
from aibos_api.modules.receptionist.deps import LLMDep, process_llm
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

TEST_KEY = SecretStr("sk-ant-test-not-a-real-key")
REPO = Path(__file__).resolve().parents[3]


def test_an_app_given_settings_has_no_model_unless_it_is_handed_one(
    make_settings: Callable[..., Settings],
) -> None:
    assert create_app(make_settings()).state.llm is None
    fake = ScriptedLLM()
    assert create_app(make_settings(), llm=fake).state.llm is fake


def test_the_real_process_builds_one_port_with_the_configured_budget(
    monkeypatch: pytest.MonkeyPatch, make_settings: Callable[..., Settings]
) -> None:
    monkeypatch.setattr(app_module, "load_settings", make_settings)
    monkeypatch.setattr(
        _claude,
        "load_llm_settings",
        lambda: LLMSettings(
            anthropic_api_key=TEST_KEY, llm_run_budget_usd=Decimal("0.25")
        ),
    )
    built = create_app().state.llm
    assert isinstance(built, CallRunner)
    assert built.budget.limit == Decimal("0.25")


def test_the_real_process_without_a_key_has_no_model(
    monkeypatch: pytest.MonkeyPatch, make_settings: Callable[..., Settings]
) -> None:
    monkeypatch.setattr(app_module, "load_settings", make_settings)
    monkeypatch.setattr(
        _claude, "load_llm_settings", lambda: LLMSettings(anthropic_api_key=None)
    )
    assert create_app().state.llm is None
    assert process_llm(LLMSettings(anthropic_api_key=SecretStr("  "))) is None


def test_the_real_process_can_queue_both_source_jobs(
    monkeypatch: pytest.MonkeyPatch, make_settings: Callable[..., Settings]
) -> None:
    """T207: the queue the API enqueues with must know `sources.read_website`, or the
    route answers 500 for every address (a queue refuses a job it does not know)."""
    monkeypatch.setattr(app_module, "load_settings", make_settings)
    monkeypatch.setattr(
        _claude, "load_llm_settings", lambda: LLMSettings(anthropic_api_key=None)
    )
    queue = create_app().state.job_queue
    assert {"sources.extract", "sources.read_website"} <= set(queue._known)


def probe(llm: ScriptedLLM | None) -> TestClient:
    app = FastAPI()
    install_error_handlers(app)
    app.state.llm = llm

    @app.get("/probe")
    async def probe_route(model: LLMDep) -> dict[str, bool]:
        return {"has_model": model is not None}

    return TestClient(app)


def test_a_route_that_needs_the_model_answers_503_when_none_is_wired() -> None:
    answer = probe(None).get("/probe")
    assert answer.status_code == 503
    assert answer.json()["error"]["code"] == "model_unavailable"
    assert probe(ScriptedLLM()).get("/probe").json() == {"has_model": True}


def test_start_sh_gives_uvicorn_time_to_close_streams_before_its_own_kill() -> None:
    """C4: uvicorn waits for open connections before it runs the lifespan shutdown
    (which ends the running turns), and `scripts/start.sh` sends `kill -9` after
    `STOP_SECONDS`. The wait for connections, the runner's grace and a moment to write
    the `interrupted` endings must fit inside that."""
    script = (REPO / "scripts" / "start.sh").read_text()
    wait = re.search(r"--timeout-graceful-shutdown\s+(\d+)", script)
    stop = re.search(r"^STOP_SECONDS=(\d+)", script, re.MULTILINE)
    assert wait is not None, "uvicorn must be started with --timeout-graceful-shutdown"
    assert stop is not None
    assert int(wait.group(1)) + runner_module.SHUTDOWN_GRACE_SECONDS + 2 <= int(
        stop.group(1)
    )
