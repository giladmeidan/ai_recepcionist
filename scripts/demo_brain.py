"""`make demo-brain` (T212): the empty start of the Phase 2 demo.

    uv run --locked --all-packages python scripts/demo_brain.py
    uv run --locked --all-packages python scripts/demo_brain.py --fresh
    (the second is `make demo-brain FRESH=1`)

The Phase 2 demo (`docs/runbooks/demo-phase-2.md`) takes a NEW salon from an interview
to a published receptionist, so its clock must start on an empty businesses list. This
command makes that start, with an account of its own (`demo-brain@example.com`, a local
test password, below) so the owner's Phase 1 salon (`make demo`) is never in the way and
is never touched.

  - No account: it makes one (a sign-up on the local stack) and prints how to start.
  - An account with no business: it only prints.
  - An account with a business: it WRITES NOTHING, says how to start over, and exits 1
    (the demo cannot start from an empty list).
  - `--fresh` (`make demo-brain FRESH=1`): removes this one account and its businesses,
    then makes the account again. The removal is the evals' own path (`run_evals.
    remove_accounts`: `docker exec` psql on the local database container, the one
    place that can delete a business), scoped by the exact email below. Any other
    account, the Phase 1 demo's included, is left as it is.

LOCAL ONLY, the same way as `make demo-salon`: `demo_salon.refusal` is the first thing
that runs (APP_ENV, the Auth and database addresses, no variable that could move the
connection), then, for `--fresh`, the check that Docker is this computer's (a socket),
then the tables check. Nothing is sent and nothing is removed before they pass.

The receptionist's key is never read here but for one question: is it set (yes or no).
Its value is never kept or printed.
"""

import argparse
import asyncio
import importlib
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import httpx
from aibos_api.core.db import create_engine, create_session_factory
from aibos_api.core.errors import AppError
from aibos_api.core.settings import Settings, load_settings
from aibos_api.modules.identity.businesses import list_businesses
from aibos_api.modules.identity.service import UserContext, user_session_scope
from pydantic import ValidationError

demo_salon: Any = importlib.import_module("demo_salon")

REPO_ROOT = Path(__file__).resolve().parents[1]

# The demo's account. A TEST VALUE for the local stack only, like the Phase 1 demo's:
# the one place the password is written, never used anywhere but a local stack.
DEMO_EMAIL = "demo-brain@example.com"
DEMO_PASSWORD = "demo-brain-local-only"
SITE_ADDRESS = "dana-salon.example"
PRICE_LIST = REPO_ROOT / "packages/eval-datasets/samples/dana-price-list.txt"
RUNBOOK = "docs/runbooks/demo-phase-2.md"
START_OVER = "make demo-brain FRESH=1"


def remove_account() -> None:
    """Remove this demo's account and its businesses, and no other. The evals' own
    removal (businesses first, then the user; the rest cascades), with the exact email
    as the only condition. Local Docker only (checked by the caller)."""
    run_evals: Any = importlib.import_module("run_evals")
    try:
        run_evals.remove_accounts(DEMO_EMAIL)
    except (OSError, subprocess.SubprocessError, run_evals.EvalError):
        raise demo_salon.DemoError(
            "Could not remove the demo-brain account. Is Docker running? "
            "(make up starts it.) Nothing else was changed."
        ) from None


def docker_refusal() -> str | None:
    """Why the removal must not run: Docker is not this computer's."""
    run_evals: Any = importlib.import_module("run_evals")
    reason: str | None = run_evals.docker_refusal(run_evals.environment())
    return reason


async def businesses_of(factory: Any, user: UserContext) -> int:
    async with user_session_scope(factory, user) as session:
        return len(await list_businesses(session))


