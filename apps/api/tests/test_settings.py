from collections.abc import Callable
from pathlib import Path

import pytest
from aibos_api.app import create_app
from aibos_api.core.settings import ENV_FILE, Settings, load_settings
from fastapi.testclient import TestClient
from pydantic import ValidationError


def test_settings_default_env_file_is_repo_root_dotenv() -> None:
    assert ENV_FILE.name == ".env"
    assert (ENV_FILE.parent / ".env.example").is_file()
    assert (ENV_FILE.parent / "pyproject.toml").is_file()


def test_settings_defaults_without_any_file() -> None:
    settings = load_settings(env_file=None)
    assert settings.app_env == "local"
    assert settings.log_level == "INFO"


def test_settings_value_is_read_from_env_file(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("APP_ENV=staging\nLOG_LEVEL=ERROR\n")
    settings = load_settings(env_file=env_file)
    assert settings.app_env == "staging"
    assert settings.log_level == "ERROR"


def test_settings_environment_overrides_env_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("LOG_LEVEL=ERROR\n")
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    assert load_settings(env_file=env_file).log_level == "DEBUG"


def test_settings_ignore_keys_that_belong_to_other_apps(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "ANTHROPIC_API_KEY=k-sentinel\n"
        "SUPABASE_SECRET_KEY=s-sentinel\n"
        "GOOGLE_OAUTH_CLIENT_ID=g-sentinel\n"
        "LOG_LEVEL=WARNING\n"
    )
    settings = load_settings(env_file=env_file)
    assert settings.log_level == "WARNING"
    assert set(settings.model_dump()) == {"app_env", "log_level"}
    assert "sentinel" not in repr(settings)


def test_settings_reject_an_unknown_log_level() -> None:
    with pytest.raises(ValidationError, match="log_level"):
        Settings(log_level="CHATTY")  # type: ignore[arg-type]


def test_settings_log_level_warning_suppresses_info_access_lines(
    logged: Callable[[], list[dict[str, object]]],
) -> None:
    client = TestClient(create_app(Settings(log_level="WARNING")))
    assert client.get("/health").status_code == 200
    assert logged() == []


def test_settings_log_level_info_writes_one_json_access_line(
    logged: Callable[[], list[dict[str, object]]],
) -> None:
    client = TestClient(create_app(Settings(log_level="INFO")))
    client.get("/health")
    assert [x["logger"] for x in logged()] == ["aibos_api.access"]
