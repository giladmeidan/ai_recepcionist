"""The calendar reconciler's decisions (T331, ADR-030 "Bad", ADR-034 decision 12).

WHAT IT FIXES. `create_booking` takes a claim in phase A, creates the Google event in
B and writes the `bookings` row in C. A process that dies between B and C, or a create
that timed out and was never read back, leaves an event in the owner's calendar with no
booking behind it: the customer was told it failed, and the slot is busy for nobody.
The worker's job, per business, REMOVES such an event and deletes old claims. It never
records one: "booked" is said only after C commits the row (invariant 8), and the claim
holds a key and times only (no contact, service, name or phone), so a row made from it
would be a booking nobody agreed to.

"OURS" IS PROVEN BY OUR OWN CLAIM ROW, NOT BY LISTING. The event id has no prefix (it is
`event_id_from_key`: 52 base32hex characters, any app's shape), and `events.list` cannot
tell our events from the owner's. Every Google create follows a claim committed in phase
A that holds the key, so the reconciler reads only
`read_event_state(event_id_from_key(claim.booking_key))`, for a claim whose key
starts with `CREATE_BOOKING_KEY_PREFIX` and is older than the grace. An event the
owner made, and an event with another id, are never read.

AN EVENT IS REMOVED ONLY IF ALL FIVE HOLD (each has a test in which it alone fails):

1. no `bookings` row for (business, key), read before holding and again right before
   the delete (a late create's own call may reach phase C in between);
2. no claim of the same key within the grace (a retry may be booking now), read at the
   same two moments; the grace is more than `BOOKING_SECONDS`, the bound of B and C;
3. the event at the derived id is UNTOUCHED since our insert: a timed event with the
   claim's exact start and end, not part of a series, whose last change (`updated`) is
   no later than `policy.touch_tolerance` after its creation (`created`), with a
   version the calendar named. Any fact the calendar did not give counts as touched.
   The owner who renamed it, wrote a note in it, made it weekly or all-day, or moved it
   has adopted it: it is hers, the claims go, the event stays (`changed`, one log line
   with the business id: "left an event the owner changed"). The delete itself is
   CONDITIONAL on the version just read (`If-Match`): a change between the read and the
   delete is refused by the calendar (`CHANGED`) and is the same outcome. Residual: a
   change that does not move `updated` or the version (a reminder), and one made
   within the tolerance of the insert, are not seen;
4. the slot has not ended (database clock): an orphan in the past blocks nothing, so
   removing it would only take history from the owner's calendar. Its claims wait for
   the keep age (`skipped_past`);
5. the reconciler's OWN claim (`reconcile:<key>`) on the slot was inserted. The database
   refuses it while another booking's live claim overlaps (skip), and refuses a retry's
   new claim while it is held (`slot_taken`, never "booked"), so no booking can start
   between the second look and the delete.

THE RECONCILER'S OWN CLAIM IS A LEASE of at most `BOOKING_SECONDS` (the table's
`booking_claims_lease_check`), and only while it runs does a same-key retry get
`slot_taken`. Once it has run out, a retry could take a new claim, meet
`DUPLICATE_ID`, read the event back, write its row and say "booked": deleting the
event then would leave a booking with no event. So the delete is made only while the
lease has at least `policy.delete_margin` left, read AFTER the second look and right
before the delete (a second look that stalls is thereby counted), and the margin
covers one delete call (each calendar call is bounded by `CALENDAR_CALL_SECONDS`, and
the policy refuses a margin shorter than that). Past it the run releases its claim,
keeps the key's claims and counts `late`; the next tick tries again.

A RUN HAS A TIME BOUND (`policy.max_run`, a setting, on the monotonic clock): it starts
no new key once that much time has passed, counts the keys left as `deferred`, and the
next tick goes on; slow answers from the calendar, all within their own bounds, can no
longer keep the one worker from every other job for long.

NO CLOCK OF THIS PROCESS IS COMPARED WITH THE DATABASE'S. The lease is the database's:
the store reports it (`Held.lease_until`) as an instant on THIS process's MONOTONIC
clock, computed so that any error shortens it (the store's `hold`: the remaining lease
as the database measured it at the insert, counted from a reading taken BEFORE the
insert), and the reconciler compares it with `monotonic()`, never with a wall clock.
The ages (grace, keep age) are durations handed to the store, which cuts them with the
database's `now()`. A worker whose wall clock is minutes wrong therefore changes
nothing here.

Whenever it is unsure it does nothing: a refused hold, a row, a young claim, a calendar
that answered nothing, a calendar that is not Google's (a demo or a simulated one has no
claims and no event of the owner's to remove).

ONE FAILED CALENDAR CALL ENDS THE BUSINESS'S RUN: that claim stays and the next tick
tries again. The reconciler's own claim is released on every path where no delete
was sent (a refused look, a failed read, `late`, any other error). ONCE
`delete_event` HAS BEEN CALLED it is never released early: if the call times out,
fails or is cancelled, Google may still carry it out, and a same-key retry that took
the slot at once would meet `DUPLICATE_ID`, read the event back, write its row, say
"booked", and then the late delete would land: a booking with no event. So the claim
keeps its lease (at most `BOOKING_SECONDS`, during which the retry gets
`slot_taken`) and the sweep takes the leftover after the grace; the same holds for a
`finish` that fails after the delete. An honest RESIDUAL: a delete that Google
executes later than the lease has left. The next run's own `hold` is not blocked by
the leftover (same key). Any other error is raised after the release. A KEY IS
HANDLED ONCE PER RUN, and at most `max_claims` of them.

NO TRANSACTION IS OPEN DURING A CALENDAR CALL (ADR-030 decision 6). This module opens
none: `ClaimStore` is the seam, each of its methods is one short transaction of its own
(step 3 implements it on the job principal's session; the DELETEs, the reconciler's
claim and the audit event live there, so this file holds only the decisions). The
grace, the claims per run and the keep age are the caller's arguments (settings,
bounded; step 4), checked here only for what the logic needs.

Logs carry the business id and counts, never a key, a time, an event id or text. The
run's one summary line (`calendar reconcile ran`) is the worker's, from the result."""

