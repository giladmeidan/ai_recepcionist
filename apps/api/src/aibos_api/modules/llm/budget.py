"""Prices, call cost and the per-run `Budget` (the hard cost cap).

Cost is computed from the provider's `usage` and a price table in code, in `Decimal`.
Adding a model means adding its row here, and that is also where the owner's yes for a
larger model applies (CLAUDE.md rule 7). Today only `claude-haiku-5-5` has a row; a
request for any other model is refused before anything is sent.

The cap works by reservation. Before a call the budget reserves `max_tokens` times the
model's highest output price PLUS an upper bound on the input
(`bounds.input_token_bound`: the request's UTF-8 bytes, which is more tokens than any
text has, plus a small constant) at the dearest input rate of the tier that bound falls
in, the long-prompt tier included. It refuses the call if spent plus reserved would pass
the limit; after the call it settles to the actual cost (zero for a call that failed).
So the cap holds for any number of calls in flight (review S1): what is reserved plus
what is spent never passes it.
"""

import threading
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Protocol

from aibos_api.modules.llm.bounds import input_token_bound
from aibos_api.modules.llm.errors import BudgetExceeded, UnknownModelPrice
from aibos_api.modules.llm.port import LLMRequest, Usage

_MILLION = Decimal(1_000_000)


@dataclass(frozen=True)
class Rates:
    """US dollars per million tokens."""

    input: Decimal
    cache_write: Decimal  # 5-minute cache write; the adapter never asks for 1 hour
    cache_read: Decimal
    output: Decimal


@dataclass(frozen=True)
class ModelPrice:
    standard: Rates
    # Haiku 5.5 only: a prompt longer than the threshold (cache reads and writes
    # included) is billed at these rates, the whole request.
    long_prompt: Rates | None = None
    long_prompt_over_tokens: int = 100_000

    def rates_for(self, prompt_tokens: int) -> Rates:
        if (
            self.long_prompt is not None
            and prompt_tokens > self.long_prompt_over_tokens
        ):
            return self.long_prompt
        return self.standard

    @property
    def max_output_rate(self) -> Decimal:
        rates = [self.standard.output]
        if self.long_prompt is not None:
            rates.append(self.long_prompt.output)
        return max(rates)


# Source: https://platform.claude.com/docs/en/about-claude/pricing (2026-12-01).
PRICES: dict[str, ModelPrice] = {
    "claude-haiku-5-5": ModelPrice(
        standard=Rates(
            input=Decimal("0.10"),
            cache_write=Decimal("0.125"),
            cache_read=Decimal("0.01"),
            output=Decimal("0.50"),
        ),
        long_prompt=Rates(
            input=Decimal("0.50"),
            cache_write=Decimal("0.625"),
            cache_read=Decimal("0.05"),
            output=Decimal("2.50"),
        ),
    ),
}


# Prices of the larger models, for a comparison run the owner approved (T229, D8).
# They are NOT in `PRICES`: a port refuses Sonnet and Opus (`UnknownModelPrice`) unless
# the one harness that was told to (`scripts/conversation_evals.larger_models_priced`)
# adds them for the length of one run and removes them again. Per million tokens; the
# cache write is the 5-minute rate (1.25x input); no long-prompt tier. Source:
# docs/references/claude-api.md "Cost"
# (https://platform.claude.com/docs/en/about-claude/pricing).
LARGER_MODEL_PRICES: dict[str, ModelPrice] = {
    "claude-sonnet-5-5": ModelPrice(
        standard=Rates(
            input=Decimal(2),
            cache_write=Decimal("2.50"),
            cache_read=Decimal("0.10"),
            output=Decimal(10),
        ),
    ),
    "claude-opus-5-5": ModelPrice(
        standard=Rates(
            input=Decimal(4),
            cache_write=Decimal(5),
            cache_read=Decimal("0.20"),
            output=Decimal(20),
        ),
    ),
}


def price_for(model: str) -> ModelPrice:
    try:
        return PRICES[model]
    except KeyError:
        raise UnknownModelPrice(
            f"no price for model {model!r}; add its row to budget.PRICES "
            "(a larger model needs the owner's yes, CLAUDE.md rule 7)"
        ) from None


