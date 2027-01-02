"""The clean-up's database side (T384, ADR-053): one function here for each function of
`..._retention.sql` that a role of ours may call, and the waiting list's own (T394).
What is due, the switch, the floor of 30 days and the salon are checked there, not here;
no table is read or written from Python."""

import json
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

type Days = Mapping[str, int]


@dataclass(frozen=True)
class Look:
    """One salon's look: `count` is over already; `delete` begins, or goes on with the
    counts of a run that was cut."""

    mode: Literal["count", "delete"]
    counts: dict[str, int]


@dataclass(frozen=True)
class JobsLook:
    mode: Literal["count", "delete"]
    jobs: int
    over: bool


@dataclass(frozen=True)
class OldFile:
    source_id: uuid.UUID
    path: str


async def _run(session: AsyncSession, sql: str, **values: Any) -> Any:
    return await session.execute(text(sql), values)


# --- one salon, as its job ------------------------------------------------------------


async def start(session: AsyncSession, days: Days) -> Look:
    result = await _run(
        session,
        "select private.retention_start(cast(:days as jsonb))",
        days=json.dumps(dict(days)),
    )
    found = result.scalar_one()
    return Look(found["mode"], found["counts"])


async def delete(session: AsyncSession, kind: str, days: Days, limit: int) -> int:
    """How many of the kind went: 0 when nothing is left, or the rest is in use."""
    result = await _run(
        session,
        "select private.retention_delete(:kind, cast(:days as jsonb), "
        "cast(:limit as integer))",
        kind=kind,
        days=json.dumps(dict(days)),
        limit=limit,
    )
    return int(result.scalar_one())


async def files(session: AsyncSession, days: Days, limit: int) -> list[OldFile]:
    result = await _run(
        session,
        "select * from private.retention_files(cast(:days as jsonb), "
        "cast(:limit as integer))",
        days=json.dumps(dict(days)),
        limit=limit,
    )
    return [OldFile(r.source_id, r.path) for r in result]


async def file_deleted(session: AsyncSession, source_id: uuid.UUID, days: Days) -> bool:
    """Its file is gone from storage. False: it was not due, and nothing is written."""
    result = await _run(
        session,
        "select private.retention_file_deleted(cast(:source as uuid), "
        "cast(:days as jsonb))",
        source=source_id,
        days=json.dumps(dict(days)),
    )
    return bool(result.scalar_one())


async def finish(session: AsyncSession) -> dict[str, int]:
    result = await _run(session, "select private.retention_finish()")
    counts: dict[str, int] = result.scalar_one()
    return counts


async def clean_waitlist(session: AsyncSession) -> int:
    """How many waiting requests were over and went (T394): whatever the switch says."""
    result = await _run(session, "select private.waitlist_clean()")
    return int(result.scalar_one())


# --- across salons, on the worker's login ---------------------------------------------


async def due_salons(session: AsyncSession, limit: int) -> list[uuid.UUID]:
    result = await _run(
        session,
        "select business_id from private.retention_due(cast(:limit as integer))",
        limit=limit,
    )
    return list(result.scalars())


async def finished_jobs(
    session: AsyncSession, days: Days, limit: int
) -> JobsLook | None:
    """One step over the queue's finished jobs; None when none is due."""
    result = await _run(
        session,
        "select private.retention_jobs(cast(:days as jsonb), cast(:limit as integer))",
        days=json.dumps(dict(days)),
        limit=limit,
    )
    found = result.scalar_one()
    if found is None:
        return None
    return JobsLook(found["mode"], int(found["jobs"]), bool(found["over"]))
