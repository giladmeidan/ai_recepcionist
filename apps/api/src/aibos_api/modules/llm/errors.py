"""Typed errors of `LLMPort`.

Every error that can end a call carries the stable `outcome` code that the call record
(`LLMCallRecord.outcome`) and the log line hold. A message is fixed text plus the status
and the provider request id: never a provider error body, a key or any prompt content.
"""

from decimal import Decimal
from typing import ClassVar, Literal

from aibos_api.modules.llm.port import Usage

Outcome = Literal[
    "ok",
    "budget_exceeded",
    "unknown_model_price",
    "refused",
    "truncated",
    "invalid_output",
    "rejected",
    "auth_error",
    "rate_limited",
    "spend_limit",
    "spend_check_failed",
    "overloaded",
    "unavailable",
    "timeout",
    "recording_missing",
    "script_exhausted",
    "internal_error",
    "cancelled",
]


class LLMError(Exception):
    """Base of every error a call can end with. `outcome` is its record code."""

    outcome: ClassVar[Outcome] = "internal_error"

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        provider_request_id: str | None = None,
        retry_after_seconds: float | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.provider_request_id = provider_request_id
        self.retry_after_seconds = retry_after_seconds
        # Set by the runner when the provider did answer (a refusal, a cut-off or an
        # invalid output still used tokens and cost money).
        self.usage: Usage | None = None
        self.cost_usd: Decimal = Decimal(0)


class LLMConfigurationError(Exception):
    """The port cannot be built (a missing key). The message never holds a value."""


class BudgetExceeded(LLMError):
    """The run's budget would be passed; no request was sent."""

    outcome: ClassVar[Outcome] = "budget_exceeded"


class PlatformCapReached(BudgetExceeded):
    """The platform's spend in the window, this process's calls in flight and this call
    would pass `LLM_PLATFORM_DAILY_CAP_USD`; no request was sent (T323, ADR-038). A
    `BudgetExceeded`, so every path that ends a refused call `budget_exhausted` ends
    this one the same way."""


class SpendCheckFailed(LLMError):
    """The platform's spend could not be read, so the cap cannot be checked: the call is
    refused (fail closed) and no request was sent. The message never holds the cause."""

    outcome: ClassVar[Outcome] = "spend_check_failed"


class UnknownModelPrice(LLMError):
    """The model has no row in the price table; no request was sent."""

    outcome: ClassVar[Outcome] = "unknown_model_price"


class ModelRefused(LLMError):
    """`stop_reason` was `refusal`. `category` is the provider's category, if any."""

    outcome: ClassVar[Outcome] = "refused"

    def __init__(
        self,
        message: str,
        *,
        category: str | None = None,
        provider_request_id: str | None = None,
    ) -> None:
        super().__init__(message, provider_request_id=provider_request_id)
        self.category = category


class OutputTruncated(LLMError):
    """`stop_reason` was `max_tokens`: the output is cut off and is never used."""

    outcome: ClassVar[Outcome] = "truncated"


class InvalidOutput(LLMError):
    """The structured output did not validate against the requested model."""

    outcome: ClassVar[Outcome] = "invalid_output"


class RequestRejected(LLMError):
    """The provider refused the request itself (400, 413, other 4xx)."""

    outcome: ClassVar[Outcome] = "rejected"


class AuthenticationFailed(LLMError):
    """401 or 403. The message never holds the key."""

    outcome: ClassVar[Outcome] = "auth_error"


class RateLimited(LLMError):
    """429 that a later retry can fix."""

    outcome: ClassVar[Outcome] = "rate_limited"


class SpendLimitReached(LLMError):
    """The provider account's spend limit is reached; retrying cannot help."""

    outcome: ClassVar[Outcome] = "spend_limit"


class ProviderOverloaded(LLMError):
    """529."""

    outcome: ClassVar[Outcome] = "overloaded"


class ProviderUnavailable(LLMError):
    """5xx, or a connection that failed."""

    outcome: ClassVar[Outcome] = "unavailable"


class ProviderTimeout(LLMError):
    outcome: ClassVar[Outcome] = "timeout"


class RecordingMissing(LLMError):
    """Replay found no recording for the request (names the cassette, not the body)."""

    outcome: ClassVar[Outcome] = "recording_missing"


class ScriptExhausted(LLMError):
    """The scripted fake was called with nothing left in its queue."""

    outcome: ClassVar[Outcome] = "script_exhausted"
