"""What a process of each lane runs, sets up and opens (T379), with no database. What a
lane does to running jobs is `tests/integration/test_worker_lanes.py`'s."""

import logging
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any

import pytest
from aibos_api.core import db
from aibos_api.core.jobs.port import Lane
from aibos_api.core.settings import Settings
from aibos_api.modules.integrations.calendars import same_calendar_for_all
from aibos_workers import (
    billing,
    calendar_reconcile,
    extract,
    lanes,
    retention,
    simulation,
    website,
    whatsapp,
    worker,
)
from pydantic import SecretStr

pytestmark = pytest.mark.anyio

CUSTOMERS, BACKGROUND = Lane.CUSTOMERS, Lane.BACKGROUND
BOTH = None


def settings_with(**values: Any) -> Settings:
    return Settings(
        **{
            "app_env": "local",
            "database_url": SecretStr("postgresql://u:pw@127.0.0.1:1/db"),
            "worker_database_url": SecretStr("postgresql://w:pw@127.0.0.1:1/db"),
            "supabase_url": "http://127.0.0.1:54321",
            **values,
        }
    )


def names(lane: Lane | None) -> set[str]:
    return {b.definition.name for b in lanes.handlers_of(lane, lanes.HANDLERS)}


def test_the_customers_lane_runs_the_turn_and_the_background_lane_the_rest() -> None:
    every = {b.definition.name for b in lanes.HANDLERS}
    assert names(CUSTOMERS) == {"channels.whatsapp_turn"}
    assert names(BACKGROUND) == every - {"channels.whatsapp_turn"}
    assert names(BOTH) == every


@pytest.mark.parametrize(
    ("lane", "jobs", "for_jobs"),
    [(CUSTOMERS, 8, 18), (BACKGROUND, 2, 10), (BOTH, 10, 26)],
)
def test_the_jobs_and_the_connections_of_the_brief_s_table(
    lane: Lane | None, jobs: int, for_jobs: int
) -> None:
    """Design point 10, with the default settings and a spend gate of 2 (the load test
    saw no wait worth more, `tasks/evidence/T379/`); the queue's own pool is measured in
    `test_a_process_opens_what_its_lane_needs`."""
    settings = settings_with()
    assert lanes.jobs_at_once(settings, lane) == jobs
    found = lanes.connections(settings, lane)
    assert (found.jobs, found.gate, found.ticks) == (for_jobs, 2, 2)


class _Engine:
    async def dispose(self) -> None: ...


