# T331 — No phantom event in the salon's Google Calendar: orphan events removed, old booking claims swept

| | |
|---|---|
| Phase | 3 |
| Track | `full` |
| Tags | `security` `schema` (the board row says `security`; step 3 is a migration) |
| Depends on | T303, T328 (merged); **T043 for steps 3 and 4** (they need its worker login and the migration slot) |
| Branch | `task/T331-calendar-reliability` |
| Status | see `tasks/BOARD.md` |

## Brief — written by `planner`

### Goal
The worker removes an event our booking made in Google with no `bookings` row behind it (death between create and row,
or a late create never read back) and deletes old `booking_claims`: a slot is busy only for a real booking (Phase 3).
BEFORE_PILOT entries taken in: "T301 `security`" (orphans); "Google Calendar connection" item (2) only (the sweep).

### Design, decided here
- **"Ours" is proven by our claim row, not by listing.** The id has no prefix (`event_id_from_key`: 52 base32hex
  characters, any app's shape). Every Google create follows a claim committed in phase A holding the key, so the
  reconciler reads only `get_event(event_id_from_key(claim.booking_key))`. `events.list` rejected: it cannot tell ours.
- **Remove only, never record** (Q1). "Booked" is said only after C commits the row (invariant 8): an orphan's customer
  was told it failed, so a row books her for a slot she thinks lost; and the claim holds key and times only (no
  conversation, contact, service, name, phone; the key is a hash; the event's text is the owner's to edit).
- **A same-key retry racing it:** before deleting, the reconciler inserts its OWN claim on the slot (`reconcile:<key>`):
  the exclusion constraint refuses the retry's new claim (`slot_taken`, never "booked"), or the retry's live claim refuses
  the reconciler's (skip). A claim of the key younger than the grace (> `BOOKING_SECONDS`, B and C's bound) means skip.
- **A migration (step 3, after T043):** the job role has no DELETE on claims; the tick needs a cross-business lookup (as
  billing's). Rejected: a delayed job queued in phase A (needs `modules/receptionist`; a user transaction cannot call
  `aibos_enqueue_v2`); reconciling in a booking turn (latency; a business that stops booking keeps its phantom).

### In scope
- `CalendarPort.delete_event` (Google, `FakeCalendar` and so demo, simulation, eval; `FollowingCalendar`; `FakeGoogle`);
  the reconciler and sweep (job `calendar.reconcile`, a worker tick); the migration; settings; docs.

### Out of scope
- Connection items (1), (3)–(5); a notice about a removed event (audit only); recording; an event marker; cancel, move,
  edit (ADR-014: `delete_event` is no tool). No change to `Makefile`, `scripts/`, `core/db`, `core/jobs`, the worker's
  connection or pool, `modules/receptionist`, `packages/eval-datasets`.

### Steps (each ends with its tests green; CI runs the gate on the draft PR)
1. *Now:* `delete_event` everywhere, `FakeGoogle`'s DELETE, the reference (criteria 1–2).
2. *Now:* `modules/tools/claims.py`, the reconciler, its decisions unit-tested on the fakes.
3. *After T043 merges and the orchestrator gives the migration slot:* the orchestrator brings `main` in (merge, never
   rebase); the migration against T043's job principal
   and worker login (never left applied on the shared stack before); integration and isolation tests (3–10).
4. *Then:* settings, job and tick in the worker, `.env.example`, ADR notes, runbook (11–14).

### Acceptance criteria
1. `delete_event(id) -> bool`: True removed, False gone (404, 410); `TIMEOUT`, `UNAVAILABLE` (5xx, rate limit after backoff,
   `invalid_grant` as today), `BAD_REQUEST` (bad id, no call). Google: `DELETE …/primary/events/{id}?sendUpdates=none`;
   `FakeGoogle` then answers `status: cancelled` to a get (`get_event` None), 410 to a delete, and frees the slot.
2. No new scope: `calendar.events.owned` covers `events.delete` (read 2026-12-18); old connections need no reconnect.
3. Only claims keyed `create_booking:` (a constant in `booking.py`) older than the grace are reconciled; an event goes
   only if ALL hold: no `bookings` row for (business, key), no claim of the key within the grace, the derived id's event
   has the claim's exact start and end, the reconciler's own claim was inserted. The owner's event at the same time, an
   event with another id, and one moved by the owner (times differ: claims deleted, logged `moved`) survive.
4. Race tests: a retry with a claim younger than the grace books and nothing is removed; a retry started while the
   reconciler's claim is held gets `slot_taken`, never `booked`; a row written before the re-check stops the removal.
