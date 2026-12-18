"""`make billing-close` (T455, ADR-040): the period close on the demo salon. LOCAL ONLY.

    make billing-close                 age the salon's billing one cycle, close, print
    it make billing-close ARGS=--no-age   close only what is already due (nothing, if it
    is not)

A period closes after it ends, which takes a month. To try it today, the first form
moves the demo salon's billing ONE CYCLE BACK in the local database (as `/newchat` ages
a chat, through `docker exec psql`): the subscription's anchor and trial end, its items,
the usage ledger's `recorded_at` and the statements already written, and it clears
`next_close_at`. So the period that held today has ended and is due. It then does what
the worker's tick and job do: asks which businesses are due
(`private.billing_due_businesses`, the worker's lookup) and closes the demo salon's
period (`close_period_now`, as its job principal, with the reconciliation), and prints
the statement. Run it twice and the second statement is the period after the first.

An earlier statement keeps its amounts when it is aged; only its dates move (and the day
count, so the table's own check holds). Bookings and WhatsApp messages are not moved.

It refuses, before anything is changed, unless the stack and Docker are this computer's
(`demo_salon.refusal`, `run_evals.docker_refusal`), and when the salon's anchor day is
after the 28th (a month back would land on a different day). `--no-age` writes no
statement unless one is due.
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
from aibos_api.core.db import create_engine, create_session_factory, session_scope
from aibos_api.core.jobs.business import JOB_ROLE, business_scope
from aibos_api.core.settings import Settings, load_settings
from aibos_api.modules.billing.statements import (
    close_period_now,
    due_businesses,
    list_statements,
)
from aibos_api.modules.billing.subscriptions import read_live
from aibos_workers.billing import period_sources
from pydantic import ValidationError

demo_salon: Any = importlib.import_module("demo_salon")

MAX_ANCHOR_DAY = 28
RUNBOOK = "docs/runbooks/billing.md"

# One cycle back, in the business's own zone (the instants are local midnights): the
# anchor, the trial's end, the items' dates, the ledger's time and the statements'
# dates. psql fills `:'business'`, `:'zone'` and `:'months'` as quoted literals from
# `-v` arguments, never inside this text. It prints how many statements it moved.
AGE_SQL = """\
begin;
select set_config('timezone', :'zone', true) is not null;
with s as (select make_interval(months => (:'months')::int) as m)
update public.billing_subscriptions b set
  anchor_date = (b.anchor_date - s.m)::date,
  trial_ends_at = b.trial_ends_at - s.m,
  next_close_at = null
from s where b.business_id = (:'business')::uuid and b.status <> 'canceled';
with s as (select make_interval(months => (:'months')::int) as m)
update public.billing_subscription_items i set
  active_from = (i.active_from - s.m)::date,
  active_to = (i.active_to - s.m)::date
from s where i.business_id = (:'business')::uuid;
with s as (select make_interval(months => (:'months')::int) as m)
update public.usage_events u set recorded_at = u.recorded_at - s.m
from s where u.business_id = (:'business')::uuid;
with s as (select make_interval(months => (:'months')::int) as m)
update public.billing_statements t set
  period_first_day = (t.period_first_day - s.m)::date,
  period_end_day = (t.period_end_day - s.m)::date,
  period_days = (t.period_end_day - s.m)::date - (t.period_first_day - s.m)::date,
  period_start = t.period_start - s.m,
  period_end = t.period_end - s.m,
  trial_end_day = (t.trial_end_day - s.m)::date
