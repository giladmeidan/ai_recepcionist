"""The reconciler's decisions (T331 step 2), on in-memory fakes: a store that behaves
like the claims and bookings tables, and `FakeCalendar`. No database, no network.

Deleting from a real salon's calendar is the sensitive part, so each of the four
conditions has a test where ONLY that condition is broken and nothing may be deleted: it
fails if that one condition is dropped. The database's own part (the exclusion
constraint that refuses a retry while the reconciler's claim is held, the grants, RLS)
is step 3's integration tests."""

import asyncio
import dataclasses
import logging
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

import pytest
from aibos_api.modules.integrations.calendar_port import (
    CalendarCapabilities,
    CalendarCode,
    CalendarPort,
    EventState,
    event_id_from_key,
)
from aibos_api.modules.integrations.fake_calendar import FakeCalendar
from aibos_api.modules.tools.booking import (
    BOOKING_SECONDS,
    CALENDAR_CALL_SECONDS,
    CREATE_BOOKING_KEY_PREFIX,
)
from aibos_api.modules.tools.claims import (
    RECONCILE_KEY_PREFIX,
    DueClaim,
    Held,
    KeyState,
    ReconcilePolicy,
    ReconcileResult,
    reconcile_business,
)

pytestmark = pytest.mark.anyio

BUSINESS = uuid.UUID(int=1)
NOW = datetime(2027, 6, 1, 12, 0, tzinfo=UTC)
GRACE = timedelta(seconds=600)
KEEP = timedelta(days=30)
MARGIN = timedelta(seconds=20)
TOLERANCE = timedelta(seconds=10)
RUN = timedelta(seconds=60)
POLICY = ReconcilePolicy(
    grace=GRACE,
    max_claims=20,
    keep_age=KEEP,
    delete_margin=MARGIN,
    touch_tolerance=TOLERANCE,
    max_run=RUN,
)


def policy(**changes: object) -> ReconcilePolicy:
    """`POLICY` with some fields changed."""
    return dataclasses.replace(POLICY, **changes)  # type: ignore[arg-type]


SLOT = (NOW + timedelta(days=2), NOW + timedelta(days=2, hours=1))
GOOGLE = CalendarCapabilities(provider="google", refuses_overlap=False)


def slot_of(n: int) -> tuple[datetime, datetime]:
    """Booking `n`'s slot: the first is SLOT, the others do not overlap it."""
    shift = timedelta(hours=2 * (n - 1))
    return SLOT[0] + shift, SLOT[1] + shift


def key_of(n: int) -> str:
    return f"{CREATE_BOOKING_KEY_PREFIX}{n:064x}"


@dataclass
class Row:
    id: uuid.UUID
    key: str
    starts_at: datetime
    ends_at: datetime
    created_at: datetime
    lease_ends_at: datetime


@dataclass
class Store:
    """The claims and bookings of ONE business, with the semantics of the tables the
    real store reads: a claim is live while its lease runs; the reconciler's claim is
    refused when another key's live claim overlaps the slot."""

    now: datetime = NOW  # the DATABASE's clock in this fake
    mono: float = 1000.0  # the process's monotonic clock; it moves with `now`
    claims: list[Row] = field(default_factory=list)
    bookings: set[str] = field(default_factory=set)
    audits: list[dict[str, str]] = field(default_factory=list)
    open_transactions: int = 0
    calls: list[str] = field(default_factory=list)
    # Keys whose row is committed just after `candidates` answered (a late create).
    booked_after_candidates: set[str] = field(default_factory=set)

    def claim(
        self,
        key: str,
        age: timedelta,
        *,
        slot: tuple[datetime, datetime] = SLOT,
        lease: timedelta = timedelta(seconds=60),
    ) -> Row:
        made = self.now - age
        row = Row(uuid.uuid4(), key, slot[0], slot[1], made, made + lease)
        self.claims.append(row)
        return row

    def claim_keys(self) -> list[str]:
        return [row.key for row in self.claims]

    # --- the seam ---

    def pass_time(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)
        self.mono += seconds

    async def sweep(self, *, grace: timedelta, keep_age: timedelta, limit: int) -> int:
        self.calls.append("sweep")
        grace_cutoff, keep_cutoff = self.now - grace, self.now - keep_age
        self.open_transactions += 1
        try:
            doomed = [
                row
                for row in self.claims
                if row.created_at < keep_cutoff
                or (
                    row.created_at < grace_cutoff
                    and (
                        row.key in self.bookings
                        or row.key.startswith(RECONCILE_KEY_PREFIX)
                    )
                )
            ][:limit]
            for row in doomed:
                self.claims.remove(row)
            return len(doomed)
        finally:
            self.open_transactions -= 1

    async def candidates(self, *, grace: timedelta, limit: int) -> list[DueClaim]:
        self.calls.append("candidates")
        grace_cutoff = self.now - grace
        rows = sorted(
            (
                row
                for row in self.claims
                if row.key.startswith(CREATE_BOOKING_KEY_PREFIX)
                and row.created_at < grace_cutoff
                and row.ends_at > self.now
                and row.key not in self.bookings
            ),
            key=lambda row: row.created_at,
        )
        found = [
            DueClaim(row.id, row.key, row.starts_at, row.ends_at, row.created_at)
            for row in rows[:limit]
        ]
        self.bookings |= self.booked_after_candidates
        return found

    async def key_state(self, key: str, *, grace: timedelta) -> KeyState:
        self.calls.append("key_state")
        grace_cutoff = self.now - grace
        return KeyState(
            booked=key in self.bookings,
            recent_claim=any(
                row.key == key and row.created_at >= grace_cutoff for row in self.claims
            ),
            ended=any(
                row.key == key and row.ends_at <= self.now for row in self.claims
            ),
        )

    async def hold(self, claim: DueClaim) -> Held | None:
        self.calls.append("hold")
        for row in self.claims:
            if (
                row.key != RECONCILE_KEY_PREFIX + claim.booking_key
                and row.key != claim.booking_key
                and row.starts_at < claim.ends_at
                and row.ends_at > claim.starts_at
                and row.lease_ends_at > self.now
            ):
                return None
        row = self.claim(
            RECONCILE_KEY_PREFIX + claim.booking_key,
            timedelta(0),
            slot=(claim.starts_at, claim.ends_at),
        )
        return Held(row.id, self.mono + (row.lease_ends_at - self.now).total_seconds())

    async def release(self, held: Held) -> None:
        self.calls.append("release")
        self.claims = [row for row in self.claims if row.id != held.id]

    async def finish(
        self,
        claim: DueClaim,
        held: Held,
        *,
        grace: timedelta,
        audit: bool,
    ) -> None:
        self.calls.append("finish")
        grace_cutoff = self.now - grace
        self.claims = [
            row
            for row in self.claims
            if row.id != held.id
            and not (row.key == claim.booking_key and row.created_at < grace_cutoff)
        ]
        if audit:
            self.audits.append(
                {
                    "action": "calendar_event.removed",
                    "target_type": "booking_claim",
                    "target_id": str(claim.id),
                    "reason": "orphan",
                    "provider": "google",
                }
            )


