"""The reconciler's decisions (T331 step 2), on in-memory fakes: a store that behaves
like the claims and bookings tables, and `FakeCalendar`. No database, no network.

Deleting from a real salon's calendar is the sensitive part, so each of the four
conditions has a test where ONLY that condition is broken and nothing may be deleted: it
fails if that one condition is dropped. The database's own part (the exclusion
constraint that refuses a retry while the reconciler's claim is held, the grants, RLS)
is step 3's integration tests."""

import asyncio
import logging
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, timezone

import pytest
from aibos_api.modules.integrations.calendar_port import (
    CalendarCapabilities,
    CalendarCode,
    CalendarPort,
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
POLICY = ReconcilePolicy(
    grace=GRACE, max_claims=20, keep_age=KEEP, delete_margin=MARGIN
)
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
    assert rig.calendar.calls == ["get_event", "delete_event"]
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
    assert held_at == [True, True]  # get_event and delete_event, both under the claim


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
    rig.then["get_event"] = lambda: rig.store.bookings.add(key)
    done = await rig.run()
    assert rig.calendar.calls == ["get_event"]  # read, not deleted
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
    rig.then["get_event"] = lambda: rig.store.claim(key, timedelta(0))
    done = await rig.run()
    assert rig.calendar.calls == ["get_event"] and done.skipped_young == 1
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
    assert rig.calendar.calls == ["get_event"]
    assert key_event(key) in rig.calendar.events
    assert done.moved == 1 and done.removed == 0 and rig.store.audits == []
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
    assert rig.calendar.calls == ["get_event"]  # only the id its own claim proves
    assert list(rig.calendar.events) == [event_id_from_key("the owner's own")]
    assert key not in rig.store.claim_keys() and rig.store.audits == []


async def test_no_event_at_the_derived_id_deletes_the_claims_with_no_audit(
    rig: Rig,
) -> None:
    await rig.orphan(1, event=False)
    done = await rig.run()
    assert done.no_event == 1 and rig.store.claims == []
    assert rig.store.audits == [] and rig.calendar.calls == ["get_event"]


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
    assert rig.calendar.calls == ["get_event", "delete_event"]
    assert rig.store.claims == []


async def test_claims_per_run_is_a_bound(rig: Rig) -> None:
    for n in range(1, 6):
        await rig.orphan(n, age=timedelta(minutes=30 + n))
    done = await rig.run(
        policy=ReconcilePolicy(GRACE, max_claims=2, keep_age=KEEP, delete_margin=MARGIN)
    )
    assert done.removed == 2 and len(rig.calendar.events) == 3
    assert len(rig.store.claims) == 3
    assert (await rig.run()).removed == 3  # the next tick takes the rest


# --- errors end the business's run ---


@pytest.mark.parametrize("operation", ["get_event", "delete_event"])
@pytest.mark.parametrize("code", [CalendarCode.TIMEOUT, CalendarCode.UNAVAILABLE])
async def test_a_failed_calendar_call_ends_the_run_and_keeps_the_claim(
    rig: Rig, operation: str, code: CalendarCode
) -> None:
    first = await rig.orphan(1, age=timedelta(minutes=40))
    await rig.orphan(2, age=timedelta(minutes=30))
    rig.calendar.fail(operation, code)
    done = await rig.run()
    assert done.stopped == code.value and done.removed == 0
    assert len(rig.calendar.calls) == (1 if operation == "get_event" else 2)  # one only
    # Theirs kept. The reconciler's own claim is released after a failed READ, and
    # still held after a failed DELETE (Google may yet carry it out).
    held = [] if operation == "get_event" else [RECONCILE_KEY_PREFIX + first]
    assert rig.store.claim_keys() == [first, key_of(2), *held]
    assert ("release" in rig.store.calls) is (operation == "get_event")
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

    rig.then["get_event"] = boom
    with pytest.raises(RuntimeError):
        await rig.run()
    assert not any(row.key.startswith(RECONCILE_KEY_PREFIX) for row in rig.store.claims)
    assert rig.calendar.calls == ["get_event"]


async def test_a_release_that_fails_does_not_hide_the_first_error(rig: Rig) -> None:
    await rig.orphan(1)
    rig.calendar.fail("get_event", CalendarCode.TIMEOUT)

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
        ReconcilePolicy(
            timedelta(seconds=BOOKING_SECONDS),
            max_claims=1,
            keep_age=KEEP,
            delete_margin=MARGIN,
        )
    ReconcilePolicy(
        timedelta(seconds=BOOKING_SECONDS + 1),
        max_claims=1,
        keep_age=KEEP,
        delete_margin=MARGIN,
    )


@pytest.mark.parametrize(
    ("grace", "claims", "keep", "margin"),
    [
        (GRACE, 0, KEEP, MARGIN),
        (GRACE, 1, GRACE, MARGIN),
        (GRACE, 1, GRACE - timedelta(seconds=1), MARGIN),
        # The margin covers one calendar call and is shorter than the lease.
        (
            GRACE,
            1,
            KEEP,
            timedelta(seconds=CALENDAR_CALL_SECONDS) - timedelta(seconds=1),
        ),
        (GRACE, 1, KEEP, timedelta(seconds=BOOKING_SECONDS)),
        (GRACE, 1, KEEP, timedelta(0)),
    ],
)
def test_the_policy_refuses_nonsense(
    grace: timedelta, claims: int, keep: timedelta, margin: timedelta
) -> None:
    with pytest.raises(ValueError):
        ReconcilePolicy(grace, max_claims=claims, keep_age=keep, delete_margin=margin)


def test_the_margin_may_be_exactly_one_calendar_call() -> None:
    ReconcilePolicy(
        GRACE,
        max_claims=1,
        keep_age=KEEP,
        delete_margin=timedelta(seconds=CALENDAR_CALL_SECONDS),
    )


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
    slow(rig, "get_event", 45)  # 60 s lease - 20 s margin = 40 s: past it
    done = await rig.run()
    assert done.late == 1 and done.removed == 0 and done.stopped is None
    assert rig.calendar.calls == ["get_event"]  # no delete_event
    assert key_event(key) in rig.calendar.events and rig.store.audits == []
    assert rig.store.claim_keys() == [key]  # the key's claim kept, ours released
    assert rig.store.calls.count("key_state") == 1  # no second look: the lease is first
    again = await rig.run()  # the next tick, with a fresh lease
    assert again.removed == 1 and rig.store.claims == []


async def test_a_read_that_leaves_the_margin_still_deletes(rig: Rig) -> None:
    await rig.orphan(1)
    slow(rig, "get_event", 39)  # 21 s of lease left, a margin of 20
    done = await rig.run()
    assert done.removed == 1 and done.late == 0
    assert rig.calendar.calls == ["get_event", "delete_event"]


async def test_exactly_the_margin_left_is_too_late(rig: Rig) -> None:
    key = await rig.orphan(1)
    slow(rig, "get_event", 40)  # the lease has exactly the margin left
    done = await rig.run()
    assert done.late == 1 and "delete_event" not in rig.calendar.calls
    assert key_event(key) in rig.calendar.events


async def test_a_fast_run_deletes_with_the_lease_far_from_its_end(rig: Rig) -> None:
    await rig.orphan(1)
    slow(rig, "get_event", 1)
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
    slow(rig, "get_event", 11)  # 60 - 30 - 20 = 10 s of room, 11 s used
    done = await rig.run()
    assert done.late == 1 and key_event(key) in rig.calendar.events


@pytest.mark.parametrize("operation", ["get_event", "delete_event"])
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


async def test_a_moved_event_is_logged_without_a_key_or_a_time(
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
    assert "moved" in logged and str(BUSINESS) in logged
    assert key not in logged and event_id_from_key(key) not in logged
    assert "private" not in logged


def key_event(key: str) -> str:
    return event_id_from_key(key)
