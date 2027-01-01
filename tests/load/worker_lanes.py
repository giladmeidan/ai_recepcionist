"""The full numbers of T379's criteria 1 to 4 and 6, and what the worker's processes
open. Run by hand, once; CI runs the same criteria small (`test_worker_lanes.py`).

    uv run --all-packages python -m tests.load.worker_lanes reading [--small]
    ... burst | busy | two | older | connections

Each scenario makes a throwaway database with every migration on the local stack
(`make up`), starts real worker processes on it (`lane_process.py`: scripted model, fake
WhatsApp, everything else the worker's own) and drops it. No key is read, nothing is
paid. Each customer's contact id is random, as in life, so two of a salon may share a
place. A time is the database's: from the message's row to the moment its reply is
marked sent. `older` needs the code before T379: the merge base with `origin/main`.

It prints what it measured beside the criterion, and ends 1 when one is missed."""

import argparse
import asyncio
import io
import json
import os
import statistics
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import uuid
from collections import Counter
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Self

from aibos_api.core.db import create_engine
from aibos_api.core.settings import load_settings
from aibos_api.modules.channels.jobs import WHATSAPP_TURN, turn_lock_name
from aibos_api.modules.sources.jobs import EXTRACT, ExtractPayload
from aibos_workers.sample import PING, PingPayload
from sqlalchemy import text

from tests.integration.test_businesses import settings_for
from tests.integration.test_worker_lanes import Customer, Town
from tests.support.throwaway_db import psql, throwaway_database_with_principal

REPO = Path(__file__).resolve().parents[2]
CHILD = Path(__file__).with_name("lane_process.py")
# Supabase's own services and this script are not the worker's.
ACTIVITY = (
    "select application_name, count(*) from pg_stat_activity "
    "where backend_type = 'client backend' group by 1"
)


def say(line: str) -> None:
    print(line, flush=True)


def anyone(number: int, business: uuid.UUID, connection: uuid.UUID) -> Customer:
    """A customer with a random id, as the webhook makes her."""
    made = Customer(number, business, connection)
    made.contact = uuid.uuid4()
    return made