async def command_brain(
    settings: Settings,
    transport: httpx.AsyncBaseTransport | None,
    term: Any,
    *,
    fresh: bool,
    remove: Callable[[], None],
) -> bool:
    """True when the account is ready (it has no business); False when it has one."""
    engine = create_engine(settings)
    try:
        factory = create_session_factory(engine)
        term.say("Checking the local database ...")
        await demo_salon.check_database(factory)
        if fresh:
            term.say(
                "Starting over: removing the demo-brain account and its salons ..."
            )
            await asyncio.to_thread(remove)
        term.say("Signing in as the demo-brain account ...")
        made = False
        try:
            user = await demo_salon.demo_user(
                settings,
                transport,
                may_sign_up=False,
                email=DEMO_EMAIL,
                password=DEMO_PASSWORD,
            )
        except demo_salon.NoAccount:
            term.say("There is no account yet: making it ...")
            user = await demo_salon.demo_user(
                settings,
                transport,
                may_sign_up=True,
                email=DEMO_EMAIL,
                password=DEMO_PASSWORD,
            )
            made = True
        count = await businesses_of(factory, user)
    finally:
        await engine.dispose()
    term.say()
    if count:
        term.say(
            f"This account already has {count} business(es), so nothing was written."
        )
        term.say(f"To start over from an empty list, run:  {START_OVER}")
        term.say(
            "  (it removes this demo account and its businesses; no other account)"
        )
    elif made:
        term.say("Done. The demo-brain account is made and has no business yet.")
    else:
        term.say("The demo-brain account is there and has no business. Nothing to do.")
    term.say()
    show_start(term)
    return not count  # a business: the demo cannot start from an empty list (exit 1)


def show_start(term: Any) -> None:
    term.say("SIGN IN (local only)")
    term.say("-" * 56)
    term.say(f"  Address:   {demo_salon.WEB_ADDRESS}   (start it with:  make start)")
    term.say(f"  Email:     {DEMO_EMAIL}")
    term.say(f"  Password:  {DEMO_PASSWORD}")
    term.say()
    term.say("WHAT YOU WILL TYPE AND UPLOAD")
    term.say("-" * 56)
    term.say(
        f"  Website address:  {SITE_ADDRESS}   (an invented site, read with no network)"
    )
    term.say(f"  Price list file:  {PRICE_LIST}")
    term.say()
    term.say("THE KEY")
    term.say("-" * 56)
    if demo_salon.anthropic_key_is_set():
        term.say(
            "  ANTHROPIC_API_KEY is set. The interview and the readings cost a little."
        )
    else:
        term.say("  ANTHROPIC_API_KEY is NOT set, so the setup agent cannot answer.")
        term.say(
            "  Add the line  ANTHROPIC_API_KEY=...  to the .env file in this folder,"
        )
        term.say("  then start the app (it reads .env when it starts).")
    term.say()
    term.say("NEXT")
    term.say("-" * 56)
    term.say("  1. make start      (keep it open; Ctrl-C stops it)")
    term.say(f"  2. Follow the guide: {RUNBOOK}")


def main(
    argv: Sequence[str] | None = None,
    *,
    settings: Settings | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    remove: Callable[[], None] = remove_account,
    docker_check: Callable[[], str | None] = docker_refusal,
) -> int:
    """0 on success, 1 when the owner has something to do first, 2 when refused."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="demo_brain")
    parser.add_argument(
        "--fresh", action="store_true", help="remove the demo-brain account first"
    )
    args = parser.parse_args(argv)
    term = demo_salon.Terminal()
    try:
        settings = settings or load_settings()
    except ValidationError:
        term.say(demo_salon.STACK_DOWN)
        return 1
    # First, before a key is read, an address is opened or a byte is sent.
    reason = demo_salon.refusal(settings)
    if reason is None and args.fresh:
        reason = docker_check()
    if reason is not None:
        term.say("Stopped: the demo only runs on your own computer's local stack.")
        term.say(f"  {reason}")
        term.say("Nothing was done.")
        return 2
    try:
        ready = asyncio.run(
            command_brain(settings, transport, term, fresh=args.fresh, remove=remove)
        )
    except demo_salon.DemoError as problem:
        term.say()
        term.say(str(problem))
        return 1
    except KeyboardInterrupt:
        term.say()
        term.say("Stopped. You can safely run the same command again.")
        return 1
    except AppError as error:
        term.say(f"\nThe app refused this ({error.code.value}).")
        return 1
    except Exception as error:  # noqa: BLE001 - the last net: plain words, no trace
        term.say(f"\nSomething unexpected went wrong ({type(error).__name__}). ")
        term.say("Run it again; if it repeats, tell the developer.")
        return 1
    return 0 if ready else 1


if __name__ == "__main__":
    sys.exit(main())
