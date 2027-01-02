"""The calendar reconciler on a real database and the fake Google (T331 step 3,
criteria 3 to 9; ADR-030 "Bad", ADR-034 decision 12).

THROWAWAY ONLY: `t303g_*` with the job principal and the worker's login (T043), the
fixtures of `test_google_booking.py`. The reconciler runs as the worker does: its
`SqlClaimStore` on the job principal's side transactions of the WORKER's engine, and its
Google calendar from `business_calendar` (the worker's own `GoogleCalendars`, the sealed
token opened as the job role). The races use REAL `create_booking` calls on the owner's
session. Nothing reaches Google.

Orphans are made the two ways they really happen: a process that dies between the
event and its row (`_write_booking` raises a `BaseException`, so nothing settles the
claim and no row is written), and a create that happened but whose read-back timed out
(the customer is told it failed). Then the claim is aged in the database, never the
clock of the test.
"""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from aibos_api.core.credentials import CredentialKeyring
from aibos_api.core.db import create_session_factory
from aibos_api.core.jobs.business import JobScope, business_scope
from aibos_api.core.jobs.port import JobId, execute_job
from aibos_api.core.jobs.procrastinate_adapter import ProcrastinateJobQueue
from aibos_api.modules.diary.calendar_adapter import OwnDiaries
from aibos_api.modules.integrations.calendar_port import (
    CalendarCapabilities,
    CalendarPort,
    event_id_from_key,
)
from aibos_api.modules.integrations.calendars import CalendarDirectory
from aibos_api.modules.integrations.fake_calendar import FakeCalendar
from aibos_api.modules.integrations.fake_google import FakeEvent
from aibos_api.modules.tools import ToolOutcome
from aibos_api.modules.tools.booking import CALENDAR_CALL_SECONDS
from aibos_api.modules.tools.claims import (
    DueClaim,
    Held,
    ReconcilePolicy,
    ReconcileResult,
    reconcile_business,
)
from aibos_api.modules.tools.claims_store import SqlClaimStore
from aibos_workers import calendar_reconcile, worker
from aibos_workers.calendar_reconcile import CALENDAR_RECONCILE
from aibos_workers.whatsapp import business_calendar
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from tests.integration.test_booking_tools import body
from tests.integration.test_businesses import (
    AuthUsers,
    Seed,
    Target,
    seed,
    worker_engine,
)
from tests.integration.test_google_booking import (
    Google,
    all_ended,
    engine,
    google,
    google_built,
    one_claim_at_a_time,
    sessions,
    throwaway,
    throwaway_db,
)
from tests.integration.test_google_booking import (
    booking as book_in_google,
)
from tests.support.booking_sql import booking_sql
from tests.support.booking_world import FAR_MONDAY_MORNING, at
from tests.support.booking_world import FAR_TUESDAY as TUESDAY
from tests.support.throwaway_db import JobPrincipal, login_connection

__all__ = [
    "engine",
    "google",
    "google_built",
    "one_claim_at_a_time",
    "sessions",
    "throwaway",
    "throwaway_db",
]

pytestmark = pytest.mark.anyio

GRACE = timedelta(seconds=600)
POLICY = ReconcilePolicy(
    grace=GRACE,
    max_claims=20,
    keep_age=timedelta(days=30),
    delete_margin=timedelta(seconds=CALENDAR_CALL_SECONDS * 2),
    touch_tolerance=timedelta(seconds=10),
    max_run=timedelta(seconds=60),
)
# Every slot here is far ahead: the reconciler leaves a slot that has ended alone, by
# the database's clock.
ELEVEN = at(TUESDAY, 11)
TWELVE_THIRTY = at(TUESDAY, 12, 30)
FOURTEEN = at(TUESDAY, 14)


async def booking(google: Google, **more: Any) -> ToolOutcome:
    """`test_google_booking.booking` on this file's slot and clock."""
    more.setdefault("start", at(TUESDAY, 10))
    return await book_in_google(google, now=FAR_MONDAY_MORNING, **more)


class Died(BaseException):
    """A process that was killed: not an `Exception`, so nothing in `create_booking`
    catches it, settles the claim or writes a row."""


@pytest.fixture
async def job_engine(
    throwaway: Target, google_built: tuple[str, JobPrincipal]
) -> AsyncIterator[AsyncEngine]:
    """The worker's engine, on the worker login (T043)."""
    made = worker_engine(throwaway.settings, google_built[0], google_built[1])
    try:
        yield made
    finally:
        await made.dispose()