class Load(Town):
    """The town, its worker processes and what they wrote down."""

    customer = staticmethod(anyone)
    folder: Path
    counts: Counter[uuid.UUID]  # the messages each contact wrote
    missed = False

    def says(self, what: str, held: bool) -> None:
        say(f"  {'held  ' if held else 'MISSED'} {what}")
        self.missed = self.missed or not held

    async def message(
        self, customers: Sequence[Customer], *, old: bool = False
    ) -> None:
        """Each of them writes now; `old` queues the turn as the code before T379."""
        rows = []
        for customer in customers:
            self.written += 1
            rows.append(
                f"('{customer.business}', '{customer.connection}', "
                f"'{customer.contact}', 'inbound', 'wamid.in.{self.written}', 'text', "
                f"'turn', 'הודעה {self.number_of(customer)}', now(), now())"
            )
        self.sql(
            "insert into public.channel_messages (business_id, connection_id, "
            "contact_id, direction, provider_message_id, kind, handled_as, body, "
            f"provider_timestamp, received_at) values {', '.join(rows)}"
        )
        await asyncio.gather(
            *(self.older_wake(c) if old else self.wake(c) for c in customers)
        )

    def number_of(self, customer: Customer) -> int:
        self.counts[customer.contact] += 1
        return self.counts[customer.contact]

    async def older_wake(self, customer: Customer) -> None:
        await self.older_call(
            customer.business,
            "aibos_enqueue_v2(:name, cast(:payload as jsonb), :lock, 0)",
            name=WHATSAPP_TURN.name,
            payload=customer.payload.model_dump_json(),
            lock=turn_lock_name(customer.contact),
        )

    async def older_call(self, business: uuid.UUID, call: str, **values: str) -> None:
        async with self.scope(business) as session:
            await session.execute(text(f"select procrastinate.{call}"), values)

    def answers(self, customers: Sequence[Customer]) -> list[float]:
        """For each, the seconds from her first message to her first reply."""
        found = self.sql(
            "select i.contact_id, extract(epoch from min(o.delivery_status_at) - "
            "min(i.received_at)) from public.channel_messages i "
            "join public.channel_messages o on o.contact_id = i.contact_id "
            "and o.direction = 'outbound' and o.delivery_status = 'sent' "
            "where i.direction = 'inbound' group by 1"
        )
        times = dict(row.split("|") for row in found)
        return [float(times[str(c.contact)]) for c in customers]

    async def answered(self, customers: Sequence[Customer]) -> None:
        ids = ", ".join(f"'{c.contact}'" for c in customers)
        await self.until(
            lambda: (
                self.sql(
                    "select count(distinct contact_id) from public.channel_messages "
                    "where direction = 'outbound' and delivery_status = 'sent' "
                    f"and contact_id in ({ids})"
                )
                == [str(len(customers))]
            )
        )

    async def until(self, done: Callable[[], bool], seconds: float = 120) -> None:
        async with asyncio.timeout(seconds):
            while not done():
                await asyncio.sleep(0.05)

    async def all_done(self, seconds: float = 120) -> None:
        left = "status in ('todo', 'doing')"
        try:
            await self.until(lambda: not self.jobs(where=left), seconds)
        except TimeoutError:
            shown = "task_name, queue_name, status, attempts, scheduled_at - now()"
            raise AssertionError(self.jobs(shown, left)) from None

    @asynccontextmanager
    async def process(
        self,
        lane: str,
        *,
        name: str | None = None,
        turn: str = "1,1",
        reading: str = "1,1",
        gap: float = 0.0,
        gate: int | None = None,
        older: Path | None = None,
    ) -> AsyncIterator[None]:
        """A worker process, ended with SIGTERM when the block ends."""
        name = name or lane
        environment = {
            "PATH": os.environ["PATH"],
            "PGAPPNAME": f"load {name}",
            "DATABASE_URL": "postgresql://aibos_api:x@127.0.0.1:1/x",  # never used
            "WORKER_DATABASE_URL": self.settings.worker_database_url.get_secret_value(),
            "SUPABASE_URL": self.settings.supabase_url,
            "APP_ENV": "local",
            "ANTHROPIC_API_KEY": "",
            "WHATSAPP_QUIET_GAP_SECONDS": str(gap),
            "LOAD_NAME": name,
            "LOAD_LANE": lane,
            "LOAD_LOG": str(self.folder / f"{name}.jsonl"),
            "LOAD_TURN": turn,
            "LOAD_READING": reading,
            "LOAD_QUEUE_ROLE": self.principal.queue_role,
            "LOAD_JOB_ROLE": self.principal.role,
        }
        if gate is not None:
            environment["LOAD_GATE"] = str(gate)
        if older is not None:
            environment["PYTHONPATH"] = os.pathsep.join(
                str(older / "apps" / app / "src") for app in ("api", "workers")
            )
        output = self.folder / f"{name}.out"
        with output.open("w") as out:
            child = await asyncio.create_subprocess_exec(
                sys.executable,
                str(CHILD),
                cwd=older or REPO,
                env=environment,
                stdout=out,
                stderr=out,
            )
        try:
            await self.until(
                lambda: (
                    '"worker started"' in output.read_text()
                    or child.returncode is not None
                ),
                30,
            )
            if child.returncode is not None:
                raise RuntimeError(f"{name} did not start: {output.read_text()}")
            (code,) = [e for e in self.events(name) if e["event"] == "code"]
            inside = Path(code["path"]).is_relative_to(older or REPO)
            assert inside, f"{name} runs the wrong code: {code['path']}"
            yield
        finally:
            if child.returncode is None:
                child.terminate()
            ended = await asyncio.wait_for(child.wait(), 40)
            if ended != 0:
                say(output.read_text()[-3000:])
                self.says(f"the process {name} ended with {ended}", False)

    def events(self, *names: str) -> list[dict[str, Any]]:
        """What the processes wrote down, in the order of time."""
        files = (
            [self.folder / f"{name}.jsonl" for name in names]
            if names
            else sorted(self.folder.glob("*.jsonl"))
        )
        found = [
            json.loads(line)
            for file in files
            if file.exists()
            for line in file.read_text().splitlines()
        ]
        return sorted(found, key=lambda event: float(event["at"]))

    def source(self, business: uuid.UUID, pages: int = 3) -> uuid.UUID:
        """A file of `pages` parts that waits to be read, as the upload leaves it."""
        source = uuid.uuid4()
        page = "תספורת אישה עולה מאה ועשרים שקלים. " * 165  # one part each
        self.sql(
            "insert into public.knowledge_sources (business_id, id, kind, name, "
            f"file_type, size_bytes, sha256, pages, characters) values ('{business}', "
            f"'{source}', 'file', 'a.pdf', 'pdf', 1, '{source.hex * 2}', {pages}, "
            f"{len(page) * pages}); insert into public.documents (business_id, "
            "source_id, position, page_number, text) select "
            f"'{business}', '{source}', n, n, '{page}' "
            f"from generate_series(1, {pages}) n"
        )
        return source

    async def read(self, business: uuid.UUID) -> None:
        await self.add(
            EXTRACT,
            ExtractPayload(source_id=self.source(business), time_zone="UTC"),
            business,
        )


