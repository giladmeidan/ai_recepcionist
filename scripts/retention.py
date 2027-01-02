"""What is due to be deleted, the switch that lets it be, and erasing one customer
(T384, ADR-053). Guide: `docs/runbooks/keeping-data.md`.

    uv run python scripts/retention.py report
    uv run python scripts/retention.py on
    uv run python scripts/retention.py off
    uv run python scripts/retention.py erase --business <salon id>

`report` changes nothing. `on` shows the same numbers, then asks to type the host and
the name of the database; from the next hour the worker deletes what is due, for good,
in that database.
`off` is at once: a run in progress stops at its next step. `erase` asks for the
customer's number here (an argument would stay in the shell's history), shows how much
is hers, and erases after a typed word; it works with the switch off. An appointment to
come stops it; `--calendar-cancelled` says that one in an outside calendar (Google's)
was cancelled there, which this app is never told.

THE DATABASE is the local stack's. Another one only through
`RETENTION_ADMIN_DATABASE_URL` in the environment, the address of the database's OWNER
(never in `.env`): no role of ours may do any of this. The user, host, port and name of
the database are always shown first, the password never.

Nothing printed holds a name or a number: salons are ids, and the rest is counts.
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import sys
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qsl, unquote, urlsplit

import psycopg
from aibos_api.core.retention_settings import (
    RetentionNotConfigured,
    load_retention_settings,
)
from aibos_api.core.settings import Settings, load_settings
from aibos_api.modules.tools.validation import normalize_phone
from pydantic import ValidationError

demo_salon: Any = importlib.import_module("demo_salon")

ADDRESS = "RETENTION_ADMIN_DATABASE_URL"
# The Supabase CLI's public defaults for the local stack: not a secret.
LOCAL_OWNER, LOCAL_PASSWORD = "postgres", "postgres"
ENCRYPTED = ("require", "verify-ca", "verify-full")
ERASE_WORD = "erase"
NOT_REACHED = (
    "Not reached: what somebody else wrote about her in another chat, what was left "
    "there under another number, the salon's own Google Calendar, and backups made "
    "before today."
)
OTHER_NUMBERS = (
    "Other numbers on her bookings: {}. If one is an old number of hers, erase again "
    "with it: what is left under it in other chats stays until then."
)


class Stopped(Exception):
    """Nothing was changed; the message says why, with no address, name or number."""


@dataclass(frozen=True)
class Owner:
    """Where to connect as the database's owner."""

    conninfo: Mapping[str, Any]
    note: str = ""

    @property
    def named(self) -> str:
        """What is typed to turn deleting on: one host may hold several databases."""
        return f"{self.conninfo['host']}/{self.conninfo['dbname']}"

    @property
    def shown(self) -> str:
        of = self.conninfo
        return (
            f"user {of['user']}, host {of['host']}, port {of['port']}, "
            f"database {of['dbname']}{self.note}"
        )


def owner_of(environ: Mapping[str, str], settings: Callable[[], Settings]) -> Owner:
    moved = [name for name in demo_salon.CONNECTION_VARIABLES if environ.get(name)]
    if moved:
        raise Stopped(f"{moved[0]} is set: it could send the connection elsewhere.")
    given = environ.get(ADDRESS)
    if given is not None and not given.strip():
        raise Stopped(f"{ADDRESS} is set and empty.")
    return _named(given) if given else _local(settings())


def _local(settings: Settings) -> Owner:
    url = settings.engine_url
    if not demo_salon.is_loopback(url.host):
        raise Stopped(
            "DATABASE_URL is not on this computer. For another database, name its "
            f"owner's address in {ADDRESS}."
        )
    return Owner(
        {
            "host": url.host,
            "port": url.port or 5432,
            "dbname": url.database or "postgres",
            "user": LOCAL_OWNER,
            "password": LOCAL_PASSWORD,
        },
        " (the local stack)",
    )


def _named(address: str) -> Owner:
    try:
        url = urlsplit(address)
        host, port = url.hostname, url.port or 5432
    except ValueError:
        raise Stopped(f"{ADDRESS} is not an address.") from None
    options = dict(parse_qsl(url.query))
    if url.scheme not in ("postgres", "postgresql") or not host or not url.username:
        raise Stopped(f"{ADDRESS} must be postgresql://owner:password@host:port/name.")
    if set(options) - demo_salon.HARMLESS_URL_PARTS:
        raise Stopped(f"{ADDRESS} has extra settings that could send it elsewhere.")
    if not demo_salon.is_loopback(host):
        options.setdefault("sslmode", "require")
        if options["sslmode"] not in ENCRYPTED:
            raise Stopped(f"{ADDRESS} must be encrypted (sslmode=require or stricter).")
    return Owner(
        {
            **options,
            "host": host,
            "port": port,
            "dbname": unquote(url.path.removeprefix("/")) or "postgres",
            "user": unquote(url.username),
            "password": unquote(url.password or ""),
        },
    )


# --- what it says ---------------------------------------------------------------------

type Say = Callable[[str], None]
type Ask = Callable[[str], str]
type Connection = psycopg.Connection[Any]


def _one(connection: Connection, statement: str, *values: Any) -> Any:
    row = connection.execute(statement, values).fetchone()
    return None if row is None else row[0]


def report(connection: Connection, days: Mapping[str, int], say: Say) -> None:
    """The switch, the periods, and how much is due now in each salon."""
    since = _one(connection, "select turned_on_at from private.retention_switch")
    say(
        "Deleting old data is OFF: the worker only counts."
        if since is None
        else f"Deleting old data is ON since {since:%Y-%m-%d %H:%M} UTC."
    )
    say("Days kept: " + ", ".join(f"{kind} {n}" for kind, n in days.items()) + ".")
    periods, totals, empty = json.dumps(dict(days)), dict[str, int](), 0
    salons = connection.execute("select id from public.businesses order by id")
    for (salon,) in salons.fetchall():
        counts = _one(
            connection, "select private.retention_counts(%s, %s::jsonb)", salon, periods
        )
        due = {kind: number for kind, number in counts.items() if number}
        if not due:
            empty += 1
            continue
        say(f"  {salon}: " + said(due))
        for kind, number in due.items():
            totals[kind] = totals.get(kind, 0) + number
    jobs = _one(
        connection,
        "select count(*) from private.retention_finished_jobs(%s::jsonb)",
        periods,
    )
    say(f"Due now: {said(totals) or 'nothing'}; finished jobs {jobs}.")
    say(f"Salons with nothing due: {empty}.")


def said(counts: Mapping[str, int]) -> str:
    return ", ".join(f"{kind.replace('_', ' ')} {n}" for kind, n in counts.items() if n)


def turn_on(
    connection: Connection, owner: Owner, days: Mapping[str, int], say: Say, ask: Ask
) -> None:
    report(connection, days, say)
    say("")
    say(f"Turning it on deletes this, and what becomes due later, in {owner.named}.")
    say("It is FOR GOOD.")
    say("The worker deletes by its own RETENTION_* settings; the days above are from")
    say("this computer's.")
    if ask(f"To turn it on, type {owner.named}: ").strip() != owner.named:
        raise Stopped("It was not turned on.")
    connection.execute(
        "insert into private.retention_switch default values on conflict do nothing"
    )
    connection.commit()
    say("Deleting old data is ON. To stop it: scripts/retention.py off")


def turn_off(connection: Connection, say: Say) -> None:
    connection.execute("delete from private.retention_switch")
    connection.commit()
    say("Deleting old data is OFF. What was deleted does not come back.")


def erase(
    connection: Connection,
    business: uuid.UUID,
    contact: uuid.UUID | None,
    say: Say,
    ask: Ask,
    *,
    calendar_cancelled: bool = False,
) -> None:
    phone = normalize_phone(ask("The customer's number: "))
    if phone is None:
        raise Stopped("That is not a phone number.")

    def run() -> tuple[dict[str, int], int]:
        """What went, and how many other numbers stood on her bookings."""
        counts: dict[str, int] = _one(
            connection,
            "select private.erase_customer(%s, %s, %s, %s)",
            business,
            contact,
            phone,
            calendar_cancelled,
        )
        hers = {kind: n for kind, n in counts.items() if kind != "other_numbers"}
        return hers, counts.get("other_numbers", 0)

    try:
        found, others = run()
        connection.rollback()  # only to see how much: the same function, taken back
        if not any(found.values()):
            raise Stopped("This salon has nothing of a customer with that number.")
        say(f"Hers in this salon: {said(found)}.")
        if others:
            say(OTHER_NUMBERS.format(others))
        say("Erasing is FOR GOOD. Bills and the log keep numbers and ids, no name.")
        if ask(f"To erase it, type {ERASE_WORD}: ").strip() != ERASE_WORD:
            raise Stopped("Nothing was erased.")
        gone, others = run()
        connection.commit()
    except psycopg.Error as error:
        why = _refused(error)
        if why is None:
            raise
        raise Stopped(why) from None
    say(f"Erased: {said(gone)}.")
    if others:
        say(OTHER_NUMBERS.format(others))
    say(NOT_REACHED)


def _refused(error: psycopg.Error) -> str | None:
    """Why the function did not erase her: its own sentences hold no name or number.
    None for any other error, whose text might."""
    if error.sqlstate in ("55P03", "40P01"):
        return "Nothing was erased: she is being answered now. Try again in a minute."
    if error.sqlstate in ("55000", "22023"):
        hint = error.diag.message_hint
        why = f"Nothing was erased: {error.diag.message_primary}."
        return f"{why} {hint}" if hint else why
    return None


# --- the command ----------------------------------------------------------------------


def parser() -> argparse.ArgumentParser:
    made = argparse.ArgumentParser(
        prog="retention", description="Old data: what is due, the switch, one customer."
    )
    commands = made.add_subparsers(dest="command", required=True)
    commands.add_parser("report", help="what is due now; changes nothing")
    commands.add_parser("on", help="let the worker delete what is due, in a database")
    commands.add_parser("off", help="stop deleting, at once")
    one = commands.add_parser("erase", help="erase one customer of one salon")
    one.add_argument("--business", type=uuid.UUID, required=True, help="the salon's id")
    one.add_argument(
        "--contact", type=uuid.UUID, help="her id, if WhatsApp gave no number"
    )
    one.add_argument(
        "--calendar-cancelled",
        action="store_true",
        help="her appointments to come in an outside calendar are cancelled there",
    )
    return made


def main(
    argv: Sequence[str] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    settings: Callable[[], Settings] = load_settings,
    connect: Callable[..., Connection] = psycopg.connect,
    ask: Ask = input,
) -> int:
    """0 when it was done, 1 when it was not (and nothing changed)."""
    args = parser().parse_args(argv)
    say: Say = demo_salon.Terminal().say
    try:
        owner = owner_of(os.environ if environ is None else environ, settings)
        days = load_retention_settings().days()
        say(f"Database: {owner.shown}")
        with connect(**owner.conninfo, connect_timeout=10) as connection:
            if args.command == "report":
                report(connection, days, say)
            elif args.command == "on":
                turn_on(connection, owner, days, say, ask)
            elif args.command == "off":
                turn_off(connection, say)
            else:
                erase(
                    connection,
                    args.business,
                    args.contact,
                    say,
                    ask,
                    calendar_cancelled=args.calendar_cancelled,
                )
    except (Stopped, RetentionNotConfigured) as stopped:
        say(f"Stopped: {stopped}")
        return 1
    except ValidationError:
        say(f"Stopped: {demo_salon.STACK_DOWN}")
        return 1
    except (EOFError, KeyboardInterrupt):
        say("\nStopped: nothing was typed, so nothing was changed.")
        return 1
    except (psycopg.errors.UndefinedFunction, psycopg.errors.UndefinedTable):
        say("Stopped: this database does not have the clean-up's migration yet.")
        return 1
    except psycopg.errors.InsufficientPrivilege:
        say("Stopped: only the database's owner may do this.")
        return 1
    except psycopg.Error as error:
        # (its text can hold the address, or a row)
        say(
            f"Stopped: the database did not answer or refused ({type(error).__name__})."
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
