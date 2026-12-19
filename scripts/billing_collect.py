"""`make billing-collect` (T457, ADR-041): make the demo salon due for collection, and
say what happened to its payment. LOCAL ONLY.

    make billing-collect                 nudge the worker, wait, print the state
    make billing-collect ARGS=--age      first move its charges back ~15 days
    make billing-collect ARGS=--release  release the held statement, then as above

The charge is made by the WORKER's tick (`make start` runs it with the demo gateway,
`PAYMENTS_DEMO=1`, whose outcome comes from the demo card, `make billing-card`): this
script does not charge anything itself, because the demo gateway lives in the worker's
memory. It sets the salon's next collection to now, waits up to 30 seconds for the
tick, and prints each charge of the salon's statements and the subscription's status.

`--age` is how a retry is tried today: the retries are 1, 3, 7 and 14 days apart, so it
moves the salon's charges (and their next tries) 15 days back in the local database, as
`make billing-close` ages the billing. Run it with a declining card four times and the
fifth failure suspends the subscription. `--release` is the operator's release of a
statement held as unusual (usage charges above the plan's own): it writes a control row
and the next tick charges it.

It refuses, before anything is sent or written, unless the stack and Docker are this
computer's (`demo_salon.refusal`, `run_evals.docker_refusal`). Docker is only needed
for `--age`.
"""

from __future__ import annotations

import argparse
import asyncio
import importlib
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from typing import Any

import httpx
from aibos_api.core.db import create_engine, create_session_factory
from aibos_api.core.jobs.business import JOB_ROLE, business_scope
from aibos_api.core.settings import Settings, load_settings
from aibos_api.modules.billing.charges import release_statement
from aibos_api.modules.billing.subscriptions import read_live
from pydantic import ValidationError
from sqlalchemy import text

demo_salon: Any = importlib.import_module("demo_salon")
closer: Any = importlib.import_module("billing_close")

RUNBOOK = "docs/runbooks/billing.md"
WAIT_SECONDS = 30
AGE_DAYS = 15

# Move the salon's charges back, then make it due now. psql fills `:'business'` and
# `:'days'` as quoted literals from `-v` arguments, never inside this text.
AGE_SQL = """\
begin;
with s as (select make_interval(days => (:'days')::int) as d)
update public.billing_charges c set
  retry_at = c.retry_at - s.d,
  settled_at = c.settled_at - s.d,
  next_lookup_at = c.next_lookup_at - s.d
from s where c.business_id = (:'business')::uuid;
update public.billing_subscriptions set next_collect_at = now()
where business_id = (:'business')::uuid and status <> 'canceled';
commit;
"""

_STATE_SQL = text(
    "select s.period_number, s.gross_minor, s.currency, c.attempt, c.status, "
    "c.reason, c.retry_at, c.document_number, c.lookups "
    "from public.billing_statements s left join public.billing_charges c "
    "on c.business_id = s.business_id and c.statement_id = s.id "
    "where s.business_id = :b and s.gross_minor > 0 "
    "order by s.period_number, c.attempt"
)
_NUDGE_SQL = text(
    "update public.billing_subscriptions set next_collect_at = now() "
    "where business_id = :b and status <> 'canceled'"
)


class CollectError(Exception):
    """Something to tell the owner in plain words; nothing was changed by it."""


def describe(rows: Sequence[Sequence[Any]], status: str, term: Any) -> None:
    """Print each statement's charges, one line each, and the subscription's status."""
    last: int | None = None
    for row in rows:
        number, gross, currency, attempt, state, reason, retry, document, lookups = row
        if number != last:
            term.say(
                f"STATEMENT {number}: {closer.money(gross, currency)} "
                "(the amount to charge)"
            )
            last = number
        if attempt is None:
            term.say("  not charged yet (waiting for the worker's tick, or held)")
            continue
        detail = {
            "succeeded": f"PAID, document {document}",
            "failed": f"failed: {reason}"
            + (f", next try {retry:%Y-%m-%d %H:%M} UTC" if retry else ", no more"),
            "pending": "sent to the provider, no answer written yet",
            "unknown": f"the provider has not said yet (looked {lookups} times)",
        }[state]
        term.say(f"  attempt {attempt}: {detail}")
    term.say(f"The subscription is: {status}")