class Rig:
    def __init__(self) -> None:
        self.store = Store()
        self.calendar = FakeCalendar(capabilities=GOOGLE, before_call=self.looking)
        self.seen_open: list[int] = []
        self.then: dict[str, object] = {}

    async def looking(self, operation: str) -> None:
        self.seen_open.append(self.store.open_transactions)
        hook = self.then.pop(operation, None)
        if callable(hook):
            hook()

    async def orphan(
        self, n: int, *, age: timedelta = timedelta(minutes=30), event: bool = True
    ) -> str:
        """A claim of key `n` old enough, and (by default) the event it left behind."""
        key = key_of(n)
        start, end = slot_of(n)
        self.store.claim(key, age, slot=(start, end))
        if event:
            await self.calendar.create_event(
                event_id=event_id_from_key(key),
                start=start,
                end=end,
                summary="x",
            )
            self.calendar.calls.clear()
            self.seen_open.clear()
        return key

    async def run(self, policy: ReconcilePolicy = POLICY) -> ReconcileResult:
        return await self.run_on(self.calendar, policy)

    async def run_on(
        self, calendar: CalendarPort | None, policy: ReconcilePolicy = POLICY
    ) -> ReconcileResult:
        return await reconcile_business(
            BUSINESS,
            calendar,
            self.store,
            policy=policy,
            monotonic=lambda: self.store.mono,
        )


@pytest.fixture
def rig() -> Rig:
    return Rig()


# --- the decision: an orphan goes ---


async def test_an_orphan_event_is_removed_and_its_claims_with_it(rig: Rig) -> None:
    key = await rig.orphan(1)
    rig.store.claim(key, timedelta(minutes=29))  # a retry's second claim, also old
    done = await rig.run()
    assert done.removed == 1 and done.stopped is None
    assert rig.calendar.events == {}
    assert rig.calendar.calls == ["read_event_state", "delete_event"]
    assert rig.store.claims == []  # the key's claims and the reconciler's own
    (audit,) = rig.store.audits
    assert audit["action"] == "calendar_event.removed"
    assert audit["target_type"] == "booking_claim"
    assert (audit["reason"], audit["provider"]) == ("orphan", "google")


async def test_the_reconcilers_own_claim_is_held_before_the_calendar_is_read(
    rig: Rig,
) -> None:
    await rig.orphan(1)
    held_at: list[bool] = []

    async def look(operation: str) -> None:
        held_at.append(
            any(row.key.startswith(RECONCILE_KEY_PREFIX) for row in rig.store.claims)
        )

    rig.calendar.before_call = look
    await rig.run()
    assert held_at == [
        True,
        True,
    ]  # read_event_state and delete_event, both under the claim


# --- the four conditions: each broken alone, nothing may be deleted ---


