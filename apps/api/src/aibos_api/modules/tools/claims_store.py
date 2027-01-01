"""The calendar reconciler's `ClaimStore` on the job principal (T331 step 3, ADR-030).

Every method is ONE short transaction of its own (`side()`, the job scope's side
transaction: the role, the business, the marker and the end check of any job
transaction), committed before the method returns, so no transaction, connection or
lock is open while the reconciler waits for the calendar (ADR-030 decision 6). The
caller passes the scope's `side` for ITS business; every statement also names that
business, and the job role's policies (`business_id = (select
private.job_business_id())`) refuse any other.

AGES ARE THE DATABASE'S. The grace and the keep age arrive as durations and are cut in
SQL with the database's `now()`, and so is "the slot has ended" (`ends_at <= now()`):
this process's wall clock decides no age and no end (a worker whose clock is wrong
changes nothing).

THE LEASE IS THE DATABASE'S TOO, AND ONLY EVER SHORTENED. `hold` inserts the
reconciler's own claim (`reconcile:<key>`); the lease is the row's `lease_ends_at`,
and the same statement returns how long is left of it by the database's reading
(`clock_timestamp()`). The process then counts that from a reading of its MONOTONIC
clock taken BEFORE the transaction opened, so every delay between that reading and the
insert (a slow connection, a slow commit) is subtracted too: the instant the
reconciler believes the lease ends is never later than the real one.

WHAT THE REFUSAL IS. Only the exclusion constraint `booking_claims_no_overlap` means
"another booking's live claim overlaps this slot": `hold` answers `None`. Any other
database error (a check, a permission, a dropped connection, a statement timeout) is
raised, never read as a refusal.

WHAT IT DELETES, ONLY: the sweep's rows (older than the grace and booked, or the
reconciler's own leftovers, or older than the keep age), the reconciler's own claim
(`reconcile:` keys only, whatever id is passed), and, after an event was removed or
found gone, the key's own `create_booking:` claims older than the grace. The audit
event of a removal is written in the same transaction as those deletes."""

import time
import uuid
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.audit.service import AuditAction, AuditTarget, record
from aibos_api.modules.tools.booking import CREATE_BOOKING_KEY_PREFIX, lock_claims
from aibos_api.modules.tools.claims import (
    RECONCILE_KEY_PREFIX,
    REMOVABLE_PROVIDER,
    DueClaim,
    Held,
    KeyState,
)

__all__ = ["SqlClaimStore", "calendar_due_businesses"]

type Side = Callable[[], AbstractAsyncContextManager[AsyncSession]]

# `booking_claims.booking_key`'s check (1 to 128 characters).
_KEY_COLUMN_LIMIT = 128
_OVERLAP_SQLSTATE = "23P01"
_OVERLAP_CONSTRAINT = "booking_claims_no_overlap"
# What an orphan's audit event says: codes only, nothing else.
_AUDIT_PAYLOAD = {"reason": "orphan", "provider": REMOVABLE_PROVIDER}

# A key the reconciler could hold: its own prefix must fit the column too.
_MAX_BOOKING_KEY = _KEY_COLUMN_LIMIT - len(RECONCILE_KEY_PREFIX)

_AGO = (
    "pg_catalog.now() - "
    "pg_catalog.make_interval(secs => cast(:{} as pg_catalog.float8))"
)
_GRACE_AGO = _AGO.format("grace")
_KEEP_AGO = _AGO.format("keep")
_BOOKED = (
    "exists (select from public.bookings k "
    "where k.business_id = c.business_id and k.booking_key = c.booking_key)"
)

_SWEEP = text(
    f"""
    with doomed as (
      select c.id from public.booking_claims c
      where c.business_id = :business
        and (
          c.created_at < {_KEEP_AGO}
          or (
            c.created_at < {_GRACE_AGO}
            and (pg_catalog.starts_with(c.booking_key, :reconcile) or {_BOOKED})
          )
        )
      order by c.created_at, c.id
      limit :limit
    )
    delete from public.booking_claims d using doomed
    where d.business_id = :business and d.id = doomed.id
    returning d.id
    """
)

# One row per key (its newest claim older than the grace), the oldest keys first.
_CANDIDATES = text(
    f"""
    select t.id, t.booking_key, t.starts_at, t.ends_at, t.created_at
    from (
      select distinct on (c.booking_key)
        c.id, c.booking_key, c.starts_at, c.ends_at, c.created_at
      from public.booking_claims c
      where c.business_id = :business
        and pg_catalog.starts_with(c.booking_key, :prefix)
        and pg_catalog.char_length(c.booking_key) <= :max_key
        and c.created_at < {_GRACE_AGO}
        and c.ends_at > pg_catalog.now()
        and not {_BOOKED}
      order by c.booking_key, c.created_at desc, c.id
    ) t
    order by t.created_at, t.id
    limit :limit
    """
)

_KEY_STATE = text(
    f"""
    select
      exists (select from public.bookings k
              where k.business_id = :business and k.booking_key = :key),
      exists (select from public.booking_claims c
              where c.business_id = :business and c.booking_key = :key
                and c.created_at >= {_GRACE_AGO}),
      exists (select from public.booking_claims c
              where c.business_id = :business and c.booking_key = :key
                and c.ends_at <= pg_catalog.now())
    """
)

# The lease left, by the database's own reading at the insert (never this process's).
_HOLD = text(
    """
    insert into public.booking_claims (business_id, booking_key, starts_at, ends_at)
    values (:business, :key, :starts_at, :ends_at)
    returning id,
      extract(epoch from (lease_ends_at - pg_catalog.clock_timestamp()))
    """
)

_RELEASE = text(
    """
    delete from public.booking_claims
    where business_id = :business and id = :id
      and pg_catalog.starts_with(booking_key, :reconcile)
    """
)

_FINISH_OWN = _RELEASE
_FINISH_KEY = text(
    f"""
    delete from public.booking_claims c
    where c.business_id = :business and c.booking_key = :key
      and pg_catalog.starts_with(c.booking_key, :prefix)
      and c.created_at < {_GRACE_AGO}
    """
)


_DUE = text("select business_id from private.calendar_claims_due(:grace, :keep, :max)")


async def calendar_due_businesses(
    session: AsyncSession,
    *,
    grace: timedelta,
    keep_age: timedelta,
    limit: int,
) -> list[uuid.UUID]:
    """The ids of businesses with booking claims the worker can act on, oldest claim
    first, at most `limit` (1 to 1000): `private.calendar_claims_due`, which only the
    worker's login (`aibos_worker`) executes (T331). Like billing's lookup it is the
    one call that crosses businesses, and it returns ids and nothing else. The ages are
    whole seconds, cut by the database's `now()` inside the function; it refuses
    (22023) an argument outside its bounds, never answers more than asked."""
    rows = await session.execute(
        _DUE,
        {
            "grace": int(grace.total_seconds()),
            "keep": int(keep_age.total_seconds()),
            "max": limit,
        },
    )
    return list(rows.scalars())


def is_overlap_refusal(error: IntegrityError) -> bool:
    """True only for the exclusion constraint of the claims: an overlap with another
    booking's live claim. A different violation, or one whose constraint the driver did
    not name, is not a refusal."""
    original: Any = error.orig
    diag = getattr(original, "diag", None)
    return (
        getattr(original, "sqlstate", None) == _OVERLAP_SQLSTATE
        and getattr(diag, "constraint_name", None) == _OVERLAP_CONSTRAINT
    )


class SqlClaimStore:
    """The `ClaimStore` of one business, on the job principal's side transactions."""

    def __init__(
        self,
        side: Side,
        business_id: uuid.UUID,
        *,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._side = side
        self._business = business_id
        self._monotonic = monotonic

    async def sweep(self, *, grace: timedelta, keep_age: timedelta, limit: int) -> int:
        async with self._side() as session:
            deleted = await session.execute(
                _SWEEP,
                {
                    "business": self._business,
                    "reconcile": RECONCILE_KEY_PREFIX,
                    "grace": grace.total_seconds(),
                    "keep": keep_age.total_seconds(),
                    "limit": limit,
                },
            )
            return len(deleted.all())

    async def candidates(self, *, grace: timedelta, limit: int) -> list[DueClaim]:
        async with self._side() as session:
            rows = await session.execute(
                _CANDIDATES,
                {
                    "business": self._business,
                    "prefix": CREATE_BOOKING_KEY_PREFIX,
                    "max_key": _MAX_BOOKING_KEY,
                    "grace": grace.total_seconds(),
                    "limit": limit,
                },
            )
            return [
                DueClaim(
                    id=row.id,
                    booking_key=row.booking_key,
                    starts_at=row.starts_at,
                    ends_at=row.ends_at,
                    created_at=row.created_at,
                )
                for row in rows
            ]

    async def key_state(self, key: str, *, grace: timedelta) -> KeyState:
        async with self._side() as session:
            booked, recent, ended = (
                await session.execute(
                    _KEY_STATE,
                    {
                        "business": self._business,
                        "key": key,
                        "grace": grace.total_seconds(),
                    },
                )
            ).one()
            return KeyState(
                booked=bool(booked), recent_claim=bool(recent), ended=bool(ended)
            )

    async def hold(self, claim: DueClaim) -> Held | None:
        key = RECONCILE_KEY_PREFIX + claim.booking_key
        if len(key) > _KEY_COLUMN_LIMIT:
            # A programming error, not a refusal: `candidates` never returns such a key.
            raise ValueError("the reconciler's claim key does not fit the column")
        # Read BEFORE the transaction opens: whatever the connection and the insert
        # cost is counted against the lease, so the instant below is never too late.
        started = self._monotonic()
        async with self._side() as session:
            await lock_claims(session, self._business)
            try:
                async with session.begin_nested():
                    row = (
                        await session.execute(
                            _HOLD,
                            {
                                "business": self._business,
                                "key": key,
                                "starts_at": claim.starts_at,
                                "ends_at": claim.ends_at,
                            },
                        )
                    ).one()
            except IntegrityError as error:
                if not is_overlap_refusal(error):
                    raise
                return None
        remaining = max(float(row[1]), 0.0)
        return Held(id=row[0], lease_until=started + remaining)

    async def release(self, held: Held) -> None:
        async with self._side() as session:
            await session.execute(
                _RELEASE,
                {
                    "business": self._business,
                    "id": held.id,
                    "reconcile": RECONCILE_KEY_PREFIX,
                },
            )

    async def finish(
        self, claim: DueClaim, held: Held, *, grace: timedelta, audit: bool
    ) -> None:
        async with self._side() as session:
            await session.execute(
                _FINISH_OWN,
                {
                    "business": self._business,
                    "id": held.id,
                    "reconcile": RECONCILE_KEY_PREFIX,
                },
            )
            await session.execute(
                _FINISH_KEY,
                {
                    "business": self._business,
                    "key": claim.booking_key,
                    "prefix": CREATE_BOOKING_KEY_PREFIX,
                    "grace": grace.total_seconds(),
                },
            )
            if audit:
                await record(
                    session,
                    business_id=self._business,
                    action=AuditAction.CALENDAR_EVENT_REMOVED,
                    target_type=AuditTarget.BOOKING_CLAIM,
                    target_id=claim.id,
                    payload=_AUDIT_PAYLOAD,
                )