import asyncio
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Protocol

from aibos_api.modules.integrations.calendar_port import (
    CalendarCode,
    CalendarError,
    CalendarPort,
    EventState,
    event_id_from_key,
)
from aibos_api.modules.tools.booking import (
    BOOKING_SECONDS,
    CALENDAR_CALL_SECONDS,
    CREATE_BOOKING_KEY_PREFIX,
)

__all__ = [
    "RECONCILE_KEY_PREFIX",
    "REMOVABLE_PROVIDER",
    "ClaimStore",
    "DueClaim",
    "Held",
    "KeyState",
    "ReconcilePolicy",
    "ReconcileResult",
    "reconcile_business",
]

# The key of the reconciler's own claim on a slot: `reconcile:` + the booking key. The
# claim table's key column allows 128 characters; this is at most 10 + 15 + 64.
RECONCILE_KEY_PREFIX = "reconcile:"
# The only provider an event is ever removed from. The demo and simulated calendars take
# no claims (ADR-036) and a test's fake says what it is.
REMOVABLE_PROVIDER = "google"

_log = logging.getLogger(__name__)


@dataclass(frozen=True)
class ReconcilePolicy:
    """What a run is allowed, from the settings (step 4): the grace a claim must be
    older than, the keys one run handles, the age past which a claim is deleted, the
    time that must be left of the reconciler's own claim (its lease) for a delete to
    start (at least one calendar call, and less than the lease), how long after its
    creation an event's last change may be and still read as untouched, and how long a
    run may go on before it starts no new key."""

    grace: timedelta
    max_claims: int
    keep_age: timedelta
    delete_margin: timedelta
    touch_tolerance: timedelta
    max_run: timedelta

    def __post_init__(self) -> None:
        # B and C of a booking are bounded by `BOOKING_SECONDS`: a reconciler that
        # waited no longer could race a booking that is still writing its row.
        if self.grace <= timedelta(seconds=BOOKING_SECONDS):
            raise ValueError("grace must be longer than the bound of a booking")
        if self.max_claims < 1:
            raise ValueError("max_claims must be at least 1")
        if self.keep_age <= self.grace:
            raise ValueError("keep_age must be longer than the grace")
        if not (
            timedelta(seconds=CALENDAR_CALL_SECONDS)
            <= self.delete_margin
            < timedelta(seconds=BOOKING_SECONDS)
        ):
            raise ValueError(
                "delete_margin must cover a calendar call and be shorter than the lease"
            )
        if self.touch_tolerance <= timedelta(0):
            raise ValueError("touch_tolerance must be positive")
        if self.max_run < timedelta(seconds=CALENDAR_CALL_SECONDS):
            raise ValueError("max_run must allow at least one calendar call")


@dataclass(frozen=True)
class DueClaim:
    """One claim the store found old enough, as it is in the table."""

    id: uuid.UUID
    booking_key: str
    starts_at: datetime
    ends_at: datetime
    created_at: datetime


@dataclass(frozen=True)
class KeyState:
    """What the database says about one booking key right now."""

    booked: bool  # a `bookings` row for (business, key)
    recent_claim: bool  # a claim of exactly this key created at or after the cutoff
    ended: bool  # the key's slot ended before the database's now


@dataclass(frozen=True)
class Held:
    """The reconciler's own claim (`reconcile:<key>`) on the slot, and when its lease
    ends, as an instant of the process's MONOTONIC clock (`time.monotonic()`'s scale):
    after that a retry may take the slot. The store computes it from the database's own
    reading of the lease and never later than the truth."""

    id: uuid.UUID
    lease_until: float


