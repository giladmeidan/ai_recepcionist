"""Settings read from the single repo-root `.env`; real environment variables win."""

import ipaddress
import re
from pathlib import Path
from types import EllipsisType
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError

# core/ -> aibos_api/ -> src/ -> api/ -> apps/ -> repo root. Computed from this file so
# it works from any working directory; test_settings.py fails loudly if the file moves.
ENV_FILE = Path(__file__).resolve().parents[5] / ".env"

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR"]

# The engine always uses psycopg 3; `postgresql://` is only a spelling of it (we do not
# rely on SQLAlchemy's default driver).
ENGINE_DRIVER = "postgresql+psycopg"
_ACCEPTED_DRIVERS = ("postgresql", ENGINE_DRIVER)

# Fixed text: these messages reach the terminal, so they never contain the value.
_HOSTNAME = re.compile(r"[A-Za-z0-9._-]+")
_MISSING = "DATABASE_URL is required. Run make up to start the local database."
_MALFORMED = "DATABASE_URL is not a valid postgresql:// URL."
_WRONG_SCHEME = (
    "DATABASE_URL must be a postgresql:// URL; only postgresql:// and "
    "postgresql+psycopg:// are accepted."
)


class Settings(BaseSettings):
    """Only what the API uses. The root `.env` also holds keys for other apps; they are
    ignored on purpose (`extra="ignore"`) and never declared here."""

    # No env_file here: `load_settings` passes it, so `Settings()` is hermetic in tests.
    model_config = SettingsConfigDict(extra="ignore", hide_input_in_errors=True)

    app_env: str = "local"
    log_level: LogLevel = "INFO"
    # Required. The empty default exists only so a missing value reaches the validator
    # below and gets our message ("run make up") instead of "Field required".
    database_url: SecretStr = Field(default=SecretStr(""), validate_default=True)

    @field_validator("database_url")
    @classmethod
    def _check_database_url(cls, value: SecretStr) -> SecretStr:
        raw = value.get_secret_value().strip()
        if not raw:
            raise ValueError(_MISSING)
        try:
            url = make_url(raw)
        except (ArgumentError, ValueError):
            raise ValueError(_MALFORMED) from None
        if url.drivername not in _ACCEPTED_DRIVERS:
            raise ValueError(_WRONG_SCHEME)
        if url.host is not None and not _is_host(url.host):
            # An unencoded "@" in the password splits it; the tail becomes the "host".
            raise ValueError(_MALFORMED)
        normalised = url.set(drivername=ENGINE_DRIVER)
        return SecretStr(normalised.render_as_string(hide_password=False))

    @property
    def engine_url(self) -> URL:
        """The database URL as a SQLAlchemy `URL` (its `repr` hides the password)."""
        return make_url(self.database_url.get_secret_value())


def _is_host(value: str) -> bool:
    """A plain hostname or an IP address: nothing a password fragment could pass as."""
    if _HOSTNAME.fullmatch(value):
        return True
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return False
    return True


def load_settings(env_file: Path | EllipsisType | None = ...) -> Settings:
    """Load settings from `env_file` plus the environment.

    The default (`...`) is the repo-root `.env`, looked up when called; `None` means no
    file. Rejected values are never printed in validation errors.
    """
    return Settings(_env_file=ENV_FILE if env_file is ... else env_file)
