"""The worker's side of the WhatsApp simulator (T315 step 5): the process refuses to
start with the flag on and no explicit `APP_ENV=local` (criterion 12), and it starts
with the simulator's messaging adapter only when the flag is on. The adapter itself and
the window are `apps/api/tests/test_whatsapp_sim.py`."""

import logging
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from aibos_api.core.settings import Settings, load_settings
from aibos_api.modules.channels import SimulatorMessaging
from aibos_api.modules.integrations.calendars import same_calendar_for_all
from aibos_workers import worker
from pydantic import SecretStr

ENV = (
    "DATABASE_URL=postgresql://u:pw@127.0.0.1:1/db\n"
    "SUPABASE_URL=http://127.0.0.1:54321\n"
)


@pytest.fixture
def clean_logging() -> Iterator[None]:
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    yield
    logging.captureWarnings(False)
    root.handlers[:] = handlers
    root.setLevel(level)


@pytest.mark.parametrize("app_env", ["", "APP_ENV=staging\n", "APP_ENV=production\n"])
def test_the_worker_refuses_to_start_with_the_flag_and_no_local_app_env(
    app_env: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    clean_logging: None,
) -> None:
    for name in ("APP_ENV", "WHATSAPP_SIM", "DATABASE_URL", "SUPABASE_URL"):
        monkeypatch.delenv(name, raising=False)
    env = tmp_path / ".env"
    env.write_text(ENV + "WHATSAPP_SIM=1\n" + app_env)
    monkeypatch.setattr(worker, "load_settings", lambda: load_settings(env_file=env))
    assert worker.run_process(worker.Options()) == worker.EXIT_FAILED
    assert "WHATSAPP_SIM is on" in capsys.readouterr().out


@pytest.mark.parametrize("flag", [True, False])
def test_the_worker_starts_with_the_simulators_adapter_only_when_the_flag_is_on(
    flag: bool, monkeypatch: pytest.MonkeyPatch, clean_logging: None
) -> None:
    settings = Settings(
        app_env="local",
        whatsapp_sim=flag,
        whatsapp_app_secret=SecretStr("s"),
        database_url=SecretStr("postgresql://u:pw@127.0.0.1:1/db"),
        worker_database_url=SecretStr("postgresql://w:pw@127.0.0.1:1/db"),
        supabase_url="http://127.0.0.1:54321",
    )
    seen: list[object] = []

    async def nothing(*args: object, **kwargs: object) -> None:
        return None

    def keep(_settings: Settings, *, messaging: object = None) -> Any:
        seen.append(messaging)
        # What `configure` returns, as far as the worker reads it (T331: the calendars).
        return SimpleNamespace(calendars=same_calendar_for_all(None))

    monkeypatch.setattr(worker, "load_settings", lambda: settings)
    monkeypatch.setattr(worker, "_serve", nothing)
    monkeypatch.setattr(worker, "configure", keep)
    assert worker.run_process(worker.Options()) == worker.EXIT_OK
    assert [isinstance(m, SimulatorMessaging) for m in seen] == [flag]
