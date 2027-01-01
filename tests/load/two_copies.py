"""The full numbers of T383's criterion 6: two copies of the API and both workers at
full work, and the most database connections open at one moment. Run by hand.

    uv run --all-packages python -m tests.load.two_copies full [--small]
        [--connections database,gate,webhook]

It makes a throwaway database with every migration on the local stack (`make up`),
starts two real `uvicorn` processes (`api_process.py`) behind `balancer.py` and the two
worker lanes (`lane_process.py`), signs up one throwaway user with local Auth, and drops
it all. Every model call is scripted, under the real spend gate: no key is read, nothing
is paid. It reuses `worker_lanes.Load` (the salons and the workers) and `Peak`.

`--connections` sets the copies' three pools; without it the settings' own numbers hold.

It prints what it measured beside the criterion, and ends 1 when it is missed."""

import argparse
import asyncio
import contextlib
import json
import os
import socket
import sys
import tempfile
import time
import uuid
from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator, Sequence
from pathlib import Path
from typing import Any

import httpx
from aibos_api.core.db import create_engine
from aibos_api.core.settings import (
    LOCAL_TEST_APP_SECRET,
    LOCAL_TEST_VERIFY_TOKEN,
    load_settings,
)
from aibos_api.modules.channels import Customer as Sender
from aibos_api.modules.channels import PayloadBuilder

from tests.integration.conftest import sign_up
from tests.integration.test_businesses import settings_for
from tests.load.balancer import HOST, balancer
from tests.load.worker_lanes import REPO, Load, Peak, most_at_once, say
from tests.support.throwaway_db import psql, throwaway_database_with_principal

CHILD = Path(__file__).with_name("api_process.py")
POOLS = ("database", "gate", "webhook")
# Both workers' pools, from the runbook's table, and what Supabase's sign-in and
# storage services are counted as.
WORKERS_AT_MOST, SERVICES = 28 + 19, 4
TO_STAY_FREE = 10
# Who is connected, by the name each process gives itself, else by login and database.
EVERY_CLIENT = (
    "select coalesce(nullif(application_name, ''), usename || '@' || datname), "
    "count(*) "
    "from pg_stat_activity where backend_type = 'client backend' group by 1"
)
# This script's own: what seeds and looks, not a part of the product.
OWN = ("aibos-tests-admin", "load harness")


class EveryPeak(Peak):
    """`Peak` over every client connection of the server, whoever's."""

    def __init__(self) -> None:
        super().__init__()
        self.product = 0  # the most at one moment, without this script's own
        self.everything = 0
        self.then: dict[str, int] = {}

    def _look(self) -> None:
        while not self._stop.wait(0.02):
            rows = (row.rsplit("|", 1) for row in psql("postgres", EVERY_CLIENT))
            now = {name: int(count) for name, count in rows}
            for name, count in now.items():
                self.of[name] = max(self.of[name], count)
            product = sum(c for n, c in now.items() if n not in OWN)
            if product > self.product:
                self.product, self.then = product, now
            self.everything = max(self.everything, sum(now.values()))
            self.looks += 1


def named(counts: dict[str, int]) -> str:
    return ", ".join(
        f"{name.removeprefix('load ')} {count}"
        for name, count in sorted(counts.items())
    )


class Shops(Load):
    """`worker_lanes.Load` with the token of the user who owns its salons."""

    token: str


# The copies ---------------------------------------------------------------------------


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind((HOST, 0))
        return int(probe.getsockname()[1])