5. Removed, or gone after a match: the key's claims and the reconciler's deleted, and one audit `calendar_event.removed`
   (target `booking_claim`; payload `reason: orphan`, `provider: google`, nothing else) in that transaction; no customer
   is told. No event at the derived id: claims deleted, no audit. A key is handled once per run.
6. Sweep: claims older than the grace whose key has a row, and the reconciler's leftovers, go with no calendar call; any
   claim past the keep age goes. After a playground booking on fake Google, the grace and one run: 0 claims, booking kept.
7. A calendar error ends the business's run (one failed call at most: one job at a time): that claim kept, the
   reconciler's released or deleted, the next tick retries.
8. No Google calendar for the job principal (none, `needs_reconnect`, no key or client, demo): no call, claims kept to the
   keep age, counted `unreached`; no demo event is ever removed. Demo, fake, simulated calendars take no claims (ADR-036).
9. No transaction is open during `get_event` or `delete_event` (side transactions only; ADR-030 decision 6's pool proof).
10. `private.calendar_claims_due(min_age_seconds, max)`: definer, `search_path = ''`, bounded, ids only, EXECUTE for the
    worker's login only; DELETE `to aibos_job` with the job-business policy. Isolation: A's job principal cannot see or
    delete B's claims; `authenticated` (an owner too) still cannot delete one; `anon` nothing; self-check pins updated.
11. A serving worker ticks every `CALENDAR_RECONCILE_TICK_SECONDS`, one `calendar.reconcile` per due business (queueing
    lock `calendar-reconcile`); a draining worker never ticks; a failed lookup or enqueue is one line with the error's
    class; a run logs `calendar reconcile ran` with the business id and counts only.
12. Bounded settings (`core/settings.py`, `.env.example`), refused out of bounds, passed as arguments: tick 300 s
    (30–86400); grace 600 s (> `BOOKING_SECONDS`, pinned by a test; ≤ 86400); claims per run 20 (1–200); businesses per
    tick 100 (1–1000); keep age 30 days (`HORIZON_DAYS` + 2 to 365, so its slot has ended).
13. Docs: ADR-030 note (remove-only, the race, residuals); ADR-034 decision 12 note; docstrings; runbook; reference:
    `events.delete` (scopes, `sendUpdates`, 410), `events.get` returns cancelled, `events.list` unused and why.
14. Owner's try: Google connected, book in "שיחת ניסיון"; after grace and a tick the log shows the claim swept.

### Files likely touched
- `apps/api/src/aibos_api/modules/integrations/{calendar_port,google_calendar,fake_calendar,fake_google,calendars}.py`;
  `modules/tools/{claims (new),booking,__init__}.py`; `modules/audit/service.py` (shared: one action, one target)
- After T043 (shared): `core/settings.py`, `apps/workers/src/aibos_workers/worker.py` (one binding, one tick as billing's),
  `.env.example`; new `apps/workers/src/aibos_workers/calendar_reconcile.py`, `supabase/migrations/<ts>_claims_sweep.sql`
- Tests: `apps/api/tests/{test_google_calendar,test_calendar,test_calendar_claims}.py`; new
  `tests/integration/test_google_reconcile.py`; `tests/tenant-isolation/{test_job_isolation,test_schema_self_check}.py`;
  `apps/workers/tests/`. Docs: ADR-030, ADR-034, the Google reference, `docs/runbooks/connect-google-calendar.md`

### Tests
Unit (adapter, fakes, decisions); integration on RLS with `FakeGoogle` (3–9, races with real booking calls); isolation (10).

### Review panel
`reviewer` (always); `security-reviewer` (`security`: a job-role write grant, a definer function, deletes in an owner's
real calendar); `qa-reviewer` (`security`, `schema`: the races and unhappy paths need tests that fail).

### Risks, invariants and what to read first
- Invariants 1–3, 8, 13; ports only; ADR-030 d6. Residuals: a same-key retry after removal is `calendar_unavailable`
  (re-insert of a deleted id unverified); another Google account after reconnect hides the old orphan; demo, until restart.
- Read: ADR-030, -034 (11, 12), -036 (8), -014, the reference, both integrations migrations, `booking.py`, worker's billing tick.

### Questions for the owner
- Q1: remove orphans only, never record them (recommended; the row says "recorded or removed"). Steps 1–2 can start.
- Q2: DELETE on `booking_claims` for the job role and a lookup function for the worker's login (step 3, after T043).

### Owner approval
Needed: yes (`security`, `schema`, a job-role write grant, events removed from the owner's calendar) · Given on:
2026-12-18, approved by the orchestrator, within the owner's 2026-12-18 scope. Q1: remove only, never record (the customer
was told it failed; the claim lacks her details, so a row would be a booking nobody agreed to; say so in ADR-030's note).
Q2: DELETE on `booking_claims` for the job role and a bounded lookup for the worker's login, granted to the job role as
on `main` after T043 and tested on T043's `aibos_worker` login. Steps 1–2 now; 3–4 only after the orchestrator says
T043 merged (then one `git merge origin/main`).

---

## Build log — written by `builder`

**Steps 1 to 3 of 4 built (2026-12-18/20). Step 4 (settings, worker tick, ADRs, runbook) is NOT built.**
- Step 1: `CalendarPort.delete_event(id) -> bool` (Google adapter `DELETE .../events/{id}?sendUpdates=none`; 404/410 False; bad id
  refused before a call), `FakeCalendar`, `FollowingCalendar`, `FakeGoogle` (a deleted event stays `cancelled`). Read from Google's docs.
- Step 2: `tools/claims.py`: `reconcile_business` over the `ClaimStore` seam; the four conditions, the second look, one failed
  calendar call ends the run, `ReconcilePolicy` bounds, every call bounded by `CALENDAR_CALL_SECONDS`, the lease margin before a delete.
- Step 3: `20261219100000_booking_claims_sweep.sql` (job DELETE policy + grant, `created_at` index, `private.calendar_claims_due`,
  worker login only); `tools/claims_store.py` (`SqlClaimStore` on the job principal, one short side transaction per call);
  audit action `calendar_event.removed` / target `booking_claim`; self-check, job-role, worker-login and job-isolation pins;
  `tests/integration/test_google_reconcile.py` (38 tests). `claims_store.py` is a file beyond the brief's list (the store).
- Clocks: no clock of this process is compared with the database's. Ages (grace, keep age) are cut in SQL with `now()`; the lease is
  the database's remaining interval (RETURNING `lease_ends_at - clock_timestamp()`), counted from a monotonic reading taken BEFORE
  the insert (an error only shortens it); `Held.lease_until` is a monotonic instant; the reconciler compares `monotonic()`.
- Starvation: `calendar_claims_due` is oldest-claim-first with `limit max`; a business whose claims cannot be worked (no connected
  Google) is due only past the keep age, so it cannot sit at the head of the list tick after tick.
- Decisions: only an exclusion violation of `booking_claims_no_overlap` (`23P01` AND that constraint) means refused; any other
  DB error raises. `finish` deletes the claims and writes the audit in one transaction (payload `reason: orphan`, `provider: google`).
- **Deviations from the brief:** (1) `calendar_claims_due(min_age_seconds, keep_age_seconds, max)` has THREE bounded arguments, not
  two: the keep age is a third (AC 10 says two). (2) AC 7 says the reconciler's claim is "released or deleted": once `delete_event`
  has been CALLED it is neither released on error nor on cancellation (coordinator's finding): a delete that timed out may still be
  executed, and a same-key retry that took the slot would book on the event and then lose it. The claim keeps its lease (<= 60 s) and
  the sweep takes it after the grace. Residual: a delete Google runs later than that lease. A failed `get_event` still releases.
- Residuals, stated: a delete that happened but timed out leaves no audit event (the next run reads a cancelled event and cannot tell
  it from one that never existed; the calendar is clean). Two reconcilers for one business at once are NOT excluded by the table
  (`reconcile:<key>` rows share a key); step 4's queueing lock `calendar-reconcile` must exclude them.
- **UNPROVEN until CI: all SQL** (the migration, the store's statements, the due function, grants, RLS) and every integration and
  isolation test; the shared stack was off limits, nothing ran against a database. Only unit tests, ruff, mypy, lint-imports ran.
- Commands: `ruff check` and `ruff format --check` clean; `mypy` (Makefile paths, and `tests/integration tests/tenant-isolation`)
  clean; `lint-imports` 26 kept, 0 broken; `pytest apps/api/tests` 5465 passed, 1 skipped; `pytest tests/test_calendar_claims.py tests/test_calendar_claims_store.py tests/test_audit.py`
  108 passed (before the delete-fate fix; 54 in `test_calendar_claims.py` after); `pytest --collect-only` collects the integration and
  isolation files. `make lint`'s eslint step cannot run (no `node_modules`). No `make verify`, `integration`, `tenant-isolation`.

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

---

## Verification — written by `verifier` (full track only)

---

## Outcome — written by the orchestrator

- Pull request:
- Added to `BEFORE_PILOT.md`:
- Docs, rules or skills changed because of what we learned:
