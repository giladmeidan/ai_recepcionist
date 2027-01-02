"""How long old data is kept (T384, ADR-053): one period in days for each kind.

A class of its own, not `core.settings.Settings`: only the clean-up job and
`scripts/retention.py` read it. The numbers turn nothing on: the clean-up deletes only
where the switch in the database is on. The database refuses a period under 30 days as
well, whatever is set here.
"""

from pathlib import Path
from types import EllipsisType

from pydantic import Field, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from aibos_api.core import settings as core_settings

MIN_DAYS = 30
MAX_DAYS = 3650


class RetentionNotConfigured(Exception):
    """A period is not one the clean-up accepts. The message names the setting."""


def _days(default: int) -> int:
    value: int = Field(default, ge=MIN_DAYS, le=MAX_DAYS)
    return value


class RetentionSettings(BaseSettings):
    # No env_file here: the loader passes it, so a direct call is hermetic in tests.
    model_config = SettingsConfigDict(
        extra="ignore", hide_input_in_errors=True, env_prefix="RETENTION_", frozen=True
    )

    # After the last message of a WhatsApp chat; a customer with nothing left goes too.
    chats_days: int = _days(365)
    # After the appointment.
    appointments_days: int = _days(730)
    # Practice chats, simulations and the drafts made for them.
    practice_days: int = _days(90)
    # The uploaded file, after it was read. Its text stays.
    files_days: int = _days(90)
    # Rejected suggestions, and the history of facts that are gone from the Brain.
    suggestions_days: int = _days(365)
    # After a published version was replaced.
    versions_days: int = _days(365)
    # Finished background jobs.
    jobs_days: int = _days(30)

    def days(self) -> dict[str, int]:
        """What the functions of `..._retention.sql` take: days, by kind."""
        return {
            name.removesuffix("_days"): getattr(self, name)
            for name in type(self).model_fields
        }


def load_retention_settings(
    env_file: Path | EllipsisType | None = ...,
) -> RetentionSettings:
    """From the repo-root `.env` (the default) plus the environment; `None`: no file."""
    try:
        # Looked up here, so a test that points the settings elsewhere moves this too.
        path = core_settings.ENV_FILE if env_file is ... else env_file
        return RetentionSettings(_env_file=path)
    except ValidationError as error:
        name = str(error.errors()[0]["loc"][0]).upper()
    name = name if name.startswith("RETENTION_") else f"RETENTION_{name}"
    raise RetentionNotConfigured(
        f"{name} must be a whole number of days from {MIN_DAYS} to {MAX_DAYS}."
    )