class Copies:
    """The running copies: their processes, what each wrote, and the one address."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.children: list[asyncio.subprocess.Process] = []
        self.url = ""

    def output(self, number: int) -> str:
        return (self.folder / f"copy {number}.out").read_text()

    def events(self, number: int) -> list[dict[str, Any]]:
        file = self.folder / f"copy {number}.jsonl"
        return [json.loads(line) for line in file.read_text().splitlines()]


def environment(town: Load, **extra: str) -> dict[str, str]:
    """What a copy runs on. The real environment wins over the root `.env`."""
    return {
        "PATH": os.environ["PATH"],
        "DATABASE_URL": town.settings.database_url.get_secret_value(),
        "WORKER_DATABASE_URL": town.settings.worker_database_url.get_secret_value(),
        "SUPABASE_URL": town.settings.supabase_url,
        "APP_ENV": "local",
        "ANTHROPIC_API_KEY": "",
        "WHATSAPP_WEBHOOK_ENABLED": "1",
        "WHATSAPP_APP_SECRET": LOCAL_TEST_APP_SECRET,
        "WHATSAPP_VERIFY_TOKEN": LOCAL_TEST_VERIFY_TOKEN,
        "WHATSAPP_QUIET_GAP_SECONDS": "0",
        "LOAD_JOB_ROLE": town.principal.role,
        **extra,
    }


@contextlib.asynccontextmanager
async def copies(
    town: Load, count: int, *, turn: str, **extra: str
) -> AsyncIterator[Copies]:
    """`count` copies behind the balancer, each ended with SIGTERM when the block
    ends."""
    made = Copies(town.folder / "copies")
    made.folder.mkdir()
    ports = [free_port() for _ in range(count)]
    try:
        for number, port in enumerate(ports, 1):
            own = {
                "PGAPPNAME": f"load copy {number}",
                "LOAD_PORT": str(port),
                "LOAD_LOG": str(made.folder / f"copy {number}.jsonl"),
                "LOAD_TURN": turn,
            }
            with (made.folder / f"copy {number}.out").open("w") as out:
                made.children.append(
                    await asyncio.create_subprocess_exec(
                        sys.executable,
                        str(CHILD),
                        cwd=REPO,
                        env=environment(town, **own, **extra),
                        stdout=out,
                        stderr=out,
                    )
                )
        async with httpx.AsyncClient(trust_env=False) as probe:
            for number, port in enumerate(ports, 1):
                async with asyncio.timeout(40):
                    while not await healthy(probe, port):
                        if made.children[number - 1].returncode is not None:
                            raise RuntimeError(made.output(number)[-3000:])
                        await asyncio.sleep(0.1)
        async with balancer(ports) as front:
            made.url = f"http://{HOST}:{front}"
            yield made
    finally:
        for number, child in enumerate(made.children, 1):
            if child.returncode is None:
                child.terminate()
            ended = await asyncio.wait_for(child.wait(), 40)
            if ended != 0:
                say(made.output(number)[-3000:])
                town.says(f"copy {number} ended with {ended}", False)


async def healthy(probe: httpx.AsyncClient, port: int) -> bool:
    try:
        return (await probe.get(f"http://{HOST}:{port}/health")).status_code == 200
    except httpx.TransportError:
        return False


# Full work ----------------------------------------------------------------------------

Tally = Counter[tuple[str, str]]
Request = Callable[[int], Awaitable[httpx.Response]]


async def repeat(
    kind: str, request: Request, until: float, pause: float, tally: Tally
) -> None:
    """One caller: the same kind of request again and again, with a short pause."""
    number = 0
    while time.monotonic() < until:
        number += 1
        try:
            answered = await request(number)
        except httpx.HTTPError as error:
            tally[kind, type(error).__name__] += 1
        else:
            outcome = str(answered.status_code)
            if kind == "answers" and answered.status_code == 200:
                # The stream's last event says how the turn ended.
                ended = "event: done" in answered.text
                outcome = "done" if ended else "failed"
            elif answered.status_code not in (200, 201):
                outcome += " " + answered.json()["error"]["code"]
            tally[kind, outcome] += 1
        await asyncio.sleep(pause)


GOOD = {"answers": "done", "saves": "200", "lists": "200", "webhooks": "200"}
# A send that comes before the last answer's place is given back: the limit, working.
BUSY = ("answers", "429 receptionist_busy")


def problems(text: str) -> Counter[str]:
    """The warnings and errors a process logged, and anything that is not a log line."""
    found: Counter[str] = Counter()
    for line in text.splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            found[f"not a log line: {line[:120]}"] += 1
            continue
        if entry.get("level") in ("WARNING", "ERROR", "CRITICAL"):
            error = entry.get("error") or entry.get("sink_error") or ""
            found[f"{entry.get('message')} {error}".strip()] += 1
    return found


def report_pools(running: Copies) -> int:
    """Each copy's waits for a connection. How many waited out the pool's 3 s."""
    out = 0
    for number in range(1, len(running.children) + 1):
        pools = {
            e["whose"]: e["waits"]
            for e in running.events(number)
            if e["event"] == "pool"
        }
        for name in POOLS:
            taken = pools.get(name, [])
            out += sum(w >= 3000 for w in taken)
            say(
                f"  copy {number}, {name} pool: taken {len(taken)} times, waited 1 ms "
                f"or more {sum(w >= 1 for w in taken)} times, longest "
                f"{max(taken, default=0):.0f} ms"
            )
    return out


def report_connections(town: Shops, peak: EveryPeak, per_copy: int) -> None:
    most, reserved = (
        int(psql("postgres", f"show {name}")[0])
        for name in ("max_connections", "superuser_reserved_connections")
    )
    say(
        f"  max_connections {most}, {reserved} kept for superusers: "
        f"{most - reserved} for everyone ({peak.looks} looks at pg_stat_activity)"
    )
    say(f"  each at most: {named(peak.of)}")
    say(
        f"  all client connections at one moment, at most: {peak.everything} (this "
        f"script's own among them), {peak.product} without them"
    )
    say(f"  at that moment: {named(peak.then)}")
    free = most - reserved - peak.product
    town.says(
        f"free at the peak: {free} (at least {TO_STAY_FREE})", free >= TO_STAY_FREE
    )
    worst = 2 * per_copy + WORKERS_AT_MOST + SERVICES
    say(
        f"  by the pools, at most: 2 x {per_copy} + {WORKERS_AT_MOST} (workers) + "
        f"{SERVICES} (sign-in and storage) = {worst} of {most - reserved}"
    )


async def full(town: Shops, small: bool, connections: Sequence[int] | None) -> None:
    salons, others = (2, 4) if small else (8, 12)
    seconds = 8 if small else 30
    say(f"Criterion 6: {5 * salons // 2} answers on each of two copies, with saves,")
    say(f"lists and webhooks, and both workers busy, for {seconds} s.")
    limits = {"BRAIN_WRITE_RATE_LIMIT": "100000", "PLAYGROUND_DAILY_CAP_USD": "100"}
    if connections is not None:
        names = (
            "API_DATABASE_CONNECTIONS",
            "API_SPEND_GATE_CONNECTIONS",
            "API_WEBHOOK_CONNECTIONS",
        )
        limits |= dict(zip(names, map(str, connections), strict=True))
        say(f"  the copies' pools asked for: {', '.join(map(str, connections))}")
    made = town.salons(*[1] * salons, *[8] * others)
    chatting = [salon[0].business for salon in made[:salons]]
    whatsapp = made[salons:]
    senders = [
        (
            PayloadBuilder(
                LOCAL_TEST_APP_SECRET, f"sim.{salons + at}", id_prefix=f"wamid.{at}"
            ),
            [
                Sender(user_id=c.address, phone=f"97250{c.number:07d}", name=None)
                for c in salon
            ],
        )
        for at, salon in enumerate(whatsapp)
    ]
    headers = {"Authorization": f"Bearer {town.token}"}
    tally: Tally = Counter()
    async with (
        town.process("customers", turn="1,1"),
        town.process("background", reading="2,2"),
        copies(town, 2, turn="1,3", **limits) as running,
        contextlib.AsyncExitStack() as stack,
    ):

        async def client() -> httpx.AsyncClient:
            """A caller with a connection of its own, which stays on its copy."""
            one = httpx.AsyncClient(
                base_url=running.url, headers=headers, trust_env=False, timeout=60
            )
            return await stack.enter_async_context(one)

        with EveryPeak() as peak:
            # The chats first, one connection each: half land on each copy.
            chats = []
            for business in chatting:
                for _ in range(5):
                    caller = await client()
                    path = f"/v1/businesses/{business}/conversations"
                    started = await caller.post(path, json={})
                    assert started.status_code == 201, started.text
                    chat = f"{path}/{started.json()['conversation_id']}"
                    chats.append((caller, business, chat))
            for salon in whatsapp:
                for _ in range(1 if small else 3):
                    await town.read(salon[0].business)
            savers = [await client() for _ in chatting]
            listers = [await client() for _ in chatting]
            posters = [await client() for _ in range(2 if small else 8)]
            until = time.monotonic() + seconds

            def answer(caller: httpx.AsyncClient, chat: str) -> Request:
                return lambda n: caller.post(
                    f"{chat}/messages",
                    json={"message_key": str(uuid.uuid4()), "text": f"הודעה {n}"},
                )

            def save(caller: httpx.AsyncClient, business: uuid.UUID) -> Request:
                path = f"/v1/businesses/{business}/brain/location"
                return lambda n: caller.put(path, json={"city": f"עיר {n}"})

            def show(caller: httpx.AsyncClient, at: int) -> Request:
                _, business, chat = chats[at * 5]
                pages = (
                    "/v1/businesses",
                    f"/v1/businesses/{business}/brain",
                    f"/v1/businesses/{business}/conversations",
                    chat,
                )
                return lambda n: caller.get(pages[n % len(pages)])

            def deliver(caller: httpx.AsyncClient, at: int) -> Request:
                async def send(n: int) -> httpx.Response:
                    # Each poster goes over the salons and their customers in turn.
                    builder, people = senders[(at + n) % len(senders)]
                    who = people[(at + n // len(senders)) % len(people)]
                    delivery = builder.deliver(
                        builder.text(
                            f"הודעה {n}",
                            customer=who,
                            message_id=f"wamid.{at}.{n}",
                        )
                    )
                    return await caller.post(
                        "/v1/webhooks/whatsapp",
                        content=delivery.body,
                        headers=delivery.headers,
                    )

                return send

            async with asyncio.TaskGroup() as group:
                for caller, _, chat in chats:
                    group.create_task(
                        repeat("answers", answer(caller, chat), until, 0.2, tally)
                    )
                for at, (caller, business) in enumerate(
                    zip(savers, chatting, strict=True)
                ):
                    group.create_task(
                        repeat("saves", save(caller, business), until, 0.05, tally)
                    )
                    group.create_task(
                        repeat("lists", show(listers[at], at), until, 0.05, tally)
                    )
                for at, caller in enumerate(posters):
                    group.create_task(
                        repeat("webhooks", deliver(caller, at), until, 0.2, tally)
                    )
            await town.all_done(100)

    for kind in GOOD:
        found = {o: n for (k, o), n in sorted(tally.items()) if k == kind}
        say(f"  {kind}: {found}")
    failed = sum(
        count
        for (kind, outcome), count in tally.items()
        if outcome != GOOD[kind] and (kind, outcome) != BUSY
    )
    town.says(f"requests that failed: {failed}", failed == 0)
    town.says(
        "every kind of request got through",
        all(tally[kind, good] for kind, good in GOOD.items()),
    )
    at_once = [most_at_once(running.events(n)) for n in (1, 2)]
    half = 5 * salons // 2
    both = at_once == [half, half]
    town.says(f"answers at once on each copy: {at_once} ({half})", both)
    jobs = Counter(town.jobs())
    say(
        f"  worker jobs: {dict(jobs)}; customer turns at once: "
        f"{most_at_once(town.events('customers'))}; readings ran: "
        f"{sum(e['event'] == 'start' for e in town.events('background'))}"
    )
    town.says("every job succeeded", set(jobs) == {"succeeded"})
    # A turn that fails is still a job that succeeded: the chats say it themselves.
    (failed_turns,) = town.sql(
        "select count(*) from public.conversation_events where kind = 'turn_failed'"
    )
    town.says(f"turns that failed: {failed_turns}", failed_turns == "0")
    waited_out = report_pools(running)
    town.says(f"waits of 3 s or more for a connection: {waited_out}", waited_out == 0)
    logs = {f"copy {n}": running.output(n) for n in (1, 2)}
    logs |= {
        lane: (town.folder / f"{lane}.out").read_text()
        for lane in ("customers", "background")
    }
    quiet = True
    for name, text in logs.items():
        if found_there := problems(text):
            quiet = False
            say(f"  {name} logged: {dict(found_there.most_common(8))}")
    town.says("no process logged a warning or an error", quiet)
    pools = connections or (
        town.settings.api_database_connections,
        town.settings.api_spend_gate_connections,
        town.settings.api_webhook_connections,
    )
    report_connections(town, peak, sum(pools))


SCENARIOS = {"full": full}


@contextlib.contextmanager
def throwaway_user() -> Iterator[Any]:
    """A user of local Auth for this run. The integration tests' prefix, so a run that
    was killed is swept by their next one."""
    user = sign_up(load_settings(), f"t007-load-{uuid.uuid4().hex[:10]}@example.com")
    try:
        yield user
    finally:
        psql("postgres", f"delete from auth.users where id = '{user.id}'")


async def run(name: str, small: bool, connections: Sequence[int] | None) -> int:
    os.environ["PGAPPNAME"] = "load harness"  # this process's own connections
    with (
        throwaway_user() as user,
        throwaway_database_with_principal("t383_", auth_user_ids=[user.id]) as made,
        tempfile.TemporaryDirectory(prefix="t383-load-") as folder,
    ):
        database, principal = made
        assert principal is not None
        engine = create_engine(settings_for(load_settings(), database), login="worker")
        town = Shops(database, principal, user.id, engine)
        town.folder, town.counts = Path(folder), Counter()
        town.token = user.token
        began = time.monotonic()
        try:
            await SCENARIOS[name](town, small, connections)
        finally:
            await engine.dispose()
        say(f"  took {time.monotonic() - began:.0f} s")
        return int(town.missed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("scenario", choices=list(SCENARIOS))
    parser.add_argument("--small", action="store_true", help="a quick try")
    parser.add_argument(
        "--connections",
        type=lambda given: [int(n) for n in given.split(",")],
        help="the copies' pools: database,gate,webhook",
    )
    asked = parser.parse_args()
    if asked.small:
        say("A SMALL TRY, not the criterion's numbers.")
    raise SystemExit(asyncio.run(run(asked.scenario, asked.small, asked.connections)))