class Rig:
    """The reconciler's side of one connected business: the job scope on the worker's
    engine, the worker's own Google calendar, and helpers that read and age claims."""

    def __init__(
        self, google: Google, engine: AsyncEngine, principal: JobPrincipal
    ) -> None:
        self.google = google
        self.engine = engine
        self.principal = principal
        self.business = google.business
        self.job: JobScope = business_scope(engine, job_role=principal.role)
        self.worker_google = google.process()  # a second process, its own tokens
        self.directory = CalendarDirectory(lambda _b: None, google=self.worker_google)

    def store(self, **options: Any) -> SqlClaimStore:
        return SqlClaimStore(
            lambda: self.job.side(self.business), self.business, **options
        )

    async def calendar(self) -> CalendarPort | None:
        """What the worker's tick hands the run: `business_calendar`, read under the job
        principal's side transactions."""
        return await business_calendar(
            self.directory, lambda: self.job.side(self.business), self.business
        )

    async def run(
        self,
        calendar: CalendarPort | None | Any = ...,
        policy: ReconcilePolicy = POLICY,
    ) -> ReconcileResult:
        chosen = await self.calendar() if calendar is ... else calendar
        return await reconcile_business(
            self.business, chosen, self.store(), policy=policy
        )

    # --- what the database holds ---

    def claim_keys(self) -> list[str]:
        return self.google.target.sql(
            "select booking_key from public.booking_claims order by booking_key"
        )

    def claims(self) -> int:
        return self.google.count("booking_claims")

    def own_claims(self) -> int:
        return int(
            self.google.one(
                "select count(*) from public.booking_claims "
                "where booking_key like 'reconcile:%'"
            )
        )

    def audits(self) -> list[str]:
        return self.google.target.sql(
            "select action || '|' || target_type || '|' || (payload ->> 'reason') "
            "|| '|' || (payload ->> 'provider') || '|' || "
            "(select count(*) from jsonb_object_keys(payload)) || '|' || "
            "coalesce(actor_user_id::text, 'null') from public.audit_events "
            "where action = 'calendar_event.removed'"
        )

    def age(self, key: str, minutes: int) -> None:
        """Make the key's claims `minutes` old, their leases long over."""
        self.google.target.sql(
            "update public.booking_claims set "
            f"created_at = now() - interval '{minutes} minutes', "
            f"lease_ends_at = now() - interval '{minutes} minutes' "
            f"where booking_key = '{key}'"
        )

    def put_claim(
        self, key: str, *, minutes: int = 30, day: str = "2094-07-01", hour: int = 8
    ) -> None:
        """A claim as postgres writes it (no policy): `minutes` old, an empty lease."""
        self.google.target.sql(
            "insert into public.booking_claims (business_id, booking_key, starts_at, "
            "ends_at, created_at, lease_ends_at) values "
            f"('{self.business}', '{key}', '{day} {hour:02d}:00+00', "
            f"'{day} {hour:02d}:30+00', now() - interval '{minutes} minutes', "
            f"now() - interval '{minutes} minutes')"
        )

    def event(self, key: str) -> FakeEvent:
        return self.google.fake.events[event_id_from_key(key)]

    def has_live_event(self, key: str) -> bool:
        found = self.google.fake.events.get(event_id_from_key(key))
        return found is not None and not found.cancelled

    # --- orphans, made the way they happen ---

    async def died_after_create(
        self, monkeypatch: pytest.MonkeyPatch, *, start: Any = None
    ) -> tuple[str, uuid.UUID]:
        """A booking whose process died between the event and its row: the event is
        in Google, no row, the claim never settled. Returns its key and chat."""
        conversation = await self.google.world.conversation()

        async def died(*_a: Any, **_k: Any) -> None:
            raise Died

        with monkeypatch.context() as patched:
            patched.setattr("aibos_api.modules.tools.booking._write_booking", died)
            with pytest.raises(Died):
                await booking(
                    self.google,
                    conversation=conversation,
                    start=start or at(TUESDAY, 10),
                )
        key = self.google.one(
            "select booking_key from public.booking_claims "
            "order by created_at desc, id limit 1"
        )
        assert self.has_live_event(key) and self.google.count("bookings") == 0
        # Its claim was never settled (nothing was there to do it).
        assert (
            self.google.one(
                "select outcome is null from public.booking_claims "
                f"where booking_key = '{key}'"
            )
            == "t"
        )
        return key, conversation

    async def late_create_never_read_back(self, start: Any) -> str:
        """Google made the event, the answer timed out and so did the read-back: the
        customer is told it failed, the claim is released, the event is there."""
        fake = self.google.fake
        fake.fail("insert", "timeout_after")

        async def then_the_read_back_times_out(operation: str) -> None:
            if operation == "insert":
                fake.fail("get", "timeout")

        fake.before = then_the_read_back_times_out
        failed = await booking(self.google, start=start)
        fake.before = None
        assert failed.outcome is None and "booking_unconfirmed" in failed.content
        key = self.google.one(
            "select booking_key from public.booking_claims "
            "order by created_at desc, id limit 1"
        )
        assert self.has_live_event(key) and self.google.count("bookings") == 0
        return key


@pytest.fixture
async def rig(
    google: Google, job_engine: AsyncEngine, google_built: tuple[str, JobPrincipal]
) -> Rig:
    await google.connect()
    return Rig(google, job_engine, google_built[1])


# --- criterion 3 and 5: an orphan goes, once, with one audit event ------------------


