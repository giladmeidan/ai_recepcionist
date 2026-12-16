"""The platform's spend cap: no store in memory, one number from the database (T323,
ADR-039, gate G1).

Spend is not remembered by the process. Before each call `PlatformSpendGate` reads what
every business spent on model calls in the rolling window (`LLM_SPEND_WINDOW_SECONDS`),
as ONE number from `private.platform_llm_spend` on the API's own login, and refuses the
call when that sum, plus what THIS process has in flight, plus this call's reservation
would pass `LLM_PLATFORM_DAILY_CAP_USD`. So a restart forgets nothing, the API and the
worker see each other's spend, and one business at its own caps cannot stop another: the
platform cap is the circuit breaker above all of them.

What it can and cannot bound (ADR-039). Each process (the API, the worker; and one more
for every extra API or worker process) holds its own reservations in flight, which the
others cannot see, so the total can pass the cap by at most what the other processes had
in flight when the cap was reached, which assumes one API process and one worker. It
refuses only the call that OPENS a turn (`LLMRequest.opens_turn`): the later calls of a
turn that began pass (still reserved, still counted), so a turn is never cut after its
tool ran. The total can then pass the cap by a turn's rounds times the turns in
flight. A call the SDK retried inside one call (a dropped connection) and a row whose
write failed are spent and not counted, which the cap's margin covers. The cap is a
circuit breaker, not the provider's invoice.

A reservation lives until its call's `llm_calls` row is written (the runner calls
`release` then), so a call that finished is counted in the database or in flight, never
in neither. A call that finishes WHILE the sum is being read may be counted twice (its
row in the sum and its reservation, added back): that errs on the side of refusing.

The sum cannot be read: the call is refused before the provider (`SpendCheckFailed`,
fail closed); never a success, never a hang (the read has its own deadline).
"""

import asyncio
import logging
import threading
from decimal import Decimal
from typing import Protocol

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from aibos_api.core.db import (
    create_engine,
    create_session_factory,
    transaction_deadline,
)
from aibos_api.core.db import session_scope as database_session
from aibos_api.core.settings import Settings
from aibos_api.modules.llm.budget import Reservation
from aibos_api.modules.llm.errors import PlatformCapReached, SpendCheckFailed

logger = logging.getLogger("aibos_api.modules.llm")

# One indexed range sum (`llm_calls_created_at_idx`); the same bound as the webhook's
# one lookup (`channels/door.py`), well inside a turn's own deadline.
READ_DEADLINE_SECONDS = 3.0

_SPEND = text("select private.platform_llm_spend(cast(:window as integer))")


class PlatformSpendReader(Protocol):
    async def spent(self, window_seconds: int) -> Decimal:
        """What every business spent on model calls in the last `window_seconds`. Raises
        when it cannot be read."""
        ...


class DatabasePlatformSpend:
    """The reader on the API's own login: a short session, no role switch, the one
    definer function (`20261216120002_platform_llm_spend.sql`). It owns the engine it is
    given and opens a connection only when it reads."""

    def __init__(self, engine: AsyncEngine) -> None:
        self._factory = create_session_factory(engine)

    async def spent(self, window_seconds: int) -> Decimal:
        async with (
            transaction_deadline(READ_DEADLINE_SECONDS),
            database_session(self._factory) as session,
        ):
            value = (
                await session.execute(_SPEND, {"window": window_seconds})
            ).scalar_one()
        return Decimal(value)


class PlatformSpendGate:
    """The `SpendGate` of a real process. One per process, shared by every copy of its
    port (`CallRunner.with_sinks`), so the reservations in flight are the process's."""

    def __init__(
        self,
        reader: PlatformSpendReader,
        *,
        cap_usd: Decimal,
        window_seconds: int,
    ) -> None:
        if not cap_usd.is_finite() or cap_usd < 0:
            raise ValueError("the platform cap must be zero or a positive number")
        self._reader = reader
        self._cap = cap_usd
        self._window = window_seconds
        self._in_flight = Decimal(0)
        # Everything ever released, only growing: a read that began at `before` adds
        # back what was released since, so a call that ended during the read is not
        # missed.
        self._released = Decimal(0)
        self._lock = threading.Lock()

    @property
    def cap(self) -> Decimal:
        return self._cap

    @property
    def window_seconds(self) -> int:
        return self._window

    @property
    def in_flight(self) -> Decimal:
        return self._in_flight

    async def reached(self) -> bool:
        """Whether the platform's spend plus this process's calls in flight has reached
        the cap, with no reservation made: for a path that asks no model but must know
        (a WhatsApp voice note is answered by a fixed line, or by none, at the cap).
        Raises when the sum cannot be read; the caller chooses what that means."""
        spent = await self._reader.spent(self._window)
        with self._lock:
            return bool(spent + self._in_flight >= self._cap)

    async def acquire(self, amount: Decimal, *, opens_turn: bool = True) -> Reservation:
        if not opens_turn:
            # A later call of a turn that began: it passes (a booking may already be
            # made; the customer must get the answer to it), reads nothing and is still
            # reserved, so other turns' openers see it in flight and its row counts.
            with self._lock:
                self._in_flight += amount
                return Reservation(amount)
        before = self._released
        try:
            spent = await self._reader.spent(self._window)
        except asyncio.CancelledError:
            raise
        except Exception as error:  # noqa: BLE001 - fail closed on anything
            logger.error(
                "the platform's spend could not be read; the call is refused",
                extra={"fields": {"error": type(error).__name__}},
            )
            raise SpendCheckFailed(
                "the platform's spend could not be read, so no call is allowed"
            ) from None
        # No await from here to the return: the check and the reservation are one step.
        with self._lock:
            in_flight = self._in_flight + (self._released - before)
            if spent + in_flight + amount > self._cap:
                raise PlatformCapReached(
                    f"the platform's spend cap of ${self._cap} would be passed "
                    f"(spent ${spent}, in flight ${in_flight}, "
                    f"this call may cost up to ${amount})"
                )
            self._in_flight += amount
            return Reservation(amount)

    def release(self, reservation: Reservation, actual: Decimal) -> None:
        with self._lock:
            if reservation.settled:
                return
            reservation.settled = True
            self._in_flight -= reservation.amount
            self._released += reservation.amount


def build_platform_gate(settings: Settings) -> PlatformSpendGate:
    """The real process's gate, from its settings, on an engine of its own. Raises
    `ValueError` (naming `LLM_PLATFORM_DAILY_CAP_USD`) when the cap is not set outside
    an explicit `APP_ENV=local`: the API and the worker call this at start."""
    cap = settings.platform_cap_usd()
    return PlatformSpendGate(
        DatabasePlatformSpend(create_engine(settings)),
        cap_usd=cap,
        window_seconds=settings.llm_spend_window_seconds,
    )
