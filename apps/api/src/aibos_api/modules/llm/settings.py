"""`LLMSettings`: what the llm module reads from the root `.env`.

Kept in the module (no change to `core/settings.py`). It reads the same file as the rest
of the API and real environment variables win over it. The key is a `SecretStr`, and
validation errors never print the rejected value.
"""

from decimal import Decimal
from pathlib import Path
from types import EllipsisType

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from aibos_api.core.settings import ENV_FILE

DEFAULT_RUN_BUDGET_USD = Decimal("1.00")

_BAD_BUDGET = (
    "LLM_RUN_BUDGET_USD must be a positive number of US dollars, for example 1.00."
)


class LLMSettings(BaseSettings):
    # No env_file here: `load_llm_settings` passes it, so `LLMSettings()` is hermetic.
    # The root `.env` holds keys for other apps; they are ignored on purpose.
    model_config = SettingsConfigDict(extra="ignore", hide_input_in_errors=True)

    # Optional here; the real adapter refuses to start without it, naming the variable.
    anthropic_api_key: SecretStr | None = None
    llm_default_model: str = Field(default="claude-haiku-5-5", min_length=1)
    llm_run_budget_usd: Decimal = DEFAULT_RUN_BUDGET_USD

    @field_validator("anthropic_api_key")
    @classmethod
    def _blank_key_is_no_key(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and not value.get_secret_value().strip():
            return None
        return value

    @field_validator("llm_run_budget_usd", mode="before")
    @classmethod
    def _blank_budget_is_default(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return DEFAULT_RUN_BUDGET_USD
        return value

    @field_validator("llm_run_budget_usd")
    @classmethod
    def _check_budget(cls, value: Decimal) -> Decimal:
        if not value.is_finite() or value <= 0:
            raise ValueError(_BAD_BUDGET)
        return value


def load_llm_settings(env_file: Path | EllipsisType | None = ...) -> LLMSettings:
    """Load from `env_file` plus the environment (default: the repo-root `.env`)."""
    return LLMSettings(_env_file=ENV_FILE if env_file is ... else env_file)
