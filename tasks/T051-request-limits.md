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

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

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

---

## Verification — written by `verifier`

---

## Outcome — written by the orchestrator

- Pull request:
- Added to `BEFORE_PILOT.md`:
- Docs, rules or skills changed because of what we learned:
