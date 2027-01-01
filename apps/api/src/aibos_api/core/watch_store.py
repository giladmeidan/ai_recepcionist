"""The watch's database side (T381, ADR-051): one function per bounded definer function
of `..._watch.sql`, on a session the caller opened on the worker's login. No table is
read or written here: the login holds no right on any of them."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True)
class Numbers:
    """What one look found: ages, counts and codes, and the refused connections' ids."""

    lanes: dict[str, float]  # lane -> seconds since its last beat
    model_calls: int
    model_failures: int
    auth_failures: int
    cap_refusals: int
    recent_failure: bool
    ok_since_failure: bool
    ok_since_auth_failure: bool
    turn_jobs_failed: int  # a customer's turn
    jobs_failed: int  # any other job
    connections: tuple[tuple[uuid.UUID, uuid.UUID], ...]  # (business, connection)
    connections_cut: bool


@dataclass(frozen=True)
class Incident:
    kind: str
    business_id: uuid.UUID | None
    connection_id: uuid.UUID | None


@dataclass(frozen=True)
class Raised:
    """An incident that was just closed or is due its reminder."""

    business_id: uuid.UUID | None
    count: int
    opened_at: datetime


@dataclass(frozen=True)
class Owed:
    """One mail that is owed, leased to the caller: for one incident, or for all the
    refused connections that were due together."""

    ids: tuple[uuid.UUID, ...]
    phase: str
    kind: str
    count: int
    opened_at: datetime
    closed_at: datetime | None


@dataclass(frozen=True)
class Waiting:
    business_id: uuid.UUID
    connection_id: uuid.UUID
    contact_id: uuid.UUID


async def _run(session: AsyncSession, sql: str, **values: Any) -> Any:
    return await session.execute(text(sql), values)


async def beat(session: AsyncSession, lanes: Sequence[str]) -> None:
    await _run(
        session,
        "select private.watch_beat(cast(:lanes as text[]))",
        lanes=list(lanes),
    )


async def look_alone(session: AsyncSession) -> bool:
    """True for the one process that may decide now; the lock ends with the
    transaction, so two watching processes never decide from the same state."""
    result = await _run(
        session,
        "select pg_catalog.pg_try_advisory_xact_lock("
        "pg_catalog.hashtext('private.watch'))",
    )
    return bool(result.scalar_one())


async def limit_statements(session: AsyncSession, seconds: float) -> None:
    """How long each statement of the rest of this transaction may take."""
    await _run(
        session,
        "select pg_catalog.set_config('statement_timeout', :limit, true)",
        limit=f"{int(seconds * 1000)}ms",
    )


async def look_age(session: AsyncSession) -> float | None:
    """Seconds since a process last read everything and decided; None: never."""
    result = await _run(session, "select private.watch_look_age()")
    age = result.scalar_one()
    return None if age is None else float(age)


async def waiting(session: AsyncSession, older_seconds: int) -> int:
    """How many messages have waited longer than this with no answer."""
    result = await _run(
        session,
        "select private.watch_waiting(cast(:older as integer))",
        older=older_seconds,
    )
    return int(result.scalar_one())


async def numbers(
    session: AsyncSession,
    *,
    job_failed_seconds: int,
    model_window_seconds: int,
    model_quiet_seconds: int,
) -> Numbers:
    result = await _run(
        session,
        "select private.watch_numbers(cast(:jobs as integer), "
        "cast(:window as integer), cast(:quiet as integer))",
        jobs=job_failed_seconds,
        window=model_window_seconds,
        quiet=model_quiet_seconds,
    )
    found = result.scalar_one()
    model = found["model"]
    return Numbers(
        lanes={lane: float(age) for lane, age in found["lanes"].items()},
        model_calls=model["calls"],
        model_failures=model["failures"],
        auth_failures=model["auth_failures"],
        cap_refusals=model["cap_refusals"],
        recent_failure=model["recent_failure"],
        ok_since_failure=model["ok_since_failure"],
        ok_since_auth_failure=model["ok_since_auth_failure"],
        turn_jobs_failed=found["turn_jobs_failed"],
        jobs_failed=found["jobs_failed"],
        connections=tuple(
            (uuid.UUID(c["business_id"]), uuid.UUID(c["connection_id"]))
            for c in found["connections"]
        ),
        connections_cut=found["connections_cut"],
    )


async def now(session: AsyncSession) -> datetime:
    """The transaction's time: what a row opened in it says."""
    result = await _run(session, "select pg_catalog.now()")
    value: datetime = result.scalar_one()
    return value


async def open_incidents(session: AsyncSession) -> list[Incident]:
    result = await _run(session, "select * from private.watch_incidents()")
    return [Incident(r.kind, r.business_id, r.connection_id) for r in result]


async def open_incident(
    session: AsyncSession, incident: Incident, count: int, reminder_seconds: int
) -> bool:
    """True when this call opened one that is to be told."""
    result = await _run(
        session,
        "select private.watch_open(:kind, cast(:business as uuid), "
        "cast(:connection as uuid), cast(:count as integer), "
        "cast(:reminder as integer))",
        kind=incident.kind,
        business=incident.business_id,
        connection=incident.connection_id,
        count=count,
        reminder=reminder_seconds,
    )
    return bool(result.scalar_one())


async def close_incident(
    session: AsyncSession, kind: str, connection_id: uuid.UUID | None
) -> Raised | None:
    result = await _run(
        session,
        "select * from private.watch_close(:kind, cast(:connection as uuid))",
        kind=kind,
        connection=connection_id,
    )
    row = result.one_or_none()
    return None if row is None else Raised(row.business_id, row.count, row.opened_at)


async def reminders(
    session: AsyncSession, reminder_seconds: int
) -> list[tuple[Incident, Raised]]:
    result = await _run(
        session,
        "select * from private.watch_remind(cast(:seconds as integer))",
        seconds=reminder_seconds,
    )
    return [
        (
            Incident(r.kind, r.business_id, r.connection_id),
            Raised(r.business_id, r.count, r.opened_at),
        )
        for r in result
    ]


async def claim_mail(session: AsyncSession, *, lease_seconds: int) -> Owed | None:
    """The next mail that is owed, leased; None when there is none."""
    result = await _run(
        session,
        "select * from private.watch_claim_mail(cast(:lease as integer))",
        lease=lease_seconds,
    )
    row = result.one_or_none()
    if row is None:
        return None
    return Owed(
        tuple(row.ids), row.phase, row.kind, row.count, row.opened_at, row.closed_at
    )


async def mail_done(
    session: AsyncSession, incidents: Sequence[uuid.UUID], phase: str, sent: bool
) -> None:
    await _run(
        session,
        "select private.watch_mail_done(cast(:ids as uuid[]), :phase, :sent)",
        ids=list(incidents),
        phase=phase,
        sent=sent,
    )


async def pick_up(
    session: AsyncSession, *, older_seconds: int, max_attempts: int, limit: int
) -> list[Waiting]:
    """The contacts whose waiting message is to get its job again, each counted."""
    result = await _run(
        session,
        "select * from private.watch_pickup(cast(:older as integer), "
        "cast(:attempts as integer), cast(:limit as integer))",
        older=older_seconds,
        attempts=max_attempts,
        limit=limit,
    )
    return [Waiting(r.business_id, r.connection_id, r.contact_id) for r in result]
