"""The watch as a worker process runs it (T381, acceptance criteria 7 to 10 and 12), on
a throwaway database with every migration: the real functions, the worker's own login,
the real queue, and the fake alert port. Rows are aged and the watch's clock is moved;
nothing waits for a limit."""

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Iterator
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
from aibos_workers import lanes, watch
from aibos_workers.worker import Options, _run, watch_transaction
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.test_businesses import AuthUsers, settings_for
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
    beats = world.sql("select lane from private.watch_beats")
    assert beats == ["customers"]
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

        world.sql("select private.watch_beat(array['customers', 'background'])")
        assert await ask() == (200, [])
        world.sql(
            "update private.watch_beats set beat_at = now() - interval '3 minutes'"
        )
        assert await ask() == (
            503,
            ["background_lane_silent", "customers_lane_silent"],
        )


class MovedClock:
    seconds = 0.0

    def __call__(self) -> datetime:
        return datetime(2027, 1, 1, tzinfo=UTC) + timedelta(seconds=self.seconds)
