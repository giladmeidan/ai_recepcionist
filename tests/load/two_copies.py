"""T383 with two real copies of the API. Run by hand.

    uv run --all-packages python -m tests.load.two_copies SCENARIO [--small]

- `limits`: criteria 1 and 2, the per-user limits at the default numbers, with copies
  restarted in the middle.
- `places`: criteria 3 and 7, a salon's answers, and a copy killed with `kill -9`.
- `writes`: criterion 5, what the count in the database adds to a Brain change.
- `full`: criterion 6, both copies and both workers at full work, and the most database
  connections open at one moment. `--connections database,gate,webhook` sets the
  copies' three pools; without it the settings' own numbers hold.
- `web`: for a person to try in a browser: two web apps in front of the two copies,
  left running until Ctrl-C.

It makes a throwaway database with every migration on the local stack (`make up`),
starts real `uvicorn` processes (`api_process.py`) behind `balancer.py`, signs up one
throwaway user with local Auth, and drops it all. Every model call is scripted, under
the real spend gate: no key is read, nothing is paid. It reuses `worker_lanes.Load`
(the salons and the workers) and `Peak`.

`--small` is a quick try: fewer requests, and rows aged where the full run waits.
It prints what it measured beside the criterion, and ends 1 when one is missed."""

import argparse
import asyncio
import contextlib
import json
import os
import re
import signal
import socket
import statistics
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
from tests.integration.test_brain_routes import PUBLISH
from tests.integration.test_businesses import Seed, seed, settings_for
from tests.integration.test_receptionist_turn import publish_as_postgres
from tests.integration.test_snapshots import fill
from tests.load.balancer import HOST, balancer
from tests.load.worker_lanes import REPO, Load, Peak, most_at_once, say
from tests.support.throwaway_db import psql, throwaway_database_with_principal

sys.path.insert(0, str(REPO / "scripts"))  # `demo_salon` is a script, not a package
from demo_salon import refusal

