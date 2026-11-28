"""The sample job and the worker's handler table, through the in-memory fake."""

import inspect
import logging
import uuid
from typing import cast

import pytest
from aibos_api.core.jobs.fake import InMemoryJobQueue
from aibos_api.core.jobs.port import JobRejected, JobStatus
from aibos_api.core.jobs.procrastinate_adapter import ProcrastinateJobQueue
from aibos_api.core.settings import Settings
from aibos_workers.sample import PING, PingPayload
from aibos_workers.worker import DEFINITIONS, HANDLERS, run
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.anyio

BUSINESS = uuid.UUID("22222222-2222-4222-8222-222222222222")
SESSION = cast(AsyncSession, object())  # the fake never touches it


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


async def test_the_sample_job_runs_and_logs_ids_but_not_the_note(
    caplog: pytest.LogCaptureFixture,
) -> None:
    queue = InMemoryJobQueue(DEFINITIONS)
    job_id = await queue.enqueue(
        SESSION, PING, business_id=BUSINESS, payload=PingPayload(note="ref-123")
    )
    with caplog.at_level(logging.INFO, logger="aibos_workers"):
        await queue.run_pending(HANDLERS)

    (record,) = queue.jobs
    assert (record.status, record.attempts) == (JobStatus.SUCCEEDED, 1)
    (entry,) = [r for r in caplog.records if r.getMessage() == "sample job ran"]
    assert entry.fields == {  # type: ignore[attr-defined]
        "business_id": str(BUSINESS),
        "job_id": job_id,
        "attempt": 1,
    }
    assert "ref-123" not in [
        r.getMessage() for r in caplog.records if r.name.startswith("aibos_workers")
    ]


@pytest.mark.parametrize("note", ["x" * 101, "", "free text with spaces", "a@b.c"])
async def test_the_note_is_a_short_label_not_free_text(note: str) -> None:
    queue = InMemoryJobQueue(DEFINITIONS)
    bad = PingPayload.model_construct(note=note)
    with pytest.raises(JobRejected):
        await queue.enqueue(SESSION, PING, business_id=BUSINESS, payload=bad)
    assert queue.jobs == []


def test_every_definition_has_a_handler_and_the_other_way_round() -> None:
    assert [b.definition for b in HANDLERS] == list(DEFINITIONS)


def test_the_worker_run_has_no_default_scope() -> None:
    parameter = inspect.signature(run).parameters["scope"]
    assert parameter.default is inspect.Parameter.empty


async def test_run_without_a_scope_fails_before_any_connection() -> None:
    settings = Settings(
        supabase_url="http://127.0.0.1:54321",
        database_url=SecretStr("postgresql://u:pw-sentinel@127.0.0.1:1/postgres"),
    )
    queue = ProcrastinateJobQueue(settings, DEFINITIONS)
    with pytest.raises(TypeError, match="scope"):
        await run(queue, wait=False)  # type: ignore[call-arg]
    assert not queue.is_open