def cost_usd(model: str, usage: Usage) -> Decimal:
    """Exact cost of one call from its usage (no rounding)."""
    rates = price_for(model).rates_for(usage.prompt_tokens)
    total = (
        usage.input_tokens * rates.input
        + usage.cache_creation_tokens * rates.cache_write
        + usage.cache_read_tokens * rates.cache_read
        + usage.output_tokens * rates.output
    )
    return total / _MILLION


def reservation_usd(
    model: str, max_tokens: int, input_bound_tokens: int = 0
) -> Decimal:
    """What a call can cost at most: `max_tokens` of output at the highest output rate,
    and `input_bound_tokens` (more than the input can have, `bounds.input_token_bound`)
    at the dearest input rate of the tier that bound falls in. Cache writes cost more
    than plain input, so they set the rate; a prompt over the long-prompt threshold is
    billed whole at the long-prompt rates, so a bound over it reserves at them."""
    price = price_for(model)
    rates = price.rates_for(input_bound_tokens)
    input_rate = max(rates.input, rates.cache_write, rates.cache_read)
    return (max_tokens * price.max_output_rate + input_bound_tokens * input_rate) / (
        _MILLION
    )


def request_reservation_usd(model: str, request: LLMRequest) -> Decimal:
    """The reservation of one request: output and the bound on its input."""
    return reservation_usd(model, request.max_tokens, input_token_bound(request))


@dataclass
class Reservation:
    amount: Decimal
    settled: bool = field(default=False)


class SpendGate(Protocol):
    """What `CallRunner` asks before a call and tells after it: the one place a spend
    cap lives. `acquire` may refuse (`BudgetExceeded`, or `SpendCheckFailed`) and may
    await, but only BEFORE it hands a reservation over: once it returns, the runner
    awaits nothing until the provider call. `release` is told once, after the call's
    `llm_calls` row was written (or its write failed), with what the call cost.

    `opens_turn` False says the call is a later one of a turn already started: a gate
    that stops the whole platform (T323, ADR-039) lets it pass, and still reserves."""

    async def acquire(
        self, amount: Decimal, *, opens_turn: bool = True
    ) -> Reservation: ...

    def release(self, reservation: Reservation, actual: Decimal) -> None: ...


class Budget:
    """The money one SCRIPT RUN may spend (a recording, `make eval`, a test): a lifetime
    total held in memory. The API's and the worker's real processes do not use it; they
    use the platform cap, read from `llm_calls` (`platform_cap.PlatformSpendGate`).
    Safe to share between concurrent calls."""

    def __init__(self, limit_usd: Decimal) -> None:
        if not limit_usd.is_finite() or limit_usd <= 0:
            raise ValueError("a budget limit must be a positive number")
        self._limit = limit_usd
        self._spent = Decimal(0)
        self._reserved = Decimal(0)
        self._lock = threading.Lock()

    @property
    def limit(self) -> Decimal:
        return self._limit

    @property
    def spent(self) -> Decimal:
        return self._spent

    @property
    def reserved(self) -> Decimal:
        return self._reserved

    def reserve(self, amount: Decimal) -> Reservation:
        with self._lock:
            if self._spent + self._reserved + amount > self._limit:
                raise BudgetExceeded(
                    f"run budget of ${self._limit} would be passed "
                    f"(spent ${self._spent}, in flight ${self._reserved}, "
                    f"this call may cost up to ${amount})"
                )
            self._reserved += amount
            return Reservation(amount)

    def settle(self, reservation: Reservation, actual: Decimal) -> None:
        """Replace the reservation with what the call really cost. Idempotent."""
        with self._lock:
            if reservation.settled:
                return
            reservation.settled = True
            self._reserved -= reservation.amount
            self._spent += actual

    async def acquire(self, amount: Decimal, *, opens_turn: bool = True) -> Reservation:
        """`reserve`, as a `SpendGate`. It awaits nothing, so it never yields. A run
        budget is one total, so a later call of a turn is checked like any other."""
        return self.reserve(amount)

    def release(self, reservation: Reservation, actual: Decimal) -> None:
        self.settle(reservation, actual)
