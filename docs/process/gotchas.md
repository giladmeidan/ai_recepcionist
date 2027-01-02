# Gotchas

Traps that cost someone time and are not visible in the code you are about to change. One or two lines each;
delete a line when it stops being true. What is in flight today belongs in `HANDOFF.md`, not here.

The long handoff this came from, with notes on every Phase 0 task, is in git: `git show 8232273:HANDOFF.md`.

## Machine and commands

- Node 24 is required and agent shells may start on 20: `source ~/.nvm/nvm.sh && nvm use 24` before pnpm or a
  commit (the pre-commit hook calls pnpm). Docker Desktop must be running.
- Use `/usr/bin/make` (3.81). Never `make -i`; trust the `RESULT:` line.
- After pulling `main`: `make setup`, `make up`, then restart any dev server.
- Do not `brew upgrade uv`. The pin is in `pyproject.toml` and `ci.yml` together; a task bumps both.
- `make build` (so `make verify` and CI) needs network to Google Fonts: `next/font/google` downloads Inter, Heebo
  and IBM Plex Mono at build time. The browser never calls Google.
- One `make e2e` per worktree at a time; it shares `apps/web/.next` with `make build`.
- `make typecheck` does not check `tests/integration`; `make integration` runs `mypy tests/integration` first, so a type
  error there fails all three integration legs in CI in two minutes. Run `uv run mypy tests/integration` after editing them (T212).
- An eval set's `main` runs its own `asyncio.run`, and a real Claude client's pooled connections stay bound to the loop that
  opened them: a port shared across sets fails every other set with `ProviderUnavailable` in milliseconds (T212, `--set all`).
- Dependencies newer than pnpm's release-age cooldown are pinned back, not excepted.

## The shared local stack

- All worktrees use one stack, unless one ran `make up STACK=second` (T391; `docs/runbooks/local-stack.md`). A worktree has no `.env` until `make up` runs in it. Never run `make down`: a hook
  refuses it, and a restart is the owner's (`docs/runbooks/local-stack.md`, "Restart").
- Never a bare `supabase start`; `make up` supplies the per-machine secrets. `supabase status` fails in a
  worktree; use `make status`.
- A checkout older than the running stack's config must bring `main` in before `make up`, `make down` or
  `make verify`: an old `make up` can put the old config back. Last restart: 2026-12-02, for T029's redirect list.
- Older code fails the exact-membership tests on a database with newer migrations (T047's third membership of
  `aibos_api`). Bring `main` in first.
- T043 (ADR-044) moves the job and queue roles from `aibos_api` to a login of its own, `aibos_worker`, in one window.
  Before the window the real `aibos_api` still holds both roles, so the API's startup guard refuses it: a test that
  starts the app on the real `DATABASE_URL` (`TestClient(app)`) fails on the shared stack, and passes in CI and after the
  window. After the window an older checkout's worker (still on `DATABASE_URL`) cannot become the queue role ("cannot
  switch to the job queue role"), and it fails the exact-membership tests: bring `main` in first. A checkout whose `.env`
  has no `WORKER_DATABASE_URL` (written by `make up`, once the role exists) has a worker that refuses to start, and
  `make eval` refuses too, even for a set that opens no job scope: run `make up` in that worktree.
- On a new volume, restart the API and the worker after the first `make up`: pooled sessions keep the old setting.
- `SUPABASE_URL` must be the value `make up` writes (`http://127.0.0.1:54321`), not `localhost`; the token issuer is
  compared exactly.
- A Docker VM clock that drifts shows as `clock skew: the token was issued ...` in tests that sign up. Restart
  Docker Desktop.
- Interrupted test runs leave `t019q_`/`t019l_` roles, and a SIGKILL leaves `aibos_jobs_test_*` schemas (48 role
  pairs and 77 schemas counted on 2026-12-01). Clean up only when no pytest runs anywhere; the queries are in the
  Outcome of `tasks/T049-shared-stack-test-reliability.md`.
- Under `CI=true` on the laptop, the tenant-isolation `real` self-check fails while such schemas exist. Run it with
  `CI` unset.