@pytest.fixture
def built(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """`worker._run` with everything that reaches a database replaced: what it asked
    for, by name."""
    seen: dict[str, Any] = {"ticks": set()}

    class Queue:
        def __init__(self, settings: Any, definitions: Any, **kwargs: Any) -> None:
            seen["known"] = {d.name for d in definitions}
            seen["lane"], seen["at_once"] = kwargs["lane"], kwargs["jobs"]

        async def nothing(self) -> None: ...

        preflight = open = close = nothing

        async def run_worker(self, handlers: Any, scope: Any, **kwargs: Any) -> None:
            seen["runs"] = {b.definition.name for b in handlers}
            kwargs["on_ready"]()

    @asynccontextmanager
    async def scope(
        settings: Any, *, job_role: str, connections: int
    ) -> AsyncIterator[Any]:
        seen["for_jobs"] = connections
        yield object()

    def engine(settings: Any, *, login: str, connections: int) -> Any:
        seen["for_ticks"] = connections
        return _Engine()

    async def tidy(queue: Any) -> None: ...

    async def tick(
        run: Any, interval: float, stop: Any, *, what: str = "billing", wake: Any = None
    ) -> None:
        seen["ticks"].add(what)

    monkeypatch.setattr(worker, "ProcrastinateJobQueue", Queue)
    monkeypatch.setattr(worker, "open_business_scope", scope)
    monkeypatch.setattr(db, "create_engine", engine)
    monkeypatch.setattr(db, "create_session_factory", lambda engine: object())
    monkeypatch.setattr(worker, "tidy_queue", tidy)
    monkeypatch.setattr(worker, "tick_forever", tick)
    return seen


@pytest.mark.parametrize("lane", [CUSTOMERS, BACKGROUND, BOTH])
async def test_a_process_runs_its_lane_s_jobs_and_ticks_and_knows_them_all(
    lane: Lane | None, built: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    settings = settings_with(
        worker_customer_jobs=5, worker_background_jobs=3, alert_smtp_host=""
    )
    with caplog.at_level(logging.INFO):
        await worker._run(
            settings,
            worker.Options(lane=lane),
            schema="s",
            queue_role="q",
            job_role="j",
            shutdown_timeout=1,
            handlers=worker.HANDLERS,
            sweep_interval=100,
        )
    jobs = {CUSTOMERS: 5, BACKGROUND: 3, BOTH: 8}[lane]
    assert built == {
        # Any process sweeps every lane's jobs, so it knows every definition.
        "known": names(BOTH),
        "lane": lane,
        "at_once": jobs,
        "runs": names(lane),
        "for_jobs": {CUSTOMERS: 12, BACKGROUND: 14, BOTH: 24}[lane],
        "for_ticks": 2,  # the ticks' and the watch's
        # T381: every serving process keeps the watch, whatever its lane.
        "ticks": {"beat", "watch"}
        | (
            set()
            if lane is CUSTOMERS
            else {"billing", "calendar reconcile", "old data"}
        ),
    }
    (started,) = [r for r in caplog.records if r.getMessage() == "worker started"]
    fields = started.fields  # type: ignore[attr-defined]
    assert fields["lane"] == ("all" if lane is None else lane.value)
    assert (fields["concurrency"], fields["jobs"]) == (jobs, sorted(names(lane)))
    assert fields["alert_mail"] == "off"


@pytest.mark.parametrize("drain", [False, True])
async def test_a_mail_server_gets_a_loop_of_its_own_in_a_serving_process_only(
    drain: bool, built: dict[str, Any]
) -> None:
    settings = settings_with(
        alert_smtp_host="127.0.0.1",
        alert_smtp_tls="none",
        alert_mail_from="a@b.invalid",
        alert_mail_to="c@d.invalid",
    )
    await worker._run(
        settings,
        worker.Options(lane=CUSTOMERS, drain=drain),
        schema="s",
        queue_role="q",
        job_role="j",
        shutdown_timeout=1,
        handlers=worker.HANDLERS,
        sweep_interval=100,
    )
    assert built["ticks"] == (set() if drain else {"beat", "watch", "alert mail"})


@pytest.fixture
def forgotten(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Every module's process configuration, empty, and put back after the test."""
    for module, name in (
        (extract, "_gate"),
        (extract, "_cap"),
        (whatsapp, "_config"),
        (simulation, "_config"),
        (calendar_reconcile, "_config"),
        (billing, "_payments"),
        (retention, "_periods"),
    ):
        monkeypatch.setattr(module, name, [])
    monkeypatch.setattr(website, "_demo_pages", None)
    yield


@pytest.mark.parametrize("lane", [CUSTOMERS, BACKGROUND, BOTH])
def test_a_process_sets_up_only_what_its_lane_needs(
    lane: Lane | None, forgotten: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("WEBSITE_DEMO_SITES", "1")
    settings = settings_with(payments_demo=True)

    def turn() -> Any:
        return whatsapp.configure(settings)

    lanes.set_up(settings, lane, whatsapp=turn)
    customers, background = lane is not BACKGROUND, lane is not CUSTOMERS
    (gate,) = extract._gate  # the spend cap: both lanes ask the model
    reader: Any = gate.reader
    assert reader._factory.kw["bind"].pool.size() == 2
    assert bool(whatsapp._config) is customers
    assert bool(simulation._config) is background
    assert bool(calendar_reconcile._config) is background
    assert billing.payments_configured() is background
    assert bool(retention._periods) is background
    assert (website._demo_pages is not None) is background


def test_one_process_for_both_lanes_has_one_set_of_calendars(forgotten: None) -> None:
    """The demo's events are in memory and a token has a lock per directory, so the turn
    and the reconciler share them where they run together."""
    directory = same_calendar_for_all(None)
    made: Any = SimpleNamespace(calendars=directory)
    lanes.set_up(settings_with(), BOTH, whatsapp=lambda: made)
    (reconciler,) = calendar_reconcile._config
    assert reconciler.calendars is directory


@pytest.mark.parametrize(
    ("argument", "lane"),
    [([], BOTH), (["--lane", "all"], BOTH)]
    + [(["--lane", lane.value], lane) for lane in Lane],
)
def test_the_command_line_names_the_lane(
    argument: list[str], lane: Lane | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[worker.Options] = []

    def run(options: worker.Options) -> int:
        seen.append(options)
        return 0

    monkeypatch.setattr(worker, "run_process", run)
    assert worker.main(argument) == 0
    assert seen == [worker.Options(lane=lane)]