async def test_condition_1_a_booking_row_keeps_the_event(rig: Rig) -> None:
    key = await rig.orphan(1)
    rig.store.booked_after_candidates.add(key)  # committed after the list was read
    done = await rig.run()
    assert rig.calendar.calls == [] and key_event(key) in rig.calendar.events
    assert done.skipped_booked == 1
    assert done.removed == 0 and rig.store.audits == []


async def test_condition_1_a_row_written_before_the_recheck_stops_the_removal(
    rig: Rig,
) -> None:
    """The late create's own call reaches phase C between the read and the delete."""
    key = await rig.orphan(1)
    rig.then["read_event_state"] = lambda: rig.store.bookings.add(key)
    done = await rig.run()
    assert rig.calendar.calls == ["read_event_state"]  # read, not deleted
    assert key_event(key) in rig.calendar.events
    assert done.skipped_booked == 1 and done.removed == 0
    assert rig.store.audits == []
    assert not any(row.key.startswith(RECONCILE_KEY_PREFIX) for row in rig.store.claims)


async def test_condition_2_a_claim_of_the_key_within_the_grace_keeps_the_event(
    rig: Rig,
) -> None:
    """A retry of the same booking took a claim a minute ago: it may be booking now."""
    key = await rig.orphan(1)
    rig.store.claim(key, timedelta(minutes=1))
    done = await rig.run()
    assert rig.calendar.calls == [] and done.skipped_young == 1
    assert key_event(key) in rig.calendar.events and rig.store.audits == []
    assert "hold" not in rig.store.calls  # not even the reconciler's own claim


async def test_condition_2_a_retry_claim_that_appears_before_the_recheck_stops_it(
    rig: Rig,
) -> None:
    key = await rig.orphan(1)
    rig.then["read_event_state"] = lambda: rig.store.claim(key, timedelta(0))
    done = await rig.run()
    assert rig.calendar.calls == ["read_event_state"] and done.skipped_young == 1
    assert key_event(key) in rig.calendar.events and rig.store.audits == []


@pytest.mark.parametrize("which", ["start", "end"])
async def test_condition_3_an_event_with_other_times_is_the_owners_not_ours(
    rig: Rig, which: str
) -> None:
    """The owner moved it (or edited its length): it is hers now. Never deleted; the
    claims go, so nothing looks at it again."""
    key = key_of(1)
    rig.store.claim(key, timedelta(minutes=30))
    start, end = SLOT
    if which == "start":
        start += timedelta(minutes=30)
    else:
        end += timedelta(minutes=30)
    await rig.calendar.create_event(
        event_id=event_id_from_key(key), start=start, end=end, summary="x"
    )
    rig.calendar.calls.clear()
    done = await rig.run()
    assert rig.calendar.calls == ["read_event_state"]
    assert key_event(key) in rig.calendar.events
    assert done.changed == 1 and done.removed == 0 and rig.store.audits == []
    assert rig.store.claims == []


async def test_condition_3_the_same_instant_in_another_zone_still_matches(
    rig: Rig,
) -> None:
    key = key_of(1)
    rig.store.claim(key, timedelta(minutes=30))
    zone = timezone(timedelta(hours=3))
    await rig.calendar.create_event(
        event_id=event_id_from_key(key),
        start=SLOT[0].astimezone(zone),
        end=SLOT[1].astimezone(zone),
        summary="x",
    )
    assert (await rig.run()).removed == 1


async def test_condition_4_a_live_claim_of_another_booking_keeps_the_event(
    rig: Rig,
) -> None:
    """The reconciler's own claim is refused (another booking holds the slot): it does
    not touch the calendar at all."""
    key = await rig.orphan(1)
    rig.store.claim(key_of(2), timedelta(seconds=5))  # a live claim of another key
    done = await rig.run()
    assert rig.calendar.calls == [] and done.skipped_live == 1
    assert key_event(key) in rig.calendar.events and rig.store.audits == []


# --- what is not ours, and what is not there ---


async def test_the_owners_event_at_the_same_time_survives(rig: Rig) -> None:
    key = await rig.orphan(1, event=False)
    await rig.calendar.create_event(
        event_id=event_id_from_key("the owner's own"),
        start=SLOT[0],
        end=SLOT[1],
        summary="the owner's",
    )
    rig.calendar.calls.clear()
    done = await rig.run()
    assert done.no_event == 1 and done.removed == 0
    assert rig.calendar.calls == [
        "read_event_state"
    ]  # only the id its own claim proves
    assert list(rig.calendar.events) == [event_id_from_key("the owner's own")]
    assert key not in rig.store.claim_keys() and rig.store.audits == []


async def test_no_event_at_the_derived_id_deletes_the_claims_with_no_audit(
    rig: Rig,
) -> None:
    await rig.orphan(1, event=False)
    done = await rig.run()
    assert done.no_event == 1 and rig.store.claims == []
    assert rig.store.audits == [] and rig.calendar.calls == ["read_event_state"]


