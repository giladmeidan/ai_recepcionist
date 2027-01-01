"""The watch as a worker process runs it (T381, acceptance criteria 7 to 10 and 12), on
a throwaway database with every migration: the real functions, the worker's own login,
the real queue, and the fake alert port. Rows are aged and the watch's clock is moved;
nothing waits for a limit."""

import asyncio
import json
import logging
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import procrastinate
import pytest
from aibos_api.app import create_app
from aibos_api.core.alerts import AlertPhase, FakeAlerts, compose
from aibos_api.core.db import create_engine, create_session_factory
from aibos_api.core.jobs.business import JobScope, business_scope
from aibos_api.core.jobs.port import Binding, JobContext, Lane
from aibos_api.core.jobs.procrastinate_adapter import ProcrastinateJobQueue
from aibos_api.core.settings import Settings, load_settings
from aibos_api.modules.channels.jobs import WHATSAPP_TURN, WhatsappTurnPayload
from aibos_api.modules.llm import DatabasePlatformSpend
from aibos_api.modules.sources.jobs import READ_WEBSITE, ReadWebsitePayload
from aibos_api.modules.sources.website_job import read_website_source
from aibos_workers import lanes, watch
from aibos_workers.worker import Options, _run, watch_transaction
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.test_businesses import AuthUsers, settings_for
from tests.integration.test_website_job import ADDRESS, HOST, unreachable
from tests.support.smtp_sink import Sink, mail_server
from tests.support.throwaway_db import (
    JobPrincipal,
    throwaway_database_with_principal,
)
from tests.support.watch_world import PLANTED, World

pytestmark = pytest.mark.anyio


@pytest.fixture(scope="module")
def principal_db(auth_users: AuthUsers) -> Iterator[tuple[str, JobPrincipal]]:
    with throwaway_database_with_principal(
        "t381w_", auth_user_ids=[user.id for user in auth_users]
    ) as (name, principal):
        assert principal is not None
        yield name, principal


@pytest.fixture
def world(
    principal_db: tuple[str, JobPrincipal], auth_users: AuthUsers
) -> Iterator[World]:
    made = World(principal_db[0], auth_users[0].id)
    made.clear()
    yield made
    made.clear()


class Clock:
    now = 0.0

    def __call__(self) -> float:
        return self.now


class Watchers:
    """Worker processes' watches on the throwaway database, each on its own engine."""

    def __init__(self, database: str, principal: JobPrincipal) -> None:
        self.settings = settings_for(load_settings(), database)
        self.principal = principal
        self.queue = ProcrastinateJobQueue(
            self.settings, [b.definition for b in lanes.HANDLERS]
        )
        self.alerts = FakeAlerts()
        self.engines: list[AsyncEngine] = []

    def engine(self) -> AsyncEngine:
        made = create_engine(self.settings, login="worker", connections=2)
        self.engines.append(made)
        return made

    def transaction(self) -> watch.Transaction:
        return watch_transaction(create_session_factory(self.engine()))

    def watch(
        self,
        served: tuple[str, ...] = watch.LANES,
        *,
        uptime: float = 1000.0,
        settings: Settings | None = None,
    ) -> watch.Watch:
        settings = settings or self.settings
        engine = self.engine()
        scope: JobScope = business_scope(self.engine(), job_role=self.principal.role)
        spend = DatabasePlatformSpend(
            engine,
            per_business_ceiling_usd=settings.platform_per_business_ceiling_usd(),
            deadline_seconds=10,
        )
        clock = Clock()
        made = watch.Watch(
            settings,
            served=served,
            transaction=watch_transaction(create_session_factory(engine)),
            spent=lambda: spend.spent(settings.llm_spend_window_seconds),
            pick_up=lambda one: watch.queue_turn(scope, self.queue, one),
            clock=clock,
        )
        clock.now = uptime
        return made

    async def deliver(self) -> None:
        await watch.deliver(self.transaction(), self.alerts)

    def sent(self) -> list[tuple[str, AlertPhase, int]]:
        return [(a.kind, a.phase, a.count) for a in self.alerts.sent]


