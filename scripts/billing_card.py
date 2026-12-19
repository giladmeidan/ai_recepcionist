"""`make billing-card` (T457, ADR-041): put a demo card on the demo salon. LOCAL ONLY.

    make billing-card ARGS='--card approve'
    make billing-card ARGS='--card decline'

The card is the stand-in for the provider's hosted page (the only way a card is added in
T457). Its outcome decides what the demo gateway does with the next charge: `approve`,
`decline`, `insufficient` (no funds), `timeout-after` (charged, the answer lost),
`timeout-before` (no answer, nothing charged), `late` (charged, not visible at the
first look). Saving a card replaces the one on file and makes the salon's collection
due at once, so the worker's next tick charges the unpaid statement (make start runs
the worker with the demo gateway, `PAYMENTS_DEMO=1`).

The token is sealed with the machine's `CONNECTION_CREDENTIALS_KEY` (`make up` makes it
once): without it nothing is written and the script says so. It refuses, before anything
is sent or written, unless the stack is this computer's (`demo_salon.refusal`). One
audit event is written (the provider and whether a card was replaced: never the token).
"""

from __future__ import annotations

import argparse
import asyncio
import importlib
import sys
from collections.abc import Sequence
from typing import Any

import httpx
from aibos_api.core.credentials import CredentialKeyring
from aibos_api.core.db import create_engine, create_session_factory
from aibos_api.core.jobs.business import JOB_ROLE, business_scope
from aibos_api.core.settings import Settings, load_settings
from aibos_api.modules.billing.demo_payments import (
    CARD_OUTCOMES,
    DemoPayments,
    demo_card,
)
from aibos_api.modules.billing.payment_methods import save_card
from pydantic import ValidationError

demo_salon: Any = importlib.import_module("demo_salon")

NOT_CONFIGURED = (
    "This computer has no CONNECTION_CREDENTIALS_KEY, so a card cannot be kept. "
    "Run:  make up   (it makes one) and try again. Nothing was written."
)
NO_SUBSCRIPTION = "The demo salon has no subscription yet. Run:  make demo-salon"


def parser() -> argparse.ArgumentParser:
    made = argparse.ArgumentParser(prog="billing_card")
    made.add_argument(
        "--card",
        required=True,
        choices=CARD_OUTCOMES,
        help="what the demo gateway does with the next charge on this card",
    )
    return made


async def run(
    settings: Settings,
    transport: httpx.AsyncBaseTransport | None,
    term: Any,
    *,
    outcome: str,
    keyring: CredentialKeyring,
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
        info = await DemoPayments().complete_card_setup(demo_card(outcome))
        async with business_scope(jobs_engine, job_role=JOB_ROLE)(
            business.id
        ) as session:
            card = await save_card(session, business.id, info, "demo", keyring)
    finally:
        await engine.dispose()
        await jobs_engine.dispose()
    term.say(
        f"Saved the demo card **** {card.last_four} ({outcome}) on the demo salon. "
        "It replaces any card on file."
    )
    term.say(
        "The worker's next tick tries the unpaid statement on it (make start runs the "
        "worker with the demo gateway). To see the result:  make billing-collect"
    )


def main(
    argv: Sequence[str] | None = None,
    *,
    settings: Settings | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> int:
    """0 when the card was saved, 1 when something must be done first, 2 when the stack
    is not local. Argument mistakes exit 2 (argparse)."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = parser().parse_args(argv)
    term = demo_salon.Terminal()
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
    keyring = CredentialKeyring.from_setting(settings.connection_credentials_key)
    if not keyring.configured:
        term.say(NOT_CONFIGURED)
        return 1
    try:
        asyncio.run(run(settings, transport, term, outcome=args.card, keyring=keyring))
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
