"""`make billing-adjust` (T455, ADR-040): give the demo salon a credit or a percent off
its next statement, as an operator would. LOCAL ONLY.

    make billing-adjust ARGS='--credit-minor 5000 --reason "goodwill"'
    make billing-adjust ARGS='--percent-bp 1000 --reason "launch offer"'

`--credit-minor` is an amount in minor units (5000 is 50.00 shekels) in `--currency`
(default ILS), which must be the currency of the salon's subscription. `--percent-bp` is
basis points (1000 is 10%). The adjustment is PENDING: the next statement the close
writes lists and consumes it, and the owner's preview ("חיוב") shows it at once.

There is no operator screen yet (BEFORE_PILOT). This is the job principal's write, with
no actor, exactly as the close's own carry-forward: the script signs in as the demo
account only to find the salon, and refuses, before anything is sent or written, unless
the stack is this computer's (`demo_salon.refusal`). One audit event is written, with
the kind and the amount, never the reason.
"""

from __future__ import annotations

import argparse
import asyncio
import importlib
import sys
from collections.abc import Sequence
from typing import Any

import httpx
from aibos_api.core.db import create_engine, create_session_factory
from aibos_api.core.jobs.business import JOB_ROLE, business_scope
from aibos_api.core.settings import Settings, load_settings
from aibos_api.modules.billing.adjustments import (
    AdjustmentRefused,
    add_adjustment,
    clean_reason,
)
from pydantic import ValidationError

demo_salon: Any = importlib.import_module("demo_salon")

REFUSED_TEXT = {
    "bad_kind": "Give one of --credit-minor or --percent-bp.",
    "bad_amount": "The amount is not one the billing accepts.",
    "bad_reason": "The reason must be 1 to 200 characters, with no control or "
    "invisible characters.",
    "currency_mismatch": "That currency is not the one of the salon's subscription.",
    "percent_over_100": "The pending percents would add up to more than 100%.",
    "no_subscription": "The demo salon has no subscription yet. Run:  make demo-salon",
}


def money(minor: int, currency: str) -> str:
    whole, cents = divmod(minor, 100)
    return f"{whole}.{cents:02d} {currency}"


def parser() -> argparse.ArgumentParser:
    made = argparse.ArgumentParser(prog="billing_adjust")
    kind = made.add_mutually_exclusive_group(required=True)
    kind.add_argument("--credit-minor", type=int, help="a credit, in minor units")
    kind.add_argument("--percent-bp", type=int, help="a percent off, in basis points")
    made.add_argument("--reason", required=True, help="why (up to 200 characters)")
    made.add_argument("--currency", default="ILS", help="the credit's currency")
    return made


async def run(
    settings: Settings,
    transport: httpx.AsyncBaseTransport | None,
    term: Any,
    *,
    credit_minor: int | None,
    percent_bp: int | None,
    reason: str,
    currency: str,
) -> None:
    demo = demo_salon.load_demo()
    engine = create_engine(settings)
    # T043: the job scope (and the billing lookup) run on the worker's login, never the
    # API's; the demo account's own reads stay on the API engine.
    jobs_engine = demo_salon.worker_engine(settings)
    try:
        factory = create_session_factory(engine)
        await demo_salon.check_database(factory)
        user = await demo_salon.demo_user(settings, transport, may_sign_up=False)
        business = await demo_salon.find_salon(factory, user, demo.business.name)
        if business is None:
            raise demo_salon.DemoError(demo_salon.NO_SALON)
        async with business_scope(jobs_engine, job_role=JOB_ROLE)(
            business.id
        ) as session:
            await add_adjustment(
                session,
                business.id,
                reason=reason,
                credit_minor=credit_minor,
                percent_bp=percent_bp,
                currency=currency,
            )
    finally:
        await engine.dispose()
        await jobs_engine.dispose()
    if credit_minor is not None:
        term.say(f"Added a credit of {money(credit_minor, currency.upper())}.")
    else:
        assert percent_bp is not None
        term.say(f"Added {percent_bp / 100:g}% off.")
    term.say(
        "It is pending: the owner's preview ('חיוב') shows it now, and the next "
        "statement the close writes consumes it."
    )


def main(
    argv: Sequence[str] | None = None,
    *,
    settings: Settings | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> int:
    """0 when it was added, 1 when something must be done first or the billing refused
    it, 2 when the stack is not local. Argument mistakes exit 2 (argparse)."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = parser().parse_args(argv)
    term = demo_salon.Terminal()
    try:
        # The reason is checked before anything is read or sent: a bad one needs no
        # stack.
        reason = clean_reason(args.reason)
    except AdjustmentRefused as refused:
        term.say(REFUSED_TEXT[refused.code])
        return 1
    try:
        settings = settings or load_settings()
    except ValidationError:
        term.say(demo_salon.STACK_DOWN)
        return 1
    why = demo_salon.refusal(settings)
    if why is not None:
        term.say("Stopped: this only runs on your own computer's local stack.")
        term.say(f"  {why}")
        term.say("Nothing was done.")
        return 2
    try:
        asyncio.run(
            run(
                settings,
                transport,
                term,
                credit_minor=args.credit_minor,
                percent_bp=args.percent_bp,
                reason=reason,
                currency=args.currency,
            )
        )
    except AdjustmentRefused as refused:
        term.say(REFUSED_TEXT[refused.code])
        term.say("Nothing was written.")
        return 1
    except demo_salon.DemoError as problem:
        term.say(str(problem))
        return 1
    except KeyboardInterrupt:
        term.say("Stopped. Nothing was written.")
        return 1
    except Exception as error:  # noqa: BLE001 - the last net: plain words, no trace
        term.say(f"Something unexpected went wrong ({type(error).__name__}).")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