async def snapshot(session: Any, business_id: Any) -> list[tuple[Any, ...]]:
    result = await session.execute(_STATE_SQL, {"b": business_id})
    return [tuple(r) for r in result.all()]


async def command(
    settings: Settings,
    transport: httpx.AsyncBaseTransport | None,
    term: Any,
    *,
    age: bool,
    release: bool,
    run_sql: Callable[[str, Mapping[str, str]], list[str]],
    wait_seconds: float = WAIT_SECONDS,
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
            raise CollectError(demo_salon.NO_SALON)
        scope = business_scope(jobs_engine, job_role=JOB_ROLE)
        async with scope(business.id) as session:
            if await read_live(session, business.id) is None:
                raise CollectError(
                    "The demo salon has no subscription. Run:  make demo-salon"
                )
            before = await snapshot(session, business.id)
        if release:
            held = [r for r in before if r[3] is None]
            if not held:
                term.say("The demo salon has no statement waiting to be released.")
            for number, *_ in held:
                async with scope(business.id) as session:
                    (statement,) = (
                        await session.execute(
                            text(
                                "select id from public.billing_statements where "
                                "business_id = :b and period_number = :n"
                            ),
                            {"b": business.id, "n": number},
                        )
                    ).one()
                    done = await release_statement(session, business.id, statement)
                term.say(
                    f"Released statement {number}."
                    if done
                    else f"Statement {number} was not held."
                )
        if age:
            term.say(f"Moving the salon's charges {AGE_DAYS} days back ...")
            run_sql(AGE_SQL, {"business": str(business.id), "days": str(AGE_DAYS)})
        else:
            async with scope(business.id) as session:
                await session.execute(_NUDGE_SQL, {"b": business.id})
        term.say("Waiting for the worker's tick to collect (make start runs it) ...")
        async with scope(business.id) as session:
            start = await snapshot(session, business.id)
        waited = 0.0
        rows = start
        while waited < wait_seconds:
            await asyncio.sleep(1)
            waited += 1
            async with scope(business.id) as session:
                rows = await snapshot(session, business.id)
            if rows != start:
                await asyncio.sleep(1)
                break
        async with scope(business.id) as session:
            rows = await snapshot(session, business.id)
            live = await read_live(session, business.id)
    finally:
        await engine.dispose()
        await jobs_engine.dispose()
    term.say()
    status = "none" if live is None else live[0].status.value
    describe(rows, status, term)
    if rows == start:
        term.say(
            "Nothing changed. Is the worker running (make start, with the demo "
            "gateway)? Was a card saved (make billing-card)? Is there a statement "
            "(make billing-close)? Is the next try in the future (try --age)?"
        )


def parser() -> argparse.ArgumentParser:
    made = argparse.ArgumentParser(prog="billing_collect")
    made.add_argument(
        "--age",
        action="store_true",
        help="move the charges 15 days back so the next retry is due",
    )
    made.add_argument(
        "--release",
        action="store_true",
        help="release a statement held as unusual",
    )
    return made


def main(
    argv: Sequence[str] | None = None,
    *,
    settings: Settings | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    docker_check: Callable[[], str | None] = closer.docker_refusal,
    run_sql: Callable[[str, Mapping[str, str]], list[str]] = closer.local_psql,
    wait_seconds: float = WAIT_SECONDS,
) -> int:
    """0 when it ran, 1 when something must be done first, 2 when the stack (or Docker,
    for `--age`) is not this computer's."""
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
    why = demo_salon.refusal(settings) or (docker_check() if args.age else None)
    if why is not None:
        term.say("Stopped: this only runs on your own computer's local stack.")
        term.say(f"  {why}")
        term.say("Nothing was changed.")
        return 2
    try:
        asyncio.run(
            command(
                settings,
                transport,
                term,
                age=args.age,
                release=args.release,
                run_sql=run_sql,
                wait_seconds=wait_seconds,
            )
        )
    except (CollectError, demo_salon.DemoError, subprocess.SubprocessError) as problem:
        term.say(str(problem))
        return 1
    except KeyboardInterrupt:
        term.say("Stopped. You can run the same command again.")
        return 1
    except Exception as error:  # noqa: BLE001 - the last net: plain words, no trace
        term.say(f"Something unexpected went wrong ({type(error).__name__}).")
        term.say(f"If it repeats, see {RUNBOOK}.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