class ClaimStore(Protocol):
    """One business's claims and booking rows, as the job principal sees them. Every
    method is ONE short transaction, committed before it returns: the reconciler holds
    none while it waits for the calendar. `grace` and `keep_age` are durations: a
    claim is "older" when its `created_at` is before the DATABASE's now minus the
    duration (the store cuts them in SQL, so this process's clock decides no age)."""

    async def sweep(self, *, grace: timedelta, keep_age: timedelta, limit: int) -> int:
        """Delete, with no calendar call, at most `limit` claims that are: older than
        `grace` and whose key has a `bookings` row; older than `grace` and keyed
        `reconcile:` (leftovers); or older than `keep_age` (any). Returns how many."""
        ...

    async def candidates(self, *, grace: timedelta, limit: int) -> list[DueClaim]:
        """At most `limit` claims, oldest first, keyed `create_booking:`, older than
        `grace`, whose key has no `bookings` row and whose slot has not ended."""
        ...

    async def key_state(self, key: str, *, grace: timedelta) -> KeyState: ...

    async def hold(self, claim: DueClaim) -> Held | None:
        """Insert the reconciler's claim on the slot of `claim` and return it with its
        lease end on the monotonic clock (see `Held`). `None` only when the database
        refuses it for overlapping another booking's live claim; any other failure
        raises."""
        ...

    async def release(self, held: Held) -> None:
        """Delete the reconciler's own claim; the booking claims stay."""
        ...

    async def finish(
        self, claim: DueClaim, held: Held, *, grace: timedelta, audit: bool
    ) -> None:
        """In one transaction: delete the key's claims older than `grace` and
        the reconciler's own, and, with `audit`, write one `calendar_event.removed`
        audit event (target `booking_claim`; payload `reason: orphan`,
        `provider: google`, nothing else)."""
        ...


@dataclass
class ReconcileResult:
    """What one run did, in counts (nothing else is logged)."""

    business_id: uuid.UUID
    swept: int = 0  # claims deleted with no calendar call
    removed: int = 0  # events this run deleted
    gone: int = 0  # the event was matched, then gone before our delete
    no_event: int = 0  # no event at the derived id: claims deleted, no audit
    changed: int = 0  # the owner changed the event (times, text, series...): hers now
    skipped_booked: int = 0  # a row appeared: the booking is real
    skipped_young: int = 0  # a claim of the key within the grace
    skipped_live: int = 0  # the database refused the reconciler's claim
    skipped_past: int = 0  # the slot has ended: nothing blocked, claims wait
    late: int = 0  # too little of the reconciler's lease left to delete: next tick
    deferred: int = 0  # keys left unstarted because the run's time was up
    unreached: int = 0  # no Google calendar: no call; claims wait for the keep age
    stopped: str | None = None  # the code of the calendar error that ended the run


class _Verdict(StrEnum):
    REMOVED = "removed"
    GONE = "gone"
    NO_EVENT = "no_event"
    CHANGED = "changed"
    BOOKED = "skipped_booked"
    YOUNG = "skipped_young"
    PAST = "skipped_past"
    LIVE = "skipped_live"
    LATE = "late"


async def reconcile_business(
    business_id: uuid.UUID,
    calendar: CalendarPort | None,
    store: ClaimStore,
    *,
    policy: ReconcilePolicy,
    monotonic: Callable[[], float] = time.monotonic,
) -> ReconcileResult:
    """One run for one business: sweep, then reconcile what is due. `calendar` is the
    business's Google calendar for the job principal, or `None`. `monotonic` is the
    clock `Held.lease_until` is on (the store's must be the same one)."""
    result = ReconcileResult(business_id)
    began = monotonic()
    result.swept = await store.sweep(
        grace=policy.grace, keep_age=policy.keep_age, limit=policy.max_claims
    )
    due = _once_per_key(
        await store.candidates(grace=policy.grace, limit=policy.max_claims)
    )
    if not _may_remove_from(calendar):
        result.unreached = len(due)
        return result
    assert calendar is not None
    for position, claim in enumerate(due):
        if monotonic() - began >= policy.max_run.total_seconds():
            result.deferred = len(due) - position  # the next tick goes on
            break
        try:
            verdict = await _handle(
                business_id, claim, calendar, store, policy, monotonic
            )
        except CalendarError as error:
            result.stopped = error.code.value
            break
        setattr(result, verdict.value, getattr(result, verdict.value) + 1)
    return result


def _may_remove_from(calendar: CalendarPort | None) -> bool:
    """Only a real Google calendar: never the demo, a simulation's, or none."""
    if calendar is None:
        return False
    capabilities = calendar.capabilities
    return capabilities.provider == REMOVABLE_PROVIDER and not capabilities.simulated


