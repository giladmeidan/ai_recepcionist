"""`make billing-shadow` (T458, ADR-038 note, plan 3.8): what the plan would have
limited in the demo salon, beside the number of new contacts a day. LOCAL ONLY.

    make billing-shadow                    the last 14 days
    make billing-shadow ARGS='--days 30'   1 to 90 days

Start the worker with `BILLING_ENFORCEMENT=shadow make start`: after each reply the
worker writes one record when the plan would have limited the turn (or the booking it
made), and the customer gets what she always gets. This script only READS, as the demo
salon's owner, and prints one line per local day of the business's own time zone:

- new contacts (each is a new customer, the figure to tune the unusual-bill hold by),
- model turns and confirmed bookings (the usage ledger's own counts),
- what would have been limited, per event (`turn`, `booking`) and reason.

Counts only: no phone, no contact id, no name, no message text is read or printed, and
nothing is stored anywhere. Every demo booking is flagged `feature_not_included` while
the demo trial has no booking add-on (the owner's decision of 2026-12-16).

It refuses, before anything is sent or read, unless the stack is this computer's
(`demo_salon.refusal`).
"""

from __future__ import annotations

import argparse
import asyncio
import importlib
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from aibos_api.core.db import create_engine, create_session_factory
from aibos_api.core.settings import Settings, load_settings
from aibos_api.modules.audit.service import AuditAction, count_by_day
from aibos_api.modules.billing.usage import (
    BOOKING_CONFIRMED,
    RECEPTIONIST_TURN,
    usage_by_day,
)
from aibos_api.modules.identity.service import user_session_scope
from aibos_api.modules.receptionist.contacts import new_contacts_by_day
from pydantic import ValidationError

demo_salon: Any = importlib.import_module("demo_salon")

RUNBOOK = "docs/runbooks/billing.md"
DEFAULT_DAYS = 14
MAX_DAYS = 90


class ShadowError(Exception):
    """Something to tell the owner in plain words; nothing was changed by it."""


@dataclass(frozen=True)
class Day:
    """One local day's counts."""

    day: date
    contacts: int
    turns: int
    bookings: int
    limited: tuple[tuple[str, str, int], ...]  # (event, reason, count), sorted


def window(
    today: date, days: int, zone: ZoneInfo
) -> tuple[list[date], datetime, datetime]:
    """The `days` local days ending on `today` (oldest first), and the instants of the
    first one's midnight and the midnight after `today`, in UTC."""
    first = today - timedelta(days=days - 1)
    listed = [first + timedelta(days=n) for n in range(days)]

    def midnight(day: date) -> datetime:
        return datetime.combine(day, time(0), tzinfo=zone).astimezone(UTC)

    return listed, midnight(first), midnight(today + timedelta(days=1))


def combine(
    days: Sequence[date],
    contacts: Mapping[date, int],
    usage: Mapping[tuple[date, str], int],
    limits: Mapping[tuple[date, str, str], int],
) -> list[Day]:
    """One `Day` for each local day listed, zeros where nothing happened."""
    rows: list[Day] = []
    for day in days:
        limited = sorted(
            (event, reason, count)
            for (when, event, reason), count in limits.items()
            if when == day
        )
        rows.append(
            Day(
                day,
                contacts.get(day, 0),
                usage.get((day, RECEPTIONIST_TURN), 0),
                usage.get((day, BOOKING_CONFIRMED), 0),
                tuple(limited),
            )
        )
    return rows


def describe(rows: Sequence[Day], zone_name: str, term: Any) -> None:
    term.say(f"Days are in the salon's own time zone ({zone_name}), oldest first.")
    term.say()
    term.say(
        f"{'day':<12}{'new contacts':>13}{'turns':>8}{'bookings':>10}  would limit"
    )
    for row in rows:
        limited = ", ".join(f"{e} {r} x{n}" for e, r, n in row.limited) or "-"
        term.say(
            f"{row.day.isoformat():<12}{row.contacts:>13}{row.turns:>8}"
            f"{row.bookings:>10}  {limited}"
        )
    term.say()
    totals: dict[tuple[str, str], int] = {}
    for row in rows:
        for event, reason, count in row.limited:
            totals[(event, reason)] = totals.get((event, reason), 0) + count
    term.say(
        f"In these days: {sum(r.contacts for r in rows)} new contacts, "
        f"{sum(r.turns for r in rows)} turns, {sum(r.bookings for r in rows)} bookings."
    )
    if totals:
        term.say(
            "Would have been limited: "
            + ", ".join(f"{e} {r} x{n}" for (e, r), n in sorted(totals.items()))
        )
    else:
        term.say(
            "Nothing would have been limited. Is the worker running in shadow "
            "(BILLING_ENFORCEMENT=shadow make start)?"
        )


async def command(
    settings: Settings,
    transport: httpx.AsyncBaseTransport | None,
    term: Any,
    *,
    days: int,
    clock: Callable[[], datetime],
) -> None:
    demo = demo_salon.load_demo()
    engine = create_engine(settings)
    try:
        factory = create_session_factory(engine)
        await demo_salon.check_database(factory)
        user = await demo_salon.demo_user(settings, transport, may_sign_up=False)
        business = await demo_salon.find_salon(factory, user, demo.business.name)
        if business is None:
            raise ShadowError(demo_salon.NO_SALON)
        zone = ZoneInfo(business.time_zone)
        listed, start, end = window(clock().astimezone(zone).date(), days, zone)
        async with user_session_scope(factory, user) as session:
            contacts = await new_contacts_by_day(
                session, business.id, start, end, business.time_zone
            )
            usage = await usage_by_day(
                session, business.id, start, end, business.time_zone
            )
            limits = await count_by_day(
                session,
                business.id,
                AuditAction.BILLING_ENTITLEMENT_WOULD_LIMIT,
                start,
                end,
                business.time_zone,
            )
    finally:
        await engine.dispose()
    describe(combine(listed, contacts, usage, limits), business.time_zone, term)


def days_argument(raw: str) -> int:
    try:
        days = int(raw)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{raw!r} is not a whole number") from None
    if not 1 <= days <= MAX_DAYS:
        raise argparse.ArgumentTypeError(f"days is 1 to {MAX_DAYS}, not {days}")
    return days


def parser() -> argparse.ArgumentParser:
    made = argparse.ArgumentParser(prog="billing_shadow")
    made.add_argument(
        "--days",
        type=days_argument,
        default=DEFAULT_DAYS,
        help=f"how many local days to show, 1 to {MAX_DAYS} (default {DEFAULT_DAYS})",
    )
    return made


def main(
    argv: Sequence[str] | None = None,
    *,
    settings: Settings | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> int:
    """0 when it ran, 1 when something must be done first, 2 when the days are not 1
    to 90 (argparse) or the stack is not this computer's."""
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
        term.say("Nothing was read.")
        return 2
    try:
        asyncio.run(command(settings, transport, term, days=args.days, clock=clock))
    except (ShadowError, demo_salon.DemoError) as problem:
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
