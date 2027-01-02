"""The clean-up's job and tick in the worker, with no database (T384): what one run
calls and in which order, when it stops, what a switch turned off or storage that is
down does to it, and that one salon never stops the rest. What is due and what goes is
`tests/integration/test_retention.py`'s."""

import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from aibos_api.core import retention_store
from aibos_api.core.jobs.port import JobContext, Lane, PermanentJobError
from aibos_api.core.retention_settings import RetentionSettings
from aibos_api.core.retention_store import JobsLook, Look, OldFile
from aibos_api.core.storage import FakeStorage, StorageUnavailable
from aibos_api.core.storage_settings import StorageNotConfigured
from aibos_workers import retention
from aibos_workers.retention import (
    RETENTION_CLEAN,
    RUN_SECONDS,
    STEPS,
    CleanPayload,
    handle_retention_clean,
    queue_due,
    tidy_finished_jobs,
)
from sqlalchemy.exc import DBAPIError

pytestmark = pytest.mark.anyio

KINDS = [kind for kind, _ in STEPS]


class Store:
    """The database's side in memory: how much of each kind is left."""

    def __init__(self, mode: str = "delete", **left: int) -> None:
        self.mode: Any = mode
        self.left = left
        self.files_left: list[OldFile] = []
        self.calls: list[str] = []
        self.marked: list[UUID] = []
        self.off_at: str | None = None
        self.jobs: list[JobsLook | None] = []
        self.waits: list[str] = []

    async def clean_waitlist(self, _: Any) -> int:
        assert self.calls == []  # before everything else
        self.waits.append("cleaned")
        return 2

    async def start(self, _: Any, days: dict[str, int]) -> Look:
        assert days["chats"] == 365
        return Look(self.mode, {"chats": 7})

    async def delete(self, _: Any, kind: str, days: Any, limit: int) -> int:
        self.calls.append(kind)
        if kind == self.off_at:
            raise DBAPIError("select", {}, cast(Any, SimpleNamespace(sqlstate="55000")))
        gone = min(limit, self.left.get(kind, 0))
        self.left[kind] = self.left.get(kind, 0) - gone
        return gone

    async def files(self, _: Any, days: Any, limit: int) -> list[OldFile]:
        self.calls.append("files")
        return self.files_left[:limit]

    async def file_deleted(self, _: Any, source: UUID, days: Any) -> bool:
        self.marked.append(source)
        self.files_left = [f for f in self.files_left if f.source_id != source]
        return True

    async def finish(self, _: Any) -> dict[str, int]:
        self.calls.append("finish")
        return {"chats": 3}

    async def finished_jobs(self, _: Any, days: Any, limit: int) -> JobsLook | None:
        self.calls.append("jobs")
        return self.jobs.pop(0)


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> Callable[..., Store]:
    monkeypatch.setattr(retention, "_periods", [RetentionSettings()])

    def made(mode: str = "delete", **left: int) -> Store:
        store = Store(mode, **left)
        for name in (
            "clean_waitlist",
            "start",
            "delete",
            "files",
            "file_deleted",
            "finish",
        ):
            monkeypatch.setattr(retention_store, name, getattr(store, name))
        monkeypatch.setattr(retention_store, "finished_jobs", store.finished_jobs)
        return store

    return made


@asynccontextmanager
async def transaction() -> AsyncIterator[Any]:
    yield object()


def context() -> JobContext:
    return cast(
        JobContext, SimpleNamespace(business_id=uuid4(), side_transaction=transaction)
    )


async def clean(storage: Any = FakeStorage, clock: Any = lambda: 0.0) -> None:
    await handle_retention_clean(
        context(), CleanPayload(), storage=storage, clock=clock
    )


def lines(caplog: pytest.LogCaptureFixture, level: int = logging.INFO) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.levelno >= level]


def test_the_job_is_the_last_of_the_background_lane_and_is_not_retried() -> None:
    assert RETENTION_CLEAN.lane is Lane.BACKGROUND
    assert (RETENTION_CLEAN.priority, RETENTION_CLEAN.max_attempts) == (0, 1)