from s where t.business_id = (:'business')::uuid;
select count(*) from public.billing_statements
where business_id = (:'business')::uuid;
commit;
"""


class CloseError(Exception):
    """Something to tell the owner in plain words; nothing was changed by it."""


def local_psql(sql: str, variables: Mapping[str, str]) -> list[str]:
    """`psql -U postgres` in the local database container, as `/newchat` does."""
    sim: Any = importlib.import_module("whatsapp_sim")
    try:
        lines: list[str] = sim.local_psql(sql, variables)
    except sim.SimError as problem:  # Docker down: its own words, with the hint
        raise CloseError(str(problem)) from None
    return lines


def docker_refusal() -> str | None:
    sim: Any = importlib.import_module("whatsapp_sim")
    reason: str | None = sim._docker_refusal()  # the same check as `/newchat`
    return reason


def money(minor: int, currency: str) -> str:
    sign = "-" if minor < 0 else ""
    whole, cents = divmod(abs(minor), 100)
    return f"{sign}{whole}.{cents:02d} {currency}"


async def command(
    settings: Settings,
    transport: httpx.AsyncBaseTransport | None,
    term: Any,
    *,
    age: bool,
    run_sql: Callable[[str, Mapping[str, str]], list[str]] = local_psql,
) -> None:
    demo = demo_salon.load_demo()
    engine = create_engine(settings)
    # T043: the job scope (and the billing lookup) run on the worker's login, never the
    # API's; the demo account's own reads stay on the API engine.
    jobs_engine = demo_salon.worker_engine(settings)
    try:
        factory = create_session_factory(engine)
        term.say("Checking the local database ...")
        await demo_salon.check_database(factory)
        user = await demo_salon.demo_user(settings, transport, may_sign_up=False)
        business = await demo_salon.find_salon(factory, user, demo.business.name)
        if business is None:
            raise CloseError(demo_salon.NO_SALON)
        scope = business_scope(jobs_engine, job_role=JOB_ROLE)
        async with scope(business.id) as session:
            live = await read_live(session, business.id)
        if live is None:
            raise CloseError(
                "The demo salon has no subscription. Run:  make demo-salon"
            )
        subscription, _ = live
        if age:
            if subscription.anchor_date.day > MAX_ANCHOR_DAY:
                raise CloseError(
                    "The salon's billing starts on day "
                    f"{subscription.anchor_date.day} of the month, so moving it back "
                    "a month would land on another day. "
                    "Nothing was changed."
                )
            months = 12 if subscription.cycle.value == "yearly" else 1
            term.say(
                "Moving the salon's billing one cycle back (local database only) ..."
            )
            run_sql(
                AGE_SQL,
                {
                    "business": str(business.id),
                    "zone": business.time_zone,
                    "months": str(months),
                },
            )
        term.say(
            "Asking which businesses have a period to close (the worker's tick) ..."
        )
        async with session_scope(create_session_factory(jobs_engine)) as session:
            due = await due_businesses(session)
        if business.id not in due:
            term.say("The demo salon has no period to close now. Nothing was written.")
            return
        term.say("Closing its oldest ended period (the worker's job) ...")
        async with scope(business.id) as session:
            result = await close_period_now(
                session, business.id, sources=period_sources
            )
        if result.outcome != "closed":
            term.say(f"Nothing was closed ({result.outcome}).")
            return
        async with scope(business.id) as session:
            (statement,) = await list_statements(session, business.id, limit=1)
    finally:
        await engine.dispose()
        await jobs_engine.dispose()
    term.say()
    term.say(
        f"STATEMENT {statement.period_number}: {statement.period_first_day} to "
        f"{statement.period_end_day} (end day not included)"
    )
    term.say("-" * 56)
    for line in statement.lines:
        label = line.reason or line.metric or line.price_id or line.kind
        term.say(
            f"  {line.kind:<14} {label}  x{line.quantity}  "
            f"{money(line.amount_minor, line.currency)}"
        )
    if not statement.lines:
        term.say("  (no lines: nothing was owed this period)")
    term.say(f"  before VAT      {money(statement.net_minor, statement.currency)}")
    term.say(f"  VAT             {money(statement.vat_minor, statement.currency)}")
    term.say(f"  total           {money(statement.gross_minor, statement.currency)}")
    if statement.carry_forward_minor:
        term.say(
            "  credit carried to the next period: "
            f"{money(statement.carry_forward_minor, statement.currency)}"
        )
    term.say(
        f"Missing from the ledger: {result.missing_bookings} bookings, "
        f"{result.missing_parts} messages."
    )
    term.say()
    term.say("It is on the owner's screen 'חיוב'. Run it again for the next period.")
    term.say(
        "To charge it (T457): put a demo card on the salon with  make billing-card "
        "ARGS='--card approve'  while  make start  runs, then  make billing-collect."
    )


def parser() -> argparse.ArgumentParser:
    made = argparse.ArgumentParser(prog="billing_close")
    made.add_argument(
        "--no-age",
        action="store_true",
        help="do not move the billing back; close only what is already due",
    )
    return made


def main(
    argv: Sequence[str] | None = None,
    *,
    settings: Settings | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    docker_check: Callable[[], str | None] = docker_refusal,
    run_sql: Callable[[str, Mapping[str, str]], list[str]] = local_psql,
) -> int:
    """0 when it ran, 1 when something must be done first, 2 when the stack (or Docker)
    is not this computer's."""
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
    why = demo_salon.refusal(settings) or docker_check()
    if why is not None:
        term.say("Stopped: this only runs on your own computer's local stack.")
        term.say(f"  {why}")
        term.say("Nothing was changed.")
        return 2
    try:
        asyncio.run(
            command(settings, transport, term, age=not args.no_age, run_sql=run_sql)
        )
    except (CloseError, demo_salon.DemoError, subprocess.SubprocessError) as problem:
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
