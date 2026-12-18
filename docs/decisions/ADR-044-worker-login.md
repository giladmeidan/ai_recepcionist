# ADR-044: The worker's own login, `aibos_worker`

## Status

Accepted in part, 18 December 2026. D1, D3, D4, D5, D8 and D9 were approved with the T043 brief by the orchestrator within the owner's scope; D2, D6 and D7 are **decided (owner, 2026-12-18)**. Closes the "until T043" residual in ADR-017, ADR-018, ADR-020, ADR-032, ADR-033, ADR-039, ADR-040, ADR-041 and ADR-043 (dated notes added as the steps land). Step 1 (the roles, the grants, the throwaway fixture, the self-check) is built; the settings, the worker and the webhook door follow in steps 2 to 4.

## Context

The API and the worker share one login, `aibos_api`, which may SET ROLE to `aibos_queue` (ADR-018) and `aibos_job` (ADR-020). Code on a user-serving connection could therefore become the job role and read every business's rows, one ADR note after another called this the residual "until T043". A role cannot be split inside one process (ADR-020 rejected a role per business), so the separation has to be by login: the process that serves users holds the login that cannot switch, the process that runs jobs holds the one that can.

## Decision

1. **D1 Role shape.** `aibos_worker`: LOGIN, NOSUPERUSER, NOBYPASSRLS, NOCREATEDB, NOCREATEROLE, NOREPLICATION, NOINHERIT, no password in the file, owns nothing, member of exactly `aibos_queue` and `aibos_job` (SET true, INHERIT false, ADMIN false), not of `authenticated`. Both memberships are revoked from `aibos_api`, which is back to ADR-017's one (`authenticated`). The members of the job role and the queue role are exactly `aibos_worker` and the migration role, and `aibos_worker` has no member but the migration role (SET ROLE follows a chain, so a member of the worker can become both); the file refuses anything else, is re-runnable, and is pinned by name and SHA-256 in the test fixture (`CLUSTER_WIDE_PINS`, `PINNED_ROLES`).
2. **D2 The webhook (W1, decided, owner, 2026-12-18).** The webhook door gets its own engine on the worker login, built only where `WHATSAPP_WEBHOOK_ENABLED=1`; `connection_for` runs on it too. Live (`make start-live`): only the listener on port 8011 holds it. Residual, recorded on purpose: under `make start` and in e2e, the main API process serves the webhook and therefore holds the worker login; a process serving the webhook reaches what the worker login reaches. Built in step 4.
3. **D3 Settings.** `WORKER_DATABASE_URL` (the worker login, a password made once per machine); the worker uses it for every engine it builds and never `DATABASE_URL`, and refuses to start without it. Step 2.
4. **D4 Guards.** The API refuses a `DATABASE_URL` login that may SET ROLE the job or the queue role; the worker and the door refuse a login that may SET ROLE `authenticated`. Name-independent where possible. Step 2.
5. **D5 Function grants.** To `aibos_worker`: USAGE on `private`; EXECUTE on `billing_due_businesses`, `billing_collect_due`, `channel_connection_for_webhook` (all three revoked from `aibos_api`) and `platform_llm_spend` (kept for `aibos_api`). `aibos_enqueue_v1` stays `aibos_api`'s. Nothing on any tenant table.
6. **D6 ADR-020 Decision 6 (accepted, owner, 2026-12-18).** Out-of-process isolation removes the API login from the set that can switch; it does not close tamper-and-restore, which needs no role switch. The residual that remains is worker login's trust boundary: code on it (handlers, the door) can name another business mid-transaction, and the end check still catches a state left changed. `test_tamper_and_restore_commits_the_recorded_residual` stays and runs on the worker login.
7. **D7 `channel_credentials` (narrowed, decided, owner, 2026-12-18).** The brief recommended recording the job role's broad SELECT policy as a residual; the owner chose to narrow it. The policy `channel_credentials_select_job` is dropped and the job role's table SELECT revoked. `private.job_channel_token(business, connection, purpose)` (SECURITY DEFINER, `search_path=''`, owned by the migration role, EXECUTE for the job role only, PUBLIC revoked) returns the sealed token (key id, nonce, ciphertext) only where the business is the current job scope (`private.job_business_id()`), so any other business, no scope, or a stale marker returns no row. The self-check pins it in `DEFINERS`. **What this does and does not change.** The old policy already gave one business per transaction, so the per-business reach is the same, and under D6 code on the worker login that names business B and sets B's marker still gets B's ciphertext through the function. What changed: there is no table read left (no filter-less SELECT, no column or join the job could add), and the caller must name the connection and the purpose. The protection that remains against a stolen worker login is the key: `CONNECTION_CREDENTIALS_KEY` is absent from the live listener (`start-live` blanks it), so ciphertext alone opens nothing there. The Python caller (`modules/channels/token.py`) switches in step 3, because the shared database lacks the function until the merge window. `integration_credentials` (Google) is unchanged and is a candidate for the same treatment.
8. **D8 T321.** T043 changes no `authenticated` grant, and the Data API is off (`supabase/config.jsonc`, checked by `stack.sh`); ADR-043's note records it and the entry's trigger becomes "if the Data API is ever turned on".
9. **D9 Throwaway roles before the window.** The role file is absent from the shared cluster until the window, so the fixture's mode B makes four stand-ins per run (`t043a_` API login, `t043w_` worker login, `t043j_` job, `t043q_` queue), renames them into every file it applies, and drops only its own tag; refused under `CI` or `REQUIRE_WORKER_LOGIN`. The one real role it touches is the existing grant of `authenticated` to the API stand-in (the app role file does it, and an API login must be able to become `authenticated`); nothing real is granted to a stand-in in the other direction. `tests/support/migration_window.py` (`t043_state`) skips `real` cases before the window and fails a partly applied database. The stand-in logins carry `valid until` one hour after their run starts, so a run killed before its cleanup leaves a login that stops working by itself, and the fixture drops any `t043[awjq]_` role of an earlier run that no live database uses. The same migrations also narrow `proposals_insert_job` to a list: `kind in ('service','hours','policy','employee','faq')`, the five kinds a source can name (`sources/verify.py` `KINDS`, checked by a test). A kind added to the table later is closed to jobs until the list is widened on purpose, and the self-check pins the clause literally.

## Consequences

Good:

- A user-serving process holding `aibos_api` cannot become the job role or the queue role, by SET ROLE or `set_config('role')`: the self-check, a catalog test and a connection test each fail if it ever can.
- The job role no longer has a table read of the sealed WhatsApp tokens: the one path left is a pinned function that names the connection and the purpose and answers for the job's own business only. The per-business reach is the same as before (D6 applies to it); the key stays the protection against stolen ciphertext.

Bad:

- Two logins, two passwords, a new setting, and a guard to keep right; a forgotten engine on `DATABASE_URL` fails closed with 42501.
- Roles are cluster-wide: after the window an older checkout fails the exact-membership tests until `main` is brought in.
- Process-level residuals stay: tamper-and-restore on the worker login (D6), and the webhook in `make start` and e2e (D2).
- After the window the older role files (`queue_role`, `job_role`) cannot be replayed on that cluster: they re-grant the job and queue roles to `aibos_api` and their member checks refuse the worker. A `supabase db reset` there fails at them; start from a new cluster instead (`docs/process/gotchas.md`). The test fixture leaves both files out where `aibos_worker` exists.
- Mode B's stand-in API login holds `authenticated`, the one real role it touches; a run killed before cleanup leaves it, bounded by its one-hour `valid until` and swept by the next run.

## Alternatives considered

- **Direct table grants to the login.** A second policy target on every table.
- **A third login for the webhook (W2).** One more role, password and stand-in for little reach gained: the job role can enqueue anyway. A pilot entry.
- **A listener process in every mode for the webhook (W1b).** A fourth process in `make start` and changes to the simulator and e2e.
- **An enqueue-only webhook (W3).** Moves the store-once, lock and block logic out of the door; refused.
- **Record the `channel_credentials` residual (the brief's recommendation).** The per-business reach is the same either way; the owner chose the function, which removes the table read.

## Revisit when

A pilot or hosted deployment needs the webhook on its own login (W2), or any other policy gives the job role a table-wide read of a secret (the same function shape applies, `integration_credentials` first).
