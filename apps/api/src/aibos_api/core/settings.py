"""Settings read from the single repo-root `.env`; real environment variables win."""

from pathlib import Path
from types import EllipsisType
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
    model_config = SettingsConfigDict(extra="ignore", hide_input_in_errors=True)

    app_env: str = "local"
    log_level: LogLevel = "INFO"


def load_settings(env_file: Path | EllipsisType | None = ...) -> Settings:
    """Load settings from `env_file` plus the environment.

    The default (`...`) is the repo-root `.env`, looked up when called; `None` means no
    file. Rejected values are never printed in validation errors.
    """
    return Settings(_env_file=ENV_FILE if env_file is ... else env_file)