async def test_an_orphan_of_a_process_that_died_is_removed_with_one_audit_event(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    key, _ = await rig.died_after_create(monkeypatch)
    rig.age(key, 30)
    done = await rig.run()
    assert (done.removed, done.stopped, done.skipped_live) == (1, None, 0)
    assert not rig.has_live_event(key) and rig.event(key).cancelled
    (deleted,) = rig.google.fake.deletes
    assert deleted["query"] == {"sendUpdates": "none"}
    assert deleted["if_match"] == '"1"'  # the version we read, never a bare delete
    assert rig.claim_keys() == []  # the key's claims and the reconciler's own are gone
    # One audit event, codes only, no actor (the job has none).
    assert rig.audits() == ["calendar_event.removed|booking_claim|orphan|google|2|null"]
    assert rig.google.count("bookings") == 0  # never recorded, only removed
    assert rig.google.fake.problems == []
    # A second run finds nothing and calls nothing more.
    calls = list(rig.google.fake.calls)
    again = await rig.run()
    assert (again.removed, again.swept, again.no_event) == (0, 0, 0)
    assert set(rig.google.fake.calls[len(calls) :]) <= {"refresh"}
    assert len(rig.audits()) == 1


async def test_a_create_that_happened_but_was_never_read_back_is_removed(
    rig: Rig,
) -> None:
    key = await rig.late_create_never_read_back(ELEVEN)
    assert rig.google.one("select outcome from public.booking_claims") == "released"
    rig.age(key, 45)
    done = await rig.run()
    assert done.removed == 1 and not rig.has_live_event(key)
    assert rig.claim_keys() == [] and len(rig.audits()) == 1
    # The slot is free in Google again.
    calendar = await rig.calendar()
    assert calendar is not None
    assert await calendar.free_busy(at(TUESDAY, 8), at(TUESDAY, 20)) == []


async def test_the_owners_own_event_at_the_same_time_is_never_touched(
    rig: Rig,
) -> None:
    """An orphan claim whose derived event does not exist (the create never happened):
    the claims go, nothing is deleted, and the owner's event stays."""
    fake = rig.google.fake
    fake.fail("insert", "timeout")  # nothing is made, the read-back finds nothing
    await booking(rig.google, start=ELEVEN)
    key = rig.google.one("select booking_key from public.booking_claims")
    assert not rig.google.fake.events
    fake.events["salonevent01"] = FakeEvent(
        "salonevent01",
        ELEVEN.astimezone(UTC),
        (ELEVEN + timedelta(hours=1)).astimezone(UTC),
        "private appointment",
        "Asia/Jerusalem",
    )
    rig.age(key, 30)
    done = await rig.run()
    assert (done.no_event, done.removed) == (1, 0)
    assert fake.deletes == [] and not fake.events["salonevent01"].cancelled
    assert rig.claim_keys() == [] and rig.audits() == []  # no event: no audit


async def test_an_event_the_owner_moved_is_hers_the_claims_go_and_it_stays(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    key, _ = await rig.died_after_create(monkeypatch)
    moved = rig.event(key)
    moved.start += timedelta(hours=2)
    moved.end += timedelta(hours=2)
    rig.age(key, 30)
    done = await rig.run()
    assert (done.changed, done.removed) == (1, 0)
    assert rig.google.fake.deletes == [] and not moved.cancelled
    assert rig.claim_keys() == [] and rig.audits() == []


async def test_an_event_the_owner_renamed_is_hers_at_the_same_times(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """She saw "תספורת" in her calendar, phoned the customer and wrote a note in it:
    start and end are the same, but it is hers now (Google's `updated` moved on)."""
    key, _ = await rig.died_after_create(monkeypatch)
    rig.event(key).edit(summary="Dana, deposit paid")
    rig.age(key, 30)
    done = await rig.run()
    assert (done.changed, done.removed, done.stopped) == (1, 0, None)
    assert rig.google.fake.deletes == [] and rig.has_live_event(key)
    assert rig.claim_keys() == [] and rig.audits() == []


async def test_an_event_the_owner_made_weekly_is_never_deleted_with_its_series(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    key, _ = await rig.died_after_create(monkeypatch)
    # `updated` reads as just made: only the series itself says it is hers.
    rig.event(key).edit(recurrence=("RRULE:FREQ=WEEKLY",), after=timedelta(0))
    rig.age(key, 30)
    done = await rig.run()
    assert (done.changed, done.removed) == (1, 0)
    assert rig.google.fake.deletes == [] and rig.has_live_event(key)


async def test_an_all_day_event_is_an_event_with_other_times_and_the_run_goes_on(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The oldest key's event became all-day (a date, no times): hers, the claims go,
    the next key's orphan is still removed, and no run stops at it again."""
    first, _ = await rig.died_after_create(monkeypatch, start=ELEVEN)
    second, _ = await rig.died_after_create(monkeypatch, start=FOURTEEN)
    rig.event(first).edit(all_day=True, after=timedelta(0))
    rig.age(first, 40)
    rig.age(second, 30)
    done = await rig.run()
    assert (done.changed, done.removed, done.stopped) == (1, 1, None)
    assert rig.has_live_event(first) and not rig.has_live_event(second)
    assert rig.claim_keys() == [] and len(rig.audits()) == 1
    assert (await rig.run()).changed == 0


async def test_a_change_between_our_read_and_our_delete_is_refused_by_google(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The owner edits it while our delete is on its way: `If-Match` no longer fits,
    Google answers 412, nothing is deleted, and it is the same outcome as any change."""
    key, _ = await rig.died_after_create(monkeypatch)
    rig.age(key, 30)
    fake = rig.google.fake

    async def she_edits(operation: str) -> None:
        if operation == "delete":
            rig.event(key).edit(summary="hers now")

    fake.before = she_edits
    done = await rig.run()
    fake.before = None
    assert [d["if_match"] for d in fake.deletes] == ['"1"']  # the delete WAS sent
    assert (done.changed, done.removed, done.stopped) == (1, 0, None)
    assert rig.has_live_event(key) and rig.audits() == []
    assert rig.claim_keys() == []  # the claims go; nothing looks at it again
    assert fake.problems == []


@pytest.mark.parametrize(("gap_seconds", "removed"), [(5, 1), (30, 0)])
async def test_google_s_real_created_to_updated_gap_decides_nothing_unsafe(
    rig: Rig, monkeypatch: pytest.MonkeyPatch, gap_seconds: int, removed: int
) -> None:
    """The real gap on a fresh insert has not been observed. Inside the tolerance (10 s)
    the orphan goes; past it the job removes nothing (the safe failure) and the log
    line's `changed` count is how the owner would notice."""
    rig.google.fake.insert_gap = timedelta(seconds=gap_seconds)
    key, _ = await rig.died_after_create(monkeypatch)
    rig.age(key, 30)
    done = await rig.run()
    assert (done.removed, done.changed) == (removed, 1 - removed)
    assert rig.has_live_event(key) is (removed == 0)


async def test_an_orphan_whose_slot_has_ended_is_left_alone_until_the_keep_age(
    rig: Rig,
) -> None:
    """Nothing is blocked by it, so nothing is removed from the owner's calendar: the
    claim is not even a candidate (the database's clock), and leaves at the keep age."""
    key = "create_booking:past"
    rig.put_claim(key, minutes=30, day="2026-01-05")
    rig.google.fake.events[event_id_from_key(key)] = FakeEvent(
        event_id_from_key(key),
        datetime(2026, 1, 5, 8, tzinfo=UTC),
        datetime(2026, 1, 5, 8, 30, tzinfo=UTC),
        "x",
        "Asia/Jerusalem",
    )
    done = await rig.run()
    assert (done.removed, done.no_event, done.skipped_past) == (0, 0, 0)
    assert rig.google.fake.deletes == [] and rig.has_live_event(key)
    assert rig.claim_keys() == [key]
    rig.age(key, 31 * 24 * 60)
    assert (await rig.run()).swept == 1 and rig.claim_keys() == []
    assert rig.has_live_event(key)  # its event is not ours to touch without a claim


async def test_two_old_claims_of_one_key_are_one_candidate_and_one_removal(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real `distinct on` of the store: a retry's second claim of the same key."""
    key, _ = await rig.died_after_create(monkeypatch)
    rig.age(key, 30)
    rig.put_claim(key, minutes=35, day="2094-06-01", hour=8)  # same key, older
    assert rig.claim_keys() == [key, key]
    done = await rig.run()
    assert (done.removed, done.skipped_young) == (1, 0)
    assert len(rig.google.fake.deletes) == 1 and len(rig.audits()) == 1
    assert rig.claim_keys() == []


async def test_only_claims_older_than_the_grace_are_reconciled(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    key, _ = await rig.died_after_create(monkeypatch)
    rig.age(key, 9)  # the grace is ten minutes
    calls = list(rig.google.fake.calls)
    done = await rig.run()
    assert (done.removed, done.swept, done.skipped_young) == (0, 0, 0)
    assert rig.has_live_event(key) and rig.claims() == 1
    assert rig.google.fake.calls[len(calls) :] in ([], ["refresh"])  # no get, no delete
    rig.age(key, 11)
    assert (await rig.run()).removed == 1


# --- criterion 4: the races, with real `create_booking` calls -----------------------


async def test_a_retry_whose_claim_is_younger_than_the_grace_is_left_to_book(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    key, _ = await rig.died_after_create(monkeypatch)
    rig.age(key, 30)
    # The customer's retry has taken its claim and has not written its row yet.
    rig.google.target.sql(
        "insert into public.booking_claims (business_id, booking_key, starts_at, "
        "ends_at, created_at, lease_ends_at) select business_id, booking_key, "
        "starts_at, ends_at, now() - interval '1 minute', now() - interval '1 minute' "
        f"from public.booking_claims where booking_key = '{key}'"
    )
    calls = list(rig.google.fake.calls)
    done = await rig.run()
    assert (done.skipped_young, done.removed) == (1, 0)
    assert rig.has_live_event(key) and rig.claims() == 2
    assert rig.own_claims() == 0
    assert rig.google.fake.calls[len(calls) :] in ([], ["refresh"])


async def test_a_retry_that_books_keeps_its_event_and_the_old_claim_is_swept(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    key, conversation = await rig.died_after_create(monkeypatch)
    rig.age(key, 30)
    # The real retry (the same chat, service and start: the same key) reads its own
    # event back and writes the row.
    retried = await booking(rig.google, conversation=conversation)
    assert retried.outcome == "booked", retried.content
    assert rig.google.count("bookings") == 1
    done = await rig.run()
    assert (done.swept, done.removed) == (1, 0)
    assert rig.has_live_event(key) and rig.google.fake.deletes == []
    assert rig.google.count("bookings") == 1
    assert rig.claims() == 1  # the retry's own, still young
    assert rig.audits() == []


async def test_a_retry_while_the_reconciler_holds_its_claim_gets_slot_taken(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    key, conversation = await rig.died_after_create(monkeypatch)
    rig.age(key, 30)
    seen: dict[str, Any] = {}

    async def retry_now(operation: str) -> None:
        # The reconciler has taken its claim and is reading the event.
        if operation == "get" and not seen:
            seen["claim"] = rig.own_claims()
            seen["outcome"] = await booking(rig.google, conversation=conversation)

    rig.google.fake.before = retry_now
    done = await rig.run()
    rig.google.fake.before = None
    assert seen["claim"] == 1
    refused = seen["outcome"]
    assert refused.outcome is None
    told = json.loads(refused.content)
    assert (told["status"], told["error"]) == ("error", "slot_taken")
    assert rig.google.count("bookings") == 0  # never told "booked"
    assert done.removed == 1 and not rig.has_live_event(key)
    assert rig.claim_keys() == [] and len(rig.audits()) == 1


async def test_a_row_written_before_the_second_look_stops_the_removal(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    key, conversation = await rig.died_after_create(monkeypatch)
    rig.age(key, 30)
    wrote: list[str] = []

    async def late_row(operation: str) -> None:
        # Between the reconciler's claim and its second look: the booking is real.
        if operation == "get" and not wrote:
            wrote.append(key)
            rig.google.target.sql(
                booking_sql(f"'{rig.business}'", f"'{conversation}'", key=f"'{key}'")
            )

    rig.google.fake.before = late_row
    done = await rig.run()
    rig.google.fake.before = None
    assert wrote and (done.skipped_booked, done.removed) == (1, 0)
    assert rig.google.fake.deletes == [] and rig.has_live_event(key)
    assert rig.own_claims() == 0 and rig.audits() == []
    # The next run sweeps the old claim of a key that has a row, with no calendar call.
    assert (await rig.run()).swept == 1 and rig.claims() == 0


async def test_another_booking_whose_claim_is_live_on_the_slot_is_never_disturbed(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    key, _ = await rig.died_after_create(monkeypatch)
    rig.age(key, 30)
    # Another customer's live claim overlaps the slot: the database refuses ours.
    rig.google.target.sql(
        "insert into public.booking_claims (business_id, booking_key, starts_at, "
        "ends_at) select business_id, 'create_booking:other', starts_at, ends_at "
        f"from public.booking_claims where booking_key = '{key}'"
    )
    calls = list(rig.google.fake.calls)
    done = await rig.run()
    assert (done.skipped_live, done.removed) == (1, 0)
    assert rig.has_live_event(key) and rig.own_claims() == 0
    assert rig.google.fake.calls[len(calls) :] in ([], ["refresh"])


# --- criterion 6: the sweep ---------------------------------------------------------


async def test_after_a_normal_booking_the_grace_and_one_run_leave_no_claim(
    rig: Rig,
) -> None:
    booked = await booking(rig.google)
    assert booked.outcome == "booked", booked.content
    assert (
        rig.claims() == 1
        and rig.google.one("select outcome from public.booking_claims") == "kept"
    )
    key = rig.google.one("select booking_key from public.bookings")
    calendar = await rig.calendar()
    calls = list(rig.google.fake.calls)
    # Inside the grace nothing goes.
    assert (await rig.run(calendar)).swept == 0 and rig.claims() == 1
    rig.age(key, 11)
    done = await rig.run(calendar)
    assert (done.swept, done.removed, done.no_event) == (1, 0, 0)
    assert rig.claims() == 0 and rig.google.count("bookings") == 1
    assert rig.has_live_event(key) and rig.google.fake.deletes == []
    assert rig.google.fake.calls == calls  # the sweep made no calendar call


async def test_the_reconcilers_leftovers_and_claims_past_the_keep_age_are_swept(
    rig: Rig,
) -> None:
    rig.put_claim("reconcile:create_booking:old", minutes=11, hour=8)
    rig.put_claim("reconcile:create_booking:young", minutes=2, hour=9)
    rig.put_claim("create_booking:ancient", minutes=31 * 24 * 60, hour=10)
    rig.put_claim("create_booking:month", minutes=29 * 24 * 60, hour=11)
    # No Google calendar at all: only the sweep, which asks nobody.
    done = await rig.run(None)
    assert done.swept == 2
    assert sorted(rig.claim_keys()) == [
        "create_booking:month",
        "reconcile:create_booking:young",
    ]


async def test_a_run_sweeps_at_most_the_claims_per_run(rig: Rig) -> None:
    for number in range(5):
        rig.put_claim(f"reconcile:create_booking:{number}", minutes=30, hour=number)
    policy = ReconcilePolicy(
        grace=GRACE,
        max_claims=2,
        keep_age=timedelta(days=30),
        delete_margin=timedelta(seconds=20),
        touch_tolerance=timedelta(seconds=10),
        max_run=timedelta(seconds=60),
    )
    assert (await rig.run(None, policy)).swept == 2 and rig.claims() == 3


# --- criterion 7: a calendar error ends the run -------------------------------------


async def test_a_calendar_error_ends_the_run_keeps_the_claim_and_the_next_tick_retries(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, _ = await rig.died_after_create(monkeypatch, start=ELEVEN)
    second, _ = await rig.died_after_create(monkeypatch, start=FOURTEEN)
    rig.age(first, 30)
    rig.age(second, 20)
    calendar = await rig.calendar()
    rig.google.fake.fail("get", "server_error")
    before = rig.google.fake.calls.count("get")
    done = await rig.run(calendar)
    assert done.stopped == "unavailable" and done.removed == 0
    assert rig.google.fake.calls.count("get") - before == 1  # one failed call at most
    assert rig.has_live_event(first) and rig.has_live_event(second)
    assert sorted(rig.claim_keys()) == sorted([first, second])  # ours released
    assert rig.own_claims() == 0 and rig.audits() == []
    again = await rig.run(calendar)
    assert (again.removed, again.stopped) == (2, None)
    assert rig.claim_keys() == [] and len(rig.audits()) == 2


async def test_a_cancel_during_the_read_releases_the_reconcilers_claim(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A draining worker cancels the run (after its 20 s) while Google is being read:
    no delete was sent, so our claim is released at once (the retry is not blocked)."""
    key, _ = await rig.died_after_create(monkeypatch)
    rig.age(key, 30)
    running: list[asyncio.Future[ReconcileResult]] = []

    async def cancelled_here(operation: str) -> None:
        if operation == "get":
            running[0].cancel()
            await asyncio.sleep(1)

    rig.google.fake.before = cancelled_here
    running.append(asyncio.ensure_future(rig.run()))
    with pytest.raises(asyncio.CancelledError):
        await running[0]
    rig.google.fake.before = None
    assert rig.own_claims() == 0 and rig.claim_keys() == [key]
    assert rig.has_live_event(key) and rig.audits() == []
    assert (await rig.run()).removed == 1  # the next tick


async def test_a_delete_that_fails_keeps_the_reconcilers_claim_and_a_retry_is_refused(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Once a delete was sent its fate may be unknown: our claim keeps its lease, so a
    same-key retry gets `slot_taken` (never "booked" with the late delete to come), and
    the next run, whose own claim the leftover does not block, finishes the job."""
    key, conversation = await rig.died_after_create(monkeypatch)
    rig.age(key, 30)
    rig.google.fake.fail("delete", "server_error")
    done = await rig.run()
    assert done.stopped == "unavailable" and done.removed == 0
    assert rig.has_live_event(key) and rig.audits() == []
    assert rig.claim_keys() == [key, "reconcile:" + key]
    retry = await booking(rig.google, conversation=conversation)
    assert retry.outcome is None and "slot_taken" in retry.content
    assert rig.google.count("bookings") == 0
    # The retry's refusal wrote no claim of its own that stays live.
    assert (await rig.run()).removed == 1
    assert not rig.has_live_event(key) and len(rig.audits()) == 1


async def test_a_delete_that_happened_but_timed_out_is_found_gone_next_run(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """RESIDUAL, pinned so it is a decision and not a surprise: Google removed the
    event and the answer was lost. The run stops with `timeout`, the claims stay; the
    next run reads a cancelled event, deletes the claims and writes NO audit event (it
    cannot tell this from an event that never existed). The calendar is clean. The
    reconciler's own first claim stays until the sweep takes it after the grace."""
    key, _ = await rig.died_after_create(monkeypatch)
    rig.age(key, 30)
    rig.google.fake.fail("delete", "timeout_after")
    done = await rig.run()
    assert done.stopped == "timeout" and rig.audits() == []
    assert not rig.has_live_event(key) and rig.claim_keys() == [key, "reconcile:" + key]
    again = await rig.run()
    assert (again.no_event, again.removed) == (1, 0)
    assert rig.claim_keys() == ["reconcile:" + key] and rig.audits() == []
    rig.age("reconcile:" + key, 11)
    assert (await rig.run()).swept == 1 and rig.claim_keys() == []


# --- criterion 8: no Google calendar for the job principal --------------------------


async def test_without_a_google_calendar_nothing_is_called_and_the_claims_wait(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    key, _ = await rig.died_after_create(monkeypatch)
    rig.age(key, 30)
    calls = list(rig.google.fake.calls)

    # A connection that needs reconnecting.
    rig.google.target.sql("update public.integrations set status = 'needs_reconnect'")
    assert await rig.calendar() is None
    done = await rig.run()
    assert done.unreached == 1 and done.removed == 0

    # No connection at all.
    rig.google.target.sql("delete from public.integrations")
    assert await rig.calendar() is None
    assert (await rig.run()).unreached == 1

    # A machine with no key or no client.
    await rig.google.connect()
    for process in (
        rig.google.process(CredentialKeyring(())),
        rig.google.process(client=False),
    ):
        directory = CalendarDirectory(lambda _b: None, google=process)
        none = await business_calendar(
            directory, lambda: rig.job.side(rig.business), rig.business
        )
        assert none is None
        assert (await rig.run(none)).unreached == 1

    assert rig.google.fake.calls[len(calls) :] in ([], ["token"], ["token", "token"])
    assert rig.google.fake.deletes == []
    assert rig.has_live_event(key) and rig.claim_keys() == [key]


async def test_a_demo_or_simulated_calendar_never_removes_anything(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    key, _ = await rig.died_after_create(monkeypatch)
    rig.age(key, 30)
    demo = FakeCalendar()  # provider "demo"
    simulated = FakeCalendar(
        capabilities=CalendarCapabilities(provider="google", simulated=True)
    )
    for calendar in (demo, simulated):
        done = await rig.run(calendar)
        assert (done.unreached, done.removed) == (1, 0)
        assert calendar.calls == []
    assert rig.has_live_event(key) and rig.claim_keys() == [key]


async def test_a_booking_on_the_demo_calendar_takes_no_claim(rig: Rig) -> None:
    """ADR-036 decision 8: a calendar that refuses an overlap itself takes no claim, so
    the demo and simulated calendars leave nothing to reconcile."""
    conversation = await rig.google.world.conversation()
    done = await rig.google.world.book(conversation)  # the world's own demo calendar
    assert done.outcome == "booked" and rig.claims() == 0


# --- criterion 9: no transaction is open during a calendar call ---------------------


async def test_no_database_connection_is_held_during_any_calendar_call_of_a_run(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    key, _ = await rig.died_after_create(monkeypatch)
    rig.age(key, 30)
    rig.google.fake.fail("get", "timeout")  # a failed call too
    calendar = await rig.calendar()
    seen: list[tuple[str, int]] = []
    pool = rig.engine.pool

    async def look(operation: str) -> None:
        seen.append((operation, pool.checkedout()))  # type: ignore[attr-defined]

    rig.google.fake.before = look
    await rig.run(calendar)  # the failed read ends the run
    assert (await rig.run(calendar)).removed == 1
    rig.google.fake.before = None
    operations = [op for op, _ in seen]
    assert {"get", "delete"} <= set(operations)
    assert all(held == 0 for _, held in seen), seen


# --- the store itself: the lease, the refusal, what it deletes ----------------------


async def due(rig: Rig, **options: Any) -> list[DueClaim]:
    return await rig.store(**options).candidates(grace=GRACE, limit=10)


async def test_hold_reports_the_lease_on_the_monotonic_clock_never_beyond_the_truth(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    key, _ = await rig.died_after_create(monkeypatch)
    rig.age(key, 30)
    store = rig.store(monotonic=lambda: 5000.0)
    (claim,) = await store.candidates(grace=GRACE, limit=10)
    held = await store.hold(claim)
    assert held is not None
    # The row's lease is 60 seconds from the transaction's start, read by the database;
    # the instant is counted from the reading taken before the insert.
    assert 5050.0 < held.lease_until <= 5060.0
    own = rig.google.one(
        "select booking_key from public.booking_claims where outcome is null "
        "and booking_key like 'reconcile:%'"
    )
    assert own == "reconcile:" + key
    await store.release(held)
    assert rig.own_claims() == 0


async def test_hold_is_refused_only_by_the_overlap_constraint_any_other_error_raises(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    key, _ = await rig.died_after_create(monkeypatch)
    rig.age(key, 30)
    store = rig.store()
    (claim,) = await store.candidates(grace=GRACE, limit=10)
    # A claim that is longer than a day breaks the table's range check: not a refusal.
    broken = DueClaim(
        claim.id,
        claim.booking_key,
        claim.starts_at,
        claim.starts_at + timedelta(hours=25),
        claim.created_at,
    )
    with pytest.raises(IntegrityError) as raised:
        await store.hold(broken)
    assert getattr(raised.value.orig, "sqlstate", None) == "23514"
    assert rig.own_claims() == 0
    # The overlap of another booking's live claim is the one refusal.
    rig.google.target.sql(
        "insert into public.booking_claims (business_id, booking_key, starts_at, "
        "ends_at) select business_id, 'create_booking:other', starts_at, ends_at "
        f"from public.booking_claims where booking_key = '{key}'"
    )
    assert await store.hold(claim) is None


@pytest.mark.usefixtures("one_claim_at_a_time")
async def test_hold_and_a_booking_at_the_same_instant_wait_for_each_other(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T388: the reconciler's claim and a customer's, on one hour, never deadlock."""
    key, _ = await rig.died_after_create(monkeypatch)
    rig.age(key, 30)
    store = rig.store()
    (claim,) = await store.candidates(grace=GRACE, limit=10)
    held, told = await all_ended(store.hold(claim), booking(rig.google))
    assert body(told)["error"] == "slot_taken"
    if held is not None:
        await store.release(held)


async def test_the_store_deletes_only_what_it_says(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    key, _ = await rig.died_after_create(monkeypatch)
    rig.age(key, 30)
    rig.put_claim("create_booking:bystander", minutes=30, hour=9)
    store = rig.store()
    (claim, *_) = [c for c in await due(rig) if c.booking_key == key]
    held = await store.hold(claim)
    assert held is not None
    # `release` takes the reconciler's own claim and no other, whatever id it is given.
    stranger = rig.google.one(
        "select id from public.booking_claims "
        "where booking_key = 'create_booking:bystander'"
    )
    await store.release(Held(uuid.UUID(stranger), 0.0))
    assert "create_booking:bystander" in rig.claim_keys()
    # `finish` takes our claim and the key's own old claims, not another key's.
    await store.finish(claim, held, grace=GRACE, audit=False)
    assert rig.claim_keys() == ["create_booking:bystander"]
    assert rig.audits() == []


async def test_a_store_of_one_business_never_touches_another(
    rig: Rig, throwaway: Target, auth_users: AuthUsers
) -> None:
    (other,) = seed(throwaway, Seed(auth_users[1].id, "B"))
    throwaway.sql(
        "insert into public.booking_claims (business_id, booking_key, starts_at, "
        "ends_at, created_at, lease_ends_at) values "
        f"('{other}', 'reconcile:create_booking:b', '2094-07-01 08:00+00', "
        "'2094-07-01 08:30+00', now() - interval '40 days', now() - interval '40 days')"
    )
    rig.put_claim("reconcile:create_booking:a", minutes=40 * 24 * 60)
    assert await rig.store().sweep(grace=GRACE, keep_age=POLICY.keep_age, limit=10) == 1
    assert throwaway.sql("select count(*) from public.booking_claims") == ["1"]
    # A's own went; B's is still there for B's own run.
    assert rig.claim_keys() == ["reconcile:create_booking:b"]


# --- criterion 10: the due lookup, as the worker's login ----------------------------


async def due_businesses(
    engine: AsyncEngine, minimum: int = 600, keep: int = 2592000, maximum: int = 100
) -> list[uuid.UUID]:
    async with AsyncSession(engine) as session:
        rows = await session.execute(
            text("select business_id from private.calendar_claims_due(:a, :k, :m)"),
            {"a": minimum, "k": keep, "m": maximum},
        )
        return [row[0] for row in rows]


async def test_the_lookup_returns_the_businesses_with_work_and_only_those(
    rig: Rig, throwaway: Target, auth_users: AuthUsers, job_engine: AsyncEngine
) -> None:
    a = rig.business
    (b,) = seed(throwaway, Seed(auth_users[1].id, "B"))

    def claim_of(business: uuid.UUID, key: str, minutes: int, hour: int) -> None:
        throwaway.sql(
            "insert into public.booking_claims (business_id, booking_key, starts_at, "
            "ends_at, created_at, lease_ends_at) values "
            f"('{business}', '{key}', '2094-07-01 {hour:02d}:00+00', "
            f"'2094-07-01 {hour:02d}:30+00', now() - interval '{minutes} minutes', "
            f"now() - interval '{minutes} minutes')"
        )

    assert await due_businesses(job_engine) == []
    # A claim inside the grace is nobody's work yet.
    claim_of(a, "create_booking:young", 5, 8)
    assert await due_businesses(job_engine) == []
    # (c) an old orphan candidate of a CONNECTED Google calendar.
    claim_of(a, "create_booking:old", 30, 9)
    assert await due_businesses(job_engine) == [a]
    # ... but the same claim in a business with no Google connection is unreached: not
    # due, so it cannot sit at the head of the list tick after tick.
    claim_of(b, "create_booking:unreached", 30, 9)
    assert await due_businesses(job_engine) == [a]
    # A connection that needs reconnecting is unreached too.
    throwaway.sql("update public.integrations set status = 'needs_reconnect'")
    assert await due_businesses(job_engine) == []
    # (b) a claim past the grace whose key has a booking row: the sweep deletes it with
    # no call, so it is due whatever the connection says.
    conversation = await rig.google.world.conversation()
    claim_of(a, "create_booking:booked", 30, 12)
    throwaway.sql(
        booking_sql(f"'{a}'", f"'{conversation}'", key="'create_booking:booked'")
    )
    assert await due_businesses(job_engine) == [a]
    # (a) past the keep age: due whatever the connection, the sweep deletes it.
    claim_of(b, "create_booking:ancient", 31 * 24 * 60, 10)
    assert set(await due_businesses(job_engine)) == {a, b}
    # (b) the reconciler's own leftover, older than the grace.
    throwaway.sql(
        "delete from public.booking_claims where business_id = '" + str(a) + "'"
    )
    assert await due_businesses(job_engine) == [b]
    claim_of(a, "reconcile:create_booking:left", 11, 11)
    assert set(await due_businesses(job_engine)) == {a, b}
    # Nothing is due once those are gone.
    throwaway.sql("delete from public.booking_claims")
    assert await due_businesses(job_engine) == []
    # A past slot is nobody's work until the keep age (its event is left alone). The
    # control first: the same candidate with a slot still to come IS due.
    throwaway.sql("update public.integrations set status = 'connected'")
    claim_of(a, "create_booking:future", 30, 9)
    assert await due_businesses(job_engine) == [a]
    throwaway.sql("delete from public.booking_claims")
    throwaway.sql(
        "insert into public.booking_claims (business_id, booking_key, starts_at, "
        "ends_at, created_at, lease_ends_at) values "
        f"('{a}', 'create_booking:past', '2026-01-05 08:00+00', '2026-01-05 08:30+00', "
        "now() - interval '30 minutes', now() - interval '30 minutes')"
    )
    assert await due_businesses(job_engine) == []
    # ... until it passes the keep age (a).
    throwaway.sql(
        "update public.booking_claims set created_at = now() - interval '31 days', "
        "lease_ends_at = now() - interval '31 days'"
    )
    assert await due_businesses(job_engine) == [a]


async def test_the_lookup_orders_oldest_first_and_stops_at_max(
    rig: Rig, throwaway: Target, auth_users: AuthUsers, job_engine: AsyncEngine
) -> None:
    (b,) = seed(throwaway, Seed(auth_users[1].id, "B"))
    for business, minutes in ((rig.business, 20), (b, 50)):
        throwaway.sql(
            "insert into public.booking_claims (business_id, booking_key, starts_at, "
            "ends_at, created_at, lease_ends_at) values "
            f"('{business}', 'reconcile:create_booking:x', '2094-07-01 08:00+00', "
            "'2094-07-01 08:30+00', "
            f"now() - interval '{minutes} minutes', "
            f"now() - interval '{minutes} minutes')"
        )
    assert await due_businesses(job_engine, maximum=1000) == [b, rig.business]
    assert await due_businesses(job_engine, maximum=1) == [b]


@pytest.mark.parametrize(
    ("minimum", "keep", "maximum"),
    [
        (61, 62, 1),  # the lowest grace, the narrowest keep age, the smallest answer
        (86400, 31536000, 1000),  # the highest of each
        (600, 2592000, 10),
    ],
)
async def test_the_lookup_accepts_every_edge_of_its_bounds(
    job_engine: AsyncEngine, minimum: int, keep: int, maximum: int
) -> None:
    """A setting the code accepts must never crash the tick's lookup (review Q5)."""
    async with AsyncSession(job_engine) as session:
        rows = await session.execute(
            text(
                "select * from private.calendar_claims_due("
                "cast(:a as integer), cast(:k as integer), cast(:m as integer))"
            ),
            {"a": minimum, "k": keep, "m": maximum},
        )
        assert list(rows) == []


@pytest.mark.parametrize(
    ("minimum", "keep", "maximum"),
    [
        (60, 2592000, 10),  # not more than the 60-second lease
        (86401, 100000000, 10),
        (600, 600, 10),  # the keep age must exceed the grace
        (600, 31536001, 10),  # at most 365 days
        (600, 2592000, 0),
        (600, 2592000, -1),
        (600, 2592000, 1001),
        (None, 2592000, 10),
        (600, None, 10),
        (600, 2592000, None),
    ],
)
async def test_the_lookup_refuses_a_bound_it_does_not_accept(
    job_engine: AsyncEngine, minimum: Any, keep: Any, maximum: Any
) -> None:
    async with AsyncSession(job_engine) as session:
        with pytest.raises(DBAPIError) as refused:
            await session.execute(
                text(
                    "select * from private.calendar_claims_due("
                    "cast(:a as integer), cast(:k as integer), cast(:m as integer))"
                ),
                {"a": minimum, "k": keep, "m": maximum},
            )
        assert getattr(refused.value.orig, "sqlstate", "") == "22023"


async def test_the_lookup_is_not_fooled_by_a_type_or_table_planted_in_pg_temp(
    rig: Rig, job_engine: AsyncEngine
) -> None:
    """Rule T019/T008: every name in the body is qualified."""
    rig.put_claim("reconcile:create_booking:x", minutes=30)
    async with AsyncSession(job_engine) as session:
        await session.execute(text("create type pg_temp.int4 as enum ('x')"))
        await session.execute(text("create type pg_temp.uuid as enum ('x')"))
        await session.execute(text("create temp table booking_claims (x int)"))
        await session.execute(text("create temp table bookings (x int)"))
        await session.execute(text("create temp table integrations (x int)"))
        rows = await session.execute(
            text(
                "select business_id from private.calendar_claims_due(600, 2592000, 10)"
            )
        )
        assert [row[0] for row in rows] == [rig.business]


async def test_only_the_worker_login_may_execute_the_lookup(
    rig: Rig, google_built: tuple[str, JobPrincipal]
) -> None:
    import psycopg

    database, principal = google_built
    names = principal.names
    signature = "private.calendar_claims_due(int4, int4, int4)"

    def has_execute(role: str) -> str:
        return rig.google.one(
            f"select has_function_privilege('{role}', '{signature}', 'EXECUTE')"
        )

    # The catalog: the worker's login alone (PUBLIC revoked, so every other role, the
    # API's login and `authenticated` and `anon` and the job role, is refused).
    assert has_execute(names.worker) == "t"
    for role in (names.api, names.job, names.queue, "authenticated", "anon", "public"):
        assert has_execute(role) == "f", role
    owners = rig.google.target.sql(
        "select string_agg(grantee::regrole::text, ',' "
        "order by grantee::regrole::text) "
        f"from aclexplode((select proacl from pg_proc where oid = '{signature}'"
        "::regprocedure))"
    )
    assert set(owners[0].split(",")) == {"postgres", names.worker}

    # And behaviour: the worker's login calls it; as the job role or the API's login it
    # is refused with 42501.
    with login_connection(database, principal) as connection:
        connection.execute("select * from private.calendar_claims_due(600, 2592000, 1)")
        connection.rollback()
        connection.execute(f"set local role {names.job}")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            connection.execute(
                "select * from private.calendar_claims_due(600, 2592000, 1)"
            )
        connection.rollback()
    with login_connection(database, principal, api=True) as connection:
        for via in (None, "authenticated"):
            if via is not None:
                connection.execute(f"set local role {via}")
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                connection.execute(
                    "select * from private.calendar_claims_due(600, 2592000, 1)"
                )
            connection.rollback()


# --- criterion 11: the tick and the job, end to end ---------------------------------


async def run_queued_reconcile(
    rig: Rig, throwaway: Target, business: uuid.UUID
) -> None:
    """The stored job of `business`, run through `execute_job` with the worker's own
    binding on the worker's scope: what `run_worker` does for each job."""
    (row,) = throwaway.sql(
        "select id || '|' || args::text from procrastinate.procrastinate_jobs "
        "where task_name = 'calendar.reconcile' and status = 'todo' "
        f"and args ->> 'business_id' = '{business}'"
    )
    job_id, args = row.split("|", 1)
    (binding,) = [b for b in worker.HANDLERS if b.definition == CALENDAR_RECONCILE]
    await execute_job(
        binding, rig.job, json.loads(args), job_id=JobId(int(job_id)), attempt=1
    )


async def test_the_tick_queues_one_job_per_due_business_and_the_job_removes_the_orphan(
    rig: Rig,
    throwaway: Target,
    auth_users: AuthUsers,
    job_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The production path, each step real: the lookup on the worker's login, the real
    queue's `enqueue_once` (one waiting job per business, though every business uses
    the one lock name: a second business is never held back by the first's job), the
    stored job run on the worker's scope, the reconciler on its `SqlClaimStore` and the
    worker's own Google calendar."""
    key, _ = await rig.died_after_create(monkeypatch)
    rig.age(key, 30)
    (b,) = seed(throwaway, Seed(auth_users[1].id, "B"))
    # B has an old claim of its own (no Google connection: past the keep age, swept).
    throwaway.sql(
        "insert into public.booking_claims (business_id, booking_key, starts_at, "
        "ends_at, created_at, lease_ends_at) values "
        f"('{b}', 'create_booking:ancient', '2094-07-01 08:00+00', "
        "'2094-07-01 08:30+00', now() - interval '31 days', now() - interval '31 days')"
    )
    calendar_reconcile.configure(throwaway.settings, rig.directory)
    queue = ProcrastinateJobQueue(throwaway.settings, [CALENDAR_RECONCILE])
    throwaway.sql("delete from procrastinate.procrastinate_jobs")
    factory = create_session_factory(job_engine)
    options: dict[str, Any] = {
        "grace": GRACE,
        "keep_age": timedelta(days=30),
        "limit": 100,
    }
    try:
        first = await worker.calendar_reconcile_tick(factory, queue, rig.job, **options)
        again = await worker.calendar_reconcile_tick(factory, queue, rig.job, **options)
        assert (first.found, first.queued, first.failed) == (2, 2, 0)
        assert again.queued == 0  # a waiting job per business holds the lock
        await run_queued_reconcile(rig, throwaway, rig.business)
        await run_queued_reconcile(rig, throwaway, b)
    finally:
        await queue.close()
        throwaway.sql("delete from procrastinate.procrastinate_jobs")
        calendar_reconcile.forget()
    assert not rig.has_live_event(key) and rig.claim_keys() == []
    assert rig.audits() == ["calendar_event.removed|booking_claim|orphan|google|2|null"]
    assert rig.google.count("bookings") == 0
    assert throwaway.sql("select count(*) from public.booking_claims") == ["0"]
    # Nothing is due once both ran.
    assert await due_businesses(job_engine) == []


@pytest.mark.parametrize("paused", ["null", "now()"], ids=["own", "paused"])
async def test_an_orphan_is_removed_after_the_salon_moved_to_our_diary(
    rig: Rig, throwaway: Target, monkeypatch: pytest.MonkeyPatch, paused: str
) -> None:
    """T354: a booking that died before the switch left its event in Google, and the
    worker's turns get our diary (or none, during the copy back) since. The owner's own
    event and a booking's stay."""
    key, _ = await rig.died_after_create(monkeypatch)
    kept = await booking(rig.google, start=at(TUESDAY, 14))
    assert kept.outcome == "booked", kept.content
    booked = rig.google.one("select booking_key from public.bookings")
    for one in (key, booked):
        rig.age(one, 30)
    rig.directory = CalendarDirectory(
        lambda _b: None, google=rig.worker_google, diaries=OwnDiaries(as_job=True)
    )
    throwaway.sql(
        "insert into public.diary_settings (business_id, mode, paused_at) values "
        f"('{rig.business}', 'own', {paused})"
    )
    calendar_reconcile.configure(throwaway.settings, rig.directory)
    throwaway.sql("delete from procrastinate.procrastinate_jobs")
    queue = ProcrastinateJobQueue(throwaway.settings, [CALENDAR_RECONCILE])
    try:
        await worker.calendar_reconcile_tick(
            create_session_factory(rig.engine),
            queue,
            rig.job,
            grace=GRACE,
            keep_age=timedelta(days=30),
            limit=100,
        )
        await run_queued_reconcile(rig, throwaway, rig.business)
    finally:
        await queue.close()
        throwaway.sql("delete from procrastinate.procrastinate_jobs")
        calendar_reconcile.forget()
    assert not rig.has_live_event(key) and rig.has_live_event(booked)
    assert rig.claim_keys() == [] and len(rig.audits()) == 1


async def test_after_a_playground_booking_the_grace_and_one_job_leave_no_claim(
    rig: Rig, throwaway: Target, job_engine: AsyncEngine
) -> None:
    """Criterion 6 through the tick: a normal booking, the grace, one job: 0 claims, the
    booking and its event kept, no calendar call but the token's."""
    booked = await booking(rig.google)
    assert booked.outcome == "booked", booked.content
    key = rig.google.one("select booking_key from public.bookings")
    rig.age(key, 11)
    calendar_reconcile.configure(throwaway.settings, rig.directory)
    queue = ProcrastinateJobQueue(throwaway.settings, [CALENDAR_RECONCILE])
    throwaway.sql("delete from procrastinate.procrastinate_jobs")
    calls = list(rig.google.fake.calls)
    try:
        tick = await worker.calendar_reconcile_tick(
            create_session_factory(job_engine),
            queue,
            rig.job,
            grace=GRACE,
            keep_age=timedelta(days=30),
            limit=100,
        )
        assert (tick.found, tick.queued) == (1, 1)
        await run_queued_reconcile(rig, throwaway, rig.business)
    finally:
        await queue.close()
        throwaway.sql("delete from procrastinate.procrastinate_jobs")
        calendar_reconcile.forget()
    assert rig.claims() == 0 and rig.google.count("bookings") == 1
    assert rig.has_live_event(key) and rig.google.fake.deletes == []
    assert set(rig.google.fake.calls[len(calls) :]) <= {"refresh"}