def _once_per_key(claims: list[DueClaim]) -> list[DueClaim]:
    """Only claims of a booking's own key shape, one per key, in the order given. The
    store filters too; this is the check that matters before a calendar call."""
    seen: set[str] = set()
    kept = []
    for claim in claims:
        key = claim.booking_key
        if not key.startswith(CREATE_BOOKING_KEY_PREFIX) or key in seen:
            continue
        seen.add(key)
        kept.append(claim)
    return kept


async def _handle(
    business_id: uuid.UUID,
    claim: DueClaim,
    calendar: CalendarPort,
    store: ClaimStore,
    policy: ReconcilePolicy,
    monotonic: Callable[[], float],
) -> _Verdict:
    key = claim.booking_key
    grace = policy.grace
    # 1 and 2, first look.
    if (refused := await _refusal(store, key, grace)) is not None:
        return refused
    # 4: our own claim, before the calendar is asked anything.
    held = await store.hold(claim)
    if held is None:
        return _Verdict.LIVE
    finished = False
    delete_sent = False
    try:
        event_id = event_id_from_key(key)
        found = await _bounded(calendar.read_event_state(event_id))
        if found is None:
            await store.finish(claim, held, grace=grace, audit=False)
            finished = True
            return _Verdict.NO_EVENT
        if not _untouched(found, claim, policy):  # 3
            await store.finish(claim, held, grace=grace, audit=False)
            finished = True
            _log_changed(business_id)
            return _Verdict.CHANGED
        # The second look (1, 2 and 4) first, then the lease, right before the delete:
        # past the lease a retry may be booking, and a delete would leave a booking
        # with no event, so a second look that stalled is counted too.
        if (refused := await _refusal(store, key, grace)) is not None:
            return refused
        if monotonic() >= held.lease_until - policy.delete_margin.total_seconds():
            return _Verdict.LATE
        # From here a delete is on its way and its fate may be unknown (a timeout, a
        # 5xx, a cancelled worker): Google may still carry it out later. Our claim is
        # then NOT released on any path; its lease runs out by itself and the sweep
        # takes the leftover after the grace.
        delete_sent = True
        try:
            removed = await _bounded(
                calendar.delete_event(event_id, version=found.version)
            )
        except CalendarError as error:
            if error.code is not CalendarCode.CHANGED:
                raise
            # Refused: the owner changed it after we read it. Nothing was deleted.
            await store.finish(claim, held, grace=grace, audit=False)
            finished = True
            _log_changed(business_id)
            return _Verdict.CHANGED
        await store.finish(claim, held, grace=grace, audit=True)
        finished = True
        return _Verdict.REMOVED if removed else _Verdict.GONE
    finally:
        if not finished and not delete_sent:
            await _release_quietly(store, held)


async def _bounded[T](awaited: Awaitable[T]) -> T:
    """One calendar call, bounded as in `create_booking`: no answer in time is a
    timeout, whose result is unknown (`CalendarError`)."""
    try:
        async with asyncio.timeout(CALENDAR_CALL_SECONDS):
            return await awaited
    except TimeoutError:
        raise CalendarError(CalendarCode.TIMEOUT) from None


async def _refusal(store: ClaimStore, key: str, grace: timedelta) -> _Verdict | None:
    state = await store.key_state(key, grace=grace)
    if state.booked:
        return _Verdict.BOOKED
    if state.recent_claim:
        return _Verdict.YOUNG
    if state.ended:
        return _Verdict.PAST
    return None


def _untouched(state: EventState, claim: DueClaim, policy: ReconcilePolicy) -> bool:
    """True only if the event is still what our own create made: a timed event with the
    claim's exact times, no series, a version, and a last change no later than the
    tolerance after its creation. Whatever is missing or odd is "touched": nothing is
    deleted on a guess."""
    if state.version == "" or state.recurring:
        return False
    if state.start != claim.starts_at or state.end != claim.ends_at:
        return False
    if state.created is None or state.updated is None:
        return False
    gap = state.updated - state.created
    return timedelta(0) <= gap <= policy.touch_tolerance


def _log_changed(business_id: uuid.UUID) -> None:
    _log.info(
        "calendar reconcile left an event the owner changed",
        extra={"fields": {"business_id": str(business_id)}},
    )


async def _release_quietly(store: ClaimStore, held: Held) -> None:
    """Best effort: the claim's lease ends by itself, and the sweep takes leftovers. A
    failure here never hides the error that got us here."""
    try:
        await store.release(held)
    except Exception as error:  # noqa: BLE001 - the first error is the one that matters
        _log.warning(
            "calendar reconcile did not release its claim",
            extra={"fields": {"error": type(error).__name__}},
        )
