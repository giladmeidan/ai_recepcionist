"""Settings read from the single repo-root `.env`; real environment variables win."""

from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

# core/ -> aibos_api/ -> src/ -> api/ -> apps/ -> repo root. Computed from this file so
# it works from any working directory; test_settings.py fails loudly if the file moves.
ENV_FILE = Path(__file__).resolve().parents[5] / ".env"

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR"]


class Settings(BaseSettings):
    """Only what the API uses. The root `.env` also holds keys for other apps; they are
    ignored on purpose (`extra="ignore"`) and never declared here."""

    # No env_file here: `load_settings` passes it, so `Settings()` is hermetic in tests.
    model_config = SettingsConfigDict(extra="ignore")

    app_env: str = "local"
    log_level: LogLevel = "INFO"


def load_settings(env_file: Path | None = ENV_FILE) -> Settings:
    """Load settings from `env_file` (None means no file) plus the environment."""
    return Settings(_env_file=env_file)