class Peak:
    """The most connections seen at one moment, looked at every 20 ms."""

    def __init__(self) -> None:
        self.of: Counter[str] = Counter()
        self.workers = 0
        self.looks = 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._look, daemon=True)

    def _look(self) -> None:
        while not self._stop.wait(0.02):
            now = dict(row.rsplit("|", 1) for row in psql("postgres", ACTIVITY))
            ours = {n: int(c) for n, c in now.items() if n.startswith("load ")}
            for name, count in ours.items():
                self.of[name] = max(self.of[name], count)
            self.workers = max(self.workers, sum(ours.values()))
            self.looks += 1

    def __enter__(self) -> Self:
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._stop.set()
        self._thread.join()

    def report(self) -> None:
        each = ", ".join(f"{n.removeprefix('load ')} {c}" for n, c in self.of.items())
        say(
            f"  connections at most: {each}; together at one moment {self.workers} "
            f"({self.looks} looks at pg_stat_activity)"
        )


def spread(times: Sequence[float]) -> str:
    return (
        f"fastest {min(times):.2f} s, median {statistics.median(times):.2f} s, "
        f"slowest {max(times):.2f} s ({len(times)} customers)"
    )


# The scenarios ------------------------------------------------------------------------


async def reading(town: Load, small: bool) -> None:
    say("Criterion 1: while a reading of 300 s runs, a customer of another salon gets")
    say("the reply as fast as with no reading (within 1 s of it). A turn's model: 1 s.")
    samples = 5 if small else 30
    (reader, *_), before, during = town.salons(1, samples, samples)
    # The first attempt's answers never come: the reading is cut by its own limit
    # (300 s). The second attempt is answered at once.
    long = "8,8" if small else "1000,1000"
    async with town.process("customers"), town.process("background", reading=long):
        with Peak() as peak:
            for customer in before:
                await town.message([customer])
                await town.answered([customer])
            await town.read(reader.business)
            await town.until(
                lambda: (
                    len([e for e in town.events() if e["event"] == "part asked"]) == 3
                )
            )
            began = time.monotonic()
            for number, customer in enumerate(during):
                # Over the whole reading, not only its first seconds.
                due = number * (1 if small else 9.7)
                await asyncio.sleep(max(0, began + due - time.monotonic()))
                await town.message([customer])
                await town.answered([customer])
            await town.all_done(330)
    runs = [e for e in town.events("background") if e.get("job") == EXTRACT.name]
    start, end = runs[0]["at"], runs[1]["at"]
    say(f"  the reading's first attempt ran {end - start:.1f} s, 3 parts at once")
    inside = [
        e
        for e in town.events("customers")
        if e["event"] == "end" and start < e["at"] < end
    ]
    town.says(f"{len(inside)} turns ended while it ran", len(inside) == samples)
    alone, beside = town.answers(before), town.answers(during)
    say(f"  with no reading: {spread(alone)}")
    say(f"  with the reading: {spread(beside)}")
    worst = max(beside) - min(alone)
    town.says(
        f"slowest with it less fastest without it: {worst:.2f} s (1 s)", worst <= 1
    )
    say(f"  the source afterwards: {town.sql('select status from knowledge_sources')}")
    peak.report()


async def burst(town: Load, small: bool) -> None:
    say("Criterion 2: 24 customers of 12 salons write at the same moment, each answer")
    say("takes 5 s of model time: all are answered within 30 s (one at a time: 120 s).")
    model = 0.5 if small else 5
    salons = town.salons(*[2] * 24)
    for gap, twelve in ((0.0, salons[:12]), (3.0, salons[12:])):
        everyone = [c for salon in twelve for c in salon]
        name = f"customers gap {gap:.0f}"
        async with town.process(
            "customers", name=name, turn=f"{model},{model}", gap=gap
        ):
            with Peak() as peak:
                await town.message(everyone)
                await town.answered(everyone)
                await town.all_done()
        times = town.answers(everyone)
        say(f"  a quiet gap of {gap:.0f} s{' (the default)' if gap else ''}:")
        say(f"  {spread(times)}")
        town.says(f"the last of 24 after {max(times):.1f} s (30 s)", max(times) <= 30)
        say(f"  turns at once: {most_at_once(town.events(name))}")
        peak.report()


async def busy(town: Load, small: bool) -> None:
    say("Criterion 3: one salon with 50 waiting customers does not delay a customer of")
    say("another salon by more than one turn. A turn's model: 2 s.")
    many, (alone,), *six = town.salons(50, 1, *[1] * 6)
    others = [salon[0] for salon in six]
    turn = 0.3 if small else 2
    async with town.process("customers", turn=f"{turn},{turn}"):
        await town.message([alone])
        await town.answered([alone])
        await town.message(many)
        for other in others:
            await town.message([other])
            await asyncio.sleep(turn)
        left = town.jobs(where="status = 'todo'")
        await town.all_done()
    (usual,) = town.answers([alone])
    say(f"  a customer with nobody else writing: {usual:.2f} s")
    say(
        f"  6 customers of 6 other salons, a turn apart: {spread(town.answers(others))}"
    )
    say(f"  of the busy salon still waiting after the sixth: {len(left)}")
    late = max(town.answers(others)) - usual
    town.says(
        f"the longest delay: {late:.2f} s (one turn, {usual:.2f} s)", late <= usual
    )
    say(f"  the busy salon's own 50: {spread(town.answers(many))}")
    of = most_at_once(town.events(), str(many[0].business))
    town.says(f"its turns at once: {of} (3)", of == 3)


def most_at_once(events: Sequence[dict[str, Any]], business: str | None = None) -> int:
    now = most = 0
    for event in events:
        if event["event"] not in ("start", "end"):
            continue
        if business is None or event["business"] == business:
            now += 1 if event["event"] == "start" else -1
            most = max(most, now)
    return most


def check_every_message(town: Load, everyone: Sequence[Customer], each: int) -> None:
    """None lost, none answered twice, the replies in order: from the rows."""
    taken = town.sql(
        "select jsonb_array_elements_text(payload -> 'sources') "
        "from public.conversation_events where kind = 'customer_message'"
    )
    sent = [f"wamid.in.{n}" for n in range(1, town.written + 1)]
    lost, twice = set(sent) - set(taken), len(taken) - len(set(taken))
    town.says(
        f"{len(sent)} messages: {len(lost)} lost, {twice} taken twice",
        not lost and not twice,
    )
    replies: dict[str, list[int]] = {str(c.contact): [] for c in everyone}
    for row in town.sql(
        "select m.contact_id, substring(e.payload::text from 'הודעה (\\d+)') "
        "from public.channel_messages m join public.conversation_events e "
        "on e.conversation_id = m.conversation_id and e.turn = m.turn "
        "and e.kind = 'reply' where m.direction = 'outbound' "
        "and m.part = 1 and m.delivery_status = 'sent' order by m.delivery_status_at"
    ):
        contact, number = row.split("|")
        replies[contact].append(int(number))
    wrong = [r for r in replies.values() if r != sorted(set(r)) or r[-1:] != [each]]
    town.says(
        f"{sum(map(len, replies.values()))} replies to {len(replies)} contacts, out of "
        f"order, repeated or short of the last message: {len(wrong)}",
        not wrong,
    )
    say(f"  jobs: {dict(Counter(town.jobs()))}")
    town.says("every job succeeded", set(town.jobs()) == {"succeeded"})