CHILD = Path(__file__).with_name("api_process.py")
POOLS = ("database", "gate", "webhook")
# Both workers' pools, from the runbook's table, and what Supabase's sign-in and
# storage services are counted as.
WORKERS_AT_MOST, SERVICES = 30 + 19, 4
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
    """The copies of the API: their processes, what each wrote, and the one address in
    front of them (`url`; `urls` go straight to each). Copies are numbered from 1."""

    def __init__(self, town: Shops, folder: Path, each: Sequence[dict[str, str]]):
        self.town, self.folder, self.each = town, folder, each
        self.ports = [free_port() for _ in each]
        self.urls = [f"http://{HOST}:{port}" for port in self.ports]
        self.url = ""
        self.served: Counter[int] = Counter()  # connections the balancer gave each
        self.running: dict[int, asyncio.subprocess.Process] = {}

    async def start(self, number: int) -> None:
        with (self.folder / f"copy {number}.out").open("a") as out:
            child = await asyncio.create_subprocess_exec(
                sys.executable,
                str(CHILD),
                cwd=REPO,
                env=environment(self.town, **self.each[number - 1]),
                stdout=out,
                stderr=out,
                start_new_session=True,  # Ctrl-C reaches this script, which stops it
            )
        self.running[number] = child
        async with (
            httpx.AsyncClient(trust_env=False) as probe,
            asyncio.timeout(40),
        ):
            while not await healthy(probe, self.ports[number - 1]):
                if child.returncode is not None:
                    raise RuntimeError(self.output(number)[-3000:])
                await asyncio.sleep(0.1)

    async def stop(self, number: int) -> None:
        child = self.running.pop(number)
        if child.returncode is None:
            child.terminate()
        ended = await asyncio.wait_for(child.wait(), 40)
        if ended != 0:
            say(self.output(number)[-3000:])
            self.town.says(f"copy {number} ended with {ended}", False)

    async def kill(self, number: int) -> None:
        """`kill -9`: nothing of the process's own runs."""
        child = self.running.pop(number)
        child.kill()
        await child.wait()

    def output(self, number: int) -> str:
        return (self.folder / f"copy {number}.out").read_text()

    def events(self, number: int) -> list[dict[str, Any]]:
        file = self.folder / f"copy {number}.jsonl"
        return [json.loads(line) for line in file.read_text().splitlines()]

    def started(self, number: int) -> int:
        """How many model calls the copy has begun."""
        file = self.folder / f"copy {number}.jsonl"
        return file.read_text().count('"event": "start"') if file.exists() else 0

    def quiet(self) -> None:
        """No copy logged a warning or an error."""
        found = False
        for number in range(1, len(self.ports) + 1):
            if there := problems(self.output(number)):
                found = True
                say(f"  copy {number} logged: {dict(there.most_common(8))}")
        self.town.says("no copy logged a warning or an error", not found)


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
    town: Shops,
    count: int = 2,
    *,
    turn: str = "0,0",
    each: Sequence[dict[str, str]] = (),
    **extra: str,
) -> AsyncIterator[Copies]:
    """`count` copies behind the balancer, each ended with SIGTERM when the block
    ends. `extra` is every copy's environment, `each` one copy's own."""
    folder = town.folder / "copies"
    folder.mkdir()
    made = Copies(
        town,
        folder,
        [
            {
                "PGAPPNAME": f"load copy {n}",
                "LOAD_PORT": "",
                "LOAD_LOG": str(folder / f"copy {n}.jsonl"),
                "LOAD_TURN": turn,
                **extra,
                **(each[n - 1] if each else {}),
            }
            for n in range(1, count + 1)
        ],
    )
    for own, port in zip(made.each, made.ports, strict=True):
        own["LOAD_PORT"] = str(port)
    try:
        for number in range(1, count + 1):
            await made.start(number)
        async with balancer(made.ports, made.served) as front:
            made.url = f"http://{HOST}:{front}"
            yield made
    finally:
        for number in list(made.running):
            await made.stop(number)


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
    for number in range(1, len(running.ports) + 1):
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
    left = most - reserved - worst
    town.says(
        f"by the pools, at most: 2 x {per_copy} + {WORKERS_AT_MOST} (workers) + "
        f"{SERVICES} (sign-in and storage) = {worst} of {most - reserved}, {left} free "
        f"(at least {TO_STAY_FREE})",
        left >= TO_STAY_FREE,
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
        copies(town, 2, turn="1,3", each=(), **limits) as running,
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


# The per-user limits (criteria 1 and 2) -------------------------------------------

# kind -> (method, path, body, what an allowed one answers, the setting's name)
KINDS: dict[str, tuple[str, str, Any, int, str]] = {
    "Brain changes": (
        "PUT",
        "brain/location",
        {"city": "חיפה"},
        200,
        "brain_write",
    ),
    # Its own count, with the Brain's numbers.
    "diary changes": ("PUT", "diary/settings", {}, 200, "brain_write"),
    # Counted, then refused by the publish gate: there is no simulation of the draft.
    "publishes": (PUBLISH[0], "snapshots", PUBLISH[2], 409, "publish"),
    "practice starts": (
        "POST",
        "conversations",
        {"draft": True},
        201,
        "draft_start",
    ),
}
OVER = 10  # asked for above the limit


def fresh(town: Shops, url: str) -> httpx.AsyncClient:
    """A caller that opens a connection for every request: they take turns."""
    return httpx.AsyncClient(
        base_url=url,
        headers={"Authorization": f"Bearer {town.token}"},
        trust_env=False,
        timeout=60,
        limits=httpx.Limits(max_keepalive_connections=0),
    )


def time_passes(town: Shops, seconds: float, kind: str | None = None) -> None:
    """The counts (of one kind) are `seconds` older: the database's clock is the only
    one."""
    town.sql(
        "update private.limit_uses "
        f"set expires_at = expires_at - make_interval(secs => {seconds})"
        + (f" where kind = '{kind}'" if kind else "")
    )


async def limits(town: Shops, small: bool, pools: Sequence[int] | None) -> None:
    say("Criteria 1 and 2: each limit spread over two copies, then copies restarted.")
    (business,) = seed(town.target, Seed(town.owner, "S0"))
    fill(town.target, business)
    async with (
        copies(town, 2) as running,
        fresh(town, running.url) as caller,
    ):

        async def ask(kind: str, count: int) -> list[httpx.Response]:
            method, path, body, _, _ = KINDS[kind]
            at_a_time = asyncio.Semaphore(10)

            async def one() -> httpx.Response:
                async with at_a_time:
                    url = f"/v1/businesses/{business}/{path}"
                    return await caller.request(method, url, json=body)

            return list(await asyncio.gather(*(one() for _ in range(count))))

        for kind, (_, _, _, allowed, setting) in KINDS.items():
            limit = getattr(town.settings, f"{setting}_rate_limit")
            window = getattr(town.settings, f"{setting}_rate_window_seconds")
            before = Counter(running.served)
            answers = await ask(kind, limit + OVER)
            took = running.served - before
            statuses = Counter(a.status_code for a in answers)
            waits = [
                int(a.headers["retry-after"]) for a in answers if a.status_code == 429
            ]
            on_each = " and ".join(str(took[port]) for port in running.ports)
            say(
                f"  {kind}: {limit + OVER} asked ({on_each} on the copies), answered "
                f"{dict(statuses)}, Retry-After {min(waits, default=0)} to "
                f"{max(waits, default=0)} s"
            )
            town.says(
                f"{kind}: exactly {limit} in {window:.0f} s, the other {OVER} get 429",
                statuses == {allowed: limit, 429: OVER}
                and all(window - 30 <= w <= window for w in waits),
            )

        for restarted in ([1], [2], [1, 2]):
            for number in restarted:
                await running.stop(number)
            for number in restarted:
                await running.start(number)
            got = {
                kind: dict(Counter(a.status_code for a in await ask(kind, 2)))
                for kind in KINDS
            }
            say(f"  after restarting copy {restarted}: {got}")
            town.says(
                f"copy {restarted} restarted: no new allowance for any kind",
                all(found == {429: 2} for found in got.values()),
            )

        # The waiting time is true: short of it refused, after it one passes.
        kind = "Brain changes"
        allowed = KINDS[kind][3]
        (refused,) = await ask(kind, 1)
        wait = int(refused.headers.get("retry-after", 0))
        short = max(wait - 5, 0)
        if small:
            time_passes(town, short)
        else:
            await asyncio.sleep(short)
        (early,) = await ask(kind, 1)
        left = int(early.headers.get("retry-after", 0))
        if small:
            time_passes(town, left)
        else:
            await asyncio.sleep(left)
        (after,) = await ask(kind, 1)
        say(
            f"  {kind}: told to wait {wait} s; {short} s later {early.status_code} "
            f"({left} s left); after that {after.status_code}"
            f"{' (rows aged, not waited)' if small else ' (waited)'}"
        )
        town.says(
            "the waiting time it was told is true",
            early.status_code == 429
            and 1 <= left <= 6
            and after.status_code == allowed,
        )
        # The ten minutes of the other two are not waited out: their rows are aged.
        for kind in ("publishes", "practice starts"):
            (refused,) = await ask(kind, 1)
            wait = int(refused.headers.get("retry-after", 0))
            time_passes(town, wait, KINDS[kind][4])
            (after,) = await ask(kind, 1)
            town.says(
                f"{kind}: passes once the {wait} s it was told are over "
                f"(rows aged, not waited): {after.status_code}",
                refused.status_code == 429 and after.status_code == KINDS[kind][3],
            )
        running.quiet()


# A salon's places, and a copy killed (criteria 3 and 7) ---------------------------

LIVE_PLACES = (
    "select count(*) from private.limit_uses "
    "where kind = 'turn' and expires_at > clock_timestamp()"
)
SAID = "כמה עולה תספורת?"


async def poll(done: Callable[[], bool], seconds: float) -> None:
    async with asyncio.timeout(seconds):
        while not done():
            await asyncio.sleep(0.1)


async def places(town: Shops, small: bool, pools: Sequence[int] | None) -> None:
    turn = 3 if small else 8
    say("Criteria 3 and 7: a salon's answers over two copies, and one copy killed.")
    say(f"Each answer's model takes {turn} s.")
    (business,) = seed(town.target, Seed(town.owner, "S0"))
    publish_as_postgres(town.target, business, town.owner, 1, "120.00")
    chats_of = f"/v1/businesses/{business}/conversations"

    def held() -> int:
        return int(town.sql(LIVE_PLACES)[0])

    def started(running: Copies) -> int:
        return running.started(1) + running.started(2)

    async with (
        copies(
            town, 2, turn=f"{turn},{turn}", PLAYGROUND_DAILY_CAP_USD="100"
        ) as running,
        fresh(town, running.url) as either,
        fresh(town, running.urls[0]) as first,
        fresh(town, running.urls[1]) as second,
    ):

        async def chats(count: int) -> list[str]:
            made = [await either.post(chats_of, json={}) for _ in range(count)]
            return [f"{chats_of}/{m.json()['conversation_id']}" for m in made]

        async def send(caller: httpx.AsyncClient, chat: str) -> str:
            """How one message ended: done, failed, busy, or the broken line."""
            try:
                answered = await caller.post(
                    f"{chat}/messages",
                    json={"message_key": str(uuid.uuid4()), "text": SAID},
                )
            except httpx.HTTPError as error:
                return type(error).__name__
            if answered.status_code == 200:
                return "done" if "event: done" in answered.text else "failed"
            return f"{answered.status_code} {answered.json()['error']['code']}"

        async def at_once(count: int, *over: httpx.AsyncClient) -> Counter[str]:
            """`count` messages at the same moment, in new chats, the callers in
            turn."""
            new = await chats(count)
            return Counter(
                await asyncio.gather(
                    *(send(over[n % len(over)], c) for n, c in enumerate(new))
                )
            )

        busy = "429 receptionist_busy"
        six = await at_once(6, first, second)
        on_each = [running.started(1), running.started(2)]
        say(f"  six at once: {dict(six)}; model calls on the copies: {on_each}")
        town.says(
            "five run and one is refused as busy",
            six == {"done": 5, busy: 1} and sum(on_each) == 5 and all(on_each),
        )
        await poll(lambda: held() == 0, 10)

        dying, living = await chats(3), await chats(2)
        before = started(running)
        on_first = [asyncio.create_task(send(first, c)) for c in dying]
        on_second = [asyncio.create_task(send(second, c)) for c in living]
        await poll(lambda: started(running) == before + 5, turn)
        await running.kill(1)
        killed = time.monotonic()

        stored = await either.get(dying[0])
        read_ms = (time.monotonic() - killed) * 1000
        there = stored.status_code == 200 and SAID in json.dumps(
            stored.json(), ensure_ascii=False
        )
        lists = Counter(
            [(await either.get("/v1/businesses")).status_code for _ in range(20)]
        )
        say(
            f"  copy 1 killed with five answers running. A chat it was answering, read "
            f"through the balancer {read_ms:.0f} ms later: {stored.status_code}; 20 "
            f"more requests: {dict(lists)}"
        )
        town.says("the stored chat can be read at once", there and read_ms < 2000)
        town.says("new requests are answered by the other copy", lists == {200: 20})

        cut = await asyncio.gather(*on_first)
        finished = Counter(await asyncio.gather(*on_second))
        await poll(lambda: held() == 3, 10)
        three = await at_once(3, either)
        say(
            f"  the killed copy's sends ended {dict(Counter(cut))}, the other's "
            f"{dict(finished)}; places still held: 3; then three at once: {dict(three)}"
        )
        town.says(
            "the other copy's answers ended, and the dead copy's three places are "
            "still taken (two of three run)",
            finished == {"done": 2} and three == {"done": 2, busy: 1},
        )
        await poll(lambda: held() == 3, 10)

        if small:
            time_passes(town, 120)
            say("  the dead copy's rows aged by 120 s, not waited")
        await poll(lambda: held() == 0, 125)
        freed = time.monotonic() - killed
        five = await at_once(5, either)
        say(
            f"  no place held {freed:.1f} s after the kill; five at once then: "
            f"{dict(five)}"
        )
        town.says(
            "the dead copy's places are free within the 120 s of an answer",
            five == {"done": 5} and freed <= 120.5,  # the poll's own grain
        )
        running.quiet()


# What the count adds to a change (criterion 5) ------------------------------------


async def writes(town: Shops, small: bool, pools: Sequence[int] | None) -> None:
    saves = 40 if small else 300
    say(
        f"Criterion 5: {saves} Brain changes on a copy that counts in the database and "
        "on one that counts in its memory, one after the other in turn."
    )
    (business,) = seed(town.target, Seed(town.owner, "S0"))
    path = f"/v1/businesses/{business}/brain/location"
    headers = {"Authorization": f"Bearer {town.token}"}
    async with (
        copies(
            town,
            2,
            each=[{}, {"LOAD_LIMITS": "memory"}],
            BRAIN_WRITE_RATE_LIMIT="100000",
        ) as running,
        contextlib.AsyncExitStack() as stack,
    ):
        callers = [
            await stack.enter_async_context(
                httpx.AsyncClient(base_url=url, headers=headers, trust_env=False)
            )
            for url in running.urls
        ]
        taken: list[list[float]] = [[], []]
        warm = 10
        for n in range(warm + saves):
            for which in (0, 1) if n % 2 else (1, 0):
                began = time.perf_counter()
                saved = await callers[which].put(path, json={"city": f"עיר {n}"})
                assert saved.status_code == 200, saved.text
                if n >= warm:
                    taken[which].append((time.perf_counter() - began) * 1000)
        running.quiet()
    for name, found in zip(("database", "memory"), taken, strict=True):
        say(
            f"  {name}: median {statistics.median(found):.1f} ms, 95th "
            f"{statistics.quantiles(found, n=20)[-1]:.1f} ms over {len(found)}"
        )
    (rows,) = town.sql(
        "select count(*) from private.limit_uses where kind = 'brain_write'"
    )
    town.says(
        f"only the first copy's changes were counted in the database: {rows} rows",
        rows == str(warm + saves),
    )
    added = statistics.median(taken[0]) - statistics.median(taken[1])
    town.says(f"added to a change, median: {added:.1f} ms (at most 10)", added <= 10)


# Two web apps in front of the two copies, for a person ----------------------------


def web_environment(api: str) -> dict[str, str]:
    """As the browser tests start a web server: no secret of this shell."""
    secret = re.compile(
        r"^AIBOS_|SECRET|PASSWORD|TOKEN|API_KEY|DATABASE_URL", re.IGNORECASE
    )
    kept = {k: v for k, v in os.environ.items() if not secret.search(k)}
    return kept | {"API_BASE_URL": api, "NEXT_TELEMETRY_DISABLED": "1"}


@contextlib.asynccontextmanager
async def web_apps(town: Shops, api: str) -> AsyncIterator[str]:
    """Two `next start` of the one build behind a balancer; yields its address."""
    ports = [free_port(), free_port()]
    running = []
    try:
        for number, port in enumerate(ports, 1):
            with (town.folder / f"web {number}.out").open("w") as out:
                running.append(
                    await asyncio.create_subprocess_exec(
                        *("pnpm", "--config.verify-deps-before-run=error"),
                        *("--filter", "@aibos/web", "--fail-if-no-match"),
                        *("run", "start", "-p", str(port)),
                        cwd=REPO,
                        env=web_environment(api),
                        stdout=out,
                        stderr=out,
                        start_new_session=True,
                    )
                )
        async with (
            httpx.AsyncClient(trust_env=False, timeout=30) as probe,
            asyncio.timeout(60),
        ):
            for port in ports:
                while True:
                    try:
                        await probe.get(f"http://{HOST}:{port}/sign-in")
                        break
                    except httpx.TransportError:
                        await asyncio.sleep(0.2)
        async with balancer(ports) as front:
            yield f"http://{HOST}:{front}"
    finally:
        for child in running:
            # `pnpm` starts `next` as a child of its own: the whole group ends.
            with contextlib.suppress(ProcessLookupError):
                os.killpg(child.pid, signal.SIGTERM)
            await child.wait()


async def web(town: Shops, small: bool, pools: Sequence[int] | None) -> None:
    if not small or not (REPO / "apps/web/.next/BUILD_ID").exists():
        say("  make build ...")
        log = town.folder / "build.out"
        with log.open("w") as out:
            build = await asyncio.create_subprocess_exec(
                "make", "build", cwd=REPO, stdout=out, stderr=out
            )
        if await build.wait() != 0:
            raise RuntimeError(log.read_text()[-3000:])
    (business,) = seed(town.target, Seed(town.owner, "מספרת שני עותקים"))
    fill(town.target, business)
    publish_as_postgres(town.target, business, town.owner, 1, "120.00")
    password = f"Pw-{uuid.uuid4().hex}"  # local Auth only, and deleted at the end
    (email,) = psql(
        "postgres",
        "update auth.users set encrypted_password = "
        f"extensions.crypt('{password}', extensions.gen_salt('bf')) "
        f"where id = '{town.owner}' returning email",
    )[:1]
    async with (
        copies(town, 2, turn="1,2") as running,
        web_apps(town, running.url) as address,
    ):
        async with httpx.AsyncClient(trust_env=False, timeout=30) as probe:
            page = await probe.get(f"{address}/sign-in")
            health = await probe.get(f"{running.url}/health")
        town.says(
            f"sign-in page {page.status_code}, API {health.status_code}",
            page.status_code == 200 and health.status_code == 200,
        )
        say(f"  open {address}/sign-in")
        say(f"  email {email}")
        say(f"  password {password}")
        say(f"  the salon: {address}/businesses/{business}/details")
        if not small:
            say("  running until Ctrl-C")
            stop = asyncio.Event()
            for wanted in (signal.SIGINT, signal.SIGTERM):
                asyncio.get_running_loop().add_signal_handler(wanted, stop.set)
            await stop.wait()
        running.quiet()


SCENARIOS = {
    "limits": limits,
    "places": places,
    "writes": writes,
    "full": full,
    "web": web,
}


@contextlib.contextmanager
def throwaway_user() -> Iterator[Any]:
    """A user of local Auth for this run. The integration tests' prefix, so a run that
    was killed is swept by their next one. Nobody is signed up unless Auth and both
    database addresses are on this computer (the demo script's check)."""
    settings = load_settings()
    if why := refusal(settings):
        raise SystemExit(f"The load run needs the local stack. {why}")
    user = sign_up(settings, f"t007-load-{uuid.uuid4().hex[:10]}@example.com")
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
