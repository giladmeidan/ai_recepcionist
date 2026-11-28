"""The sample job and the worker's handler table, through the in-memory fake."""

import logging
import uuid
from typing import cast

import pytest
from aibos_api.core.jobs.fake import InMemoryJobQueue
from aibos_api.core.jobs.port import JobRejected, JobStatus
from aibos_workers.sample import PING, PingPayload
from aibos_workers.worker import DEFINITIONS, HANDLERS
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
        SESSION, PING, business_id=BUSINESS, payload=PingPayload(note="private words")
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
    assert "private words" not in caplog.text


async def test_the_note_is_limited_to_one_hundred_characters() -> None:
    queue = InMemoryJobQueue(DEFINITIONS)
    too_long = PingPayload.model_construct(note="x" * 101)
    with pytest.raises(JobRejected):
        await queue.enqueue(SESSION, PING, business_id=BUSINESS, payload=too_long)


def test_every_definition_has_a_handler_and_the_other_way_round() -> None:
    assert {d.name for d in DEFINITIONS} == set(HANDLERS)
    assert all(HANDLERS[d.name].definition == d for d in DEFINITIONS)