def overlaps(events: Sequence[dict[str, Any]]) -> int:
    """How often a contact's turn started while another of hers ran."""
    running: Counter[str] = Counter()
    found = 0
    for event in events:
        if event["event"] in ("start", "end") and event["contact"]:
            if event["event"] == "start":
                found += running[event["contact"]] > 0
            running[event["contact"]] += 1 if event["event"] == "start" else -1
    return found


def turns_of(town: Load, name: str) -> int:
    return len([e for e in town.events(name) if e["event"] == "turn asked"])


async def two(town: Load, small: bool) -> None:
    say("Criterion 4: two customer processes, 200 messages of 20 contacts: none")
    say("answered twice or lost, no turns of a contact overlap, replies in order.")
    everyone = [c for salon in town.salons(5, 5, 5, 5) for c in salon]
    rounds = 3 if small else 10
    async with (
        town.process("customers", name="first", turn="0.1,0.8"),
        town.process("customers", name="second", turn="0.1,0.8"),
    ):
        for _ in range(rounds):
            await town.message(everyone)
            await asyncio.sleep(0.7)
        await town.all_done()
    check_every_message(town, everyone, rounds)
    both = [turns_of(town, name) for name in ("first", "second")]
    town.says(f"answers made by each process: {both}", min(both) > 0)
    found = overlaps(town.events())
    town.says(f"turns of one contact that overlapped: {found}", found == 0)


def git(*words: str) -> bytes:
    return subprocess.run(
        ["git", *words], cwd=REPO, check=True, capture_output=True
    ).stdout


def base() -> str:
    """The last commit of `main` without this task."""
    return git("merge-base", "origin/main", "HEAD").decode().strip()


def unpack_base(folder: Path) -> None:
    with tarfile.open(fileobj=io.BytesIO(git("archive", base()))) as archive:
        archive.extractall(folder, filter="data")


async def older(town: Load, small: bool) -> None:
    say("Criterion 6: jobs queued before the change run after it, and an older worker")
    say(f"beside both lanes does no harm. The older code: {base()[:12]}.")
    *four, a, b, c, d = town.salons(5, 5, 5, 5, 1, 1, 1, 1)
    everyone = [customer for salon in four for customer in salon]
    readers = [salon[0].business for salon in (a, b, c, d)]
    rounds = 3 if small else 10
    with tempfile.TemporaryDirectory(prefix="t379-older-") as folder:
        unpack_base(Path(folder))
        seconds: dict[str, Any] = {"turn": "0.1,0.8", "reading": "0.5,1"}
        # Before the change: old code queues, nothing of T379 runs yet.
        await town.message(everyone, old=True)
        for business in readers[:2]:
            await town.older_call(
                business,
                "aibos_enqueue_v1(:name, cast(:payload as jsonb))",
                name=EXTRACT.name,
                payload=ExtractPayload(
                    source_id=town.source(business), time_zone="UTC"
                ).model_dump_json(),
            )
        before = town.jobs("id")
        async with town.process("old", older=Path(folder), **seconds):
            async with (
                town.process("customers", **seconds),
                town.process("background", **seconds),
            ):
                for number in range(1, rounds):
                    # The old API and the new one, one after the other.
                    await town.message(everyone, old=number % 2 == 0)
                    for business in readers:
                        await town.add(PING, PingPayload(note="new"), business)
                        await town.older_call(
                            business,
                            "aibos_enqueue_v1('sample.ping', cast(:payload as jsonb))",
                            payload='{"note": "old"}',
                        )
                    if number == 1:
                        for business in readers[2:]:
                            await town.read(business)
                    await asyncio.sleep(0.7)
                await town.all_done()
            # Going back: both lanes are stopped, the older worker is left.
            last = len(town.jobs())
            await town.message(everyone)
            await town.all_done()
    ran = {
        name: len([e for e in town.events(name) if e["event"] == "start"])
        for name in ("old", "customers", "background")
    }
    left = town.jobs(
        "id", f"id = any('{{{','.join(before)}}}') and status <> 'succeeded'"
    )
    town.says(f"{len(before)} jobs queued before: {len(left)} not run", not left)
    say(f"  jobs run by each process: {ran}")
    town.says("each of the three ran some", min(ran.values()) > 0)
    say(
        "  then both lanes stopped; the older worker alone ran "
        f"{len(town.jobs()) - last}"
    )
    check_every_message(town, everyone, rounds + 1)
    read = Counter(town.sql("select status from public.knowledge_sources"))
    town.says(f"files read: {dict(read)}", read == {"done": 4})
    say(f"  turn jobs of one contact that overlapped: {overlaps(town.events())}")


async def connections(town: Load, small: bool) -> None:
    say("What both lanes open at full work: 8 turns and 2 readings of 3 parts at once,")
    say("and how long a job waits for a connection, with a spend gate of 2 and of 4.")
    # Other customers for each: one who writes 13 times in ten minutes waits (T320).
    salons = town.salons(*[2] * 24, *[1] * 4)
    readers = [salon[0].business for salon in salons[24:]]
    for gate, twelve in ((2, salons[:12]), (4, salons[12:24])):
        everyone = [c for salon in twelve for c in salon]
        names = [f"customers, gate {gate}", f"background, gate {gate}"]
        seconds: dict[str, Any] = {
            "turn": "0.3,0.3",
            "reading": "0.3,0.3",
            "gate": gate,
        }
        rounds = 2 if small else 8
        with Peak() as peak:
            async with (
                town.process("customers", name=names[0], **seconds),
                town.process("background", name=names[1], **seconds),
            ):
                for _ in range(rounds):
                    await town.message(everyone)
                    for business in readers:
                        await town.read(business)
                    await town.all_done()
        say(f"  a gate of {gate}:")
        peak.report()
        for name in names:
            for event in town.events(name):
                if event["event"] == "pool":
                    waited = [w for w in event["waits"] if w >= 1]
                    say(
                        f"  {name}: {event['whose']} pool taken {len(event['waits'])} "
                        f"times, waited 1 ms or more {len(waited)} times, "
                        f"longest {max(event['waits']):.1f} ms"
                    )
        say(f"  jobs: {dict(Counter(town.jobs()))}")


SCENARIOS = {f.__name__: f for f in (reading, burst, busy, two, older, connections)}


async def run(name: str, small: bool) -> int:
    owner = uuid.uuid4()
    with (
        throwaway_database_with_principal("t379_", auth_user_ids=[owner]) as made,
        tempfile.TemporaryDirectory(prefix="t379-load-") as folder,
    ):
        database, principal = made
        assert principal is not None
        engine = create_engine(settings_for(load_settings(), database), login="worker")
        town = Load(database, principal, owner, engine)
        town.folder, town.counts = Path(folder), Counter()
        began = time.monotonic()
        try:
            await SCENARIOS[name](town, small)
        finally:
            await engine.dispose()
        say(f"  took {time.monotonic() - began:.0f} s")
        return int(town.missed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("scenario", choices=list(SCENARIOS))
    parser.add_argument("--small", action="store_true", help="a quick try")
    asked = parser.parse_args()
    if asked.small:
        say("A SMALL TRY, not the criterion's numbers.")
    raise SystemExit(asyncio.run(run(asked.scenario, asked.small)))