@pytest.fixture
async def watchers(
    principal_db: tuple[str, JobPrincipal],
) -> AsyncIterator[Watchers]:
    made = Watchers(*principal_db)
    try:
        yield made
    finally:
        for engine in made.engines:
            await engine.dispose()


def everything_waiting(world: World, salons: int, customers: int) -> None:
    for _ in range(salons):
        salon = world.salon()
        for _ in range(customers):
            world.message(salon, world.customer(salon))


def jobs(world: World) -> list[str]:
    return world.sql(
        "select queueing_lock from procrastinate.procrastinate_jobs order by id"
    )


STARTED, ENDED, REMINDER = AlertPhase.STARTED, AlertPhase.ENDED, AlertPhase.REMINDER


async def test_200_customers_of_20_salons_are_one_alert_at_the_start_and_one_at_the_end(
    world: World, watchers: Watchers
) -> None:
    everything_waiting(world, salons=20, customers=10)
    looking = watchers.watch()
    for _ in range(3):
        await looking.tick()
        await watchers.deliver()
    assert watchers.sent() == [("message_unanswered", STARTED, 200)]
    # Each got her job back once: a tick's limit of 100, then the rest.
    assert len(jobs(world)) == len(set(jobs(world))) == 200
    world.sql("update public.channel_messages set handled_as = 'ignored'")
    for _ in range(2):
        await looking.tick()
        await watchers.deliver()
    assert watchers.sent()[1:] == [("message_unanswered", ENDED, 200)]
    ended = watchers.alerts.sent[-1]
    assert ended.until is not None and ended.until >= ended.since
    assert ended.since == watchers.alerts.sent[0].since


async def test_two_watching_processes_send_one_alert(
    world: World, watchers: Watchers
) -> None:
    everything_waiting(world, salons=2, customers=3)
    world.sql("select private.watch_beat(array['customers', 'background'])")
    first, second = watchers.watch(("customers",)), watchers.watch(("background",))
    for _ in range(3):
        await asyncio.gather(first.tick(), second.tick())
        await asyncio.gather(watchers.deliver(), watchers.deliver())
    assert watchers.sent() == [("message_unanswered", STARTED, 6)]
    assert len(jobs(world)) == 6


async def test_an_open_alert_is_repeated_after_six_hours_and_no_sooner(
    world: World, watchers: Watchers
) -> None:
    everything_waiting(world, salons=1, customers=1)
    looking = watchers.watch()
    await looking.tick()
    await watchers.deliver()
    for hours, mails in ((5, 1), (7, 2), (0, 2)):
        if hours:
            world.sql(
                "update private.watch_incidents set "
                f"last_alerted_at = now() - interval '{hours} hours'"
            )
        await looking.tick()
        await watchers.deliver()
        assert len(watchers.alerts.sent) == mails
    assert watchers.alerts.sent[1].phase is REMINDER


async def test_a_mail_server_that_is_down_gets_the_alert_when_it_is_back(
    world: World, watchers: Watchers, caplog: pytest.LogCaptureFixture
) -> None:
    everything_waiting(world, salons=1, customers=2)
    world.llm(world.salon(), "auth_error")
    watchers.alerts.down = True
    looking = watchers.watch()
    await looking.tick()
    await watchers.deliver()
    assert watchers.alerts.sent == []
    # The log line does not wait for the mail server.
    assert [r.getMessage() for r in caplog.records].count("alert_started") == 2
    watchers.alerts.down = False
    await looking.tick()
    await watchers.deliver()
    await watchers.deliver()
    assert sorted(watchers.sent()) == [
        ("message_unanswered", STARTED, 2),
        ("model_failing", STARTED, 1),
    ]


async def test_a_stopped_lane_is_one_alert_after_the_other_s_start_up_time(
    world: World, watchers: Watchers
) -> None:
    # After a stop of everything: both beats are old, and only one lane is back so far.
    world.sql(
        "select private.watch_beat(array['customers', 'background']); "
        "update private.watch_beats set beat_at = now() - interval '1 hour'"
    )
    early = watchers.watch(("customers",), uptime=60)
    await early.tick()
    await watchers.deliver()
    assert watchers.alerts.sent == []
    late = watchers.watch(("customers",), uptime=121)
    await late.tick()
    await late.tick()
    await watchers.deliver()
    assert watchers.sent() == [("background_lane_silent", STARTED, 1)]
    await watchers.watch(("background",), uptime=1).tick()
    await watchers.deliver()
    assert watchers.sent()[1:] == [("background_lane_silent", ENDED, 1)]


