---
id: T051
title: A request body over 256 KB is refused before it is read; per account 120 Brain writes a minute and 20 publishes or rollbacks in 10 minutes; at most 10 businesses per account (a Hebrew line on the create form); a failed source's bytes count in the daily upload cap; a Storage refusal is a 403
group: phase-0
track: full
tags: security
depends: nothing open (T323 merged). **No migration.** Beside T321 and T038: shared files under "Files"
touches:
status: done
lane:
branch: task/T051-request-limits
pr: 170
done: 2026-12-17
waits:
spend:
---
# T051 — Request limits and a cap on businesses per account

| | |
|---|---|
| Phase | 3 (Receptionist that books, on WhatsApp); blocking before public sign-up (owner, T323 Q4) |
| Track | `full` |
| Tags | `security` |
| Depends on | nothing open (T323 merged). **No migration.** Beside T321 and T038: shared files under "Files" |
| Branch | `task/T051-request-limits` |
| Status | see `tasks/BOARD.md` |

## Brief — written by `planner`

### Goal
One account cannot create more than 10 businesses, and an oversized or rapid-fire request is refused at once instead of
stalling the API (a 30 MB body froze it for 7 s, T102 S4). Takes in BEFORE_PILOT "T051", "Request limits", "Phase 2 security
pass" (1), "Storage refuses an upload"; serves T323's gate (N businesses per account multiply every per-business cap).

### In scope
- **Body cap** before any parsing: a pure ASGI middleware (like `core/correlation.py`, inside it so a 413 has the request id),
  `REQUEST_BODY_MAX_BYTES` 262144. A declared `Content-Length` over it is refused before a byte is read; a body with none stops
  being read past the cap. 413, new code `request_too_large`. Exempt exactly the two routes that cap their own body while
  reading: `POST .../sources/files` (10 MB) and `POST /v1/webhooks/whatsapp` (3 MB).