- `test_queue_schema.py::test_the_function_queues_one_job_with_the_envelope_the_worker_checks[real]` fails while `make start` or a worker
  runs on the same stack: it commits one real job, and that worker takes it before the test reads it. Stop the app for the run (T351).
- `test_stack_surface.py::test_postgrest_is_off` can give 500 instead of 503 on the Mac, when Docker's own name lookup times out (T352); it
  passed in CI on the same commit. Not a pass on the Mac: only 503 proves that PostgREST is off.

## Database and migrations

- Migrations are applied and merged one at a time, and no unmerged migration stays on the shared database.
- A new tenant table is registered in `REGISTRY` (`tests/tenant-isolation/conftest.py`). `absent_on` there means
  "must be absent", not "may be": remove it in the change the merge window applies.
- A migration that creates or alters a role pins its file in `CLUSTER_WIDE_PINS` (`tests/support/throwaway_db.py`).
- After T043 (ADR-044) the older role files (`queue_role`, `job_role`) cannot be replayed on a cluster where `aibos_worker`
  exists: they grant `aibos_api` the job and queue roles again, and their own member checks refuse the worker as a member.
  Roles outlive a database, so a `supabase db reset` on that cluster fails at those files. Do nothing (the shared stack is
  never reset), or start from a new cluster (a new Docker volume, `make down` then a fresh `make up`: the owner's to run). The test fixture
  already leaves both files out where `aibos_worker` exists (`SUPERSEDED_ROLE_FILES`).
- The tests' `psql(database, sql)` (T239) is not psql: it cuts the script at `;` and sends each statement over a
  connection kept per database, so a psql backslash command, `COPY` or a `begin atomic` body raises; use `run_psql` (docker
  exec) for those, for `-1` and for `\warn`. Session state (`set`, temp tables, an open `begin`) is reset after each call.
- On the Supabase stack `postgres` is not a superuser: `alter table ... disable trigger all` is refused (it covers the
  foreign-key system triggers), though a native PostgreSQL run as superuser allows it (T458's CI). Use `disable trigger user`,
  or none where the table has no trigger of its own (an append-only table is kept so by grants, rule T6).
- Never call `auth.uid()` inside a `SECURITY DEFINER` function: a planted `pg_temp` type ran as `postgres` (ADR-019).
- A statement in a user transaction has 3 s, the whole transaction about 4.5 s. A deadline during COMMIT leaves the
  outcome unknown until T069.
- A migration that touches `storage` (T206, T378) is applied to the throwaway database against a stand-in
  schema (`stub_storage_sql` in `tests/support/throwaway_db.py`), which is not the real Supabase Storage.
  Never leave a test bucket or policy on the shared stack; clean a bucket through the Storage API, not SQL. Documents
  no longer use it (ADR-049).
- A role with no USAGE on schema `auth` cannot run a column default `auth.uid()`; the job role writes through
  defaults spelled with `pg_catalog` names (ADR-026). A test that pins a table's shape accepts the older one where
  `t206_applied(database)` is false (`real`, until the window); under `CI` or `REQUIRE_T206=1` that is a failure, and
  so is a declared-absent skip of the two new tables.
- T207's migration (`website_sources`) is applied to the throwaway database with the others; a test that pins the job role's
  grants or `knowledge_sources`' shape accepts the older one where `t207_applied(database)` is false (`real`, until the
  window); under `CI` or `REQUIRE_T207=1` that is a failure. Never apply it to the shared stack before the window.
- T318's migration (`channel_credentials`, `channel_connections.simulated` and the card's columns) is applied to the shared
  database (merge window, 2026-12-17); its tolerances (`absent_on`, `grants_until`, `PINS_NEED_FLAG`, the skips, the gate) are gone.
  Code that reads `simulated` (the worker's choice of adapter, `ensure_simulated_connection`) needs the migration, which the
  shared database now has.
- The worker sweeps stalled jobs at its start and every 60 s (T066): a test that leaves a job `doing` with a dead worker
  row sees it run again at the next start. Tests that start a worker on purpose against a stale job set the heartbeat
  themselves (`tests/integration/test_worker_process.py`).
- Applying a migration to the shared stack (the main one: `make up STACK=main` first in a worktree that used the second; take the slot first, workflow.md "Working in parallel"): apply it; run the zero-skip suite with the
  `REQUIRE_*` flags ([testing](testing.md)), with `JWT_SECRET` exported from
  `~/.config/aibos/stack-ai_recepcionist.env` and never printed; merge; release the slot (the next `make flow` or new session shows it is free).

## API, jobs and the model

- Adding a module, or changing the may-import table in `docs/architecture/overview.md` §3, means changing the contracts
  in the root `pyproject.toml` in the same pull request. `importlib` imports are not seen.
- A route or model change runs `make contracts` and commits the output.
- A job handler reaches the database only through `JobContext.session`. It has no access to a tenant table without a
  `to aibos_job` policy and a grant (ADR-020).
- A Procrastinate upgrade must re-check that the fetch orders by `priority, id` (job-queue runbook §2 step 7).
- `create_app()` with no arguments is the real process and builds the Claude port from the root `.env`; an app given settings
  never does (it gets the `llm` it is handed, or 503 `model_unavailable`). A test that needs a model passes a fake.
- `LLMPort` refuses any model but Haiku 5.5, has no budget in a process: the API and the worker read the platform's spend from `llm_calls` before each call and refuse past `LLM_PLATFORM_DAILY_CAP_USD` (T323, ADR-039; they do not start without it except under an explicit `APP_ENV=local`); `LLM_RUN_BUDGET_USD` is only for script runs (recordings, `make eval`, tests). Its first caller is
  the receptionist turn (T105). Re-recording cassettes needs the owner's go.
- Streaming (T105): an `error` event inside a stream arrives with HTTP status 200 (the SDK raises `APIStatusError` with
  `status_code` 200; map it by `body["error"]["type"]`), a streamed message has no `_request_id` (read the `request-id`
  header), and `httpx.ASGITransport` returns only when the whole body is done, so a test about WHEN something happens drives
  the ASGI app by hand (`tests/integration/test_receptionist_routes.py`, `Driven`). A reader that is slower than the model
  sees fewer `partial` events (each holds the whole text), by design. Starlette only cancels the body of a disconnected
  client for ASGI spec below 2.4; the turn does not depend on it (it is not cancelled by a disconnect either way).
- Cassettes of the receptionist (`tests/integration/cassettes/receptionist/`) are replayed by `make integration`, not by
  `make llm-replay` (the tool loop needs the stack). A change to the prompt, a tool text or a schema makes them stale: delete
  the files, name them in `PENDING_RECORDING`, and run `make record-receptionist` (three conversations, about 14 real calls, under a cent, cap 0.25 USD,
  the orchestrator's go), which refuses over an existing cassette. A wrong `check_*` after the calls is fixed on replay. The prompt holds a service's id, so the demo document's ids are made in a fixed order (`tests/support/demo_document.py`) and the eval harness's salon hash leaves them out.
- The setup interview's cassette (`tests/integration/cassettes/interview/`) is replayed by `make integration` too; a change
  to `interview-extract` or `interview-ask` (a version bump) makes it stale: delete it, and `make record-interview` (8 real
  calls, cap 0.25 USD, the orchestrator's go). The interview's evals are `make eval EVAL_ARGS="--set interview"`
  (`scripts/interview_evals.py`), on the stack's T203 tables.
- `GET /onboarding-status` lists `candidates`: everything the setup agent may ask in the step, ranked without the turn's
  follow-up. A turn's own question is picked from the top three of a ranking that follows up what was just said, so it is
  often not `candidates[0]`; the screen treats a stored question as standing while it is anywhere in `candidates` and not
  skipped (`apps/web/src/setup/view.ts`). Cutting the list to three again makes the screen ask twice.
- uvicorn waits for open connections (a browser listening to a chat stream is one) before the app's shutdown runs. Every place
  that starts the API for a person passes `--timeout-graceful-shutdown 2` (`scripts/start.sh`, the README), so the receptionist's
  running turns are ended `interrupted` inside the script's 10 s kill (`test_receptionist_wiring.py` pins the sum).
- Request limits (T051): a request body over `REQUEST_BODY_MAX_BYTES` (256 KB) is 413 `request_too_large` from a middleware, with
  no token, no database and no handler; only the WhatsApp webhook (3 MB) is exempt, by method and
  full path template, so a test or script that posts more than 256 KB to any other route gets 413. The rate limits (Brain
  and diary writes, publish, draft starts) count per account in the database (ADR-050): every API process on one database shares them
  and a restart forgets none, so a test that runs many writes for one account must raise the limit (`BRAIN_WRITE_RATE_LIMIT`), age the rows of `private.limit_uses`, or hand `create_app` a `MemoryLimits` with its own clock.
  A business created by SQL counts toward `MAX_BUSINESSES_PER_ACCOUNT` by its `created_by`, whether or not it has a member row.
  A 1 MB TXT is never read: text over 60,000 characters fails the source `file_too_long`, so a test of a large upload pads a DOCX.
- The root `.env` holds the owner's real `ANTHROPIC_API_KEY`. Agents never read, print or copy it.

- A worker running older code (for example `make start` left running in another checkout) takes queued jobs of kinds it
  does not know and marks them failed. A branch that adds a job kind is verified with no other worker on the queue, and
  every `make start` is restarted after the merge (T315).
- A structured Haiku call needs `max_tokens` of at least about 2000: thinking counts against it, and a `max_tokens` stop is an
  error, not a short answer (T229's judge at 600 lost 5 calls).

## Web

- Open the app at `http://127.0.0.1:3000`, not `localhost`, whenever a flow returns from a provider: Google's redirect URI for
  the calendar (T303) is `http://127.0.0.1:3000/auth/google-calendar`, and a session cookie made on `localhost` is not sent
  there, so the return arrives signed out and the connect is refused.
- A new page puts `HeaderFrame` or `AppSidebar` around itself; a signed-in page with `HeaderFrame` passes `account`.
  `frames.test.ts` and `account-entries.test.ts` fail otherwise.
- Never put a `loading.tsx` or a `<Suspense>` above `businesses/[id]`, `businesses/new` or `reset-password`: a 404 or a
  redirect becomes a 200 (`route-boundaries.test.ts`).
- Never add `serverActions.allowedOrigins`.
- Framing headers (`frame-ancestors 'none'`, `X-Frame-Options: DENY`) live in `next.config.ts` `headers()`, not the proxy;
  Next's own internal 308s (repeated or trailing slash, `/api/x/`) carry none, their targets do (T038).
- Next 16.4.6 workarounds to recheck on any Next upgrade: `experimental.globalNotFound`, `skipProxyUrlNormalize`, and its
  own 308 for `//` and `\` before the proxy runs (`curl --path-as-is`).
- `dynamicParams = false` in `[locale]/layout.tsx` covers the pages below it and is incompatible with `cacheComponents`. Since the home page
  reads the session (T228), Next no longer applies it to `/[locale]` itself: a missing file at the root gets our 404 from the `afterFiles` rewrite in
  `next.config.ts`.
- The proxy runs twice for one-segment static-file paths; what is added there must be safe to run twice.
- A change to the proxy or the session cookie names must keep `isRecoveryCallbackPath`, `createExchangeClient` and
  `requireRecoverySession` working. The recovery link works for 5 minutes, so T095 lands before any real owner uses it.
- The setup screen (T203) reuses the playground's relay and flows: `chat/relay.ts` (`relayInterview`), `chat/flow.ts` and
  `chat/client.ts` (`streamEvents`) are generic over the turn and the event. A change there is tested by both screens.
- A new business lands on `/businesses/<id>/setup` (T203), not on its overview: a test that creates one through the form
  expects that address.
- Test users: made with SQL as `psql -U postgres` in the db container, with a unique prefix, and deleted afterwards.

## GitHub

- The repository is public, so commit emails and paths in task files are public too. There is no licence.
- GitHub's auto-merge is allowed on the repository, but we do not use it: it would merge without `flow.py land` (the `land` skill). Using it is the owner's call.
- GitGuardian is not a required check and fails on known false positives (inbox item T043-1 until the owner marks
  them). Read any other hit.
- `docs/references/` came through a summarising tool; confirm a detail before you rely on it.