async def test_an_event_the_owner_deleted_meanwhile_is_gone_after_a_match(
    rig: Rig,
) -> None:
    """Read, then deleted by the owner before our delete: gone is the same end state;
    the claims go and the removal is recorded."""
    key = await rig.orphan(1)
    rig.then["delete_event"] = lambda: rig.calendar.events.pop(event_id_from_key(key))
    done = await rig.run()
    assert done.removed == 0 and done.gone == 1
    assert rig.store.claims == [] and len(rig.store.audits) == 1


@pytest.mark.parametrize(
    "key", ["other:" + "a" * 20, RECONCILE_KEY_PREFIX + key_of(1), ""]
)
async def test_only_create_booking_keys_are_ever_reconciled(rig: Rig, key: str) -> None:
    rig.store.claim(key, timedelta(minutes=30))
    # A store that returned it anyway (a bug there) must not make a call here.
    original = rig.store.candidates

    async def everything(*, grace: timedelta, limit: int) -> list[DueClaim]:
        return [
            DueClaim(r.id, r.key, r.starts_at, r.ends_at, r.created_at)
            for r in rig.store.claims
        ]

    rig.store.candidates = everything  # type: ignore[method-assign]
    done = await rig.run()
    rig.store.candidates = original  # type: ignore[method-assign]
    assert rig.calendar.calls == [] and "hold" not in rig.store.calls
    assert done.removed == 0


async def test_a_claim_younger_than_the_grace_is_not_looked_at(rig: Rig) -> None:
    key = key_of(1)
    rig.store.claim(key, GRACE - timedelta(seconds=1))
    done = await rig.run()
    assert rig.calendar.calls == [] and done.removed == 0
    assert key in rig.store.claim_keys()


async def test_a_claim_just_older_than_the_grace_is_reconciled(rig: Rig) -> None:
    await rig.orphan(1, age=GRACE + timedelta(seconds=1))
    assert (await rig.run()).removed == 1


async def test_a_key_is_handled_once_per_run(rig: Rig) -> None:
    key = await rig.orphan(1)
    for minutes in (31, 32, 33):
        rig.store.claim(key, timedelta(minutes=minutes))
    done = await rig.run()
    assert done.removed == 1 and len(rig.store.audits) == 1
    assert rig.calendar.calls == ["read_event_state", "delete_event"]
    assert rig.store.claims == []


async def test_claims_per_run_is_a_bound(rig: Rig) -> None:
    for n in range(1, 6):
        await rig.orphan(n, age=timedelta(minutes=30 + n))
    done = await rig.run(policy=policy(max_claims=2))
    assert done.removed == 2 and len(rig.calendar.events) == 3
    assert len(rig.store.claims) == 3
    assert (await rig.run()).removed == 3  # the next tick takes the rest


# --- errors end the business's run ---


@pytest.mark.parametrize("operation", ["read_event_state", "delete_event"])
@pytest.mark.parametrize("code", [CalendarCode.TIMEOUT, CalendarCode.UNAVAILABLE])
async def test_a_failed_calendar_call_ends_the_run_and_keeps_the_claim(
    rig: Rig, operation: str, code: CalendarCode
) -> None:
    first = await rig.orphan(1, age=timedelta(minutes=40))
    await rig.orphan(2, age=timedelta(minutes=30))
    rig.calendar.fail(operation, code)
    done = await rig.run()
    assert done.stopped == code.value and done.removed == 0
    assert len(rig.calendar.calls) == (
        1 if operation == "read_event_state" else 2
    )  # one only
    # Theirs kept. The reconciler's own claim is released after a failed READ, and
    # still held after a failed DELETE (Google may yet carry it out).
    held = [] if operation == "read_event_state" else [RECONCILE_KEY_PREFIX + first]
    assert rig.store.claim_keys() == [first, key_of(2), *held]
    assert ("release" in rig.store.calls) is (operation == "read_event_state")
    assert rig.store.audits == []
    assert key_event(first) in rig.calendar.events
    # The next tick retries (its own claim is not blocked by the leftover: the same
    # key) and gets both.
    again = await rig.run()
    assert again.removed == 2 and again.stopped is None
    assert rig.store.claim_keys() == held


async def test_a_delete_whose_fate_is_unknown_keeps_the_claim_so_a_retry_is_refused(
    rig: Rig,
) -> None:
    """The delete timed out: Google may still execute it. If our claim were released
    at once, a same-key retry could take the slot, read the event back, write its row,
    say "booked", and the late delete would land. So the claim keeps its lease (the
    database refuses a retry's claim on the slot while it runs) and the sweep takes
    it after the grace."""
    key = await rig.orphan(1)
    rig.calendar.fail("delete_event", CalendarCode.TIMEOUT)
    await rig.run()
    (leftover,) = [
        r for r in rig.store.claims if r.key.startswith(RECONCILE_KEY_PREFIX)
    ]
    assert leftover.key == RECONCILE_KEY_PREFIX + key
    assert (
        leftover.lease_ends_at > rig.store.now
    )  # live: another key's claim is refused
    # Gone with the sweep once it is older than the grace.
    rig.store.now += GRACE + timedelta(seconds=1)
    swept = await rig.run()
    assert swept.swept == 1 and not any(
        r.key.startswith(RECONCILE_KEY_PREFIX) for r in rig.store.claims
    )