- **Details cap** for every envelope (`core/errors.py`): at most `ERROR_DETAILS_MAX_ITEMS` 50, then one marker `{"loc": [],
  "msg": "More errors were left out.", "type": "too_many_errors"}`; each `loc` string and `msg` cut to `ERROR_DETAILS_MAX_CHARS`
  200 (a `loc` item can be a key from the caller's body).
- **Rate limits per account** (the verified user id, never the business, so a stranger cannot use up an owner's quota):
  in-process sliding windows (`core/rate_limit.py`, clock injected), a dependency after sign-in and before the user transaction
  opens; 429 `rate_limited` with `Retry-After` (seconds until a slot frees, at least 1); nothing written. *Brain writes:* every
  route of `proposals/router.py`'s `brain_router` and the four POSTs of its `router` (bulk-approve, approve, reject, link):
  `BRAIN_WRITE_RATE_LIMIT` 120 per `BRAIN_WRITE_RATE_WINDOW_SECONDS` 60. *Publish:* `POST .../snapshots` and `.../rollback`,
  one counter: `PUBLISH_RATE_LIMIT` 20 per `PUBLISH_RATE_WINDOW_SECONDS` 600. An empty window's key is dropped from memory.
  **Residual (in code and docs):** each API process counts alone (N processes, N times; a restart forgets); Phase 3 runs one.
  Rejected: a counter table (a migration) and counting `proposals`/`audit_events` rows (refusals leave none; a query each).
- **Business cap** `MAX_BUSINESSES_PER_ACCOUNT` 10, in `POST /v1/businesses`'s transaction: an advisory lock per user (as
  `take_website_lock`), then `count(*)` of `businesses` with `created_by = auth.uid()` in the caller's RLS (no delete path, so
  every one ever created counts; membership of another's does not). At the cap 409 `business_limit_reached`, nothing written.
- **Web:** the create form shows the refusal in its form-level slot (`CreateBusiness.errorLimit`), typed values kept; the
  exhaustive `REFUSAL_OF` in `chat/failure.ts` gets the new codes (`request_too_large` → `invalidText`, the others `unavailable`).
- **Sources (1):** the bytes of a `failed` or stalled source re-uploaded at the daily cap: 429 `upload_limit`, no job; the cap is
  checked in the writing transaction before `queue_again`, as the website route does. **(2):** `StorageRefused` with an
  unexpired token is 403 `forbidden` (the screen already says "רק בעלים ומנהלים יכולים להעלות מסמכים."), log line kept.
- Eight settings, bounded in `core/settings.py` and listed in `.env.example` (DoD); `make contracts`.

### Out of scope
T069, T065, per-account turn slots or spend (Q3); limits on other routes (chat, setup, simulation, inbox, connect, billing);
own words for 429/413 on other screens (their generic error shows); the webhook's 413 code; a migration, index or package.

**Steps**, each ending with lint, typecheck and the touched tests green: 1 codes, settings, details cap, middleware · 2 limiter
· 3 business cap · 4 web · 5 sources · 6 contracts, docs.

### Acceptance criteria ([CI leg])
1. 262145 bytes to `PUT .../brain/policies` and `POST /v1/businesses`: 413 `request_too_large` with `X-Request-ID`, with no
   token and an unreachable database (no handler ran). A declared length over the cap pulls no body byte; a 30 MB chunked
   body pulls at most cap + one chunk; exactly 262144 bytes passes [checks].
2. Route-table test: every route with a body is capped but the two exempt; the upload takes a 1 MB TXT (201) [integration-
   sources], the webhook a signed 1 MB body. A 422 of 5000 bad items: 50 details and the marker; a 300-character extra key
   cut to 200; a 422 of three errors unchanged [checks].
3. The 121st Brain write by one account in 60 s: 429 `rate_limited`, `Retry-After`, no `proposals` or `audit_events` row; past
   the window (clock moved) it passes. The 21st publish or rollback in 600 s: 429, no version, pointer move or audit event
   [checks; integration-rest].
4. B at its limit does not limit A (same business or another); a stranger under the limit still gets 404; no token is 401,
   never 429; no GET is limited (route-table test) [checks; integration-rest].
5. 10 created: the 11th is 409 `business_limit_reached`, no business, membership or audit row; membership of 10 created by
   others, or another account's 10, do not count; two creates at once with 9 give one 201, one 409 [integration-rest].
6. Each setting changes its behaviour (a test at a low value), refuses out-of-range at start, is in `.env.example` [checks].
7. On 409 `business_limit_reached` the form shows `errorLimit` (Hebrew; English under `/en`), stays on `/businesses/new`,
   typed values kept [checks vitest; e2e, an account given 10 businesses by SQL].
8. At the daily cap the bytes of a `failed` or stalled source: 429 `upload_limit`, no job or `queued_again` event; a `queued`
   duplicate still 200, no job; under the cap a failed one is queued (200, one job). `StorageRefused`, valid token: 403
   `forbidden`, no source or job, the upload slot freed; an expired token still 401 [integration-sources].
9. Owner's local run only: `MAX_BUSINESSES_PER_ACCOUNT=2 BRAIN_WRITE_RATE_LIMIT=3 make start`: the third business shows the
   line; a fourth quick save on "פרטי העסק" shows that form's error; a 300 KB `curl` gets 413.

### Files likely touched
New: `apps/api/src/aibos_api/core/{body_limit,rate_limit}.py`, `apps/api/src/aibos_api/modules/identity/limits.py`,
`apps/api/tests/test_request_limits.py`, `tests/integration/test_{request_limits,business_cap}.py`, `tests/e2e/business-limit.spec.ts`.
Changed: `apps/api/src/aibos_api/core/{errors,openapi}.py`, `apps/api/src/aibos_api/modules/{identity/router,identity/businesses,
proposals/router,snapshots/router,sources/router}.py`, `apps/api/tests/test_errors.py`, `tests/integration/test_sources_routes.py`,
`apps/web/src/api/businesses.ts`, `apps/web/src/business/actions.ts` (+ tests), `docs/security/README.md`, `.claude/rules/api.md`,
`docs/process/gotchas.md`. **Shared with T321/T038, merged keeping both sides:** `apps/api/src/aibos_api/{app,core/settings}.py`,
`.env.example`, `apps/web/src/chat/failure.ts`, `apps/web/messages/{he,en}.json`, `packages/api-contracts/*` (generated).

### Tests
Unit [checks]: the middleware on a streaming body that counts pulled bytes; details; limiter windows, eviction, `Retry-After` on
an injected clock; route tables; settings. Integration [rest, sources]: 3–5, 8 over HTTP, throwaway databases, RLS users.
Vitest, e2e: 7. No tenant table, no isolation row; 4–5 are the wrong-user cases. First grep no test passes a default limit.

### Review panel
- `reviewer`: always. `qa-reviewer`: `security`; each limit needs a test that fails without it, at the right layer.
- `security-reviewer`: `security`; an unauthenticated edge (middleware), 401/404 before 429, uploads, the webhook's exemption.
- No `ux-reviewer`: one line in an existing error slot, no new state or layout; the verifier sees it in the e2e run.

### Risks, invariants and what to read first
- Invariants 2–3: the count stays in the caller's RLS (no definer or service role); keys are user ids. 16: the middleware runs
  before the webhook's signature check, so the webhook stays exempt. Defaults sit far above a person's pace (e2e stays green).
- Read: `docs/process/{workflow,testing,definition_of_done,gotchas}.md`; overview §3, §6; ADR-017, -019, -026, -032;
  `docs/design/README.md` (create = Onboarding, `docs/design/screens/Onboarding.dc.html`: only its form error slot).

### Questions for the owner (work starts on each recommendation)
- **Q1 Numbers** (settings). Rec: 256 KB, 10 businesses (yours); per account 120 Brain writes a minute, 20 publish or rollback
  per 10 minutes; details 50 items of 200 characters.
- **Q2 Counters in memory.** Rec: yes for Phase 3; a BEFORE_PILOT entry moves them to Postgres or the edge before a 2nd process.
- **Q3 Per-account spend:** 10 businesses add up to 10 × `LLM_PLATFORM_PER_BUSINESS_CEILING_USD`. Rec: a BEFORE_PILOT entry.
- **Q4 Hebrew draft:** "הגעתם למספר העסקים המרבי בחשבון אחד, ולכן העסק לא נוצר." English: "You have reached the most
  businesses one account can have, so this one was not created." Rec: approve or give your words.
- **Q5 Storage refusal** as 403 `forbidden`. Rejected: 503 `unavailable` ("try again"), which a lost role never fixes.

### Owner approval
Needed: yes (`security`; Q1–Q5) · Given on: 2026-12-17, via the orchestrator: approved as written, every recommendation (Q1 numbers, Q2 in memory + BEFORE_PILOT entry, Q3 BEFORE_PILOT entry, Q4 Hebrew as drafted, Q5 403)

---

## Build log — written by `builder`

**Steps 1-3 (first builder; steps 4-6 are the second builder's).** Commits `T051 step 1/2/3` on the branch.
- Step 1: codes `request_too_large`, `rate_limited`, `business_limit_reached`; eight bounded settings (in `.env.example`);
  `cap_details` in `core/errors.py` (50 items + the `too_many_errors` marker, texts cut to 200); `core/body_limit.py`, a pure ASGI
  middleware added before `RequestContextMiddleware` so a 413 has the request id. A declared length over the cap is refused with
  no byte pulled; a chunked body is counted as pulled and the one that crosses is answered at once (the app is then handed
  `http.disconnect` and what it says after is dropped). `Connection: close` on the 413. `EXEMPT` = the upload and the webhook, matched
  on method and the whole path template.
- Step 2: `core/rate_limit.py` (`SlidingWindow`, `RequestLimits`, injected clock = `app.state.clock`), `identity/limits.py`
  (`brain_write_limit`, `publish_limit`), declared as ROUTE dependencies so they run after sign-in and before the user transaction.
  `brain_router` carries it for every route; in `router` of proposals, bulk-approve, approve, reject, link AND the six per-kind
  `approve/{kind}` routes (deviation: the brief says four; the edited approvals write the Brain, so I counted them). Added 429 to the
  routes' `responses` (`RATE_LIMIT_RESPONSES`).
- Step 3: `businesses.require_room_for_one_more` (advisory lock per user, `count(*)` where `created_by = auth.uid()`), called by the
  route before `create_business`, which is unchanged (scripts and tests call it directly, so the cap is not inside it).
- Environment: uv in this sandbox is 0.11, the repo pins 0.12.16; I ran `pip install uv==0.12.16` into a scratch venv outside the repo. No Docker.
- Ran: `ruff format --check`, `ruff check`, `mypy` (all PY_PATHS), `lint-imports` (26 kept, 0 broken): clean. `pytest apps/api`: 5108 passed,
  1 failed (`llm/test_llm_guards.py::test_the_guard_fires_even_when_the_sdk_wraps_the_error`: the sandbox's proxy blocks `example.invalid`;
  not my change). `apps/workers` has 2 timing failures in `test_worker_process.py` (11.7 s against an 8+3 s bound) on this machine; not run again after.
  eslint/prettier/vitest not run (no web change yet). Integration tests written and only collected: `tests/integration/test_request_limits.py`
  (rest group) and `test_business_cap.py` (rest group), not run (no stack): the first CI run is their first run.
- Left for steps 4-6: web (`errorLimit`, `REFUSAL_OF`), sources (1) and (2), `make contracts` (the committed contracts are stale until then, so
  `make contract-check` will fail on this branch), docs/rules/gotchas, `tests/integration/test_sources_routes.py` 1 MB upload, e2e.
- Open: the test for "a 1 MB TXT upload (201)" and "webhook a signed 1 MB body" (criterion 2) is not written yet; the exemption itself is
  unit-tested over raw ASGI at 3 x the cap.

**Steps 4-6 (second builder).**
- Step 4: `createBusiness` gives `{status:"limit"}` only for 409 `business_limit_reached`; the action shows `errorLimit` in the form slot, typed values
  kept (he/en as approved, Q4); `REFUSAL_OF` has the three new codes; vitest in six files; e2e `business-limit.spec.ts` (Hebrew and `/en`; `giveBusinesses`
  in `support/admin-sql.ts` inserts by `created_by`). Contracts were regenerated here: the exhaustive `REFUSAL_OF` needs the new codes to compile.
- Step 5: for a same-bytes duplicate whose status (read again in the write transaction) is `failed` or `stalled`, the daily cap is asked before
  `queue_again` (429 `upload_limit`, no job, no event); other duplicates stay 200. `StorageRefused` with an unexpired token is 403 `forbidden` (log kept,
  slot freed by the dependency, expired still 401). 7 new tests in `test_sources_routes.py`; the old "stays 500" half of the token test now asserts 403.
- Deviation (criterion 2): "the upload takes a 1 MB TXT (201)" cannot hold (text over 60,000 characters is 422 `file_too_long`). The 201 test pads a real
  DOCX with one unreferenced 1 MB part (parse checked here); a 1 MB TXT is asserted 422 `file_too_long`, not 413. The signed 1 MB webhook body is a unit test.
- Step 6: `make contracts`, `make contract-check` in sync; docs in `docs/security/README.md` (with the in-memory residual), `.claude/rules/api.md`,
  `docs/process/gotchas.md`. The BEFORE_PILOT entries for Q2/Q3 are not written (not my file): the orchestrator's.
- Ran (Node 22, no Docker): `make build` (next build, ok), eslint, prettier, tsc (web, e2e), vitest (4844 passed), ruff, mypy (PY_PATHS, tests/integration), `make imports`, api pytest
  subset (203 passed). Not run: integration (new tests only collected), e2e, tenant-isolation, `make verify`: CI is their first run.
- Review fix pass (`T051: review fixes`): Q1 the stranger-under-limit call sends `{"city": "b"}` (404, not 422); R1/Q2 a publish test at a 30 s window and a unit test of
  `POST /v1/businesses` through the app (`max_businesses_per_account=2`, stub session: 409; hardcoded 10 fails it, checked); R2 the route table pins the two exempt
  routes as a literal; Q3 the 121st-write test counts `proposals` and audit rows unchanged; S2 the daily cap is now asked after `queue_again` when it queued
  (`own=1`, the request's own event not counted; the 429 rolls the update back); S1 the business cap's Data API residual is in `docs/security/README.md`.

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| R1 | major | `identity/router.py:65`, `core/rate_limit.py:83`; tests `apps/api/tests/test_request_limits.py:427`, `tests/integration/test_business_cap.py` | Criterion 6 says each setting must have a test at a low value, and two have none. `PUBLISH_RATE_WINDOW_SECONDS` is only tested at its default (`publish_rate_window_seconds=600`). `MAX_BUSINESSES_PER_ACCOUNT` is tested only by calling `require_room_for_one_more(most=2)` directly; no test checks that the route reads the setting. The integration test runs at the default, 10. The other six settings each have a test. Fix: in the publish test, use a window such as 30 (Retry-After "30", clock moved 30). Run the 409 test once through the app with `max_businesses_per_account=2`. | Replace `request.app.state.settings.max_businesses_per_account` with `10`, or `settings.publish_rate_window_seconds` with `600.0`. Every unit and integration test still passes. | fixed in 1c1185c |
| R2 | minor | `apps/api/tests/test_request_limits.py:243`, `core/body_limit.py:30` | The route-table test checks `exempt_seen == set(EXEMPT)`, and both sides come from the same tuple. Adding a third entry that names a real route passes every test. A body route can then lose the cap with no test failing, which contradicts the new line in `.claude/rules/api.md`. Fix: pin the set as a literal, e.g. `assert set(EXEMPT) == {("POST", ".../sources/files"), ("POST", "/v1/webhooks/whatsapp")}`. | Add `("PUT", "/v1/businesses/{business_id}/brain/location")` to `EXEMPT`. Every test in `test_request_limits.py` still passes, and a 30 MB PUT to `.../brain/location` is read whole. | fixed in 1c1185c |

Judged deviations:
- **`approve/{kind}` is Brain-write limited: accepted.** An edited approval is the same decision as `approve` and writes the Brain (owner change, audit). Leaving it out would let six routes skip the limit. The OpenAPI 429 is declared on them.
- **Criterion 2 became a padded 1 MB DOCX (201) plus a 1 MB TXT (422 `file_too_long`): accepted.** The brief's 1 MB TXT cannot be a 201, because the reader refuses text over 60,000 characters. The DOCX proves at integration level that the upload takes more than 256 KB. The TXT proves its refusal comes from the reader and not from the middleware's 413.

Checked, no finding:
- **Criteria 1–8** were each checked against code and tests.
- **Middleware and ordering.**
  - The middleware sits inside `RequestContextMiddleware`.
  - Route dependencies are solved ahead of `UserSessionDep`. The unit tests show this: 503 when the limit passes, 429 when it refuses.
  - No token gives 401 before 429.
  - A stranger under the limit gets 404.
  - Refused hits are not counted, and an empty window's key is dropped.
  - `Retry-After` is at least 1.
- **Business cap.** The advisory lock comes before the count, in the create's own transaction and the caller's RLS. `businesses_select` has a creator clause, so the e2e's member-less SQL businesses count.
- **Sources.** The re-queue is checked against the cap in the write transaction. A Storage refusal is 403 and the upload slot is freed.
- **Details cap.** Every envelope goes through `_response`.
- **Web.** Only a 409 with code `business_limit_reached` maps to `errorLimit`, typed values are kept, and he/en have the approved text. `REFUSAL_OF` lists the new codes exhaustively.
- **Scope.** No migration, package or other module's table. Every setting is in `.env.example`.
- **Other tests.** No integration or e2e test does more than 120 Brain writes or 20 publishes per account in one app.
- **Ran:**
  - `pytest apps/api/tests/test_request_limits.py apps/api/tests/test_errors.py`: 27 passed (the T051 ones).
  - A scratch probe, not committed: a chunked 6.5 MB `PUT .../brain/policies` through the real app gets 413 with `X-Request-ID` and `Connection: close`, and a small chunked body gets 401.
- **Not mine, for the Outcome.** `docs/security/README.md` points to a BEFORE_PILOT entry (Q2, Q3) that is not written yet.

Verdict: **changes needed** (0 blocker, 1 major, 1 minor). R1 is a test-only fix. S2 (security) is the one code change worth making alongside it.

### Security — `security-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| S1 | minor | `docs/security/README.md` (residual paragraph: "the business cap ... counts rows"), `identity/businesses.py:195` | The cap lives only in the API route, but `authenticated` still has a column INSERT grant on `businesses` (`created_by = auth.uid()` policy, migration `20261129145405`) and on `business_members`. The Data API is off (`supabase/config.jsonc`), so this cannot be reached today. When the Data API is turned on, a signed-in user can insert any number of businesses with their own JWT and skip the cap. The doc says the business cap has no residual. Fix: name this residual in the README and add a BEFORE_PILOT entry under the existing "Data API" items (cap in the database, e.g. a trigger or definer, or no direct INSERT grant). | With the Data API on: `POST /rest/v1/businesses` with `Authorization: Bearer <user JWT>`, body `{"name":"x","time_zone":"Asia/Jerusalem","category":"salon"}`, sent 11 times. All 11 rows are created. |
| S2 | minor | `sources/router.py:374-380` | The cap is asked only when `get_source` reads `failed`/`stalled`. `queue_again` then runs its own `UPDATE ... where status='failed' or stalled` and takes a new snapshot under read committed. If the worker fails the source between those two statements, the source is queued again with no cap check: one reading over the cap per race won, by an owner who uploads bytes made to fail. Small, but closed by one move: check the cap after `queue_again` returns `queued=True` and raise, which rolls back the update and its audit event. | Unit test: monkeypatch `service.get_source` to return `status=queued` while the row is `failed`, with the business at 50 readings today. The route answers 200 and enqueues one job (expected: 429). |

Notes (no path to exploit in this change, one line each):
- The webhook is exempt and, once any `X-Hub-Signature-256` header is present, reads up to 3 MB + 64 KB before it verifies the signature. There is no rate limit, so unauthenticated memory is bounded per request but not per client. This is as before T051 and the brief leaves it out of scope. It is reachable only while the webhook is on.
- The limiter map holds one key per account active in the last window, each with at most `limit` floats (refused hits are not counted). It grows only with the number of real verified accounts. Sign-up's own rate limit bounds it.
- The limiter runs on `app.state.clock().timestamp()` (wall time). A backward clock step keeps hits in the window longer and inflates `Retry-After`. This fails toward refusing, not toward allowing.

What I checked and found sound:
- **Body middleware.** I probed it over raw ASGI (scratch tests, not committed) with these cases:
  - Two `Content-Length` headers, the first small: counted, 413 after 1200 of 1000 bytes.
  - `Content-Length: " 0x99 "`: falls back to counting, 413.
  - `/v1/webhooks/whatsapp/` and `/v1/businesses/a/b/sources/files`: not exempt (fullmatch on the decoded `scope["path"]`, no `root_path` in use).
  - A route that never reads the body: 0 bytes pulled.
- **After a 413.** The app gets `http.disconnect`. FastAPI's 400 and any later send are dropped, and the exception is swallowed only when `refused`. `Connection: close` is set. The 413 goes through `RequestContextMiddleware`'s `send`, so it carries `X-Request-ID`.
- **Exemptions.** The upload checks the token and role before it reads the body (`read_upload`). `WebhookOnly` forwards only the exact exempt path.
- **Limiter.** The key is `str(user.user_id)` from the verified token. Route dependencies are inserted ahead of `UserSessionDep`, so a refused request opens no transaction. No token gives 401 first. A stranger's 429 does not depend on whether the business exists, so it gives no enumeration oracle. `take` is synchronous, so it is atomic on the event loop. Every `brain_router` route is PUT, POST or DELETE.
- **Business cap.** `pg_advisory_xact_lock` comes before `count(*)` in the same transaction as the insert. Under read committed, the count after the lock sees the other transaction's commit. `businesses_select` includes `created_by = auth.uid()`, so membership changes cannot hide a created row. `create_business` has one caller. There is no service role and no definer.
- **Sources.** The `StorageRefused` → 403 path still checks for an expired token first, and the slot is freed in `finally`.
- **Error details.** The 422 handler copies only `loc`/`msg`/`type`. The cap applies to every envelope built by `_response`.
- **Tests run.** `pytest apps/api/tests/test_request_limits.py tests/test_errors.py`: 38 passed.

Verdict: **ready** (0 blocker, 0 major, 2 minor).

### QA — `qa-reviewer`

| # | Severity | Where | What is wrong | How to see it fail |
|---|---|---|---|---|
| Q1 | blocker | `tests/integration/test_request_limits.py`, `test_an_account_at_its_limit_does_not_limit_another_and_a_stranger_is_404`, the last three lines (`under = await fresh.put(on_a, json={}, ...)`, `refused(under)[:2] == (404, "not_found")`) | The body is `{}`, but `LocationData.city` is required (`brain/models.py:277`). FastAPI solves the route dependencies (limit, session), then validates the body, and only then calls the handler; the membership check (404) runs inside `owner.save_location`. So the stranger gets 422 `validation_error`, not 404, and the first CI run of the rest leg goes red. It also leaves criterion 4's "a stranger under the limit still gets 404" unproven (the unit tests cannot reach it: the database is unreachable). The 429 half of the same test is fine: the limit raises before body validation. | On the stack: run that test (a 422 comes back). Or on a scratch copy, send `{"city": "x"}` and the 404 appears. Fix: send a valid body (`{"city": "b"}`) on the stranger-under-limit call. |
| Q2 | minor | `apps/api/tests/test_request_limits.py` and `tests/integration/test_business_cap.py` (criterion 6) | `MAX_BUSINESSES_PER_ACCOUNT` is tested only as a bound and through `require_room_for_one_more(most=...)`. No test builds the app with a low value and creates through the route, so the line `request.app.state.settings.max_businesses_per_account` (`identity/router.py:65`) could be a hardcoded 10 and nothing goes red. The other seven settings do change behaviour in a test. Likewise `test_rate_publish_and_rollback...` passes `publish_rate_window_seconds=600`, which is the default, so the publish window setting is not proven (the brain-write window is, at 5 s). | Hardcode 10 in the router, or 600 in `RequestLimits.from_settings`: every test stays green. Add a `create_app(max_businesses_per_account=2)` unit test (header user, see Q1's fixture) and a publish window at a non-default value. |
| Q3 | minor | `tests/integration/test_request_limits.py`, the 121st and 21st tests | Criterion 3 says no `proposals` row; the test counts `audit_events` and `business_locations` only. The publish test's "writes nothing" cannot fail: its request is a wrong-hash publish, 409 with nothing written whether or not the limit exists (the status 429 vs 409 is what proves the order, and it does). No red test shows that a refused bulk-approve or reject wrote nothing. | Move the dependency after the handler's write: the first test fails on the audit/location rows, the publish one fails only on the status. Cheap fix: count `proposals` too, and for publish use a draft that would publish (`publish_over_http` helper) for the 21st. |
| Q4 | minor | `tests/integration/test_sources_routes.py` (1 MB tests); brief criterion 2 | Judged: the change (1 MB TXT 201 becomes a padded 1 MB DOCX 201, plus a 1 MB TXT 422 `file_too_long`) is sound. I ran the fixture builder here: the padded file is 1,037,064 bytes and `parse_document` reads it as `docx` (319 characters); 1,000,000 `x` is `file_too_long` (so the brief's TXT 201 can never hold, text over 60,000 characters is refused). A 413 `request_too_large` would have a different code, so the TXT test does show the upload is exempt, and the DOCX test goes red if the exemption is dropped. Only note: the approved brief still says "1 MB TXT (201)"; the orchestrator should record the deviation in the Outcome. The `os.urandom` padding is not deterministic, fine as nothing depends on its content. | n/a |

Checked and sound (no finding):
- **Ran** `apps/api/tests/test_request_limits.py`, `test_errors.py`, `test_channels_webhook.py`: 85 passed here. Mutations reasoned, each goes red: exempt dropped (webhook 1 MB test, raw ASGI test of both routes); body limit placed outside the request-context middleware (request-id equality asserts); limit placed after `UserSessionDep` (the unit tests have no database, so they would get 503 not 429); key by business (the A/B same-business and other-business asserts); refused hit counted (the 160 s boundary assert); window not sliding (the `Retry-After` 50 and 1 asserts); no `Retry-After` header; 401 counted (the no-token tests loop four times with limit 1); details cap and char cap (5000 items, 300-char key, the three-error unchanged case, both settings at low values).
- **Layers**: body, details, limiter windows, route tables, settings are unit; 429-writes-nothing, cap, wrong-account, concurrency (advisory lock; two creates at once give 201 and 409) and sources are integration over HTTP on throwaway databases with real tokens and RLS users; vitest for the form; e2e for criterion 7. The cap count test covers membership of others' businesses and another account's ten (it would go red if the count used RLS visibility instead of `created_by`).
- **Shared-stack safety**: each new integration file uses its own throwaway database (`t051_`, `t051c_`), the `throwaway` fixture deletes the businesses after each test, so the 9-then-10 seeding does not leak between tests. The e2e `giveBusinesses` inserts by `created_by` for a regex-checked test email; `cleanRun` deletes by `created_by`, so the ten rows are removed; `businessCountOf` (businesses + memberships) is 10 for ten rows with no member, so the "still 10" asserts are right.
- **Sources (1) and (2)**: the stalled test uses DB `now()` for the age (as `service.STALLED_AFTER` does), not the injected clock, so it is consistent; the seeded 49 rows plus the first upload make the 50th; the queued duplicate stays 200 with no job; under the cap 48+1+event passes; `StorageRefused` gives 403, `nothing_kept`, `objects == {}`, slot freed (a second upload is 201 after clearing `failure`); expired token still 401. The existing "50 a day" test's same-bytes 200 is not changed by the new check (its source `n1` is neither failed nor stalled).
- **Existing tests depending on default limits**: grepped `tests/`, `apps/api/tests`, `apps/workers` for bodies over 256 KB (only the 500 KB snapshot rows seeded by SQL, and webhook tests, which are exempt, 3 MB + 64 KB still reaches the webhook's own 413), loops of 21 or more publishes or 121 or more Brain writes per app, and more than 10 `POST /v1/businesses` by one user: none. Every `create_app` has its own counters, so tests do not share a window.
- **The gate**: `tests/integration/test_request_limits.py` and `test_business_cap.py` match no named group glob, so they run in `rest`; `test_sources_routes.py` stays in `sources`; the unit files are under `apps/api/tests`; `business-limit.spec.ts` matches `*.spec.ts`; vitest files are existing ones. No `SKIP` involved. The integration, sources and e2e tests have never run (no Docker here): CI's first run is theirs, and Q1 is the one I expect to fail.
- Not covered by any test, by the brief's design: criterion 9 (owner's local run), per-process counters (documented residual), a real chunked 30 MB body over a real server (the raw ASGI test pulls the same code path).

Verdict: **changes needed** (1 blocker, 0 major, 3 minor). Fix Q1; Q2 and Q3 are cheap and worth doing in the same commit; Q4 needs only a line in the Outcome.

---

**Fix pass (orchestrator, checked against the diff of 1c1185c):** Q1 fixed (valid body, the stranger gets 404; CI
integration-rest green); R1/Q2 fixed (publish window at 30 s; the route at `max_businesses_per_account=2`, a hardcoded 10
fails it); R2 fixed (exempt routes a literal); Q3 fixed (`proposals` counted); S2 fixed (the cap is asked after
`queue_again` with `own=1`, the job is enqueued after it, a 429 rolls the update back); S1 fixed (residual in
`docs/security/README.md`, BEFORE_PILOT line in the Outcome); Q4 n/a (deviation accepted, recorded in the Outcome).

## Verification — written by `verifier`

Head 1c1185c, CI run 50087120693 (every leg and `verify` success). No Docker here: nothing below ran on the local stack. Evidence is CI job logs
(`gh api repos/giladmeidan/ai_recepcionist/actions/jobs/<id>/logs`), unit tests run here, and the tests read. CI logs are non-verbose (dots per file), so
a file's line proves its tests passed, not by name; names are from the source. Skips in those legs are unrelated (`test_identity.py` 1, two cassette files,
`test_llm_replay.py:407` LLM_RECORD opt-in); none in a T051 file.

Run here (uv 0.12.16 in a scratch venv outside the repo):
$ uv run --all-packages pytest apps/api/tests/test_request_limits.py apps/api/tests/test_errors.py -q
40 passed in 7.18s

CI lines: checks (job 154423448108) `5402 passed, 2 skipped`, `All checks passed!`; integration-rest (154423447266) `1659 passed, 1 skipped`, with
`tests/integration/test_business_cap.py ...` (3 tests) and `tests/integration/test_request_limits.py ....` (4 tests), no F or s;
integration-sources (154423447417) `424 passed, 2 skipped`, `tests/integration/test_sources_routes.py ...............................` (31, no s);
e2e (154423447337) `✓ 1 [chromium] › tests/e2e/business-limit.spec.ts:10:1 › business limit: the 11th is refused on the form, in Hebrew and in English, and nothing is made (3.5s)`, `107 passed (3.3m)`.

AC1 PASS [checks]: `test_body_a_body_one_byte_over_the_cap_is_413_with_no_token_and_no_database` (PUT policies and POST /v1/businesses, 262145 bytes, 413
  `request_too_large`, `request_id == x-request-id`, unreachable DB, no token); `test_body_a_declared_length_over_the_cap_pulls_no_byte`;
  `test_body_a_chunked_body_stops_being_pulled_past_the_cap`; `test_body_exactly_the_cap_passes_the_middleware` / `..._chunked_body_of_exactly_the_cap_passes`.
  The 30 MB figure is tested at the ASGI level with a counting stream (not a real server), as the brief says. Reviewer's scratch probe of a 6.5 MB chunked PUT is theirs, not rerun.
AC2 PASS with the recorded deviation [checks; sources]: `test_body_every_route_is_capped_but_the_two_exempt` and `test_body_the_two_exempt_routes_are_not_capped` (3x cap
  reaches the app on upload and webhook); webhook signed 1 MB: added test in `test_channels_webhook.py` (body 1,000,000+ bytes, under 3 MB); details:
  `test_error_details_of_five_thousand_bad_items_are_fifty_and_a_marker`, `..._a_long_key_from_the_body_is_cut`, `..._of_three_errors_are_unchanged`.
  Upload (sources leg): `test_an_upload_of_1_mb_is_not_cut_by_the_256_kb_body_limit` (padded DOCX, 201) and `test_a_1_mb_text_is_read_and_refused_for_its_length_not_for_the_body_limit`
  (TXT 422 `file_too_long`). The brief's literal "1 MB TXT is 201" is NOT what is tested (cannot hold: text over 60,000 chars is refused); accepted by reviewers.
AC3 PASS [checks; rest]: unit `test_rate_after_the_limit_is_429_with_retry_after_and_no_database_use`, `test_rate_publish_and_rollback_share_one_counter_and_brain_writes_another`,
  `test_limiter_counts_a_window_and_says_when_a_slot_frees`, `test_limiter_drops_the_key_of_an_empty_window`; integration
  `test_the_121st_brain_write_of_an_account_is_429_and_writes_nothing` (counts proposals/audit unchanged, window moved on a clock) and
  `test_the_21st_publish_or_rollback_in_ten_minutes_is_429_and_writes_nothing` (rest leg: 4 dots). Note: the publish test's "writes nothing" cannot fail by itself
  (wrong-hash publish writes nothing either way); 429 vs 409 is what proves the order (QA Q3, accepted). Six `approve/{kind}` routes are Brain-write limited (recorded deviation, route-table test `test_rate_route_table_limits_every_write_of_the_brain_and_no_read`).
AC4 PASS: `test_rate_one_account_at_its_limit_does_not_limit_another`, `test_rate_no_token_is_401_and_never_429`, route table above (no GET limited);
  integration `test_an_account_at_its_limit_does_not_limit_another_and_a_stranger_is_404` (body fixed to `{"city":"b"}` after QA Q1) and `test_no_token_is_401_and_never_429`; rest leg green.
AC5 PASS [rest]: `test_the_eleventh_business_is_409_and_writes_nothing`, `test_membership_of_others_and_other_accounts_businesses_do_not_count`,
  `test_two_creates_at_once_with_one_place_left_give_one_201_and_one_409` (3 dots in the rest leg); unit `test_cap_the_route_reads_the_setting`, `test_cap_takes_the_users_lock_then_counts_what_they_created`.
AC6 PASS [checks]: `test_settings_each_request_limit_has_its_default_and_its_bounds`, `test_body_the_cap_is_a_setting`, `test_error_details_limits_are_the_settings`,
  `test_rate_the_limits_are_settings`, `test_rate_the_publish_window_is_a_setting`, `test_cap_the_route_reads_the_setting`; all seven names present in `.env.example` lines 174-181 (grep).
AC7 PASS [checks vitest; e2e]: vitest green in checks (web 169 files passed); `he.json:165` and `en.json:165` `CreateBusiness.errorLimit` carry the approved Q4 words; e2e
  `business-limit.spec.ts` passed (log above): Hebrew alert, stays on /businesses/new, name, zone and category kept, 10 businesses unchanged; then `/en` the English line.
  Screenshot: the run uploaded no artifacts and I could not run the app, so I did NOT see the line rendered; `ui` look (RTL, phone width) is not verified by me, only asserted by the spec.
AC8 PASS [sources]: new tests `test_at_the_daily_cap_the_same_bytes_of_a_failed_or_stalled_source_are_429`, `test_under_the_daily_cap_a_failed_or_stalled_source_is_queued_again`,
  `test_at_the_daily_cap_a_queued_duplicate_is_still_200_with_no_job`, and the changed Storage-refusal test (now asserts 403 `forbidden`); `test_sources_routes.py` 31 passed, none skipped. I read the test body of the 403 case only through the reviewers' notes and the diff stat, not line by line.
AC9 NOT VERIFIED: owner's local run only (`MAX_BUSINESSES_PER_ACCOUNT=2 BRAIN_WRITE_RATE_LIMIT=3 make start`); I did not run it and do not claim it.

Unlisted tries (reasoned from tests, not run live): (1) a request at exactly 262144 bytes on a limited route passes (AC1 test); (2) a client-supplied `X-Request-ID` is kept on a 413 (`test_body_a_client_request_id_is_kept_on_a_413`). No live HTTP probe was possible here.

Definition of done: CI green on 1c1185c (met); settings in `.env.example` (met); contracts in sync (`make contract-check` is part of the green checks, met); docs `docs/security/README.md`, `.claude/rules/api.md`, `gotchas.md` touched per build log (not re-read in full by me).
Not met or open: BEFORE_PILOT entries for Q2 (counters in memory) and Q3 (per-account spend) are not written (orchestrator's file; `docs/security/README.md` points to them); UI screenshot of the create form not seen (no artifact, no stack).

Totals: 8 PASS (AC2 with the recorded deviation), 0 FAIL, 1 NOT VERIFIED (AC9, owner's).

---

## Outcome — written by the orchestrator

- Pull request: #170 (draft; CI green on 1c1185c, run 50087120693, all ten legs and `verify`). Criteria 1–8 pass in CI;
  criterion 9 is the owner's local run. Deviations: criterion 2's 1 MB upload is a padded DOCX (201) plus a TXT (422
  `file_too_long`, a TXT over 60,000 characters can never be 201); the six `approve/{kind}` routes are Brain-write limited too.
- Proposed board row (Done): `| T051 | Request limits and at most 10 businesses per account | security | full | #170 |`.
- Proposed `BEFORE_PILOT.md`: remove "T051", "Request limits", "Storage refuses an upload" and item (1) of "Phase 2 security
  pass" (done); add **"Rate counters in one process"** `security` · *before a second API process*: the Brain-write and publish
  counters live in the API process (N processes allow N times; a restart forgets): move them to Postgres or the edge (owner
  Q2); **"Per-account spend"** `security` `ai` · *before public sign-up*: 10 businesses add up to 10 ×
  `LLM_PLATFORM_PER_BUSINESS_CEILING_USD` to the platform sum (owner Q3, T323 Q4); **"Business cap in the database"**
  `security` · *if the Data API is turned on*: `authenticated` keeps INSERT on `businesses`/`business_members`, so the cap
  is the API's only (S1): enforce it in the database or drop the grant, index `created_by`; **"Words for 413/429"** `ui` ·
  *when those screens are next touched*: the details, review and publish screens show their generic error; **"Rate limits
  on the other write routes"** `security` · *before public sign-up*: chat, setup, simulation, inbox, billing.
- Proposed HANDOFF line: T051 (#170): a request body over 256 KB is 413 before parsing; per account 120 Brain writes/min and
  20 publishes/10 min (in memory); at most 10 businesses per account (Hebrew line on the create form); sources' cap and
  Storage 403 fixed. Owner: criterion 9 (`MAX_BUSINESSES_PER_ACCOUNT=2 BRAIN_WRITE_RATE_LIMIT=3 make start`).
- Docs changed: `docs/security/README.md`, `.claude/rules/api.md`, `docs/process/gotchas.md`.