async def test_off_it_only_counts(
    store: Callable[..., Store], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    made = store("count", chats=5)
    await clean()
    assert (made.calls, made.waits) == ([], ["cleaned"])  # T394: on or off
    (line,) = [r for r in caplog.records if r.getMessage() == "old data looked at"]
    fields = cast(Any, line).fields
    assert (fields["mode"], fields["chats"]) == ("count", 7)


async def test_on_each_kind_goes_to_its_end_in_order_and_the_run_is_closed(
    store: Callable[..., Store],
) -> None:
    made = store(chats=120, drafts=1)
    await clean()
    assert made.calls == [
        *["chats"] * 4,
        *["messages", "practice", "simulations"],
        *["drafts"] * 2,
        *["appointments", "contacts", "versions", "suggestions"],
        *["files", "finish"],
    ]
    assert made.waits == ["cleaned"]


async def test_a_run_stops_when_its_time_is_up_and_stays_open(
    store: Callable[..., Store], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    made = store(chats=500)
    times = iter([0.0, 1.0, RUN_SECONDS])
    await clean(clock=lambda: next(times))
    assert made.calls == ["chats", "chats"]  # never closed: due again at the next tick
    assert "old data: the rest at the next tick" in lines(caplog)


async def test_a_file_is_deleted_from_storage_and_then_marked(
    store: Callable[..., Store],
) -> None:
    made = store()
    made.files_left = [OldFile(uuid4(), f"b/{n}") for n in range(3)]
    sources = [f.source_id for f in made.files_left]
    storage = FakeStorage()
    storage.objects = {("documents", "b/0"): b"x", ("documents", "other"): b"y"}
    await clean(storage=lambda: storage)  # two of the three are gone already
    assert made.marked == sources
    assert storage.objects == {("documents", "other"): b"y"}
    assert made.calls[-3:] == ["files", "files", "finish"]


@pytest.mark.parametrize("down", [True, False])
async def test_storage_that_is_down_or_not_set_up_leaves_the_files_for_another_day(
    down: bool, store: Callable[..., Store], caplog: pytest.LogCaptureFixture
) -> None:
    made = store(chats=1)
    made.files_left = [OldFile(uuid4(), "b/1")]

    def storage() -> Any:
        if not down:
            raise StorageNotConfigured("no key")
        return FakeStorage(failure=StorageUnavailable("down"))

    await clean(storage=storage)
    assert made.marked == [] and made.calls[-1] == "finish"
    name = "StorageUnavailable" if down else "StorageNotConfigured"
    assert lines(caplog, logging.WARNING) == [
        f"old files could not be deleted ({name})"
    ]


async def test_the_switch_turned_off_during_a_run_ends_it_quietly(
    store: Callable[..., Store],
) -> None:
    made = store()
    made.off_at = "drafts"
    await clean()
    assert made.calls == KINDS[: KINDS.index("drafts") + 1]


async def test_any_other_database_error_fails_the_job(
    store: Callable[..., Store], monkeypatch: pytest.MonkeyPatch
) -> None:
    store()

    async def broken(*_: Any) -> int:
        raise DBAPIError("select", {}, cast(Any, SimpleNamespace(sqlstate="42P01")))

    monkeypatch.setattr(retention_store, "delete", broken)
    with pytest.raises(DBAPIError):
        await clean()


async def test_a_process_with_no_periods_deletes_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(retention, "_periods", [])
    with pytest.raises(PermanentJobError):
        await clean()


# --- the tick -------------------------------------------------------------------------


async def test_one_salon_that_cannot_be_queued_never_stops_the_next(
    caplog: pytest.LogCaptureFixture,
) -> None:
    a, b, c, d = uuid4(), uuid4(), uuid4(), uuid4()
    queued: list[UUID] = []

    async def due() -> list[UUID]:
        return [a, b, c, d]

    async def enqueue_one(business_id: UUID) -> bool:
        if business_id == b:
            raise RuntimeError("postgresql://user:secret@host/db")
        if business_id == c:
            return False  # one waits already
        queued.append(business_id)
        return True

    assert await queue_due(due, enqueue_one) == 2
    assert queued == [a, d]
    assert lines(caplog, logging.WARNING) == [
        "an old-data run could not be queued (RuntimeError)"
    ]


async def test_a_failed_lookup_is_one_line_and_no_run(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def due() -> list[UUID]:
        raise RuntimeError("postgresql://user:secret@host/db")

    async def never(_: UUID) -> bool:
        raise AssertionError

    assert await queue_due(due, never) == 0
    assert lines(caplog) == ["the old-data lookup failed (RuntimeError)"]


async def test_finished_jobs_go_a_part_at_a_time_until_the_look_is_over(
    store: Callable[..., Store], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    made = store()
    made.jobs = [JobsLook("delete", 1000, False), JobsLook("delete", 1200, True), None]
    await tidy_finished_jobs(transaction, retention.periods())
    assert made.calls == ["jobs", "jobs"] and lines(caplog) == ["old jobs looked at"]
    await tidy_finished_jobs(transaction, retention.periods())  # none is due
    assert len(made.calls) == 3