async def test_a_cancelled_delete_keeps_the_claim_too(rig: Rig) -> None:
    """A draining worker cancels the run in the middle of the delete."""
    key = await rig.orphan(1)

    def cancelled() -> None:
        raise asyncio.CancelledError

    rig.then["delete_event"] = cancelled
    with pytest.raises(asyncio.CancelledError):
        await rig.run()
    assert RECONCILE_KEY_PREFIX + key in rig.store.claim_keys()
    assert "release" not in rig.store.calls


async def test_a_finish_that_fails_after_the_delete_keeps_the_claim(rig: Rig) -> None:
    key = await rig.orphan(1)

    async def broken(*_a: object, **_k: object) -> None:
        raise RuntimeError("the database is gone")

    rig.store.finish = broken  # type: ignore[method-assign]
    with pytest.raises(RuntimeError):
        await rig.run()
    assert key_event(key) not in rig.calendar.events  # the delete went through
    assert RECONCILE_KEY_PREFIX + key in rig.store.claim_keys()
    assert "release" not in rig.store.calls


async def test_a_delete_that_timed_out_after_it_was_made_is_found_gone_next_tick(
    rig: Rig,
) -> None:
    key = await rig.orphan(1)
    rig.calendar.fail("delete_event", CalendarCode.TIMEOUT, after_effect=True)
    first = await rig.run()
    assert first.stopped == "timeout" and rig.store.audits == []
    assert key in rig.store.claim_keys()
    second = await rig.run()
    assert second.no_event == 1 and rig.store.audits == []
    # Only the first run's own claim is left (never released); the sweep takes it.
    assert rig.store.claim_keys() == [RECONCILE_KEY_PREFIX + key]
    rig.store.now += GRACE + timedelta(seconds=1)
    assert (await rig.run()).swept == 1 and rig.store.claims == []


async def test_an_unexpected_error_releases_the_claim_and_is_raised(rig: Rig) -> None:
    await rig.orphan(1)

    def boom() -> None:
        raise RuntimeError("the database is gone")

    rig.then["read_event_state"] = boom
    with pytest.raises(RuntimeError):
        await rig.run()
    assert not any(row.key.startswith(RECONCILE_KEY_PREFIX) for row in rig.store.claims)
    assert rig.calendar.calls == ["read_event_state"]


async def test_a_release_that_fails_does_not_hide_the_first_error(rig: Rig) -> None:
    await rig.orphan(1)
    rig.calendar.fail("read_event_state", CalendarCode.TIMEOUT)

    async def broken(held: Held) -> None:
        raise RuntimeError("cannot release")

    rig.store.release = broken  # type: ignore[method-assign]
    done = await rig.run()
    assert done.stopped == "timeout"  # its lease ends by itself


# --- no Google calendar: no call ---


async def test_no_calendar_means_no_call_and_claims_wait_for_the_keep_age(
    rig: Rig,
) -> None:
    kept = key_of(1)
    rig.store.claim(kept, timedelta(minutes=30))
    rig.store.claim(key_of(2), KEEP + timedelta(days=1))  # past the keep age
    rig.store.claim(key_of(3), timedelta(minutes=30))
    rig.store.bookings.add(key_of(3))  # has its row: a sweep takes it
    done = await rig.run_on(None)
    assert done.unreached == 1 and done.removed == 0
    assert rig.store.claim_keys() == [kept]
    assert rig.calendar.calls == [] and rig.store.audits == []


@pytest.mark.parametrize(
    "capabilities",
    [
        CalendarCapabilities(provider="demo", refuses_overlap=True),
        CalendarCapabilities(
            provider="simulation", refuses_overlap=True, simulated=True
        ),
        CalendarCapabilities(provider="google", simulated=True),
    ],
)
async def test_a_demo_or_simulated_calendar_is_never_touched(
    rig: Rig, capabilities: CalendarCapabilities
) -> None:
    key = key_of(1)
    rig.store.claim(key, timedelta(minutes=30))
    calendar = FakeCalendar(capabilities=capabilities)
    await calendar.create_event(
        event_id=event_id_from_key(key), start=SLOT[0], end=SLOT[1], summary="x"
    )
    calendar.calls.clear()
    done = await rig.run_on(calendar)
    assert done.unreached == 1 and calendar.calls == []
    assert event_id_from_key(key) in calendar.events


# --- the sweep ---


async def test_the_sweep_takes_claims_with_a_row_and_the_reconcilers_leftovers(
    rig: Rig,
) -> None:
    booked = key_of(1)
    rig.store.claim(booked, timedelta(minutes=30))
    rig.store.claim(booked, timedelta(minutes=31))
    rig.store.bookings.add(booked)
    rig.store.claim(RECONCILE_KEY_PREFIX + key_of(9), timedelta(minutes=30))
    young = key_of(2)  # a row, but younger than the grace: a booking may be finishing
    rig.store.claim(young, timedelta(minutes=1))
    rig.store.bookings.add(young)
    done = await rig.run()
    assert done.swept == 3 and rig.store.claim_keys() == [young]
    assert rig.calendar.calls == []


async def test_any_claim_past_the_keep_age_goes_even_without_a_row(rig: Rig) -> None:
    rig.store.claim(key_of(1), KEEP + timedelta(seconds=1))
    rig.store.claim(key_of(2), KEEP - timedelta(seconds=1))
    done = await rig.run_on(None)
    assert done.swept == 1
    assert rig.store.claim_keys() == [key_of(2)]


async def test_a_claim_gone_after_a_playground_booking_leaves_the_booking(
    rig: Rig,
) -> None:
    key = key_of(1)
    rig.store.claim(key, timedelta(minutes=30))
    rig.store.bookings.add(key)
    await rig.calendar.create_event(
        event_id=event_id_from_key(key), start=SLOT[0], end=SLOT[1], summary="x"
    )
    rig.calendar.calls.clear()
    await rig.run()
    assert rig.store.claims == [] and rig.store.bookings == {key}
    assert key_event(key) in rig.calendar.events and rig.calendar.calls == []


# --- no transaction during a calendar call ---


async def test_no_transaction_is_open_during_a_calendar_call(rig: Rig) -> None:
    await rig.orphan(1)
    await rig.orphan(2, age=timedelta(minutes=31))
    await rig.run()
    assert rig.seen_open == [0, 0, 0, 0]  # two keys, a get and a delete each
    assert rig.store.open_transactions == 0


# --- the policy ---


def test_a_grace_that_does_not_clear_a_bookings_own_bound_is_refused() -> None:
    """A claim is live for `BOOKING_SECONDS`, and B and C of a booking are bounded by
    it: a reconciler that waited less could race a booking still writing its row."""
    with pytest.raises(ValueError, match="grace"):
        policy(grace=timedelta(seconds=BOOKING_SECONDS))
    policy(grace=timedelta(seconds=BOOKING_SECONDS + 1))


@pytest.mark.parametrize(
    "changes",
    [
        {"max_claims": 0},
        {"keep_age": GRACE},
        {"keep_age": GRACE - timedelta(seconds=1)},
        # The margin covers one calendar call and is shorter than the lease.
        {"delete_margin": timedelta(seconds=CALENDAR_CALL_SECONDS - 1)},
        {"delete_margin": timedelta(seconds=BOOKING_SECONDS)},
        {"delete_margin": timedelta(0)},
        {"touch_tolerance": timedelta(0)},
        {"max_run": timedelta(seconds=CALENDAR_CALL_SECONDS - 1)},
    ],
)
def test_the_policy_refuses_nonsense(changes: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        policy(**changes)


def test_the_margin_may_be_exactly_one_calendar_call() -> None:
    policy(delete_margin=timedelta(seconds=CALENDAR_CALL_SECONDS))


# --- the reconciler's own lease (the coordinator's hazard) ---


def slow(rig: Rig, operation: str, seconds: float) -> None:
    """The clock moves while `operation` is in flight: a slow call."""
    rig.then[operation] = lambda: rig.store.pass_time(seconds)


LEASE = timedelta(seconds=60)


async def test_a_slow_read_that_eats_the_lease_means_no_delete(rig: Rig) -> None:
    """After the lease a same-key retry may book (DUPLICATE_ID, read back, row,
    "booked"): deleting then would leave a booking with no event. So: release our
    claim, keep the key's, and try again next tick."""
    key = await rig.orphan(1)
    slow(rig, "read_event_state", 45)  # 60 s lease - 20 s margin = 40 s: past it
    done = await rig.run()
    assert done.late == 1 and done.removed == 0 and done.stopped is None
    assert rig.calendar.calls == ["read_event_state"]  # no delete_event
    assert key_event(key) in rig.calendar.events and rig.store.audits == []
    assert rig.store.claim_keys() == [key]  # the key's claim kept, ours released
    again = await rig.run()  # the next tick, with a fresh lease
    assert again.removed == 1 and rig.store.claims == []


async def test_a_read_that_leaves_the_margin_still_deletes(rig: Rig) -> None:
    await rig.orphan(1)
    slow(rig, "read_event_state", 39)  # 21 s of lease left, a margin of 20
    done = await rig.run()
    assert done.removed == 1 and done.late == 0
    assert rig.calendar.calls == ["read_event_state", "delete_event"]


async def test_exactly_the_margin_left_is_too_late(rig: Rig) -> None:
    key = await rig.orphan(1)
    slow(rig, "read_event_state", 40)  # the lease has exactly the margin left
    done = await rig.run()
    assert done.late == 1 and "delete_event" not in rig.calendar.calls
    assert key_event(key) in rig.calendar.events


async def test_a_fast_run_deletes_with_the_lease_far_from_its_end(rig: Rig) -> None:
    await rig.orphan(1)
    slow(rig, "read_event_state", 1)
    assert (await rig.run()).removed == 1


async def test_the_lease_is_the_claims_own_not_a_fixed_guess(rig: Rig) -> None:
    """`Held.lease_until` decides: a store saying the lease ends sooner is obeyed."""
    key = await rig.orphan(1)
    original = rig.store.hold

    async def short(claim: DueClaim) -> Held | None:
        held = await original(claim)
        assert held is not None
        return Held(held.id, held.lease_until - 30)

    rig.store.hold = short  # type: ignore[method-assign]
    slow(rig, "read_event_state", 11)  # 60 - 30 - 20 = 10 s of room, 11 s used
    done = await rig.run()
    assert done.late == 1 and key_event(key) in rig.calendar.events


@pytest.mark.parametrize("operation", ["read_event_state", "delete_event"])
async def test_a_calendar_call_that_does_not_answer_is_a_timeout(
    rig: Rig, operation: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The margin is only worth anything if one call cannot outlast it."""
    monkeypatch.setattr("aibos_api.modules.tools.claims.CALENDAR_CALL_SECONDS", 0.05)
    key = await rig.orphan(1)

    async def hang(called: str) -> None:
        if called == operation:
            await asyncio.sleep(5)

    rig.calendar.before_call = hang
    done = await rig.run()
    assert done.stopped == "timeout" and done.removed == 0
    assert key_event(key) in rig.calendar.events and rig.store.audits == []
    held = [RECONCILE_KEY_PREFIX + key] if operation == "delete_event" else []
    assert rig.store.claim_keys() == [key, *held]


# --- logs say counts and ids of the business only ---


async def test_a_changed_event_is_logged_without_a_key_or_a_time(
    rig: Rig, caplog: pytest.LogCaptureFixture
) -> None:
    key = key_of(1)
    rig.store.claim(key, timedelta(minutes=30))
    await rig.calendar.create_event(
        event_id=event_id_from_key(key),
        start=SLOT[0] + timedelta(hours=3),
        end=SLOT[1] + timedelta(hours=3),
        summary="private words",
    )
    with caplog.at_level(logging.INFO):
        await rig.run()
    logged = " ".join(
        f"{r.getMessage()} {getattr(r, 'fields', '')}" for r in caplog.records
    )
    assert "changed" in logged and str(BUSINESS) in logged
    assert key not in logged and event_id_from_key(key) not in logged
    assert "private" not in logged


def key_event(key: str) -> str:
    return event_id_from_key(key)


# --- review fixes (T331): untouched since our insert, all-day, order, past, time ---


@pytest.mark.parametrize(
    "touch",
    [
        {"summary": "Dana, deposit paid"},  # she renamed it: `updated` moved on
        # Weekly and all-day are told apart by their own fact, not by `updated`: it
        # reads as just made, so only the series (or the missing times) can stop it.
        {"recurring": True, "after": timedelta(0)},
        {"all_day": True, "after": timedelta(0)},
    ],
    ids=["renamed", "weekly", "all_day"],
)
async def test_condition_3_an_event_the_owner_touched_is_hers_even_at_the_same_times(
    rig: Rig, touch: dict[str, object]
) -> None:
    key = await rig.orphan(1)
    rig.calendar.touch(key_event(key), **touch)  # type: ignore[arg-type]
    done = await rig.run()
    assert rig.calendar.calls == ["read_event_state"]  # read, never deleted
    assert key_event(key) in rig.calendar.events and rig.store.audits == []
    assert (done.changed, done.removed, done.stopped) == (1, 0, None)
    assert rig.store.claims == []  # the claims go, so nothing looks at it again


@pytest.mark.parametrize(
    ("gap", "removed"),
    [(TOLERANCE, 1), (TOLERANCE + timedelta(seconds=1), 0), (-timedelta(seconds=1), 0)],
    ids=["at the tolerance", "past it", "updated before created"],
)
async def test_condition_3_the_tolerance_is_the_edge_between_untouched_and_touched(
    rig: Rig, gap: timedelta, removed: int
) -> None:
    key = await rig.orphan(1)
    rig.calendar.touch(key_event(key), after=gap)
    done = await rig.run()
    assert (done.removed, done.changed) == (removed, 1 - removed)


class Forgetful(FakeCalendar):
    """A calendar that does not say one of the facts the reconciler needs."""

    def __init__(self, missing: str, **kwargs: object) -> None:
        super().__init__(**kwargs)  # type: ignore[arg-type]
        self.missing = missing

    async def read_event_state(self, event_id: str) -> EventState | None:
        found = await super().read_event_state(event_id)
        if found is None:
            return None
        blank: dict[str, Any] = {"version": "", "created": None, "updated": None}
        return dataclasses.replace(found, **{self.missing: blank[self.missing]})


@pytest.mark.parametrize("missing", ["version", "created", "updated"])
async def test_a_fact_the_calendar_did_not_give_counts_as_touched(
    rig: Rig, missing: str
) -> None:
    key = key_of(1)
    rig.store.claim(key, timedelta(minutes=30))
    calendar = Forgetful(missing, capabilities=GOOGLE)
    await calendar.create_event(
        event_id=key_event(key), start=SLOT[0], end=SLOT[1], summary="x"
    )
    done = await rig.run_on(calendar)
    assert (done.changed, done.removed) == (1, 0)
    assert key_event(key) in calendar.events


async def test_the_delete_names_the_version_that_was_read_and_a_change_between_stops_it(
    rig: Rig,
) -> None:
    """The owner edits it after our read and before our delete: the calendar refuses the
    conditional delete (412 at Google) and nothing is lost."""
    key = await rig.orphan(1)
    rig.then["delete_event"] = lambda: rig.calendar.touch(
        key_event(key), summary="hers"
    )
    done = await rig.run()
    assert rig.calendar.calls == ["read_event_state", "delete_event"]
    assert key_event(key) in rig.calendar.events and rig.store.audits == []
    assert (done.changed, done.removed, done.stopped) == (1, 0, None)
    assert rig.store.claims == []  # ours and the key's: the event is hers now


async def test_an_all_day_event_does_not_stop_the_run_for_the_other_keys(
    rig: Rig,
) -> None:
    """Two keys: the oldest was made all-day by the owner. It is hers (changed); the
    run goes on and removes the other, and the next run starts at nothing."""
    first = await rig.orphan(1, age=timedelta(minutes=40))
    second = await rig.orphan(2, age=timedelta(minutes=30))
    rig.calendar.touch(key_event(first), all_day=True)
    done = await rig.run()
    assert (done.changed, done.removed, done.stopped) == (1, 1, None)
    assert key_event(first) in rig.calendar.events
    assert key_event(second) not in rig.calendar.events
    assert rig.store.claims == []
    assert (await rig.run()).changed == 0


async def test_a_second_look_that_stalls_past_the_lease_means_no_delete(
    rig: Rig,
) -> None:
    """The lease is read after the second look, right before the delete: a look whose
    transaction stalled for 45 s used up the lease's margin (60 - 20 = 40)."""
    key = await rig.orphan(1)
    real = rig.store.key_state
    looks = 0

    async def slow_second_look(k: str, *, grace: timedelta) -> KeyState:
        nonlocal looks
        looks += 1
        found = await real(k, grace=grace)
        if looks == 2:
            rig.store.pass_time(45)
        return found

    rig.store.key_state = slow_second_look  # type: ignore[method-assign,assignment]
    done = await rig.run()
    assert looks == 2 and (done.late, done.removed) == (1, 0)
    assert rig.calendar.calls == ["read_event_state"]  # never delete_event
    assert key_event(key) in rig.calendar.events and rig.store.audits == []
    assert rig.store.claim_keys() == [key]  # the key's claim kept, ours released


async def test_condition_5_an_orphan_whose_slot_has_ended_is_left_alone(
    rig: Rig,
) -> None:
    key = key_of(1)
    ended = (NOW - timedelta(hours=3), NOW - timedelta(hours=2))
    rig.store.claim(key, timedelta(minutes=30), slot=ended)
    await rig.calendar.create_event(
        event_id=key_event(key), start=ended[0], end=ended[1], summary="x"
    )
    rig.calendar.calls.clear()
    done = await rig.run()
    assert rig.calendar.calls == [] and done.removed == 0
    assert key_event(key) in rig.calendar.events and rig.store.claim_keys() == [key]
    # Its claim leaves at the keep age, with no call.
    rig.store.pass_time(KEEP.total_seconds())
    assert (await rig.run()).swept == 1 and rig.store.claims == []


async def test_condition_5_a_slot_that_ends_during_the_run_stops_the_removal(
    rig: Rig,
) -> None:
    """Checked again at the second look, on the database's clock."""
    key = await rig.orphan(1)
    rig.then["read_event_state"] = lambda: rig.store.pass_time(
        (SLOT[0] - NOW).total_seconds() + 3600  # the slot is past, and the claim's
    )
    done = await rig.run()
    assert done.skipped_past == 1 and done.removed == 0
    assert rig.calendar.calls == ["read_event_state"]
    assert key_event(key) in rig.calendar.events and rig.store.audits == []


async def test_a_run_starts_no_new_key_after_its_time_and_the_next_tick_goes_on(
    rig: Rig,
) -> None:
    for n in range(1, 5):
        await rig.orphan(n, age=timedelta(minutes=30 + n))

    async def slow_read(operation: str) -> None:
        if operation == "read_event_state":
            rig.store.pass_time(25)  # inside each call's own bound

    rig.calendar.before_call = slow_read
    done = await rig.run()  # POLICY.max_run is 60 s: keys at 0, 25 and 50 s start
    assert (done.removed, done.deferred, done.stopped) == (3, 1, None)
    assert len(rig.calendar.events) == 1
    again = await rig.run()
    assert (again.removed, again.deferred) == (1, 0)