@pytest.mark.parametrize("silent", ["customers", "background"])
async def test_each_lane_is_seen_by_the_other_once_its_beat_is_two_minutes_old(
    silent: str, world: World, watchers: Watchers
) -> None:
    (alive,) = set(watch.LANES) - {silent}
    world.sql("select private.watch_beat(array['customers', 'background'])")
    looking = watchers.watch((alive,))
    for age, mails in ((110, 0), (125, 1)):
        world.sql(
            "update private.watch_beats set "
            f"beat_at = now() - interval '{age} seconds' where lane = '{silent}'"
        )
        await looking.tick()
        await watchers.deliver()
        assert len(watchers.alerts.sent) == mails
    assert watchers.alerts.sent[0].kind == f"{silent}_lane_silent"


async def test_a_quiet_day_with_customers_who_wait_for_a_reason_raises_nothing(
    world: World, watchers: Watchers
) -> None:
    salon = world.salon()
    blocked = world.customer(salon)
    world.message(salon, blocked)
    world.block(salon, blocked)
    with_a_person = world.customer(salon)
    chat = world.conversation(salon, with_a_person, age=1000)
    world.handoff(salon, chat)
    world.message(salon, with_a_person)
    throttled = world.customer(salon)
    world.message(salon, throttled)
    world.job(salon, throttled, delay=500)
    old = world.customer(salon)
    world.message(salon, old, age=90_000)
    world.message(salon, world.customer(salon), age=100)  # not five minutes yet
    unpublished = world.salon(live=False)
    world.message(unpublished, world.customer(unpublished))
    world.llm(salon, "ok", times=20)
    world.llm(salon, "overloaded", times=2)  # two failures are not a failing model
    world.sql("select private.watch_beat(array['customers', 'background'])")
    await watchers.watch(("customers",)).tick()
    await watchers.deliver()
    assert watchers.alerts.sent == []
    assert world.sql("select count(*) from private.watch_incidents") == ["0"]
    assert len(jobs(world)) == 1  # the throttled one's own, and nothing new


async def test_a_refused_connection_and_a_failed_job_are_alerts_that_end(
    world: World, watchers: Watchers, caplog: pytest.LogCaptureFixture
) -> None:
    salon = world.salon(simulated=False)
    world.sql(
        "update public.channel_connections set last_checked_at = now(), "
        "last_check_code = 'token_refused'"
    )
    world.job(salon, world.customer(salon), status="failed")
    world.sql(
        "insert into procrastinate.procrastinate_events (job_id, type) "
        "select id, 'failed' from procrastinate.procrastinate_jobs"
    )
    looking = watchers.watch()
    await looking.tick()
    await watchers.deliver()
    assert sorted(watchers.sent()) == [
        ("connection_refused", STARTED, 1),
        ("job_failed", STARTED, 1),
    ]
    (line,) = [
        r.__dict__["fields"]
        for r in caplog.records
        if r.getMessage() == "alert_started"
        and r.__dict__["fields"]["alert"] == "connection_refused"
    ]
    assert line["business_id"] == str(salon.business)
    assert line["connection_id"] == str(salon.connection)
    world.sql(
        "update public.channel_connections set last_check_code = 'ok'; "
        "delete from procrastinate.procrastinate_jobs"
    )
    await looking.tick()
    await watchers.deliver()
    assert sorted(watchers.sent()[2:]) == [
        ("connection_refused", ENDED, 1),
        ("job_failed", ENDED, 1),
    ]


async def test_a_waiting_message_gets_its_job_again_at_most_three_times(
    world: World, watchers: Watchers
) -> None:
    salon = world.salon()
    contact = world.customer(salon)
    world.message(salon, contact)
    looking = watchers.watch()
    for _ in range(5):
        await looking.tick()
        await looking.tick()
        assert jobs(world) in ([], [f"{salon.business}:whatsapp_turn:{contact}"])
        # The job ran and did not answer her; five minutes pass.
        world.sql(
            "delete from procrastinate.procrastinate_jobs; "
            "update private.watch_pickups set picked_at = picked_at "
            "- interval '301 seconds'"
        )
    assert world.sql("select attempts from private.watch_pickups") == ["3"]


async def test_no_name_phone_text_or_key_reaches_a_line_a_mail_or_a_row(
    world: World, watchers: Watchers, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    salon = world.salon(simulated=False)
    contact = world.customer(salon)
    wamid = world.message(salon, contact)
    chat = world.conversation(salon, contact)
    world.turn(salon, chat, [wamid], failed={"code": "unavailable", "retry": True})
    world.llm(salon, "auth_error")
    world.sql(
        "update public.channel_connections set last_checked_at = now(), "
        "last_check_code = 'token_refused'"
    )
    looking = watchers.watch(("customers",))
    await looking.tick()
    await watchers.deliver()
    assert len(watchers.alerts.sent) == 4
    phones = world.sql("select phone from public.contacts")
    said = [
        *(f"{r.getMessage()} {r.__dict__.get('fields')}" for r in caplog.records),
        *(
            compose(a, "a@b.invalid", "c@d.invalid").as_string()
            for a in watchers.alerts.sent
        ),
        *world.sql("select row_to_json(i) from private.watch_incidents i"),
        *world.sql("select row_to_json(p) from private.watch_pickups p"),
        *world.sql("select row_to_json(b) from private.watch_beats b"),
    ]
    whole = "\n".join(said)
    assert whole
    for value in (*PLANTED, *phones, wamid):
        assert value not in whole, value
    mails = "\n".join(
        compose(a, "a@b.invalid", "c@d.invalid").get_content()
        for a in watchers.alerts.sent
    )
    for identifier in (salon.business, salon.connection, contact):
        assert str(identifier) not in mails


async def test_a_serving_worker_process_beats_and_picks_a_waiting_message_up(
    world: World,
    watchers: Watchers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The wiring: `_run` itself, one lane, a message whose job was lost."""
    salon = world.salon()
    contact = world.customer(salon)
    world.message(salon, contact)
    handled: asyncio.Queue[Any] = asyncio.Queue()

    async def handle(context: JobContext, payload: WhatsappTurnPayload) -> None:
        handled.put_nowait((context.business_id, payload.contact_id))

    real = procrastinate.App.run_worker_async

    async def without_signals(self: procrastinate.App, **kwargs: Any) -> None:
        await real(self, **{**kwargs, "install_signal_handlers": False})

    monkeypatch.setattr(procrastinate.App, "run_worker_async", without_signals)
    running = asyncio.ensure_future(
        _run(
            watchers.settings.model_copy(update={"alert_smtp_host": ""}),
            Options(lane=Lane.CUSTOMERS),
            schema="procrastinate",
            queue_role=watchers.principal.queue_role,
            job_role=watchers.principal.role,
            shutdown_timeout=1,
            handlers=[Binding(WHATSAPP_TURN, handle)],
            sweep_interval=3600,
            watch_interval=0.1,
        )
    )
    try:
        async with asyncio.timeout(30):
            assert await handled.get() == (salon.business, contact)
    finally:
        running.cancel()
        await asyncio.gather(running, return_exceptions=True)
    beats = world.sql("select lane from private.watch_beats order by lane")
    assert beats == ["customers", "look"]
    assert (
        json.loads(world.sql("select row_to_json(p) from private.watch_pickups p")[0])[
            "attempts"
        ]
        == 1
    )


async def test_the_health_address_reads_the_real_function_on_the_api_s_login(
    world: World, watchers: Watchers
) -> None:
    """Criterion 7's other half: with every watcher dead, the address is not ok."""
    sent = "sentinel-monitor-value-0123456789"
    app = create_app(
        watchers.settings.model_copy(
            update={
                "health_service_key": SecretStr(sent),
                "health_service_cache_seconds": 1,
            }
        ),
        clock=(moved := MovedClock()),
    )
    engine = create_engine(watchers.settings)
    watchers.engines.append(engine)
    app.state.session_factory = create_session_factory(engine)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:

        async def ask() -> tuple[int, list[str]]:
            moved.seconds += 60
            answer = await client.get("/health/service", headers={"X-Health-Key": sent})
            body = answer.json()
            details = body.get("error", {}).get("details", [])
            return answer.status_code, [d["type"] for d in details]

        world.sql("select private.watch_beat(array['customers', 'background', 'look'])")
        assert await ask() == (200, [])
        world.sql(
            "update private.watch_beats set beat_at = now() - interval '3 minutes'"
        )
        assert await ask() == (
            503,
            ["background_lane_silent", "customers_lane_silent"],
        )


# A fault of one kind is not hidden by another --------------------------------------


async def test_a_website_that_cannot_be_reached_is_the_owner_s_to_see_and_no_alert(
    world: World, watchers: Watchers
) -> None:
    """The real handler through the real queue: the job ends `failed` after both
    attempts, by design."""
    salon = world.salon()
    source = uuid.uuid4()
    args = json.dumps(
        {
            "business_id": str(salon.business),
            "payload": {"source_id": str(source), "time_zone": "UTC"},
        }
    )
    world.sql(
        "insert into public.knowledge_sources (business_id, id, kind, name, address) "
        f"values ('{salon.business}', '{source}', 'website', '{HOST}', '{ADDRESS}'); "
        "insert into procrastinate.procrastinate_jobs (queue_name, task_name, args) "
        f"values ('background', '{READ_WEBSITE.name}', '{args}')"
    )

    async def read(context: JobContext, payload: ReadWebsitePayload) -> None:
        await read_website_source(
            context, payload, llm=None, fetcher=unreachable, cap=None
        )

    queue = ProcrastinateJobQueue(
        watchers.settings,
        [READ_WEBSITE],
        schema="procrastinate",
        queue_role=watchers.principal.queue_role,
        login="worker",
    )
    scope = business_scope(watchers.engine(), job_role=watchers.principal.role)
    # No wait before the second attempt, so one drain runs both.
    at_once = replace(READ_WEBSITE, retry_wait_seconds=0)
    await queue.run_worker([Binding(at_once, read)], scope, wait=False)
    assert world.sql(
        "select status, attempts from procrastinate.procrastinate_jobs"
    ) == ["failed|2"]
    assert world.sql("select status, failure_code from public.knowledge_sources") == [
        "failed|website_unreachable"
    ]
    await watchers.watch().tick()
    await watchers.deliver()
    assert watchers.alerts.sent == []
    # The owner queues it again: the failed job of the first time still says nothing.
    world.sql(
        "update public.knowledge_sources set status = 'queued', failure_code = null, "
        "finished_at = null"
    )
    await watchers.watch().tick()
    await watchers.deliver()
    assert watchers.alerts.sent == []


async def test_a_customer_s_turn_that_failed_is_told_while_another_job_s_is_open(
    world: World, watchers: Watchers
) -> None:
    looking = watchers.watch()
    world.failed_job("billing.collect", attempts=3)
    await looking.tick()
    await watchers.deliver()
    world.failed_job(WHATSAPP_TURN.name, attempts=3)
    await looking.tick()
    await watchers.deliver()
    assert watchers.sent() == [
        ("job_failed", STARTED, 1),
        ("turn_job_failed", STARTED, 1),
    ]


async def test_connections_refused_together_are_one_mail_and_a_line_each(
    world: World, watchers: Watchers, caplog: pytest.LogCaptureFixture
) -> None:
    for _ in range(3):
        world.salon(simulated=False)
    world.sql(
        "update public.channel_connections set last_checked_at = now(), "
        "last_check_code = 'token_refused'"
    )
    await watchers.watch().tick()
    await watchers.deliver()
    assert watchers.sent() == [("connection_refused", STARTED, 3)]
    assert [r.getMessage() for r in caplog.records].count("alert_started") == 3


class SlowAlerts(FakeAlerts):
    """A mail server that takes the first mail slowly."""

    def __init__(self) -> None:
        super().__init__()
        self.held = asyncio.Event()
        self.release = asyncio.Event()

    async def send(self, alert: Any) -> None:
        if not self.held.is_set():
            self.held.set()
            await self.release.wait()
        await super().send(alert)


async def test_a_slow_mail_server_holds_one_mail_and_none_is_sent_twice(
    world: World, watchers: Watchers
) -> None:
    everything_waiting(world, salons=1, customers=1)
    world.llm(world.salon(), "auth_error")
    await watchers.watch().tick()
    watchers.alerts = slow = SlowAlerts()
    first = asyncio.ensure_future(watchers.deliver())
    async with asyncio.timeout(20):
        await slow.held.wait()
    # Only the one being sent is leased, so the lease never has to outlast a queue.
    assert world.sql(
        "select count(*) from private.watch_incidents where mail_claimed_at is not null"
    ) == ["1"]
    await watchers.deliver()
    slow.release.set()
    await first
    assert sorted(a.kind for a in slow.sent) == ["message_unanswered", "model_failing"]


# What cannot be read stops nothing else ----------------------------------------------


@contextmanager
def broken(world: World, function: str, body: str) -> Iterator[None]:
    """`function` does `body` instead in the throwaway database, then is itself."""
    original = "\n".join(
        world.sql(f"select pg_get_functiondef('{function}'::regprocedure)")
    )
    head = original[: original.index("AS $function$")]
    world.sql(f"{head} as $function$ begin {body} end $function$")
    try:
        yield
    finally:
        world.sql(original)


def kinds(watchers: Watchers) -> list[str]:
    return sorted(a.kind for a in watchers.alerts.sent)


def errors(caplog: pytest.LogCaptureFixture) -> list[tuple[str, str | None]]:
    return [
        (r.getMessage(), r.__dict__.get("fields", {}).get("read"))
        for r in caplog.records
        if r.levelno == logging.ERROR and r.getMessage().startswith("watch_")
    ]


async def test_a_read_of_the_waiting_messages_that_hangs_stops_no_other_alert(
    world: World,
    watchers: Watchers,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(watch, "READ_SECONDS", 0.3)
    everything_waiting(world, salons=1, customers=1)
    world.llm(world.salon(), "auth_error")
    with broken(
        world, "private.watch_waiting(integer)", "perform pg_catalog.pg_sleep(20);"
    ):
        early = watchers.watch(("customers",), uptime=200)
        await early.tick()
        await watchers.deliver()
        # The lane and the model are still told; the watch is not yet stale.
        assert kinds(watchers) == ["background_lane_silent", "model_failing"]
        assert errors(caplog) == [("watch_read_failed", "unanswered")]
        # Its pick-up runs all the same, and nobody said the look was complete.
        assert len(jobs(world)) == 1
        assert world.sql(
            "select count(*) from private.watch_beats where lane = 'look'"
        ) == ["0"]
        await watchers.watch(("customers",), uptime=301).tick()
        await watchers.deliver()
        assert "watch_stale" in kinds(watchers)
    before = len(watchers.alerts.sent)
    await watchers.watch(("customers",)).tick()
    await watchers.deliver()
    # Read again: the watch is no longer stale, and the waiting is told at last.
    assert {(a.kind, a.phase) for a in watchers.alerts.sent[before:]} == {
        ("watch_stale", ENDED),
        ("message_unanswered", STARTED),
    }
    assert world.sql(
        "select count(*) from private.watch_beats where lane = 'look'"
    ) == ["1"]


async def test_numbers_that_cannot_be_read_stop_neither_the_count_nor_the_pick_up(
    world: World, watchers: Watchers, caplog: pytest.LogCaptureFixture
) -> None:
    everything_waiting(world, salons=1, customers=2)
    world.sql("select private.watch_beat(array['look'])")  # a moment ago
    with broken(
        world,
        "private.watch_numbers(integer, integer, integer)",
        "raise exception 'no';",
    ):
        await watchers.watch().tick()
        await watchers.deliver()
    assert watchers.sent() == [("message_unanswered", STARTED, 2)]
    assert errors(caplog) == [("watch_read_failed", "numbers")]
    assert len(jobs(world)) == 2


# Lanes: the beat, the stop, the deploy ------------------------------------------------


@pytest.fixture
def stoppable(monkeypatch: pytest.MonkeyPatch) -> asyncio.Event:
    """`_run`'s worker fetches nothing and returns, as after a SIGTERM, when set."""
    stop = asyncio.Event()

    async def until_told(self: procrastinate.App, **kwargs: Any) -> None:
        await stop.wait()

    monkeypatch.setattr(procrastinate.App, "run_worker_async", until_told)
    return stop


def serving(
    watchers: Watchers, settings: Settings, **intervals: float
) -> "asyncio.Future[None]":
    return asyncio.ensure_future(
        _run(
            settings,
            Options(lane=Lane.CUSTOMERS),
            schema="procrastinate",
            queue_role=watchers.principal.queue_role,
            job_role=watchers.principal.role,
            shutdown_timeout=1,
            handlers=[],
            sweep_interval=3600,
            **intervals,
        )
    )


async def until(found: Callable[[], bool]) -> None:
    async with asyncio.timeout(30):
        while not found():
            await asyncio.sleep(0.05)


def age_of_beat(world: World) -> float | None:
    found = world.sql(
        "select extract(epoch from now() - beat_at) from private.watch_beats "
        "where lane = 'customers'"
    )
    return float(found[0]) if found else None


def an_hour_old(world: World) -> None:
    world.sql("update private.watch_beats set beat_at = now() - interval '1 hour'")


@pytest.mark.parametrize("beats", ["on its own loop", "at a clean stop"])
async def test_a_worker_says_it_is_alive_apart_from_its_looks_and_as_it_stops(
    beats: str,
    world: World,
    watchers: Watchers,
    stoppable: asyncio.Event,
) -> None:
    settings = watchers.settings.model_copy(update={"alert_smtp_host": ""})
    often = beats == "on its own loop"
    running = serving(
        watchers,
        settings,
        watch_interval=3600,
        beat_interval=0.1 if often else 3600,
    )
    await until(lambda: age_of_beat(world) is not None)
    an_hour_old(world)
    if not often:
        stoppable.set()
        await running
    await until(lambda: (age_of_beat(world) or 9999) < 30)
    stoppable.set()
    await running


async def test_a_deploy_under_two_minutes_raises_nothing_counted_from_the_stop(
    world: World, watchers: Watchers
) -> None:
    # Both stopped cleanly 115 seconds ago; the first back looks, and the address.
    world.sql(
        "select private.watch_beat(array['customers', 'background', 'look']); "
        "update private.watch_beats set beat_at = now() - interval '115 seconds'"
    )
    assert world.sql("select private.service_health(120, 300)") == []
    await watchers.watch(("customers",), uptime=1).tick()
    await watchers.deliver()
    assert watchers.alerts.sent == []


async def test_a_serving_process_sends_at_once_and_reads_the_spend(
    world: World, watchers: Watchers, stoppable: asyncio.Event
) -> None:
    """The wiring of `_run`: the mail loop to a real mail server, woken by the look,
    and the platform's spend against its cap."""
    world.llm(world.salon(), "ok", cost=0.02)
    with mail_server(Sink()) as sink:
        settings = watchers.settings.model_copy(
            update={
                "alert_smtp_host": "127.0.0.1",
                "alert_smtp_port": sink.port,
                "alert_smtp_tls": "none",
                "alert_mail_from": "watch@aibos.invalid",
                "alert_mail_to": "owner@aibos.invalid",
                "llm_platform_daily_cap_usd": 0.01,
                "llm_platform_per_business_ceiling_usd": 0.01,
            }
        )
        # Neither loop comes round again in the test's time: only the look's own
        # waking can send what it raised.
        running = serving(watchers, settings, watch_interval=3600, beat_interval=3600)
        try:
            await until(lambda: bool(sink.mails))
        finally:
            stoppable.set()
            await running
    (mail,) = sink.mails
    assert b"spend_cap_reached" in mail


class MovedClock:
    seconds = 0.0

    def __call__(self) -> datetime:
        return datetime(2027, 1, 1, tzinfo=UTC) + timedelta(seconds=self.seconds)
