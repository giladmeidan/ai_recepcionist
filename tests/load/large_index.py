"""T384 criterion 9 in full numbers: how long a write waits while an index is built on a
300,000-row table. Run by hand; CI runs the same point small
(`tests/integration/test_large_tables.py`).

    uv run --all-packages python -m tests.load.large_index

It makes a throwaway database with every migration on the local stack (`make up`), a
table shaped like `channel_messages` (its columns, checks and indexes; no foreign keys),
fills it with invented rows in one statement, and then, for each of the two forms of
`create index`, keeps one writer storing a message after another while the index is
built. It prints the longest single write beside the build's length, and ends 1 when a
write waited for a `concurrently` build as long as for a plain one."""

import sys
import threading
import time
from typing import Any

import psycopg
from aibos_api.core.settings import load_settings

from tests.support.throwaway_db import (
    ADMIN_PASSWORD,
    ADMIN_USER,
    psql,
    throwaway_database,
)

ROWS = 300_000
RUNS = 3
TABLE = "public.large_messages"
INDEX = "large_messages_received_idx"
FORMS = ("create index", "create index concurrently")
BODY = "היי, אפשר לקבוע תור לתספורת ביום שלישי אחר הצהריים? תודה רבה"
# Twenty invented salons, a year of messages, set-based.
ROW = (
    f"insert into {TABLE} (business_id, connection_id, contact_id, conversation_id, "
    "direction, provider_message_id, kind, handled_as, body, provider_timestamp, "
    "received_at) select md5('salon' || mod(n, 20))::uuid, "
    "md5('line' || mod(n, 20))::uuid, md5('customer' || mod(n, 20000))::uuid, "
    "md5('chat' || n / 10)::uuid, 'inbound', "
    f"'wamid.' || n, 'text', 'turn', '{BODY}', "
    "now() - n * interval '100 seconds', now() - n * interval '100 seconds' "
)


def connect(database: str) -> psycopg.Connection[Any]:
    url = load_settings().engine_url
    return psycopg.connect(
        host=url.host,
        port=url.port,
        user=ADMIN_USER,
        password=ADMIN_PASSWORD,
        dbname=database,
        connect_timeout=5,
        autocommit=True,
    )


class Writer(threading.Thread):
    """Stores one message after another, each its own transaction, and keeps when each
    began and ended."""

    def __init__(self, database: str, first: int) -> None:
        super().__init__()
        self.database = database
        self.number = first
        self.writes: list[tuple[float, float]] = []
        self.stop = threading.Event()

    def run(self) -> None:
        statement = (ROW + "from (select %s::int as n) as one").encode()
        with connect(self.database) as connection:
            while not self.stop.is_set():
                began = time.monotonic()
                connection.execute(statement, (self.number,))
                self.writes.append((began, time.monotonic()))
                self.number += 1


def measure(database: str, form: str, first: int) -> tuple[float, float, int, int]:
    """(build seconds, longest write during the build in seconds, writes that were
    stored while it ran, the next free message number)."""
    writer = Writer(database, first)
    writer.start()
    try:
        time.sleep(0.5)
        with connect(database) as builder:
            began = time.monotonic()
            builder.execute(
                f"{form} {INDEX} on {TABLE} (business_id, received_at)".encode()
            )
            ended = time.monotonic()
        time.sleep(0.5)
    finally:
        writer.stop.set()
        writer.join()
    # A writer that died early would make every build look harmless.
    assert writer.writes and writer.writes[-1][1] > ended, "the writer stopped"
    during = [(a, b) for a, b in writer.writes if b > began and a < ended]
    longest = max((b - a for a, b in during), default=0.0)
    stored = sum(1 for a, b in during if a >= began and b <= ended)
    psql(database, f"drop index public.{INDEX}")
    return ended - began, longest, stored, writer.number


def main() -> int:
    with throwaway_database("t384m_") as database:
        psql(
            database,
            f"create table {TABLE} (like public.channel_messages including all)",
        )
        started = time.monotonic()
        psql(database, ROW + f"from generate_series(1, {ROWS}) as n")
        psql(database, f"vacuum analyze {TABLE}")
        size = psql(
            database, f"select pg_size_pretty(pg_total_relation_size('{TABLE}'))"
        )
        print(f"{ROWS:,} rows seeded in {time.monotonic() - started:.1f} s, {size[0]}")
        number = ROWS + 1
        worst: dict[str, float] = {}
        builds: dict[str, float] = {}
        for form in FORMS:
            for run in range(1, RUNS + 1):
                build, longest, stored, number = measure(database, form, number)
                print(
                    f"{form}, run {run}: build {build * 1000:.0f} ms, longest write "
                    f"{longest * 1000:.0f} ms, {stored} writes stored during the build"
                )
                worst[form] = max(worst.get(form, 0.0), longest)
                builds[form] = max(builds.get(form, 0.0), build)
    plain, beside = FORMS
    print(
        f"worst of {RUNS}: a write waited {worst[plain] * 1000:.0f} ms beside a plain "
        f"build of up to {builds[plain] * 1000:.0f} ms, and {worst[beside] * 1000:.0f} "
        f"ms beside a concurrent one of up to {builds[beside] * 1000:.0f} ms"
    )
    return 0 if worst[beside] < worst[plain] else 1


if __name__ == "__main__":
    sys.exit(main())
