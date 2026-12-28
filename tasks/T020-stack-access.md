---
id: T020
title: Stack access surface
group: phase-0
track:
tags: security
depends: T006 (done), T007 (done)
touches:
status: done
lane:
branch: task/T020-stack-access
pr: 29
done: 2026-11-28
waits:
spend:
---
# T020 — Stack access surface: per-machine local secrets, PostgREST and Studio off, database hardening

| | |
|---|---|
| Phase | 0 — Foundation |
| Tags | `security` |
| Depends on | T006 (done), T007 (done) |
| Branch | `task/T020-stack-access` |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by `planner`

### Goal

The local stack stops trusting secrets that ship inside every copy of the Supabase CLI. Each
machine gets its own JWT signing key, JWT secret, API keys and `aibos_api` password. They are
generated locally, never committed, and written into every worktree's `.env` by `make up`. The
stack exposes only what the product uses: Postgres, Auth, Storage and the mail catcher. PostgREST,
Studio and pg_meta are off, and the database holds no readable copy of the JWT secret.

This serves the Phase 0 exit criteria "the tenant-isolation suite proves user B cannot read or
change business A's rows" and invariant 3 (no user path can bypass RLS). Neither means much while
anyone can sign a user token or a `service_role` token with a public key.

**Why it matters now (checked 2026-11-28 on the shared stack, CLI 3.4.0):**
- The running JWKS (`GET :54321/auth/v1/.well-known/jwks.json`) serves one ES256 key, `kid`
  `b81269f1-21d8-4f2e-b719-c2240a840d90`. That key, **private part included**, is built into the
  CLI binary as its default signing key (a JWK constant with `d` set). The key behind it is
  public, so anyone can forge a user token that T007's API accepts (`GET /v1/me` returns 200).
- `auth.jwt_secret`, `publishable_key` and `secret_key` are the CLI's built-in defaults. With the
  default secret key, Kong gives anyone `service_role`, which bypasses RLS on Storage.
- The CLI's database init runs `ALTER DATABASE postgres SET "app.settings.jwt_secret"`, so
  `current_setting('app.settings.jwt_secret', true)` is readable by every role (S10).
- `alter role "aibos_api" password '<clear text>'` (`scripts/stack.sh`) is recorded in the Postgres
  log (`log_statement = ddl`, S8). It is **also stored in `extensions.pg_stat_statements`**
  (`track_utility = on`). I counted one row holding the clear-text statement, read with the value
  masked.
- `supabase_admin` has default ACLs in `public` that grant all privileges on tables, sequences and
  functions to `anon`, `authenticated` and `service_role` (S3). `postgres` is not a member of
  `supabase_admin`, so **no migration can change them**. Only a superuser session can.

### Hard rules for this task

- Nothing paid, no new accounts, no real secrets committed. Generated values live only outside
  the repository (and in git-ignored `.env` files). Never print one: not in the build log,
  evidence, CI logs or command output. Compare values with commands that print only
  `match`/`differ` or a count.
- **Never restart, stop or reset the shared stack** (`make down`, `supabase stop`, `supabase start`
  in a checkout of project `ai_recepcionist`, `db reset`, a config reload). Never run
  `ALTER ROLE ... PASSWORD`, `ALTER DATABASE` or `ALTER DEFAULT PRIVILEGES` against the shared
  database. Read-only queries and `make status` are fine. `make up` on this branch against the
  shared stack is allowed only to prove criterion 16 (it must change nothing). All other proof
  runs on the probe stack (Test plan) or in CI.
- Never merge, never bring `main` in, never edit `tasks/BOARD.md` or `HANDOFF.md`. One pull
  request, this task only.
- No migration (T019 is the only migration writer right now), no `Makefile` change (T019 and T021
  own it), no `.github/` change. Do not touch `apps/web` (T028), `apps/workers` or `core/jobs`
  (T019), or `modules/identity`, `core/db.py` and `core/health.py` (T030).
- Real Claude API calls: none needed.

### Design

**D1. Where the per-machine secrets live.** They live in one directory per machine, outside every
checkout: `$HOME/.config/aibos/` (mode 700). It holds two files per `project_id`, each mode 600 and
a regular file, never a symlink:
- `stack-<project_id>.env`, with exactly these lines:
  `AIBOS_STACK_JWT_SECRET` (at least 32 random bytes, hex), `AIBOS_STACK_PUBLISHABLE_KEY` and
  `AIBOS_STACK_SECRET_KEY` (random, in the shape the CLI accepts: `sb_publishable_…` and
  `sb_secret_…`, see F7), and `AIBOS_API_DB_PASSWORD` (at least 32 random bytes, hex, so it is
  URL-safe in `DATABASE_URL`).
- `stack-<project_id>-signing-keys.json`: a JSON array holding one ES256 private JWK, made by
  `supabase gen signing-key --algorithm ES256`. When `signing_keys_path` is not configured, the
  CLI prints the JWK to stdout; when it is, the CLI writes the configured file with mode 600.
  Capture the output straight into the file, never to the terminal.
- A test-only override, `AIBOS_SECRETS_DIR`, points the script at a scratch directory, in the same
  way that `ENV_FILE` and `STACK_APP_ROLE` already work. The `project_id` read from config is
  checked against `[A-Za-z0-9_-]+` before it becomes part of a path.
- Why here: clones and worktrees share one stack per `project_id` (they share the lock
  `$HOME/.cache/aibos/stack-<id>.lock` already), so the secret must be per machine and per
  project, not per checkout.
  - Rejected: the git common dir (`<main>/.git/aibos/`). A second clone with the same
    `project_id` would get different secrets from the stack it shares.
  - Rejected: `$HOME/.cache`. Caches get cleaned, and a lost file means new secrets that no
    longer match the running stack.
  - Rejected: per-worktree copies as the source of truth. Copies would drift apart.

**D2. Generation.** Only `make up` generates (`scripts/stack.sh up`), only when a file is missing,
under the existing `take_lock`, with `umask 077`. Each file is written to a temporary file in the
same directory and moved into place. A second caller that waited on the lock re-checks and finds
the files.
- It never overwrites or "repairs" an existing file. A file that exists but lacks a key, has an
  empty or malformed value, is a symlink or is not a regular file ends in `STACK: fail`, names the
  file and the fix, and leaves `.env` untouched. A directory or file with looser modes is
  tightened by `up` with a printed note; `status` only warns about it.
- Randomness comes from `/dev/urandom` through POSIX tools (`od`, `tr`, `base64` or
  `openssl rand`, whichever the builder shows works on both macOS and ubuntu-24.04). A missing tool
  fails with its name.
- `make status` never creates or changes anything there. When a file is missing it reports
  `FAIL secrets … run make up`.

**D3. How the stack gets them.** `supabase/config.jsonc` refers to them by `env()` only:
`auth.jwt_secret`, `auth.publishable_key` and `auth.secret_key` are `env(AIBOS_STACK_…)`, and
`auth.signing_keys_path` is `env(AIBOS_STACK_SIGNING_KEYS_PATH)`, an absolute path to the
per-machine JWK file (F1). `scripts/stack.sh` loads the per-machine file into the **environment**
of every `supabase` call it makes (`sb()` and `read_status`). Values go in the environment, never
on a command line. The CLI's own environment wins over any `.env` file (CLI 3.4.0 reads
`supabase/.env*` and the root `.env*` for `env()`; the shell wins). No secret value is in the
committed config.
- Rejected: `SUPABASE_AUTH_*` override variables with no `env()` in the config. The config would
  no longer show where the values come from.
- Rejected: hard-coding per-machine values into a git-ignored copy of the config. The CLI reads
  one config.

**D4. How every worktree's `.env` gets them.** `make up` already writes four lines into the
worktree's root `.env` and leaves every other byte alone (`scripts/stack.sh` `sync_env`, which
follows a symlinked `.env`):
- `SUPABASE_URL` (from `status -o env` `API_URL`)
- `SUPABASE_PUBLISHABLE_KEY` (`PUBLISHABLE_KEY`)
- `SUPABASE_SECRET_KEY` (`SECRET_KEY`)
- `DATABASE_URL` (`DB_URL`, with the credentials swapped to `aibos_api:aibos_api_local`)

The same four keys stay; only their sources change. The two keys and the password now come from
the per-machine file. The URL host, port and database still come from `status -o env`. When
`status` reports keys, they must equal the per-machine ones, or the run fails with "the running
stack uses different keys than `<file>`; restart needed". No new key is added to `.env`. The JWT
secret and the signing key never go into any `.env`, because the API and the web app do not need
them. Every worktree gets the values by running `make up`. That command does not restart a healthy
stack, so it is cheap and safe in any worktree.

**D5. Manual CLI calls in a worktree** (`pnpm exec supabase --agent no migration up` and
`migration list`, used by the `db-migration` skill and by T019 right now) must keep working
without the variables in the shell (F1 finds out what the CLI does with an unset `env()`).
- If they fail or misbehave, `make up` also writes a CLI-only `supabase/.env.local` (mode 600,
  already git-ignored by `supabase/.gitignore` and the root `.env.*` rule) from the per-machine
  file. Record which case holds.
- Never start the stack with `supabase start` directly: an unset `env()` may start it with the
  literal placeholder as a secret. The `keys` health line (D7) catches that.

**D6. Database hardening done by `scripts/stack.sh up`, not by a migration.** It runs after the
stack is healthy and before `.env` is written, idempotently, with SQL sent on **stdin**, never in
`-c` arguments.
- **S8 and Q5:** set `aibos_api`'s password to `AIBOS_API_DB_PASSWORD` so that the clear text
  reaches neither the Postgres log nor `pg_stat_statements`, nor any host or container argv.
  - Preferred: psql's `\password aibos_api` inside the DB container, fed on stdin. It computes the
    SCRAM-SHA-256 verifier on the client side, so only the verifier is sent. It runs as `postgres`,
    which holds ADMIN on the role (T006 C10; CI proved it).
  - Fallback, if `\password` cannot read a non-tty stdin (F10): the CLI's own pattern (its
    `Database.reconcileContainerPassword`). That is a `supabase_admin` session over the
    container's local socket (`pg_hba` `local all supabase_admin trust`), with `BEGIN; SET LOCAL
    log_statement='none'; SET LOCAL log_min_error_statement='panic'; SET LOCAL
    log_min_duration_statement=-1; SET LOCAL log_min_duration_sample=-1; SET LOCAL
    pg_stat_statements.track_utility=off` (check that it can be set) before the `ALTER ROLE`.
    `postgres` cannot set these (`has_parameter_privilege` is `f` for all four).
- **S10:** `ALTER DATABASE postgres RESET "app.settings.jwt_secret"` as `postgres`, which owns the
  database. `app.settings.jwt_exp` may stay. No function in the database reads `app.settings.*`
  (checked: `pg_proc` has none). F5 checks whether the CLI sets it again at every start, which is
  why `make up` resets it every time.
- **S3:** `ALTER DEFAULT PRIVILEGES FOR ROLE supabase_admin IN SCHEMA public REVOKE ALL ON TABLES,
  SEQUENCES, FUNCTIONS FROM anon, authenticated, service_role`. This needs a superuser, so it runs
  as `supabase_admin` over the container's local socket. Keep `postgres`'s entries. Realistic path
  this closes: supautils runs `create extension` as `supabase_admin`, so an extension's objects in
  `public` would be granted to `anon` and `authenticated`.
  - Rejected: the global `FOR ROLE supabase_admin REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC`. It
    would change Supabase's own future internal functions. Record it as a residual instead.
- **Gate:** steps D6 and D4 run only when the running stack is the hardened one, meaning every
  `keys` and `off` check in D7 passes. A T020 checkout on today's stack must never change the
  `aibos_api` password, or it would break every other worktree's `DATABASE_URL`. After the
  restart, a pre-T020 checkout's `make up` sees `FAIL api` and so never resets the password to
  `aibos_api_local`. Together these rule out password ping-pong between old and new checkouts.
- These are statements a local dev script runs once per `make up`. They are never in
  `DATABASE_URL` or API code. The superuser is used only for the two fixed statement groups above.

**D7. `stack.sh` health lines follow.** Ports are read from `config.jsonc` (`api.port`, `db.port`,
`studio.port`, `local_smtp.port`), as `project_id` already is. This fixes T002 R8, and it lets the
probe stack run on other ports. Lines:
- **`postgres`, `auth`, `storage`, `mailpit`:** as today. Auth and Storage are probed with the
  per-machine publishable key and secret key.
- **`api` becomes `data api`:** ok when no `supabase_rest_<id>` container runs and
  `GET <api>/rest/v1/` does not answer 200 (record the code). FAIL otherwise.
- **New `keys`:** ok when the JWKS holds exactly the per-machine key's `kid`, alg ES256, and no
  other key. FAIL, naming the restart, when it holds the CLI's demo `kid`
  `b81269f1-21d8-4f2e-b719-c2240a840d90` or any other key.
- **New `db`:** ok when `app.settings.jwt_secret` is absent and `supabase_admin`'s defaults in
  `public` name no `anon`, `authenticated` or `service_role`. `up` fixes these first (D6);
  `status` only reports.
- **New `secrets`:** the per-machine files are present with the right modes.
- **`studio`:** the line goes. Studio and pg_meta join the `off` line (realtime, edge runtime,
  analytics, pooler, PostgREST, Studio, pg_meta not running). If Studio or pg_meta runs while
  this checkout's config has `studio.enabled: false`, print a `WARN studio` line
  ("unauthenticated SQL on port <studio.port>; turn it off when done, see runbook"). It never
  sets `UNHEALTHY`.
- **Restart message:** when the running stack does not match the config (PostgREST running, demo
  `kid`, keys differ), the FAIL lines say what to do: "the stack still runs the old config: restart
  it with `make down && make up` when nothing else is using it (in this project the orchestrator
  schedules it)". `make up` never restarts a stack whose containers all run (T002 R1); it reports
  `STACK: unhealthy`, exits 1 and leaves `.env` byte-identical.
- **Masking:** `mask()` also replaces the literal per-machine values, besides today's `sb_` and
  `eyJ` patterns. Values are hex or base64url, so they are safe in a `sed` pattern; say how this
  is ensured. Fix S5 from T002: strip ANSI codes before matching the `cli_progress` marker. With
  real secrets, a missed marker would print the status box unmasked.

**D8. Config switches.** In `supabase/config.jsonc`:
- `api.enabled: false` and `api.auto_expose_new_tables: false`
- `studio.enabled: false`
- the four `env()` lines (D3)
- comments that say why, and point to the runbook

- `auth.minimum_password_length` from `6` to `8`: T028's W12, folded into T020 by the owner
  (relayed by the orchestrator, 2026-11-28). It is applied by the same orchestrator-scheduled
  restart.

Auth checks the length only when a password is set (sign-up, a password change, a recovery).
Existing test accounts with 6- or 7-character passwords therefore keep signing in after the
restart; criterion 22 proves this on the probe. T028 (sign-in) enforces no minimum, and the T031
sign-up form checks 8 itself, so no other task waits on T020's timing.

Mailpit stays on (T029 needs it), Storage stays on, and realtime, edge runtime and analytics
stay off. Do not change `auth.additional_redirect_urls` (T029).

**D9. Studio on request.** The runbook gives the exact steps:
1. Set `studio.enabled` to `true` in the main checkout's `supabase/config.jsonc` (never commit it).
2. Restart: `make down && make up`, scheduled by the orchestrator.
3. Use Studio. Every checkout's `make status` shows `WARN studio` meanwhile.
4. Revert the line and restart again.

pg_meta follows Studio, or else F4 records the `-x postgres-meta` form. No new `Makefile` target.

**ADR.** None needed. PostgREST off applies overview §2 (`apps/web` must not query Postgres
tables directly). The secrets layout is local dev tooling, reversible by reverting the config and
deleting the directory. Record it in `docs/references/supabase-local.md` and the runbook.

### Facts to establish first (on the probe stack, before writing most of the code)

These were found in the CLI 3.4.0 bundle while planning, but not exercised. Record each result,
with the date, in `docs/references/supabase-local.md` ("Verified on the installed CLI"). If one
breaks the design, stop and report it to the orchestrator with the fallback below. Do not
improvise.

- **F1.** `env()` resolves from the process environment for `auth.jwt_secret`, `publishable_key`,
  `secret_key` and `signing_keys_path` (absolute path). Find out what `start`, `status`, `stop`,
  `migration list` and `migration up` do when the variable is unset: error, warning, or a literal
  `env(...)` value. Fallback if `signing_keys_path` takes no `env()`: a fixed `./signing_keys.json`.
  Add it to `supabase/.gitignore`, and have `make up` copy the per-machine file into each worktree
  (mode 600).
- **F2.** Does `status -o env` take `PUBLISHABLE_KEY`, `SECRET_KEY` and `JWT_SECRET` from the config
  (environment) or from the running containers? Are the key lines still printed with PostgREST,
  Studio and pg_meta off?
- **F3.** With `api.enabled: false`: which containers stop (Kong must stay, because Auth and Storage
  are behind it), and what `/rest/v1/` and `/graphql/v1` answer.
- **F4.** With `studio.enabled: false`: does pg_meta stop too, and what does Kong's `/pg/` route
  answer?
- **F5 (decides the restart).** Change `jwt_secret`, the keys and the signing key on an existing
  volume, then run `make down && make up`:
  - Does `start` accept it, or does it refuse? The bundle has "Credential override … conflicts
    with the saved stack value".
  - Do the data survive (a user in `auth.users` and a row in a table)?
  - Is `app.settings.jwt_secret` set again at every start, or only at initdb?
  - Are the role passwords reconciled?
- **F6.** What `auto_expose_new_tables: false` does on a fresh volume and on an existing one, and
  whether it already covers `supabase_admin`'s rows (then the S3 statement is a no-op, keep the
  check).
- **F7.** Which publishable and secret key format the CLI and Kong accept (the defaults look like
  `sb_publishable_` + 22 base64url characters + `_` + 8 characters). Is there a checksum?
- **F8 (security-critical).** After start, the JWKS lists **only** the per-machine key: the demo
  key is not added as a verify-only key. A token signed with the demo key gets 401 from Auth
  (`GET /auth/v1/user`) and from the API. If the demo key is still listed, stop: T007 would still
  accept it.
- **F9.** A real user token still has `iss` `http://127.0.0.1:54321/auth/v1`, `aud`
  `authenticated`, ES256 and a `kid`, so T007 accepts it unchanged.
- **F10.** psql `\password` reads the new password from a non-tty stdin under `docker exec -i`.
- **F11.** Auth and Storage health hold with PostgREST off and `app.settings.jwt_secret` reset.

### In scope

- D1 to D9: per-machine secret generation and storage, `env()` lines in the config, the `.env`
  sync from the per-machine file, the gated database hardening (S3, S8 including
  `pg_stat_statements`, S10), the `aibos_api` password per machine (owner Q5), PostgREST off and
  `auto_expose_new_tables = false`, Studio and pg_meta off with a documented on-switch, new and
  changed health lines, ports from config (T002 R8), masking and the ANSI marker fix (T002 S5).
- `auth.minimum_password_length` 6 → 8 (W12, the owner's choice), applied by the same restart.
- A new read-only integration test file, `tests/integration/test_stack_surface.py` (Test plan),
  that pins the hardened surface in `make verify` on every pull request. No change to
  `tests/integration/conftest.py`: other tasks edit it, so keep any fixture local to the new file.
- Docs:
  - `docs/references/supabase-local.md`: F1–F11, and correct "Not verified" and
    "Recommended approach", which still say "HS256 fallback". Add a hosted-parity note for M4:
    `supabase_admin` defaults and the Data API toggle on hosted.
  - New `docs/runbooks/local-stack.md`: where the secrets live, what `make up` does, Studio on and
    off, rotating the secrets (delete the files, then restart), recovering from a lost file, and
    the restart procedure below. Add one line to `docs/references/README.md` only if a row
    changes; add the runbook to `docs/runbooks/README.md`.
  - `README.md`: the `make up` row (no Studio), the URL line, and "Local network exposure" (keys
    and JWT secret are per machine now; Postgres is still `postgres`/`postgres`).
  - `.env.example`: only a new comment-only section headed `# --- Supabase local: per-machine
    secrets (T020) ---`, with no new keys, saying the values are per machine, generated by
    `make up`, and kept in `~/.config/aibos/`.
- The restart rehearsal on the probe stack, and the restart plan below, in the Build log.

### Out of scope

- Any migration. Neither S3 nor S10 needs one: S3 cannot be done by `postgres` at all, and S10 is
  a CLI-local setting.
- A per-machine `postgres` password (`db.password`, which CLI 3.4.0 appears to support). It is not
  in the row; see Open question 1.
- `supabase_functions.hooks` and `.migrations` being writable by `authenticated` (T006 note). It is
  not in the row; see Open question 5.
- Removing `SUPABASE_SECRET_KEY` from `.env` (Open question 4).
- `tests/integration/test_identity.py`'s HS256-with-the-real-secret test, which still skips
  because `.env` has no JWT secret, on purpose. A follow-up row could make it read the per-machine
  file.
- The Docker port binding (T002 S1/S7: the owner's Docker setting), Supavisor, TLS, `db reset`.
- `Makefile`, `.github/`, `apps/*`, `core/*`, `packages/*`, `tasks/BOARD.md`, `HANDOFF.md`,
  `CLAUDE.md`, `.claude/`.
- Restarting the shared stack. The orchestrator does it (Restart plan).

### Acceptance criteria

Conventions:
- `SUPA` = `pnpm exec supabase --agent no`.
- `SEC` = `$HOME/.config/aibos/stack-ai_recepcionist.env` (or the probe's `AIBOS_SECRETS_DIR`).
- `DB` = `docker exec -i supabase_db_<project_id> psql -U postgres -d postgres -X -tA`, with SQL
  on stdin.
- `$SCRATCH` is the session scratchpad.

Never print a value. Write a value to a mode-600 scratch file and use `grep -cFf`, or print
`match`/`differ`.

Where each criterion is proved:
- **[pre]** before the restart: the probe stack and/or the pull request's CI run.
- **[post]** on the shared stack after the orchestrator's restart.
- **[now]** on today's shared stack, read-only.

*Generation and storage*

1. [pre] A first `make up` with an empty secrets dir creates the dir (mode 700) and both files
   (mode 600, regular files). The env file has exactly the four keys, each value of the required
   length and shape:
   `stat -f '%Lp %HT'` (or `stat -c` on Linux), `awk -F= '{print $1, length($2)}' "$SEC"`. The
   JWK file parses as an array of one ES256 key with `d`: a Python one-liner that prints `kty`,
   `crv`, `alg`, `kid` and `has_d`.
2. [pre] A second `make up` leaves both files byte-identical (`shasum` before and after). Two
   `make up` started together against an empty probe secrets dir leave one consistent set: both
   exit 0, and the probe's JWKS `kid` equals the file's `kid`.
3. [pre] Unhappy paths, each giving `STACK: fail - …` naming the file and the fix, exit 1, with
   `.env` unchanged (`cmp` against a copy) and the file not regenerated:
   - the file is missing one key;
   - a value is empty;
   - the file is a symlink;
   - the JWK file is not valid JSON.

   With loose modes (644), `make up` tightens them and prints a note. With `HOME` unset, it fails
   as today. `make status` with an empty secrets dir prints `FAIL secrets`, creates nothing
   (`find "$AIBOS_SECRETS_DIR" -newer <stamp>` is empty), and exits 1.
4. [pre] No value is in git or in output:
   - `git grep -cFf <values file>` finds nothing on the branch;
   - `make secrets` passes;
   - `make up 2>&1 | grep -cFf <values file>` is 0, on the probe and in CI's `make up` step;
   - `gh run view <id> --log | grep -cE 'sb_secret_[A-Za-z0-9]'` is 0.
   - `.github/workflows/ci.yml` is unchanged and has no `secrets.` reference.

*Distribution to worktrees*

5. [pre/post] After `make up` in a worktree:
   - its `.env` `SUPABASE_PUBLISHABLE_KEY` and `SUPABASE_SECRET_KEY` equal the per-machine values;
   - `DATABASE_URL`'s user is `aibos_api` and its password equals `AIBOS_API_DB_PASSWORD`, checked
     by a script that prints `match`/`differ` per key;
   - every other line of `.env` is unchanged (`diff` of the other lines, as in T002);
   - two worktrees end with identical four lines (compare the extracted lines; print
     `match`/`differ`).
6. [pre/post] In a worktree after `make up`, `$SUPA migration list` exits 0. On an up-to-date
   database, `$SUPA migration up` prints `Local database is up to date.` and exits 0. Neither
   prints key material. Record whether D5's `supabase/.env.local` was needed.

*The running stack uses the per-machine secrets*

7. [pre/post] The JWKS holds exactly one key. It is ES256, its `kid` equals the `kid` in the
   per-machine JWK file, and it is not `b81269f1-21d8-4f2e-b719-c2240a840d90`:
   `curl -s <api>/auth/v1/.well-known/jwks.json | python3 -c '…print(kids)'`.
8. [now, pre, post] A forged user token signed with the CLI's demo key:
   - [now] the API (`GET /v1/me`, API started from this branch against the shared stack) answers
     **200**, the "before" evidence;
   - [pre, on the probe] the API gives 401 and Auth (`GET /auth/v1/user`) gives 401;
   - [post] both give 401 once the running API has been restarted or 300 s have passed (T007's key
     cache).

   A fresh token from a sign-up with the per-machine publishable key gives 200. Ways to forge it
   (record which works):
   - `$SUPA --workdir "$SCRATCH/demo" gen bearer-jwt --role authenticated --sub <uuid>
     --payload '{"aud":"authenticated","iss":"<api>/auth/v1","is_anonymous":false}'` in a scratch
     workdir with a default config (check that the header is ES256 with the demo `kid`);
   - or a token issued by the shared stack before the restart and saved by the orchestrator
     (Restart plan step 2).
9. [pre/post] The CLI's default keys stop working. The default publishable key against
   `GET <api>/auth/v1/settings`, and the default secret key against `GET <api>/storage/v1/bucket`,
   are each refused (401 or 403, record which). The per-machine keys give 200.
   - An HS256 `service_role` JWT signed with the CLI's default JWT secret is refused at
     `GET <api>/auth/v1/admin/users` and at Storage. Mint it with PyJWT from the venv.
   - Take the default values from the CLI binary with `grep -ao` into a scratch file. Never commit
     them; GitGuardian flags them.

*Database hardening*

10. [pre/post] `app.settings.jwt_secret` is gone:
    - as `aibos_api` (through `DATABASE_URL`), `select current_setting('app.settings.jwt_secret',
      true)` is NULL or empty;
    - `select (select string_agg(split_part(c,'=',1),',') from unnest(setconfig) c) from
      pg_db_role_setting where setdatabase = (select oid from pg_database where datname =
      'postgres') and setrole = 0` does not list it.

    [pre] On the probe, put it back (`ALTER DATABASE postgres SET "app.settings.jwt_secret" TO
    'x'`); one `make up` removes it, and `make status` reports `FAIL db` before that `make up`.
11. [pre/post] `select pg_get_userbyid(defaclrole), defaclobjtype, defaclacl::text from
    pg_default_acl where defaclnamespace = 'public'::regnamespace` shows no `anon=`,
    `authenticated=` or `service_role=` in any `supabase_admin` row, and `postgres` keeps its
    entries. Running `make up` twice gives the same rows.
    - [pre] On the probe, as `supabase_admin` inside `begin; … rollback;`, a new
      `public.t020_probe` table and function give `has_table_privilege` and
      `has_function_privilege` false for `anon`, `authenticated` and `service_role`. Record
      PUBLIC's EXECUTE on that function as the residual.
12. [pre/post] S8:
    - after `make up`, `docker logs supabase_db_<id> 2>&1 | grep -cFf "$SCRATCH/pw"` is 0, where
      `$SCRATCH/pw` holds `AIBOS_API_DB_PASSWORD`, mode 600;
    - `echo "select query from extensions.pg_stat_statements" | DB | grep -cFf "$SCRATCH/pw"`
      is 0;
    - the password never appears in argv (code reading, plus `ps -axo args` sampled during
      `make up` on the probe and grepped with `-cFf`: 0).

    `DATABASE_URL` works: `make integration` passes, and the API's `/health` reports database
    `ok`. The old value `aibos_api_local` no longer authenticates: a host psycopg connect gives
    "password authentication failed".
13. [pre] Password gate: on a stack still running the old config (the probe before its
    switch-over), `make up` from this branch does **not** change the `aibos_api` password.
    `select rolpassword …` needs superuser, so prove it like this: the old URL still connects, and
    no new `ALTER ROLE` line appears in `docker logs` (compare the counts).

*Access surface*

14. [pre/post] PostgREST is off:
    - no `supabase_rest_<id>` container;
    - `GET <api>/rest/v1/` and `GET <api>/graphql/v1` with the per-machine publishable key do not
      answer 200 (record the codes);
    - the config has `api.enabled: false` and `auto_expose_new_tables: false`;
    - Auth, Storage and the mail catcher still answer.
15. [pre/post] Studio and pg_meta are off: no `supabase_studio_` or `supabase_pg_meta_` container,
    `curl` to the Studio port gets `000`, and Kong's `/pg/` route does not answer 200.
    - [pre] On the probe, the runbook's Studio-on steps turn it on, and `make status` prints
      `WARN studio` and still ends `STACK: up`. Turning it off again restores the default.

*Health lines*

16. [now] On today's shared stack, from this branch, read-only:
    - `make status` prints FAIL lines for `data api` and `keys` (and `db`, `secrets` if missing)
      that say a restart is needed and how;
    - it ends `STACK: unhealthy` and exits 1;
    - it creates nothing in `$HOME/.config/aibos` (use `AIBOS_SECRETS_DIR` pointing at scratch for
      this run).

    `make up` with the same override: no `supabase stop` or `start`, `.env` byte-identical, the
    `aibos_api` password unchanged (as in criterion 13), and exit 1.
17. [pre/post] On the hardened stack, `make status` prints `ok` for `postgres`, `auth`, `storage`,
    `mailpit`, `keys`, `db`, `secrets`, `data api` and `off`, and no `WARN studio`. It ends
    `STACK: up` and exits 0. Full output goes in the Build log, values masked.
18. [pre] Ports come from `config.jsonc`: the probe stack on shifted ports (for example 55321–55329)
    gets correct health lines with no edit to `stack.sh`.
19. [pre] Masking: feed `cli_progress` a synthetic ANSI-coloured
    `supabase local development setup is running.` line followed by a box row holding a
    per-machine value. Nothing after the marker is printed, and the value does not appear.

*Whole task*

20. [pre] On the probe: `make verify` prints `RESULT: pass` (tenant isolation and LLM replay are
    still `SKIP`), including `tests/integration/test_stack_surface.py`. In the pull request's CI
    run, `make setup`, `make up` (fresh secrets generated on the runner, nothing from GitHub
    secrets) and `make verify` pass. [now] Against today's shared stack,
    `uv run --locked --all-packages pytest tests/integration/test_stack_surface.py` fails, each
    test for its stated reason (the tests bite; this is read-only). [post] `make verify` passes on
    the shared stack.
21. `git diff --stat origin/main...` lists only the files below. No migration, `Makefile`,
    `.github/`, `apps/` or `conftest.py` change.
22. **W12, minimum password length 8** (owner's choice, folded in from T028).
    `auth.minimum_password_length` is `8` in `supabase/config.jsonc`. [pre on the probe, post on
    the shared stack after the restart] Local Auth:
    - refuses a sign-up with a 7-character password (`POST <api>/auth/v1/signup`, publishable key
      in `apikey`) with error code `weak_password` (record the HTTP status, expected 422);
    - refuses setting a 7-character password on an existing user (`PUT <api>/auth/v1/user` with
      that user's token) with `weak_password`;
    - accepts 8 characters in both cases.

    [pre on the probe] An account created with a 6-character password before the switch-over (in
    step 1 of the probe rehearsal) still signs in after it
    (`POST <api>/auth/v1/token?grant_type=password` gives 200). This proves the claim that Auth
    checks the length only when a password is set. If it fails, report it before the restart:
    shared-stack test accounts would then be locked out.

    Throwaway users are deleted afterwards (same pattern as `tests/integration/conftest.py`).

### Files likely touched

- `supabase/config.jsonc`
- `scripts/stack.sh`
- `tests/integration/test_stack_surface.py` (new)
- `docs/references/supabase-local.md`
- `docs/runbooks/local-stack.md` (new), `docs/runbooks/README.md` (one line)
- `README.md` ("Running it" `make up` row and URL line, "Local network exposure")
- `.env.example` (a new comment-only T020 section)
- `supabase/.gitignore` (only under the F1 fallback)
- `tasks/T020-stack-access.md` (Build log)

Overlap risk: `README.md` may also be edited by T019 (`make worker`). Whichever merges second
resolves the conflict. Nothing else overlaps the batch (T019: migrations, `apps/workers`,
`Makefile`; T021: `Makefile` or `ci.yml`; T028: `apps/web`; T030: `apps/api`).

Size: about 200 changed lines in `stack.sh`, 20 in the config, 90 in the test and 120 in docs.
That is at the upper edge of one session. If it runs over, cut the runbook's prose first; do not
cut criteria. If it still does not fit, report it, and propose moving D6 (S3, S10) plus criteria
10 and 11 into a follow-up row. Those two need no restart.

### Test plan

- **Integration** (`make integration`, part of `make verify`, so CI checks it on every pull
  request). `tests/integration/test_stack_surface.py`, read-only, fixtures local to the file:
  1. The JWKS has exactly one key, ES256, and its `kid` is not the CLI demo `kid` (a public UUID,
     fine to commit; name the constant and say where it comes from).
  2. As `aibos_api` through the app's engine, `current_setting('app.settings.jwt_secret', true)`
     is NULL or empty.
  3. `pg_default_acl` for `supabase_admin` in `public` has no `anon`, `authenticated` or
     `service_role` grantee (the catalog is readable by `aibos_api`).
  4. `GET {SUPABASE_URL}/rest/v1/` does not answer 200.

  Each must fail on today's stack (criterion 20 [now]). Use no default key or secret in the test
  (GitGuardian). Keep Studio out of this file: it is a deliberate toggle, and the WARN line covers
  it.
- **Script harness** (as in T002 and T006). Scratch `HOME`/`AIBOS_SECRETS_DIR`/`ENV_FILE`
  directories for criteria 1–5, 13, 16 and 19, with the exact commands and outputs in the Build
  log.
- **Probe stack (the restart rehearsal).** Lay out a copy of this branch in `$SCRATCH/probe`
  (`git archive HEAD | tar -x -C …`, never `git worktree add`). Run `make setup` there, then in that
  copy only and never committed, set `project_id` to `aibos_t020_probe` and shift every port
  (api, db, shadow_db, studio, mailpit, pooler, inbucket and so on) into 55320–55329. Use
  `AIBOS_SECRETS_DIR="$SCRATCH/probe-secrets"`. **Check the copy's `project_id` before every
  `start`, `stop` or `make down`.**
  1. Start the probe with main's current config (secrets lines removed, probe ports). Sign up a
     user with a 6-character password (for criterion 22), keep its token in scratch, and create
     one row in a scratch table.
  2. Switch the copy to this branch's config and run `make down && make up`.
  3. Record F5: does it start, do the user and row survive, are the token and old keys refused.
  4. Run criteria 1–20 that are marked [pre] against the probe, with `make verify` last.
  5. Simulate an "old worktree": run main's `stack.sh` against the hardened probe and record what
     it prints and that it does not touch `.env` or the password.
  6. Tear down with `SUPA stop --no-backup` **in the probe copy only**, then remove the probe's
     Docker volumes and network by name (`docker volume ls | grep aibos_t020_probe`).

  Budget: about 1 GB RAM and a few minutes.
- **CI.** The pull request's run is the fresh-database proof: generation on Linux, `make up`, and
  `make verify` with the new test.
- Unit, contract, replay, e2e, eval: not affected.

### Restart plan (for the orchestrator; the builder only rehearses it on the probe)

**When.** After review, the fix pass and the [pre] verification. Pick a moment when no worktree is
running tests or servers against the stack. Every worktree must pick up T020 before its next
`make up` or `make verify` (Open question 3).

**Recommended order:** restart from the T020 worktree before merging, so that the verifier proves
the [post] criteria on the branch and the rollback is simply the old config. Merging first and
restarting from the main checkout works too.

1. Announce the restart: the stack is down for about 1 minute; afterwards each worktree runs
   `make up` and restarts its API, worker or web dev server.
2. Before evidence (read-only), from the T020 worktree:
   - `make status`: expect `FAIL data api`, `FAIL keys`, `FAIL db`;
   - the JWKS `kid` (the demo `kid`);
   - sign up one throwaway user and save its access token to a mode-600 scratch file
     (criterion 8 [post]).
3. `make down` (any checkout; it stops project `ai_recepcionist`, and the data volumes stay).
4. `make up` **from the checkout that has T020** (the T020 worktree, or the main checkout after
   the merge and `git pull --ff-only`). It generates `~/.config/aibos/stack-ai_recepcionist.*` if
   missing, starts the stack with them, sets the `aibos_api` password, runs the D6 hardening and
   writes that checkout's `.env`. Expect `STACK: up` with all lines `ok`.
   - If F5 showed that `start` refuses changed secrets on an existing volume, or loses data, the
     builder's Build log gives the exact extra step (for example `supabase stop --no-backup`, which
     **deletes the local database**: test users, the migration history and anything T019 applied).
     That step needs the orchestrator's and the owner's yes, and afterwards
     `pnpm exec supabase migration up` in any worktree with unmerged migrations.
5. The verifier runs the [post] criteria: 5–12, 14, 15, 17 and 22, and `make verify`.
6. In every other worktree (after it has T020: Open question 3):
   - run `make up` (no restart, it only syncs `.env`);
   - restart any running API, worker or web dev server;
   - run `pnpm exec supabase --agent no migration up` if it has pending migrations.
7. Merge, if not done yet. Update `HANDOFF.md`: the line on the GitGuardian `aibos_api_local` hit
   can go, the new "other worktrees run `make up`" line, and "never start the stack from a
   checkout without T020".

**What breaks until a worktree has run `make up` with T020:**
- **Old publishable and secret keys** in its `.env`: Kong refuses them, so the integration tests'
  sign-ups fail, Storage calls fail and the web app's Supabase Auth calls fail.
- **Old `DATABASE_URL` password:** new connections fail with "password authentication failed for
  user aibos_api". Already-open pooled connections keep working until they reconnect.
- **Old tokens:** user tokens signed with the demo key are refused once a running API's key copy is
  older than 300 s, or right away after an API restart. Browser sessions must sign in again or
  refresh.
- **A worktree whose code predates T020:** its own `stack.sh` reports `FAIL api` (`/rest/v1/` is
  not 200) and `FAIL studio`, ends `STACK: unhealthy` and **does not sync `.env`**. It must bring
  in `main` with T020 first.
- **Danger:** `make down && make up` from a pre-T020 checkout would bring the demo keys, PostgREST
  and Studio back. The new `keys`, `data api` and `db` lines make that visible as FAIL in every
  T020 checkout.

**Rollback** (if the restarted stack is unhealthy and the cause is not quickly clear):
1. `make down`.
2. `make up` from a checkout without T020 (the main checkout before the merge). The stack is back
   on the old config, and its `make up` resets the password to the old test value.
3. Each worktree runs `make up` again.

The per-machine files can stay; they are unused until the next T020 start.

### Review panel

- `reviewer`: always. Brief met, scope (no migration or `Makefile`), POSIX sh correctness,
  idempotency, simplicity.
- `security-reviewer`: required (tag `security`). Secret generation, storage and modes, values
  never in argv, logs, `pg_stat_statements` or CI logs, the demo-key forgery, the password gate,
  superuser use in `stack.sh`, masking.
- `qa-reviewer`: required (tag `security`, and the `integration` stage gains a test file). Every
  criterion and unhappy path has a command or test that would fail, and the [now] proof that the
  new tests bite.

### Risks and invariants at stake

- **Invariant 3 (no user path bypasses RLS)** depends on the `service_role` path being closed:
  the default secret key and the default JWT secret. **ADR-017 Decision 1** changes: the password
  is now per machine, not a committed test value, so update the ADR's wording only if the ADR
  process allows a dated note. Otherwise record it in the runbook and references, and flag it for
  the orchestrator.
- **T007's trust root changes.** The API trusts whatever the JWKS lists, so F8 is
  security-critical. If the CLI still lists the demo key next to ours, the main fix fails.
- **Breaking every worktree:**
  - password ping-pong (the gate, criteria 13 and 16);
  - a T020 `make up` on today's stack that changes anything (criterion 16);
  - a stale checkout restarting the stack (health lines; the HANDOFF note).
- **Data loss at the restart** if F5 needs a fresh volume. Owner's yes, Open question 2.
- **Secrets leaking:** through argv (`docker exec … -c`, `psql -v`), the CLI's status box (S5),
  `docker logs`, `pg_stat_statements`, CI logs and evidence files. Values go on stdin or in the
  environment, and outputs are checked with `grep -cFf`.
- **Superuser in `stack.sh`:** `supabase_admin` over the container's socket, for fixed
  statements only. Never in `.env` or API code.
- **Hosted parity (M4):** `supabase_admin` defaults in `public` and the PUBLIC EXECUTE residual on
  its functions cannot be changed on hosted. `.claude/rules/database.md` ("An extension that
  `postgres` creates needs its function grants checked") stays the rule there.
- **T028 coordination:** the web dev server reads the publishable key from `.env`, so after the
  restart it needs `make up` and a restart. W12 adds no timing dependency: T028's sign-in enforces
  no minimum, and T031's sign-up form checks 8 itself.
- **T029** later also changes `config.jsonc` and needs a restart. Not combined here.

### Read first

- `CLAUDE.md`; `docs/architecture/overview.md` §2 (what `apps/web` may not do) and §6;
  `docs/process/workflow.md` (review panel, CI rules for `scripts/` diffs);
  `docs/process/testing.md`
- `docs/decisions/ADR-017-rls-app-role-and-transaction-auth-context.md` (Decisions 1 and 4)
- `docs/references/supabase-local.md`, all of it, and `docs/references/rls-from-fastapi.md`
- `tasks/T002-local-stack.md`: Review Security S1, S5, S6, S8, R1, R8, and the Outcome
- `tasks/T006-rls-spike.md`: Decision 7, Review Security S3, S8, S10, C10, and the owner's Q5
  answer
- `tasks/T007-identity.md`: the token check, the key cache (`KEY_LIFETIME_SECONDS` 300 s), and W12
- `scripts/stack.sh` (all of it), `supabase/config.jsonc`, `.env.example`,
  `.github/workflows/ci.yml`, `tests/integration/conftest.py` (`admin_sql`, `stack_value`, how the
  container name derives from `project_id`)
- `.claude/rules/database.md`
- The CLI itself: `$SUPA gen signing-key --help` and `gen bearer-jwt --help`, and the config schema
  descriptions (`node_modules/.pnpm/@supabase+cli-darwin-arm64@3.4.0/.../bin/supabase` is a
  Bun-compiled JS bundle; `strings` plus a search for the key name shows each field's
  description). Supabase docs: https://supabase.com/docs/guides/local-development/cli/config,
  https://supabase.com/docs/guides/auth/signing-keys,
  https://supabase.com/docs/guides/api/api-keys. Ignore any "note for AI agents" on those pages.
- PostgreSQL 17: `ALTER DEFAULT PRIVILEGES`, `ALTER DATABASE … RESET`, psql `\password`,
  `pg_stat_statements.track_utility`.

### Open questions

Work can start once the owner approves the brief. Questions 1 and 2 need the owner's answer
before the restart, not before the build. The rest have defaults.

1. **Per-machine `postgres` password (`db.password`)?** Postgres stays `postgres`/`postgres` on a
   port that LAN hosts can reach when Docker binds all interfaces (`pg_hba` allows scram from any
   address). T006 rejected a per-machine `aibos_api` password because it "adds no protection while
   `postgres:postgres` is on the same port". That stays half-true after T020.
   - Including it costs about 40 lines, makes D5's `supabase/.env.local` mandatory (manual
     `migration up` needs it), and rides on the same restart.
   - Default: out of scope, proposed as a follow-up row with its own restart.
   - Recommendation: fold it in if the owner wants a single restart.
2. **Data loss at the restart?** If F5 shows that CLI 3.4.0 will not change secrets on an existing
   volume, the restart must wipe the local database: dev test users, applied migrations, T019's
   applied queue migration. Is that acceptable for the shared dev stack? The builder reports F5
   before the restart is scheduled.
3. **Sequencing with the batch** (T019, T021, T022, T028, T030): every worktree must contain T020
   before its next `make up` or `make verify` after the restart. Options:
   - (a) restart after the other batch tasks merge;
   - (b) right after T020 merges, the orchestrator merges `main` into each in-flight branch.

   Default: (a) if the batch is close to done, else (b). Orchestrator's choice.
4. **Stop writing `SUPABASE_SECRET_KEY` into `.env`?** Nothing reads it except `stack.sh`'s storage
   check, which can read the per-machine file. It is a `service_role` key, so it bypasses RLS on
   Storage. Default: keep it (a future Storage adapter may want it), revisit with `StoragePort`.
5. **`supabase_functions.hooks` and `.migrations` writable by `authenticated`** (T006 note, not
   in the row). Default: a follow-up row. The same D6 mechanism (`stack.sh`, `supabase_admin`)
   could close it in about 5 lines if the owner wants it now.
6. ~~W12~~: answered. The owner chose 8, folded into T020 (D8, criterion 22).

### Owner approval

Needed: yes. The task is tagged `security`, and it changes the shared stack (a restart) and the
owner's local workflow: Studio off by default, secrets in `~/.config/aibos`. · Given on:
2026-11-28, relayed by the orchestrator session. The owner's words: brief "Approve (Recommended)";
Q1 "Fold it in (Recommended)"; Q2 "OK to wipe (Recommended)".

**Decisions that change the brief above (2026-11-28):**
- **Q1, folded in.** The `postgres` password is per machine too, applied by the same restart.
  - Add `AIBOS_STACK_DB_PASSWORD` (at least 32 random bytes, hex) to the per-machine env file
    (D1), so the file holds five keys. Criterion 1 then counts five.
  - `db.password` in `supabase/config.jsonc` becomes `env(AIBOS_STACK_DB_PASSWORD)`. F1 covers it.
  - D5's CLI-only `supabase/.env.local` becomes mandatory, so a manual `migration up` and
    `migration list` in any worktree keep working. Criterion 6 covers it.
  - Anything in `stack.sh` or in tests that connects as `postgres:postgres` from the host must use
    the per-machine value, or go through `docker exec` over the socket. Note:
    `tests/integration/conftest.py` `admin_sql` is out of bounds. It uses `docker exec … psql -U
    postgres` over the socket, so it should keep working; record that it does, and if it breaks,
    stop and report. Known host connection: `tests/integration/test_auth_context.py`
    `test_the_suite_refuses_a_superuser_connection` builds a `postgres:postgres` URL. With the
    new password the connect fails at authentication, so the test may no longer prove the
    refusal. You may change only that test so it takes the per-machine `postgres` password from
    `AIBOS_SECRETS_DIR` / `~/.config/aibos`, read in the test and never printed. Its assertions
    that the message holds no password stay. Add the file to "Files likely touched".
  - **Criterion 23.** [pre/post] `postgres` with the old password `postgres` is refused from the
    host ("password authentication failed"). `postgres` with the per-machine value connects. The
    value never appears in logs, `pg_stat_statements` or argv (same checks as criterion 12). Move
    the per-machine `postgres` password from Out of scope to In scope.
- **Q2.** Wiping the local dev database at the restart is acceptable. The builder still reports
  the probe's F5 finding to the orchestrator before the restart is scheduled.
- **Q3 (orchestrator).** The orchestrator owns the restart window. The restart runs from the T020
  worktree before merge. After the merge, the orchestrator brings `main` into each in-flight
  branch.
- **Q4.** Keep `SUPABASE_SECRET_KEY` in `.env`.
- **Q5.** A follow-up row, in the Outcome draft.
- **Size.** With Q1 folded in, if the code change goes over about 400 changed lines, use the
  fallback split: move S3 and S10 (D6's two statements, criteria 10 and 11) to a follow-up row,
  and say so in the Build log.

**Decisions after the build (2026-11-28, relayed by the orchestrator):**
- **Q1, revisited.** The owner's words: "Accept + follow-up row (Recommended)". `postgres` stays
  `postgres`/`postgres`, and Docker's ports stay bound to localhost only, as today. Criterion 23 is
  dropped: on the probe, CLI 3.4.0 failed its own health check after the password change (see the
  Build log). A follow-up row goes in the Outcome draft.
- **F5.** The restart is a plain `make down && make up` from the T020 worktree, with no wipe.
- **Size split accepted.** S3, S10, the `db` health line and criteria 10 and 11 move to a follow-up
  row, which builds on commit c00e169. S10 needs `supabase_admin`, not `postgres` as D6 assumed:
  `postgres` gets "permission denied".
- **Criterion 9.** The half about the default publishable key is a recorded deviation, not a fail.
  The publishable key is public by design, and Kong does not check `apikey` on Auth routes
  (`/auth/v1/settings` answers 200 with any key or none). The half that holds stays: the default
  secret key and an HS256 `service_role` token signed with the default secret are refused.
  Criterion 8: the demo-key token gets 403 `bad_jwt` at Auth and 401 at the API, which counts as a
  pass.

---

## Build log — written by `builder`

Branch `task/T020-stack-access`. All proof ran on a probe stack (project `aibos_t020_probe`, ports
55320–55329, a `git archive` copy), plus the read-only [now] runs on the shared stack. Values are never
printed below: compared with `match`/`differ` or `grep -cFf`. Probe secrets dir = `$SCRATCH/probe-secrets*`.

### What was built

- `supabase/config.jsonc`: `api.enabled` false, `auto_expose_new_tables` false, `studio.enabled` false,
  `jwt_secret`, `publishable_key`, `secret_key`, `signing_keys_path` as `env(AIBOS_STACK_…)`,
  `minimum_password_length` 8 (W12), comments with the why.
- `scripts/stack.sh`: ports read from the config (T002 R8); per-machine secrets generated by `up` only, under the
  lock, atomically, never overwritten, validated (shape, symlink, modes, JWK via `node`), placed in the CLI's
  environment (never argv); `supabase/.env.local` for manual CLI calls; placeholders for `down`/`status` when the
  files are missing; health lines `secrets`, `data api` (replaces `api`), `keys` (JWKS = exactly the per-machine
  kid), `off` (+ WARN studio for Studio/pg_meta), restart message; the `aibos_api` password is the per-machine one,
  set through psql `\password` on stdin, only on the hardened stack (the gate); `mask()` also replaces the literal
  values (hex/base64url, so safe in sed), ANSI stripped before the `cli_progress` marker (T002 S5).
- `tests/integration/test_stack_surface.py` (new, 2 tests): JWKS is one ES256 key that is not the demo kid; `/rest/v1/`
  is not 200. `docs/references/supabase-local.md` (F1–F11, corrected HS256 lines, hosted-parity note),
  `docs/runbooks/local-stack.md` (new) and its README line, `README.md`, `.env.example`.
- Changed lines (code): `stack.sh` 269+/54−, config 18+/5−, test 49+ = **395**. Docs about 125.

### Decisions and deviations from the brief (read these)

1. **Per-machine `postgres` password (owner Q1, criterion 23) is NOT possible with CLI 3.4.0, so it is left out.**
   `db.password` is resolved with `env()` but reaches only the CLI's own client connections (`migration up`).
   The server keeps `postgres/postgres`, on a fresh volume too (checked: old password connects, per-machine one is
   refused). Worse, `supabase start`'s health check connects as `postgres` with that value: after I set
   `postgres`'s password as `supabase_admin` (the CLI's own guarded pattern, no log leak), the next
   `make down && make up` failed with "password authentication failed for user postgres" until I reset the volume.
   I first built it (commit c00e169 and the next one), found this on the probe's second restart, and removed
   it. Back to the brief's default (out of scope). `AIBOS_STACK_DB_PASSWORD`, `db.password` and the change to
   `test_auth_context.py` are gone (that file is unchanged from main). **Needs the owner's decision**: leave
   `postgres:postgres` (keep Docker on localhost-only binding) or look for another way. **Corrected in the fix pass (R2, S2):**
   what stays open is not only `postgres`: `supabase_admin` (a superuser) and the service roles also accept `postgres` from the host, so a local
   process can read the per-machine JWT secret. T020 closes the HTTP paths, not local-process access (README, runbook, references).
2. **Size split applied (about 400 changed lines).** S3 (`supabase_admin` default grants) and S10
   (`app.settings.jwt_secret`), criteria 10 and 11, the `db` health line and their two tests are out. A fully
   working version is commit c00e169 (do not restore its `harden_db` postgres-password part, see 1). Both
   statements need `supabase_admin` (S10: `postgres` gets "permission denied to set parameter", which the brief
   assumed it could do). Facts for the follow-up are in `supabase-local.md` F6. Proposed follow-up row: "stack.sh
   hardening as supabase_admin: S3 + S10 + db health line + 2 tests". Also in it: an **old** volume keeps the old default value in
   `app.settings.jwt_secret` after the restart (F5, checked); a new volume presumably gets the per-machine secret there (not checked),
   so S10 matters for new machines and CI more than for the restart.
3. **No wipe is needed at the restart (F5).** A plain `make down && make up` accepts the new secrets on the existing
   volume, data survive (below). The restart plan's `stop --no-backup` step is not needed.
4. Criterion 8: Auth answers **403** (`bad_jwt`, "unrecognized JWT kid"), not 401, to the demo-signed token; the
   API answers 401. Criterion 9: Kong does not check `apikey` on Auth routes, so "the default publishable key is
   refused at `/auth/v1/settings`" cannot hold (any key or none gets 200). What is refused: the default secret key
   and an HS256 `service_role` JWT signed with the default secret (Storage 400, Auth admin 403).
5. `supabase/.env.local` is needed (F1), written by `up` only when the stack is healthy (so a T020 `make up` on the old
   stack changes nothing). `up` with `AIBOS_SECRETS_DIR` pointing elsewhere rewrites it to that dir (test-only override).
6. `make down` with no secrets files needed valid-shaped placeholders (a JWT secret under 16 characters made
   `supabase stop` fail): found on the probe, fixed in the last commit, re-proved from the old stack.
7. `make` exits 2 when the script exits 1 (`make` wraps recipe errors); `sh scripts/stack.sh …` exits 1 as the criteria say.
8. Not done: criterion 4's CI log checks and the CI run of 20 (needs the pull request; `ci.yml` is unchanged and has
   no `secrets.` reference); the [post] items (the orchestrator's restart); `ps` was sampled every 50 ms, not continuously.

### Evidence (probe unless marked)

**F5 (existing volume, the restart).** Old config (CLI defaults), user with a 6-character password, a row in
`public.t020_scratch`, forged demo token. Then T020 `make down && make up` (output in the file `switchover.txt`
of the scratchpad: `Starting database from backup...` … all lines `ok` … `STACK: up`):
`users=1 scratch row=survives`; 6-character account signs in: **200**; demo-signed token at `/auth/v1/user`: 200 before,
**403** after; token issued before the restart: 403 after. JWKS before: `b81269f1-…` only; after: one ES256 key,
kid equals the file's (crit 7). Order A also works: `make down` with an empty secrets dir on the old stack, then
`make up` (row survives).
**Crit 1**: dir mode `drwx------`; `600 Regular File` ×2; `awk -F= '{print $1, length($2)}'`: JWT_SECRET 64,
PUBLISHABLE_KEY 46, SECRET_KEY 41, API_DB_PASSWORD 64 (four keys, since Q1 is out); JWK: `list 1 kty EC crv P-256 alg ES256 has_d True`.
**Crit 2**: shasum before/after a second `make up`: identical. Two `make up` 0.3 s apart on a nonexistent dir and a new
volume: first created dir + files and started the stack, second waited on the lock then "Stack is already running"; both exit 0; JWKS kid = file kid.
**Crit 3**: each gives `STACK: fail - <file> …` + the fix, exit 1, `.env` and files unchanged: key missing, empty value,
symlink, JWK "not a JSON array holding one ES256 private key". Modes 755/644 → `note  tightened the modes`, then 700/600.
`env -u HOME … up` → `STACK: fail - HOME is not set, so there is nowhere to keep the lock.` `status` on an empty dir:
`FAIL secrets … is missing: run make up`, `find -newer`: 0 new files, exit 1.
**Crit 4**: `git grep -cFf <values+JWK d>`: 0 files; `make secrets`: no leaks; `make up | grep -cFf`: 0; `git diff origin/main -- .github`: empty.
**Crit 5**: `.env` publishable/secret key vs file: match/match; `DATABASE_URL` user `aibos_api`, password vs `AIBOS_API_DB_PASSWORD`: match;
other lines of a second env file (with `export`, comments, foreign keys) unchanged; the four lines of two files: match ×4.
**Crit 6**: no `AIBOS_STACK_*` in the shell: `migration list` exit 0, 0 key-material lines; `migration up`: `Local database is up to date.`
`supabase/.env.local` needed: yes (F1).
**Crit 8 (probe)**: forged ES256 token with the demo kid: Auth 200 before, **403** after; API `/v1/me` **401** after; fresh token: Auth 200, API 200.
**Crit 9**: default secret key at `/storage/v1/bucket` 400 (per-machine: 200); HS256 `service_role` with the default secret: Auth admin 403, Storage 400; per-machine secret at Auth admin: 200. Default publishable key at `/auth/v1/settings`: 200 (see 4).
**Crit 12**: 41 `ps -axo args` samples during `make up`: 0 hits for any value; `make up` output 0; `docker logs … | grep -cFf pw`: 0;
`pg_stat_statements`: 0; old `aibos_api_local`: refused; per-machine: connects; `make integration`: 129 passed, 1 skipped (API `/health` database ok is in it).
**Crit 13**: on the old stack (aibos_api password set to the old test value): `make up` from this branch exit 1, containers unchanged, ALTER ROLE log count 9 → 9, old URL still connects.
**Crit 14/15**: containers `auth db inbucket kong storage`; `/rest/v1/` 503, `/graphql/v1` 503, `/pg/` 503, Studio port 000, Auth health 200, mail 200.
Studio on (probe config copy, `make down && make up`): `WARN studio … port 55323`, `STACK: up`, exit 0, 2 containers, port 307; off again: 0 WARN, 0 containers.
**Crit 16 [now], shared stack, `AIBOS_SECRETS_DIR` scratch, shared DB at main's state after the orchestrator's cleanup**: `make status`: `FAIL secrets`,
`FAIL data api … old config`, `FAIL keys` (the `up` run shows "the CLI's public demo key is still trusted"), `FAIL storage` (HTTP 400),
`STACK: unhealthy`, exit 1, 0 files created. `make up`: same, exit 1, 8 shared containers with the same ids, ALTER ROLE log count 0 → 0, no `.env`, no `supabase/.env.local`; the shared `.env` `DATABASE_URL` still connects.
**Crit 17**: `make status` on the hardened probe: `ok` for secrets, postgres, data api, auth, keys, storage, mailpit, off; no WARN; `STACK: up`; exit 0 (no `db` line: it went with S3/S10).
**Crit 18**: all of the above ran on ports 55321–55324 with no edit to `stack.sh`.
**Crit 19**: ANSI-coloured marker line, then rows holding a key and a password: 1 line printed (`Starting database...`), 0 values; the previous `cli_progress` printed 5 lines on the same input.
**Crit 20**: `make verify` on the probe: `RESULT: pass` (doctor, lint, typecheck, imports, 415 unit tests, secrets, integration 129 passed 1 skipped, contract-check, build; `SKIP tenant isolation … T009`, `SKIP LLM replay … T104`).
[now] `pytest tests/integration/test_stack_surface.py` against the shared stack: 2 failed, each for its reason ("Auth trusts the CLI's built-in signing key…", "the Data API answers…"); on the probe: 2 passed. CI run: not yet.
**Crit 21**: files touched are those in the brief minus `supabase/.gitignore` (not needed) and `test_auth_context.py` (reverted); no migration, `Makefile`, `.github/`, `apps/`, `conftest.py`.
**Crit 22**: sign-up 7 chars: HTTP 422 `weak_password`; `PUT /auth/v1/user` 7 chars: 422 `weak_password`; 8 chars: 200 and 200; the 6-character account made before the switch-over signs in after it: **200**. Throwaway users deleted.
**Crit 23 and 10, 11**: not done (decisions 1 and 2).

### F1–F11 in brief (full text in `docs/references/supabase-local.md`)

F1 `env()` works from the process environment and `supabase/.env.local` (shell wins); unset stays literal and an unset `signing_keys_path` breaks every CLI command. F2 `status -o env` prints config values, not the running ones. F3/F4 rest, Studio, pg_meta absent; `/rest/v1/`, `/graphql/v1`, `/pg/` 503. **F5** restart accepts the secrets, keeps data, no wipe; `app.settings.jwt_secret` and role passwords are not touched; `db.password` is client-side only. F6 `auto_expose_new_tables` does not touch `supabase_admin`'s defaults. F7 any random key of the CLI's shape works, no checksum; Kong ignores `apikey` on Auth routes. **F8** demo key dropped (403 at Auth, 401 at the API). F9 token unchanged in shape. F10 `\password` on stdin works and leaves no clear text. F11 health holds.

### `make verify` output (probe, `AIBOS_SECRETS_DIR` set)

```
== doctor == … ok pre-commit-hook installed   == lint == All checks passed!   == typecheck ==   == imports ==
== test == 415 passed, 1 warning   (+ api-contracts 5, ui 7, web 125 passed)   == secrets ==
== integration == 129 passed, 1 skipped, 1 warning
== tenant isolation ==  SKIP tenant isolation - not implemented yet, delivered by T009
== contract-check ==  == LLM replay ==  SKIP LLM replay - not implemented yet, delivered by T104
== build ==
RESULT: pass
```

### Not done / open questions

- Owner: `postgres:postgres` stays (decision 1). Orchestrator: follow-up row for S3 + S10 (decision 2), and the restart plan loses its wipe step (decision 3); `make down` then `make up` from the T020 worktree is enough. Every worktree needs `make up` before its next `make verify`.
- `test_identity.py`'s HS256 test still skips (out of scope). CI run, [post] criteria, and the T019 migrations on the shared DB were not touched.
- The probe's Docker volumes and network are removed at the end of this session (probe copy only).

### Fix pass

One round, after the review panel (HEAD 5aec0eb). Probe `aibos_t020_probe`, ports 55320–55329; values never printed.
Code lines now: `stack.sh` +299/−57, config +22/−7, `test_stack_surface.py` +55 = 440 against `3dc2fe8` (395 before the fix
pass; the fixes cost about 45). The new `test_stack_script.py` (303 lines) is excluded from the budget as asked.

**R1 = S3 (major), fixed.** `DATABASE_URL` is built with `awk` and `ENVIRON` (`APP_ROLE=… API_PW=… awk`), no external command
gets a value. Proof with a shim: wrappers for `awk cat chmod cmp comm cp curl cut dirname docker grep head lsof mkdir mktemp mv nc node od
readlink rm sed sort stat tr uname base64 touch sleep date ps psql python3` on `PATH` log their argv to a mode-600 file, then
`PATH=$SHIM:$PATH sh scripts/stack.sh up` on the healthy probe: exit 0, `STACK: up`, 235 logged commands (9 `awk`, 1 `docker exec -i`),
`grep -cFf <the four values and the JWK d> shim.log` = **0**. Control, the script from 5aec0eb under the same shim: **1** hit (the `sed`).
This settles Q7 (not `ps` sampling). Not shimmed: the `supabase` CLI, called by path; its arguments are fixed words and it gets values only in its environment.
**S1 (major, scope addition from review (S1), approved by the orchestrator 2026-11-28), fixed.** `storage.s3_protocol.enabled: false`; the `off`
line also FAILs when the storage container has `S3_PROTOCOL_ENABLED=true` (checked with `docker inspect … | grep -q`, nothing printed). The built-in S3 keys
are not written anywhere: the probe signer reads them from a mode-600 scratch file made from the old probe's `status -o env`.
Before (old config on the probe): SigV4 ListBuckets, region `local`: **HTTP 200** `ListAllMyBucketsResult`. After (hardened probe, restart and fresh volume): **HTTP 404**,
container env has no `S3_PROTOCOL_ENABLED=true`. On a stack still running the old config the new check shows `FAIL config … S3-protocol` and the restart message.
Pinned by `test_the_config_keeps_the_access_surface_closed`. Documented as F12 in `supabase-local.md`.
**R2 = S2 (major), fixed (docs).** README ("Local network exposure": what T020 closed and what it did not), `.env.example`, the runbook (new section
"What is protected, and what is not"), `supabase-local.md` F5 and decision 1 above now say the `postgres` password is NOT per machine. Stated plainly: `postgres`, `supabase_admin`
(a superuser) and the service roles accept the password `postgres` from the host, so a local process can become superuser and read the per-machine JWT secret
(for example from `/proc/1/environ` of the db container). T020 closes the HTTP paths, not local-process access. Docker's ports stay bound to localhost.
**Q1 (major), fixed.** `tests/integration/test_stack_script.py` (13 tests), collected by `make integration`, which `make verify` runs, no `Makefile` or `conftest.py` change.
The module replaces the conftest stack-is-up gate with a no-op, so it needs no reachable database (`status` itself needs Docker and a running project, which `make verify` has).
It runs `sh scripts/stack.sh status` with a scratch `HOME`, `AIBOS_SECRETS_DIR` and `ENV_FILE` against: a missing key, an empty value, a malformed key, a symlinked env
file, a bad JSON signing key, a signing key without `d`, a symlinked secrets directory (each: `FAIL secrets`, exit 1, no file created or removed in the directory, `ENV_FILE` byte-identical, no value in the output);
a good set (`ok secrets`) and loose modes (still `ok`, with `WARN modes too loose`, modes unchanged); an empty directory (`FAIL secrets`, `FAIL keys` saying `make up first`, nothing created).
It also runs `cli_progress` on an ANSI-coloured marker with values after it (only the line before is printed), `mask` on the four values, the JWK `d`, an `eyJ…` token and an `sb_secret_…` (all replaced), `cfg_port` on a config with a shifted port, and parses `config.jsonc`
(Q5, below). Mutation check: removing the symlink test from `secrets_problem` turns the symlink case red; removing `mask.sed` from `mask()` turns the mask test red. Values are generated at run time (the secret scanner flags key-shaped literals).
**Q2 (major), done and recorded.** Old checkout = `git archive origin/main` with the probe project id and ports, run against the hardened probe (`.env` = a copy, to see changes):
(a) all containers running: old `status` and `up` print `FAIL api`, `FAIL storage` (HTTP 400), `FAIL studio`, `STACK: unhealthy`, exit 1, containers unchanged, its `.env` byte-identical, `aibos_api` per-machine password still works, `aibos_api_local` refused. No password ping-pong.
(b) **one container stopped** (`docker stop supabase_auth_…`): old `up` says "partly running; restarting", runs `supabase stop` then `start` **on the old config**, all its checks pass, and it: brings back the CLI's public demo key in the JWKS, PostgREST and Studio; resets `aibos_api` to `aibos_api_local` (the per-machine password is then refused, so every T020 worktree's `DATABASE_URL` breaks); rewrites its `.env` with the old keys (the shared file when `.env` is a symlink). Also its unhealthy hint tells you to run `make down && make up`.
**Nothing on this branch can stop that** (it is the old script). Operational rule, now in the runbook: until a worktree has T020, do not run `make up`, `make down` or `make verify` in it. Recovery, tested: from a T020 checkout `make status` shows `FAIL data api, keys, storage, config`; `make down && make up` gives `STACK: up`, the per-machine password works again; then `make up` in every worktree.
R9 is the same family: a T020 `make up` on an old stack with a stopped container restarts it on the new config (documented in the runbook as the scheduled restart; do not run it early).
**R3, fixed.** The wrapped JWK is validated (`jwk_kid`) in the temp file before `mv`; messages reworded for a file that was just generated. Harness with a fake CLI printing junk: `STACK: fail - supabase gen signing-key did not print one ES256 private key, so no signing key file was made`, no JWK file, no leftover temp.
**R4, fixed (left out).** On the probe `supabase/.env.local` holds only `AIBOS_STACK_SIGNING_KEYS_PATH`: `migration list` exit 0, `migration up` "Local database is up to date.", with no `AIBOS_STACK_*` in the shell, so the JWT secret and keys are not needed there.
**R5 + S5, fixed.** `write_cli_env` manages only its one line (awk upsert); a `S3_HOST=x` line and a stale path line: other line kept, one path line; a symlinked `supabase/.env.local` gives `STACK: fail - … is a symlink or not a regular file`, `.env` unchanged, the target not created; written with `mktemp` then `mv`.
**S4, fixed.** `sync_env` writes `.env` as mode 600 and tightens an existing loose file with `note  tightened the mode of … to 600` (probe: 644 → 600); the same for `supabase/.env.local`.
**R6, fixed (docs and a note).** The runbook now says that a missing file is created, not refused, what then fails (`FAIL storage`, `FAIL keys`) and what to do. `up` also prints a note when it creates the env file while a stack is running ("started with other values: restart it…").
**Q4, fixed.** `test_postgrest_is_off` is parametrised over `/rest/v1/` and `/graphql/v1` and asserts **503** (F3). [now] on the shared stack (read-only): `/rest/v1/` HTTP 200 and `/graphql/v1` HTTP 404, both fail; the JWKS test fails too; on the probe all pass.
**Q5, fixed.** `test_the_config_keeps_the_access_surface_closed` parses `config.jsonc` and pins `api.enabled`, `auto_expose_new_tables`, `studio.enabled`, `s3_protocol.enabled` false, `minimum_password_length` 8 and the four `env(AIBOS_STACK_…)` names.
**Q6, fixed.** The `keys` line without secrets says "run make up first; if the stack still runs the old config, restart it…" (shared stack, scratch dir without files, shown above).
**Q10 = S7, fixed.** `mask.sed` also holds the JWK `d` (tested). The ANSI marker regex lost its `^` anchor.
**S6, fixed.** `cmd_up` fails if `SECRETS_OK` is empty right after `load_stack_env`.
**S9, fixed.** `secrets_problem` refuses a symlinked secrets directory and one not owned by you (`[ -O ]`); tested for the symlink.
**R10, fixed.** Comments corrected (four values, `jwks_kids`). D4's "running stack uses different keys" comparison is not implemented, by design: F2 says `status` prints config values, so `keys` (the JWKS) and `storage` (the secret key) are the real checks.
**R11, not fixed.** Checking whether the password already works needs a connection that is not trusted: inside the container `127.0.0.1` is `trust` (`pg_hba`), so it would need the container's own address and a stdin-fed `PGPASSWORD`. Not simple enough for the budget. `make up` still logs a new SCRAM verifier each run (no clear text; S10 accepts it).
**Q3, no code.** The verifier uses QA's [post] list. **Q7**: settled by the shim run (R1). **Q8, Q9**: notes, unchanged. **R7, R8, S8**: R8 is now answered: on a **fresh volume** (probe, new secrets) `app.settings.jwt_secret` **equals the per-machine JWT secret**, readable by every role; that raises the priority of the S10 follow-up row (and the JWT secret is a `service_role` HS256 key). R7 stays the owner's call (done: Q1 accepted).

Re-run on the probe with the final code: criteria 1 (dir 700, files 600, four keys 64/46/41/64, JWK EC P-256 ES256 with `d`), 2 (two concurrent `make up` on a new dir and a new volume, both exit 0, JWKS kid = file kid; a second `make up` leaves the files identical), 3 (`make up` with a JWK without `d`, a missing key, a symlink: `STACK: fail - <file> …`, exit 1, `.env`, `supabase/.env.local` and the files unchanged; the rest in the new tests), 5, 6 (above), 12 (shim; `make up` output, `docker logs` and `pg_stat_statements`: 0 hits for the aibos_api password; old password refused), 14 (containers `auth db inbucket kong storage`; `/rest/v1/`, `/graphql/v1`, `/pg/` 503, Studio port 000, Auth 200, Storage 200 with the secret key, mail 200), 15 (Studio on: `WARN studio`, `STACK: up`, exit 0, port 307; off: 0 WARN), 17 (`ok` for secrets, postgres, data api, auth, keys, storage, mailpit, off; `STACK: up`), 19 (the mask test), 20, 22 (7 chars: 422 `weak_password` on sign-up and on `PUT`; 8 chars: 200 and 200). Final `make verify` on the probe with the committed code: `RESULT: pass` (415 unit tests; integration 143 passed, 1 skipped; `SKIP tenant isolation … T009`, `SKIP LLM replay … T104`).

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA, …), each with its own table and verdict. The
orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

### Code — `reviewer`

Reviewed `git diff origin/main...adff07e` (9 files). Checked by running: the two new tests against
today's shared stack (read-only GETs; both fail for their stated reason, so they bite);
`sh scripts/stack.sh status` from this branch with a scratch `AIBOS_SECRETS_DIR` (prints `FAIL secrets`,
`FAIL data api … old config`, `FAIL keys`, ends `STACK: unhealthy`, exits 1, creates nothing);
`ensure_secrets` in a scratch harness, with the real CLI and with a fake generator; `cfg_port`,
`rand_hex`/`rand_b64`, the key regexes and the ANSI marker strip under dash + mawk in a throwaway
Debian container with `--network none` (all correct; Ubuntu 24.04 itself is still only proven by the
pending CI run). I read the CLI 3.4.0 bundle to check deviation 1. Scope is clean: no migration,
`Makefile`, `.github/`, `apps/`, `core/` or `conftest.py` change, and no new dependency. Invariants
§6: none breached.

Deviations: **2 (S3/S10 split) is justified.** At c00e169 the code was 511 changed lines; S3/S10 cost
about 68 lines and the `postgres` password about 47, so even without Q1 the change would be about 464,
over the owner's 400. **3 (no wipe)** and **4 (403 instead of 401; Kong ignores `apikey` on Auth)** are
backed by recorded probe evidence. **1** is backed for `db.password` only; see R7.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| R1 | major | `scripts/stack.sh:617` | The per-machine `aibos_api` password goes onto a command line. `sync_env` builds `DATABASE_URL` with `sed -E "s#…#\1$APP_ROLE:$API_PW@#"`, and `sed` is an external process (`/usr/bin/sed`), so the clear-text password is in its argv on every healthy `make up`. Any local user can read that with `ps`. This fails criterion 12 bullet 3 and D6/D7 ("never on a command line"). The build log's `ps` sampling every 50 ms missed the short-lived `sed`. | `sh -xc 'API_PW=FAKEPW0123; APP_ROLE=aibos_api; X=$(echo postgresql://postgres:postgres@h:1/d \| sed -E "s#^([a-z+]+://)[^@/]*@#\1$APP_ROLE:$API_PW@#")'` prints `++ sed -E 's#…#\1aibos_api:FAKEPW0123@#'`. Fix: do the swap in `awk` with the password taken from `ENVIRON`, as `sync_env` already does when it writes the file, or in shell parameter expansion. | fixed in 7a05dc3 (awk + ENVIRON; argv shim 0 hits) |
| R2 | major | `README.md:109-110`, `.env.example:19-20` | Both say the **`postgres`** password is per machine ("the keys, the JWT secret and the `postgres` and `aibos_api` passwords are per machine"). That is false since deviation 1: Postgres is still `postgres`/`postgres` on a port that the LAN can reach. It is also the opposite of what the brief's README item requires ("Postgres is still `postgres`/`postgres`") and of the runbook (`local-stack.md:75-77`). The README's security section now tells a reader that LAN-exposed Postgres is protected. Smaller issue: after the edit, "The CLI has no setting to change this" follows the Studio sentence, so it no longer refers to the port binding. | `grep -n 'postgres. and .aibos_api' README.md .env.example`: 2 hits. `psql postgresql://postgres:postgres@127.0.0.1:54322/postgres` still connects after T020 (F5). | fixed in 7a05dc3 (docs) |
| R3 | minor | `scripts/stack.sh:233-246` (also `:239`) | The output of `gen signing-key` is written to `SEC_JWK` before it is checked. If the CLI ever prints something else on stdout, a bad file is installed for good, and every later `make up` fails with "Nothing was changed. Restore the file from a backup, or delete both … (that needs the restart …)". All three claims are wrong for a file that was just generated and never used by a stack. The message at `:239` ("Nothing was written to $SECRETS_DIR") is also false when the env file was created in the same run. | Harness: run `ensure_secrets` with a fake `$SUPA` that prints `Generated key:` and then `{"kty":"EC"}` against an empty scratch dir. Both files are created (600) and the run gives `STACK: fail - …signing-keys.json is not a JSON array…` plus "Nothing was changed". A rerun with the real CLI fails the same way. Fix: run `jwk_kid` on the wrapped temp file before the `mv`, and word both messages for the case where the files were just created. | fixed in 7a05dc3 |
| R4 | minor | `scripts/stack.sh:689-703` | `write_cli_env` copies `AIBOS_STACK_JWT_SECRET` into `supabase/.env.local` in every worktree. D4 says the JWT secret "never go[es] into any `.env`", and crit 9's evidence shows the secret is a `service_role` credential (an HS256 token signed with it gets 200 at Auth admin). F1 names only `signing_keys_path` as breaking CLI commands when unset. Whether `migration up`/`list` need the real JWT secret, or would work with a placeholder like the one `down` uses, was not checked. | `make up` in N worktrees gives N plain-text copies of the JWT secret outside `~/.config/aibos`. Either show that the CLI needs it there (record which command fails without it), or write a valid-shaped placeholder as `load_stack_env` does. | fixed in 7a05dc3 (JWT secret left out of .env.local) |
| R5 | minor | `scripts/stack.sh:700` | `write_cli_env` replaces any existing `supabase/.env.local` wholesale. That is the file the CLI reads for every other `env()` in the config (`OPENAI_API_KEY` at `config.jsonc:124`, `S3_*` at `:494-500`, Twilio, Apple), so a developer's own values in it are silently deleted on every healthy `make up`. The runbook does not say the file is owned by `make up`. | Put `S3_HOST=x` into `supabase/.env.local` and run `make up` on the hardened stack: the line is gone. Fix: rewrite only the four `AIBOS_STACK_*` lines (the `sync_env` awk pattern), or say in the runbook and in a header comment in the file that `make up` owns it. | fixed in 7a05dc3 |
| R6 | minor | `docs/runbooks/local-stack.md:37-40` | "A file is bad or missing: `make up` stops with `STACK: fail - <file>` … It never repairs or overwrites a file." For a **missing** file the code does the opposite: `ensure_secrets` silently generates a new one. Losing only the env file then gives a stack whose keys and passwords no longer match: `FAIL storage` (HTTP 400) and the generic "Try again in a few seconds … make down && make up" hint (`:716`), not the restart message. | Delete only `stack-<id>.env` on the hardened stack and run `make up`. Expected from the runbook: `STACK: fail - … missing`. Actual: `note created …`, then `FAIL storage`, `STACK: unhealthy`, and the generic hint. | fixed in 7a05dc3 |
| R7 | note | Build log decision 1, `supabase-local.md` F5 | The claim "not possible with CLI 3.4.0" is broader than its evidence. Only `db.password` in the config was tried. The bundle keeps a per-stack credential record with a `databasePassword` field ("Credential override databasePassword conflicts with the saved stack value"; `POSTGRES_PASSWORD:Ao(C.databasePassword)` for the db container), so another override channel may exist at stack creation. Criterion 23 (owner Q1, approved) is unmet. The owner must decide before merge; the orchestrator should not treat it as done. | n/a | closed: owner accepted Q1 2026-11-28 |
| R8 | note | Build log decision 2 | Residual of the split: on a **new** volume (CI, a new machine) `app.settings.jwt_secret` presumably holds the per-machine JWT secret, readable by every role. That is the opposite of the Goal ("the database holds no readable copy"), and the secret is service-role capable (R4). This is not a regression, because main's secret is public, but it is "not checked". One read-only query in the PR's CI run would settle it and set the follow-up's priority. | n/a | answered in fix pass (fresh volume holds the per-machine secret); follow-up row |
| R9 | note | `scripts/stack.sh:749-772` | Before the scheduled restart, a T020 `make up` against an **old** stack with any stopped container stops and restarts it (the T002 path) on the new config. That is an unscheduled switch-over that breaks every pre-T020 worktree. The behaviour comes from T002, but T020 gives it this new consequence. The orchestrator should know about it during the window. | n/a | operational rule in runbook; verifier runs no make up on a partly stopped shared stack |
| R10 | note | `scripts/stack.sh:157`, `:458`; brief D4 | Stale comments: "the env file with five values" (it has four), and `jwks_kids` "Prints the kids and algs" (it prints kids only). D4's "running stack uses different keys than `<file>`" comparison is not implemented and not listed as a deviation. F2 makes it moot (status prints config values), and `keys` and `storage` cover it, but say so in the build log. | n/a | fixed in 7a05dc3 |
| R11 | note | `scripts/stack.sh:603` | Every healthy `make up` runs `\password` again: a new salt, a new `ALTER ROLE` line with a SCRAM verifier in the Postgres log, every time. Harmless (no clear text, no connection impact), but `make up` is not quiet on repeat, and crit 13's log-count method only works on the old stack. | n/a | not fixed: accepted (only a SCRAM verifier is logged); see Fix pass |

Verdict: **changes needed.** R1 (password in `sed` argv, criterion 12) and R2 (README and
`.env.example` say the `postgres` password is per machine) must be fixed. R3–R6 should be. The owner
needs to decide on R7 (criterion 23) before merge. Not verified by me: CI on ubuntu-24.04
(criteria 4 and 20), and the [pre] probe results, which I did not re-run because the probe has been torn
down. The [post] criteria were not run either.

### Security — `security-reviewer`

Reviewed `git diff origin/main...adff07e`, read-only on the shared stack (still on the old config,
unchanged by me). Values were never printed: counts, lengths, names and status codes only.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| S1 | major | `supabase/config.jsonc:156-158` (`storage.s3_protocol.enabled: true`) | A `service_role` path to Storage that uses a public CLI secret is still open after T020. Storage's S3 protocol accepts `S3_PROTOCOL_ACCESS_KEY_ID`/`_SECRET`. In CLI 3.4.0 these are built-in constants that cannot be configured: the bundle's start path sets `s3AccessKeyId:vj, s3SecretAccessKey:Tj`, and both values sit in the CLI binary. S3 keys bypass RLS. The Kong route `storage-v1-s3` has only `cors` in front of it (`Access-Control-Allow-Origin: *`; the preflight allows `authorization,x-amz-*` and every method), so any local process, and a web page in the owner's browser (subject to the browser's local-network checks), can read and write every bucket. This is the same class of hole as the default secret key that T020 closes, and the restart does not change it. | The values of the running storage container's env (`docker inspect`, scratch file mode 600) are each found 2 times in the CLI binary (`grep -caFf`). A SigV4-signed `GET http://127.0.0.1:54321/storage/v1/s3/` (ListBuckets, region `local`, a stdlib-Python signer) with them gives **HTTP 200 `ListAllMyBucketsResult`**. The same request with a wrong secret gives 403. **Fix:** set `s3_protocol.enabled: false` (nothing in the product uses S3; a future `StoragePort` can revisit it) so it rides the same restart. Add an `off` check (no `S3_PROTOCOL_ENABLED=true` in the storage container, or the signed probe refused) and a line in `supabase-local.md` and the runbook. | fixed in 7a05dc3 (scope addition, orchestrator OK) |
| S2 | major | `README.md:110`, `.env.example:19-20`; `docs/runbooks/local-stack.md:75`, `docs/references/supabase-local.md` F5, Build log decision 1 | The leftover risk is stated wrongly, and that is the basis for the owner's Q1 decision. (a) README "Local network exposure" and `.env.example` say the `postgres` password is per machine. It is not (decision 1), so a reader concludes Postgres is safe on a LAN. (b) The docs give the residual as "`postgres`/`postgres`" (a non-superuser). In fact **`supabase_admin` (superuser, bypassrls)**, `supabase_auth_admin`, `supabase_storage_admin` and `authenticator` all accept the public password `postgres` on the host port (`pg_hba`: scram from every address). Any local process can therefore read the per-machine JWT secret out of the db container's environment and mint HS256 `service_role` tokens. Auth admin accepts those (200, F7). So T020 closes the HTTP-reachable forgery paths (browser, other origins), but not the local-process path. | Host psycopg connections with password `postgres`: `supabase_admin` connects with `is_superuser=on`, and `postgres`, `supabase_storage_admin`, `supabase_auth_admin` and `authenticator` connect too. As `supabase_admin`, `select pg_read_binary_file('/proc/1/environ')` lists `POSTGRES_PASSWORD` and `JWT_SECRET` (names only printed). The CLI passes `auth.jwt_secret` into the db container's `JWT_SECRET`, so after the restart this is the per-machine value. The bundle also hard-codes `ALTER ROLE supabase_admin ... PASSWORD 'postgres'` and `password ?? "postgres"` for the service roles, which is consistent with the builder's "CLI 3.4.0 cannot" (I did not re-run that on a probe). **Fix:** correct README and `.env.example`. State the real residual (superuser and every service role on `postgres`, and per-machine secrets recoverable by any local process) in the runbook, the references and decision 1, so the owner decides on accurate facts. Propose a follow-up row: a CLI upgrade or a supported `POSTGRES_PASSWORD`, else a documented acceptance with the Docker localhost binding and the `exposed` WARN as the guard. | fixed in 7a05dc3 (docs) |
| S3 | minor | `scripts/stack.sh:617` (`sync_env`) | The `aibos_api` password is in argv. `sed -E "s#...#\1$APP_ROLE:$API_PW@#"` runs `/usr/bin/sed` with the clear-text password in its arguments, which any local user can see with `ps`, on every healthy `make up`. Criterion 12 ("never appears in argv (code reading …)") is therefore not met. The build log's "41 samples, 0 hits" is a sampling miss: `sed` lives for milliseconds. Impact today is limited by S2. | A `sed` shim on `PATH` that logs `"$*"`, then line 617 run with a dummy `API_PW`: the log holds the password (`grep -c` = 1). **Fix:** build the URL without an external command, for example `awk` with `ENVIRON["API_PW"]`, or shell parameter expansion on the `DB_URL` value. Then grep every `$API_PW`/`sec_val` use for an external-command argument. | fixed in 7a05dc3 (= R1) |
| S4 | minor | `scripts/stack.sh:667` (`sync_env` keeps the target's mode) | The per-machine secrets leak through a loose `.env`. `sync_env` keeps the existing `.env` mode. The main checkout's `.env` is **644**, and `$HOME` is 750 with group `staff`, so every local account on this Mac can traverse into it. After the restart, the main checkout's `make up` writes the per-machine `SUPABASE_SECRET_KEY` (`service_role` on Storage) and the `aibos_api` password there, which undoes the 700/600 on `~/.config/aibos`. The values used to be public, so this exposure is new. | `stat -f '%Lp' /Users/giladmeidan/ai_recepcionist/.env` gives 644 (worktree `.env` files are 600). **Fix:** `sync_env` sets the written file to 600, with a printed note as `secrets_loose` does (on the symlink target when `.env` is a link), or at least shows a `WARN` in `status`. | fixed in 7a05dc3 |
| S5 | minor | `scripts/stack.sh:697-700` (`write_cli_env`) | `supabase/.env.local` may be a symlink, and nothing checks for one. `cmp`, `cp` and `chmod 600` all follow a symlink. A branch can commit a symlink at that path (git-ignored paths can still be committed, and here agents write the branches). `make up` then writes the JWT secret and the `sb_secret_` key wherever it points, for example under `apps/web/public/`. The secrets files themselves refuse symlinks (D1); this copy does not. | Code reading: no `-L` test before `cp "$TMP/cli.env" "$_f"`. **Fix:** fail when `supabase/.env.local` is a symlink or not a regular file. Write it as the secrets are written: `mktemp` in `supabase/` with umask 077, then `mv`. | fixed in 7a05dc3 |
| S6 | note | `scripts/stack.sh:258-277, 743-744, 770` | Can the placeholders start a stack? Not on any normal path. `up` runs `ensure_secrets`, which `fail`s on any `secrets_problem` before `load_stack_env`, so the placeholder branch is reachable only by `down` and `status`. `status` uses no key for a check (`SECRETS_OK` empty: auth, storage and keys FAIL), and `stop` uses no secret. The one gap is a file edited or removed between the two `secrets_problem` calls; `sb start` would then run on public placeholders (an HS256 `service_role` with a public secret and an empty JWKS). A manual `supabase start` without `.env.local` fails closed (F1). | Code reading. **Defence in depth:** in `cmd_up`, `[ -n "$SECRETS_OK" ] \|\| fail …` right after `load_stack_env`. | fixed in 7a05dc3 |
| S7 | note | `scripts/stack.sh:117-127, 107-113, 268` | ANSI fix (T002 S5) and masking. The ANSI strip works: plain, bold, 256-colour and CR-terminated markers all filter the next row (BWK awk). The `^`-anchored regex still misses an OSC-8-hyperlinked or prefixed marker, for example `✔ Started …`, and the row after it was printed. No per-machine value leaks that way: `mask.sed` replaces all four literal values (sed-safe because `secrets_problem` checks every value against hex or base64url patterns before `mask.sed` is built), and `sb_`/`eyJ` are masked. The JWK's `d` is not in `mask.sed`, and the S3 keys are not masked (they are public, see S1). | A synthetic harness on the extracted `mask` and `cli_progress`: `osc_link` and `emoji_prefix` printed 3 lines, with the dummy value present. **Fix direction:** drop the `^` anchor, strip OSC sequences too, and add the JWK `d` to `mask.sed`. | fixed in 7a05dc3 |
| S8 | note | Build log decision 2 (S3, S10 deferred) | The deferral is justified: the owner's size fallback named exactly S3 and S10. What remains: on a **new volume** (CI, a new machine, any wipe), `app.settings.jwt_secret` presumably holds the **per-machine** JWT secret (the init's `ALTER DATABASE` takes the db container's `JWT_SECRET`), readable by every role, `aibos_api` included. An SQL injection in the API would then become Auth admin through an HS256 `service_role` token. The builder did not check a new volume. On the shared (old) volume it holds the old default (55 characters, checked), which nothing trusts after the restart. The `supabase_admin` default ACLs (S3) stay latent while PostgREST is off. | Follow-up row content: verify `app.settings.jwt_secret` on a new volume, reset it as `supabase_admin` with logging suppressed, add the S3 revoke, the `db` health line and the two tests (commit c00e169 had them). Also write down that the per-machine JWT secret is itself a `service_role` HS256 key, so every copy of it (db env, `.env.local`) counts. | follow-up row (Outcome draft) |
| S9 | note | `scripts/stack.sh:162, 205-210, 577-579` | Secrets dir hardening. `secrets_problem` refuses symlinked files but not a symlinked `$SECRETS_DIR`, and `file_mode` uses lstat (`stat -f %Lp` without `-L`), so a symlinked dir is "tightened" on every run and `status` warns forever. Ownership is not checked. `mv` onto a path that became a directory would move into it. None of this can be exploited by another user: the paths are under `~/.config` (755, owned by the user). `AIBOS_SECRETS_DIR` left in a shell would start a *down* shared stack with scratch secrets. | Code reading. **Optional:** treat a symlinked or foreign-owned dir like a symlinked file, and name `AIBOS_SECRETS_DIR` in the `secrets` line when it is set. | fixed in 7a05dc3 |
| S10 | note | `scripts/stack.sh:598-603`; F10 | `\password` sends a SCRAM verifier, which `log_statement=ddl` and `pg_stat_statements` keep on every `make up`. That is acceptable: a 256-bit random secret cannot be brute-forced offline, and a verifier cannot authenticate. The old clear-text `aibos_api_local` rows stay in logs, but the value is dead after the restart. | — | accepted, no change |

What I checked and found sound:
- **Generation:** `od -N32` from `/dev/urandom` gives 256-bit hex. `head -c 24 /dev/urandom | base64url` cut to 22+8 characters gives about 180 bits per key. The JWK comes from the CLI. Under the lock with umask 077, a `mktemp` in the same dir then `mv`; no overwrite. No value reaches argv during generation: `printf` is a builtin, and the values pass through command substitution and pipes.
- **CLI and checks:** the CLI gets the values through the environment only. `curl` gets the `apikey` through `-K -` (stdin). The DB password goes through a stdin file in the 700 `$TMP`.
- **Logs and history:** no value is in the branch history (`git log -p` counts 0 for the `sb_…_{22}_` and 64-hex shapes). The kong, storage and auth logs hold 0 `sb_` or `eyJ` strings and no `apikey`. `~/.supabase/traces` holds no keys. CI prints no env, `.env` or status (the repository is **public**, so CI logs are public). Criterion 4's CI checks are still for the verifier.
- **T007 trust root:** ES256 only, with the algorithm list fixed by the code (`_jwt.py:37,259`), plus issuer and audience. The served JWKS has no `d` (fields `alg crv ext key_ops kid kty use x y`). The 300 s cache window is documented. The `keys` gate needs exactly the file's `kid` and alg ES256.
- **Password gate:** I traced both sides. T020 changes the password and `.env` only when every check passes, including `keys` (the file's `kid`) and Storage 200 with the file's secret key. main's `stack.sh` needs `/rest/v1/` 200 and Studio, so it cannot reset the password on the hardened stack. A pre-T020 checkout that restarts a down or partly running stack brings the demo keys back (documented, shown as `FAIL keys`).
- **Surface:** PostgREST, Studio and pg_meta are off in the config, and the Kong routes for them would answer 503 (F3/F4). Ports are bound to 127.0.0.1 and `[::1]` today.

Verdict: **changes needed.** 2 major (S1, S2), 3 minor (S3–S5), 5 notes. S1 and S2 must be settled before the orchestrator's restart: S1 rides the same restart, and S2 changes what the owner is told about the postgres decision.

### QA — `qa-reviewer`

What I checked: read the brief, `scripts/stack.sh`, the config diff, the new test, `ci.yml` and `origin/main:scripts/stack.sh`. I ran the new test file against the shared stack (read-only; `.env` values taken from the main checkout's `.env` through the environment, nothing printed): 2 failed, each for its own reason (demo `kid` trusted; `/rest/v1/` answers 200). So criterion 20 [now] holds and the tests bite. `ruff` and `mypy` pass on the file, and `pytest tests/integration` collects it. I ran `make status` on the shared stack, then `sh scripts/stack.sh status` (read-only) against a scratch `AIBOS_SECRETS_DIR` with valid secrets, then with each defect in turn. Missing key, empty value, CRLF file, symlinked env file, bad JSON, two keys in the JWK file, JWK without `d`, and HOME unset all gave `FAIL secrets`. Loose modes gave a WARN on an `ok` line. A good set gave `FAIL keys … demo key is still trusted … restart it with make down && make up`. I also ran `mask` and `cli_progress` on a synthetic input (ANSI-coloured marker, a value before and after it, a value inside colour codes): 0 leaks. I did not run `make verify` (the shared stack cannot be restarted, so the integration stage cannot pass on it) and never ran `make up`.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| Q1 | major | Build log "Evidence" (lines for crit 1–3, 5, 12, 13, 16, 19); `scripts/stack.sh` (about 270 new lines of secret validation, the password gate, masking) | The script behaviour that matters most has no test in the repository, and the Build log holds summaries, not the "exact commands and outputs" the Test plan asked for (for example `switchover.txt` is in a scratchpad, not committed). The verifier cannot replay "each gives `STACK: fail - <file> …`, `.env` unchanged" or the gate from what is on the branch. Much of it can be automated read-only: `sh scripts/stack.sh status` with a tmp `AIBOS_SECRETS_DIR` reaches `FAIL secrets` for missing key, empty value, symlink, bad JSON and loose modes, touches no stack and works on the shared stack (I ran exactly that). `mask` and `cli_progress` can be run from a test on synthetic input. `cfg_port` can be run on a config copy with shifted ports. | Change `secrets_problem` so an empty `AIBOS_API_DB_PASSWORD` is accepted, drop the `-L` test, or remove `mask.sed` from `mask()`: nothing in `make verify` goes red. Only a person re-running the probe notices. | fixed in 7a05dc3 (test_stack_script.py, 13 tests) |
| Q2 | major | Test plan "Probe stack" step 5; Build log (no entry) | The "old worktree" rehearsal (main's `stack.sh` against the hardened probe: what it prints, `.env` and the password untouched) was never run or recorded. D6's claim "no password ping-pong" rests on it. By reading `origin/main:scripts/stack.sh` I expect it to hold (old `api` check wants `/rest/v1/` = 200, so it prints FAIL, and `ensure_app_role` and `sync_env` run only when `UNHEALTHY` is empty; with every container running it stops at `final_line`). But a stopped container sends the old script into `sb stop` then `sb start` with the old config, and that path is not covered either. This is the main way the restart goes wrong afterwards, and it is unproven. | On the hardened probe, run `git show origin/main:scripts/stack.sh` as `sh <file> up` in a copy of main's tree; record the output, `cmp` of `.env` and the ALTER ROLE log count. Not done. | done in fix pass; old-checkout rule in runbook |
| Q3 | major | Brief "Restart plan" step 5 ("5–12, 14, 15, 17 and 22, and `make verify`") | The [post] list is out of date after the deviations and incomplete. It names 10 and 11 (moved out), and 12 and 23 need the changes below. It leaves out checks the verifier needs. See "[post] list" under the verdict. | A verifier who follows the list literally marks 10 and 11 as failed, or skips the cases below. | handed to verifier (QA [post] list) |
| Q4 | minor | `tests/integration/test_stack_surface.py:44-49` | `test_postgrest_is_off` asserts only `!= 200`. If the `apikey` it reads is stale (a worktree whose `.env` still has the old publishable key right after the restart), Kong answers 401 and the test passes without proving PostgREST is off. A PostgREST that was switched back on would also pass in that state. `/graphql/v1` (criterion 14) is not checked. It would be firmer to assert the codes seen (503 on the probe) or to use a key that is known valid. | On the hardened stack, set `SUPABASE_PUBLISHABLE_KEY=x` in the environment: the test passes whatever PostgREST does. | fixed in 7a05dc3 |
| Q5 | minor | Config: `minimum_password_length` 8 (criterion 22), `studio.enabled` false, `auto_expose_new_tables` false | No automated check pins them. Criterion 22 (W12, the owner's choice) was proved once by hand on the probe. A later config edit (T029 touches this file) could set 6 again unseen. A non-mutating test is cheap: `POST /auth/v1/signup` with a 7-character password gives 422 `weak_password` (on an old config it creates a user, so the test needs the cleanup `conftest.py` already has). | Set `minimum_password_length` back to 6 and run `make verify` after a restart: still green. | fixed in 7a05dc3 |
| Q6 | minor | `scripts/stack.sh` `health_report`, `keys` line (lines 525-538) | When the secrets files are missing (every worktree on the shared stack until it runs `make up`), `make status` prints `FAIL keys … cannot check: Auth is not running or the secrets are missing`. Auth is running, and the line does not say the demo key is trusted or that a restart is needed. I saw this on the shared stack in this worktree. Criterion 16 [now] asks for FAIL lines that "say a restart is needed and how"; the Build log's run used a scratch dir with generated files, so it did not show this. The `data api` line does say it. | `make status` on the shared stack with no `~/.config/aibos` files (what the verifier will run). | fixed in 7a05dc3 |
| Q7 | minor | Build log crit 12 | The "values never in argv" proof is `ps` sampled every 50 ms (41 samples), which cannot rule out a short-lived process. The design (`\password` on stdin, `docker exec -i`, password file in a mode-700 `$TMP`) and code reading are sound, so this is low risk. | Not reproducible as evidence. | fixed in 7a05dc3 (argv shim) |
| Q8 | note | `.github/workflows/ci.yml` (unchanged) | CI does exercise fresh generation on Linux: a clean runner has no `~/.config/aibos`, `make up` generates it, `make up` fails (exit 1) if `keys` or `data api` are not hardened, and `make verify` then runs the new test. That is the only Linux proof (Ubuntu `dash`, GNU `od`, `base64`, `stat -c`, `mawk`), and it has not happened yet ("CI run: not yet"). I read the script for GNU differences and found none. Not covered by CI: a second `make up` is idempotent (crit 2), the unhappy paths (crit 3), the gate. | The pull request's CI run. | note, no change |
| Q9 | note | `tests/integration/test_identity.py` (HS256 test) | The integration stage still reports `1 skipped`: the HS256-with-the-real-secret test. A skip is not a pass. The closing of the default-secret `service_role` path (criterion 9) is therefore proved only by hand on the probe, and no automated test would catch the CLI's default JWT secret coming back. Out of scope by the brief, so no change needed now. | `make verify` output on any stack. | follow-up row (Outcome draft) |
| Q10 | note | `scripts/stack.sh` `load_stack_env` (`mask.sed`) | `mask()` replaces the four env values but not the JWK private part (`d`). Only an issue if the CLI ever prints the JWK. Security reviewer's call; mentioned because the masking evidence (crit 19) covers only the four values. | n/a | fixed in 7a05dc3 |

Verdict: **changes needed.** 0 blockers, 3 major (Q1, Q2, Q3), 4 minor, 3 notes. The two new tests are at the right layer (real HTTP to the running stack, read-only, no sleeps, no real secrets, no state), are collected by `make verify` and bite on today's shared stack. They are not flaky. They cover only the JWKS and PostgREST; every other new behaviour is proved by hand.

**[post] list for the verifier (after the orchestrator's restart), replacing "5–12, 14, 15, 17 and 22":**
- Before the restart (read-only, restart plan step 2): `make status` from this worktree, the JWKS `kid`, and counts of `auth.users` and `migration list` rows, so "data survive" (F5 was shown on the probe only) can be compared after. Save one throwaway user's token to a mode-600 file for criterion 8.
- Run: 5, 6, 7, 8, 9, 12 (without the "clear text in logs" half that needs the old statements gone: check only that the per-machine value is absent and that `aibos_api_local` is refused; old log lines remain), 14 (including `/graphql/v1`, Auth, Storage and the mail catcher), 15, 17, 21, 22 (7 and 8 characters; the user created before the restart still signs in), then `make verify` and `uv run … pytest tests/integration/test_stack_surface.py` (criterion 20 [post]; expect 2 passed).
- Do not run: 10, 11 and 23 (out of this change). Criterion 12's "`make integration` passes and `/health` database ok" stays.
- Add: (a) `make status` from a second worktree that has T020, before and after its own `make up` (expect FAIL on old keys, then `STACK: up`, `.env` four lines equal to the first worktree's, crit 5); (b) the old-worktree case (Q2) as read-only `status` only, never `up` from an old checkout; (c) `supabase/.env.local` exists (mode 600) and `migration list` and `migration up` work in a worktree with no `AIBOS_STACK_*` in the shell (crit 6); (d) the running API restarted, or 300 s waited, before judging the demo-token result (crit 8); (e) `make down` run from a checkout whose secrets files exist, to prove the placeholders are not used then (they are for missing files only).
- Before the restart, on the pull request: CI green, `gh run view <id> --log | grep -cE 'sb_secret_[A-Za-z0-9]'` is 0 and the log shows the "created …" notes (criteria 4 and 20, still open per the Build log).

---

## Verification — written by `verifier`

Verified HEAD `d1f7b8e` (branch `task/T020-stack-access`), 2026-11-28, scope: the [now] and [pre] criteria. The
[post] criteria wait for the restart and are not verified here. `$S` = the verifier's scratch directory. Every value
was handled in mode-600 scratch files and compared with `match`/`differ` or `grep -cFf` (one values file: the four
per-machine values and the JWK `d`); no value is printed below. Commands ran from the probe copy
(`git archive HEAD`, project `aibos_t020_probe`, ports 55320–55329, `scripts/stack.sh` byte-identical to the branch's,
`project_id` re-read before every start, stop and down) unless marked shared.

**Probe set-up.** The scratch directory still held the builder's probe volumes (`supabase_db_aibos_t020_probe`,
`supabase_storage_aibos_t020_probe`). My first start reused them, so I stopped, removed those two volumes by name and
started again from a fresh volume on main's config (`git show origin/main:supabase/config.jsonc`, probe ports): old
JWKS `kid` `b81269f1-…` only, one user with a 6-character password (sign-up HTTP 200), `public.t020_scratch` with one
row, `aibos_api` password set to the old test value, 3 migration rows. Before: Auth `/auth/v1/user` with a token forged
with the CLI demo key (`supabase gen bearer-jwt`, header `ES256` + the demo `kid`, `sub` = the real user): **200**;
`/rest/v1/` **200**; Storage SigV4 ListBuckets with the CLI's built-in S3 keys (keys read from `status -o env` into a
mode-600 file, signed by a stdlib script): **HTTP 200** `ListAllMyBucketsResult`.

| # | Result | Evidence |
|---|---|---|
| 1 [pre] | pass | First `make up` on a non-existent dir: `note created $S/v-secrets (mode 700)` + both files. `stat -f '%Lp %HT'`: `700 Directory`, `600 Regular File` x2. `awk -F= '{print $1, length($2)}'`: `AIBOS_STACK_JWT_SECRET 64`, `AIBOS_STACK_PUBLISHABLE_KEY 46`, `AIBOS_STACK_SECRET_KEY 41`, `AIBOS_API_DB_PASSWORD 64` (four keys, since Q1 is out). Shapes: hex 64 / `sb_publishable_…` / `sb_secret_…`. JWK: `list 1 kty EC crv P-256 alg ES256 kid 11808d8d… has_d True`. |
| 2 [pre] | pass | Third `make up`: exit 0, `shasum -a 256` of both files identical before and after. Two `make up` started 0.3 s apart on the non-existent dir and the fresh-config stack: A created dir and files, started the stack, `STACK: up`, exit 0; B printed `Another make up … waiting`, then `Stack is already running; not restarting it`, `STACK: up`, exit 0. JWKS: 1 key, `kid` vs file `kid`: `match`. |
| 3 [pre] | pass | Each via `sh scripts/stack.sh up` with a copy of the secrets dir and `ENV_FILE` a copy of `.env`: key missing `STACK: fail - …env has no value for AIBOS_STACK_SECRET_KEY.`; empty value `… no value for AIBOS_STACK_JWT_SECRET.`; symlink `… .env is a symlink.`; bad JSON `…-signing-keys.json is not a JSON array holding one ES256 private key.` Every one: exit 1, a second line with the fix ("Restore the file from a backup, or delete both … to have make up make new ones"), `ENV_FILE` and `supabase/.env.local` unchanged (`cmp`), 2 files in the dir, the broken file kept (not regenerated), 0 value hits. Modes 755/644: `note tightened the modes of: …`, then `700 600 600`, content unchanged, `STACK: up`. `env -u HOME … up`: `STACK: fail - HOME is not set, so there is nowhere to keep the lock.` exit 1. `status` on an empty dir: `FAIL secrets … .env is missing: run make up`, `STACK: unhealthy`, exit 1, 0 new files and 0 entries in the dir (`find -newer` stamp). |
| 4 [pre] | pass for the parts available; CI log part pending CI | `git grep -cFf $S/vals.txt HEAD`: 0 files. `make secrets` (branch worktree): `79 commits scanned … no leaks found`. Output of 7 probe runs (`make up` x4 incl. Studio on/off, shimmed up, `status`, partial restart) `grep -cFf`: 0. `git diff origin/main -- .github`: 0 lines; `git grep 'secrets\.' -- .github`: 0. Pending: `gh run view … | grep -cE 'sb_secret_[A-Za-z0-9]'` and CI's `make up` output (no PR yet). |
| 5 [pre] | pass | `.env` `SUPABASE_PUBLISHABLE_KEY` and `SUPABASE_SECRET_KEY` vs the file: `match`, `match`. `DATABASE_URL` user `aibos_api`, password vs `AIBOS_API_DB_PASSWORD`: `match`. A second env file (comments, `FOO`, `export ANTHROPIC_API_KEY=…`, stale values) after `ENV_FILE=… make up`: `updated: SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY, SUPABASE_SECRET_KEY, DATABASE_URL`; the other lines identical; the four lines of the two files: `match` x4. `.env` and `supabase/.env.local` are mode 600. |
| 6 [pre] | pass | No `AIBOS_STACK_*` in the shell. `pnpm exec supabase --agent no migration list`: exit 0, 9 lines, 0 value hits. `migration up`: `Target: local stack (127.0.0.1:55322)`, `Local database is up to date.`, exit 0. `supabase/.env.local` (holds only `AIBOS_STACK_SIGNING_KEYS_PATH`) **was needed**: with it moved aside, `migration list` exits 1 (`failed to read signing keys`). |
| 7 [pre] | pass | JWKS: one key, `ES256`, `kid 11808d8d…` equal to the file's, not `b81269f1-…`, no `d` in the JWKS. |
| 8 [pre] | pass (deviation as approved: Auth 403) | Demo-signed token after the switch-over: Auth `/auth/v1/user` **403** `bad_jwt` (200 before); API `/v1/me` (uvicorn from the probe copy, port 8031, `/health` `{"status":"ok","database":"ok"}`) **401**. Token issued before the restart: Auth 403, API 401. Fresh sign-up with the per-machine publishable key: Auth 200, API 200. Forge method that worked: `supabase --workdir <scratch> gen bearer-jwt` with a default config. [now] (API 200 on the shared stack) not run, the brief for this run lists only 16 and 20 as [now]. |
| 9 [pre] | pass for the secret-key half; publishable-key half = recorded deviation | Default secret key at `/storage/v1/bucket`: **400** (per-machine: **200**); at `/auth/v1/admin/users`: **401** (per-machine **200**). HS256 `service_role` JWT signed with the default JWT secret (PyJWT from the venv): `/auth/v1/admin/users` **403**, Storage **400**. Default publishable key at `/auth/v1/settings`: **200**, and 200 with no key at all (Kong does not check `apikey` on Auth routes); at `/rest/v1/`: 503. |
| 10, 11, 23 | not in this run | Moved out / dropped by the owner (Decisions after the build). |
| 12 [pre] | pass | `docker logs supabase_db_aibos_t020_probe | grep -cFf $S/pw`: 0; all probe containers' logs against all values: 0. `select query from extensions.pg_stat_statements` vs the password: 0 (18 `alter role`/`\password` rows exist, none with clear text). PATH shim (35 wrappers logging argv, built by me; a first attempt looped because a shell function resolved a wrapper to itself, redone with absolute paths): `PATH=$S/vshim:$PATH sh scripts/stack.sh up` exit 0, `STACK: up`, 277 logged commands (9 `awk`, 1 `docker exec -i`), `grep -cFf vals.txt` on the log: **0**; control (a command with the password in argv): 1 hit. Old `aibos_api_local`: `FATAL: password authentication failed`. Per-machine `DATABASE_URL`: connects as `aibos_api`. `/health`: database `ok`. `make integration` (inside `make verify`): 143 passed, 1 skipped. |
| 13 [pre] | pass | Old-config stack, `aibos_api` set to the old test value, branch `stack.sh` in the copy: `make up` printed `FAIL data api, keys, storage, config`, `STACK: unhealthy`, exit 1 (make: 2). Container ids identical (8), `docker logs … | grep -ci 'alter role'` 47 before, 47 after, `.env` `cmp` unchanged, old URL still connects as `aibos_api`. |
| 14 [pre] | pass | After `make down && make up` on the branch config: containers `auth db inbucket kong storage`; `/rest/v1/` **503**, `/graphql/v1` **503**, with the per-machine publishable key; config `api.enabled false`, `auto_expose_new_tables false`; Auth `/auth/v1/health` 200, mail `/api/v1/info` 200, Storage 200. |
| 15 [pre] | pass | No `supabase_studio_` or `supabase_pg_meta_` container; Studio port 55323 `000`; `/pg/` **503**. Studio on (probe config copy, `make down && make up`): `WARN studio … port 55323`, `STACK: up`, exit 0, 2 containers, port 307, `/pg/` 200; `make status` the same. Off again: 0 `WARN`, 0 containers, port `000`, `/pg/` 503. |
| 16 [now] | pass | Shared stack, `AIBOS_SECRETS_DIR` = empty scratch dir, `ENV_FILE` = a copy of the shared `.env`. All 8 shared containers were running. `make status`: `FAIL secrets … is missing: run make up`, `FAIL data api … PostgREST is running (old config); restart it with make down && make up …`, `FAIL keys … run make up first; if the stack still runs the old config, restart it with make down && make up …`, `FAIL storage`, `FAIL config … S3-protocol`, `WARN studio`, `STACK: unhealthy`, exit 1 (make 2), 0 new files in the dir. `make up` (the single run): created the two files in scratch, then `FAIL data api` (old config), `FAIL keys … the CLI's public demo key is still trusted (old config)`, `FAIL storage HTTP 400`, `FAIL config`, `STACK: unhealthy … The stack was not changed`, exit 1 (make 2). Container ids: identical (8, `cmp`); `.env` copy: byte-identical; the shared `.env` untouched; no `.env` or `supabase/.env.local` in the worktree; shared `DATABASE_URL` still connects as `aibos_api`. The shared DB log's `ALTER ROLE` count was 431 before and 431 right after; it later rose to 573 because the T019 session's tests alter `t019q_*` roles (last non-`t019q_` line is 16:51 UTC, before my run). |
| 17 [pre] | pass | `make status` on the hardened probe: `ok` for secrets, postgres, data api, auth, keys, storage, mailpit, off (`realtime, edge runtime, analytics, pooler, S3 protocol not running`); no `WARN studio`; `STACK: up`, exit 0; 0 value hits. There is no `db` line: it moved out with S3/S10. |
| 18 [pre] | pass | Everything above ran on 55321–55324 with `scripts/stack.sh` byte-identical to the branch's (`diff -q`): correct lines for api, postgres and mailpit, Studio checked on 55323. |
| 19 [pre] | pass | `cli_progress` on an ANSI-coloured `supabase local development setup is running.` line preceded by a progress line and followed by box rows holding the secret key and the DB password: 1 line printed (`Starting database from backup...`), `grep -cFf vals.txt` on the output 0 (the input had 2). Also covered by `test_stack_script.py`. |
| 20 [pre] | pass for the probe; CI part pending CI | `make verify` on the probe: `doctor` ok, `lint` All checks passed, `typecheck`, `imports`, 415 unit tests passed (+ api-contracts 5, ui 7, web 125), `secrets` no leaks found, integration **143 passed, 1 skipped** (`test_identity.py:121` HS256 test: the JWT secret is not in the environment), `SKIP tenant isolation … T009`, `contract-check`, `SKIP LLM replay … T104`, `build`, `RESULT: pass` (exit 0). `pytest tests/integration/test_stack_surface.py tests/integration/test_stack_script.py` on the probe: 16 passed. |
| 20 [now] | pass (the tests bite) | `uv run --locked --all-packages pytest tests/integration/test_stack_surface.py` on the shared stack, values from a copy of the shared `.env`: **3 failed** (2 tests, one parametrised twice): `test_auth_trusts_one_es256_key_and_it_is_not_the_cli_demo_key` ("Auth trusts the CLI's built-in signing key … The stack runs the old config"), `test_postgrest_is_off[/rest/v1/]` ("/rest/v1/ gave HTTP 200, expected 503"), `test_postgrest_is_off[/graphql/v1]` ("HTTP 404, expected 503"). `tests/integration/test_stack_script.py` on the shared stack: **13 passed**. |
| 21 | pass | `git diff --stat origin/main...HEAD`: 10 files (`.env.example`, `README.md`, `docs/references/supabase-local.md`, `docs/runbooks/README.md`, `docs/runbooks/local-stack.md`, `scripts/stack.sh`, `supabase/config.jsonc`, the task file, `tests/integration/test_stack_script.py`, `test_stack_surface.py`). `git diff --name-only … | grep -E '^(Makefile|\.github/|apps/|core/|supabase/migrations/)|conftest.py'`: 0. |
| 22 [pre] | pass | `auth.minimum_password_length` 8 in the config. Sign-up with 7 characters: **HTTP 422** `weak_password` ("Password should be at least 8 characters."). `PUT /auth/v1/user` with 7: **422** `weak_password`. 8 characters: sign-up **200**, `PUT` **200**. The 6-character account made on the old stack signs in after the switch-over (`POST /auth/v1/token?grant_type=password`): **200**; again 200 after the partial restart. Users, scratch row and migrations survive the plain `make down && make up` (users 1 -> 2 after my fresh sign-up, row `survives`, 3 migration rows). The probe database, with the throwaway users, was removed in the teardown. |
| S1 [pre] | pass | SigV4 ListBuckets (region `local`, built-in S3 keys from the CLI via `status -o env` into a mode-600 file, never printed or committed): old config **HTTP 200**; hardened probe **HTTP 404** (`Route GET:/s3 not found`); the storage container env has no `S3_PROTOCOL_ENABLED=true` (count 0); `off` line `… S3 protocol not running`. On the old stack the check printed `FAIL config … S3-protocol`. |

**Two things the brief did not list, run on the probe.**
1. `make up` with a different, new secrets directory while the hardened stack runs (a user deleted `~/.config/aibos`):
   created the new files with `note a stack is running that was started with other values: restart it …`, then
   `FAIL keys … are not exactly the per-machine key`, `FAIL storage HTTP 400`, `STACK: unhealthy`, exit 1, "The stack
   was not changed"; `ENV_FILE` unchanged and the original `DATABASE_URL` still connects (no password swap). One side
   effect: it rewrote `supabase/.env.local` to point at the new dir (documented test-only override behaviour); the next
   `make up` with the right dir put it back.
2. `docker stop` on the Auth container, then `make up` on the branch: `The stack is only partly running; restarting it
   (your data is kept).`, all `ok` lines, `STACK: up`, exit 0, same JWKS `kid`, no value in the output, the 6-character
   account still signs in (200). The restart stayed hardened.

**Teardown.** `supabase stop --no-backup` in the probe copy only (project_id checked first), then volumes and
networks named `aibos_t020_probe` removed: 0 containers, 0 volumes, 0 networks left. Shared stack afterwards: the same
8 container ids, shared `.env` byte-identical.

**Not verified here.** [post] criteria (5–9, 12, 14, 15, 17, 22, `make verify` on the restarted shared stack); criterion
4's CI-log checks and criterion 20's CI run (need the pull request); criterion 8 [now] (API 200 with a forged token on the
shared stack, not requested for this run); the old-checkout rehearsal (builder's Q2 evidence, not repeated). The
HS256 `test_identity.py` test still skips, so the default-JWT-secret closure (criterion 9) is proved by hand only.

Definition-of-done lines not met:
- "Every acceptance criterion … shown working": the [post] items, criterion 4's CI-log checks and the CI part of 20 are not shown yet.
- "Pull request merged with green CI (run URL in the task file) … Outcome section": no pull request yet; Outcome not filled.
- "New behaviour has tests": met for the JWKS, PostgREST, config pins and the script (16 tests); the closure of the default JWT secret has no automated test (HS256 test skips) and the `postgres:postgres` exposure is documented, not closed (owner accepted).
- Met: `make verify` on the probe `RESULT: pass` (SKIP stages are not passes); review panel's findings closed or turned into follow-up rows; no secrets added (gitleaks and `git grep -cFf` 0); docs updated (README, runbook, references); scope kept (S1 is an approved addition); `security-reviewer` ran and its majors are fixed.

### [post] after the restart

Verified 2026-11-28 on the shared stack (project `ai_recepcionist`, ports 543xx) after the orchestrator's `make down`
then `make up` from this worktree (HEAD `02252ae`, code unchanged since). Values stayed in mode-600 scratch files
(`vals.txt` = the four per-machine values and the JWK `d`); compared with `match`/`differ` or `grep -cFf`; none printed.
The API ran from this branch (`uvicorn --factory aibos_api.app:create_app`, port 8047, started after the restart so its
key cache was fresh) and was stopped afterwards (port 8047 free).

**Before / after**

| What | Before the restart | After the restart |
|---|---|---|
| JWKS `kid` | one key, ES256, the CLI demo `kid` `b81269f1-21d8-4f2e-b719-c2240a840d90` | one key, ES256, `kid` `713556b5-…`, equal to the per-machine JWK file's, not the demo `kid`, no `d` in the JWKS |
| PostgREST | `supabase_rest_` container running; `make status` `FAIL data api` (old config) | no container; `/rest/v1/` 503 and `/graphql/v1` 503 (per-machine publishable key); `ok data api … off` |
| Studio and pg_meta | containers running; `WARN studio` on port 54323 | no `supabase_studio_`, `supabase_pg_meta_` or `supabase_rest_` container (`docker ps -a` count 0); port 54323 `000`; Kong `/pg/` 503 |
| S3 protocol | enabled; `FAIL config … S3-protocol` | SigV4 ListBuckets with the CLI's built-in S3 keys: **HTTP 404** (`Route GET:/s3 not found`); storage container has no `S3_PROTOCOL_ENABLED=true` (count 0); `ok off … S3 protocol not running` |
| Demo-signed token (saved before the restart, ES256, demo `kid`) | Auth `/auth/v1/user` **200** | Auth **403** `bad_jwt` ("unrecognized JWT kid b81269f1-…"); API `/v1/me` **401** |
| Fresh token (sign-up with the per-machine publishable key) | n/a | Auth **200**, API `/v1/me` **200** |
| `auth.users` | 0 when counted (the before user was made after that count) | 3: the before user (made before the restart) and the 2 users I made. The before user signs in with its 6-character password: 200 |
| Migrations | max `20261128115733`, 3 rows | max `20261128115733`, 3 rows (`migration list`: Local = Remote for all three) |
| `make status` | `STACK: unhealthy - secrets, data api, auth, keys, storage, config`, make exit 2 | `STACK: up`, exit 0 |
| Containers | 8 (studio, pg_meta, storage, rest, inbucket, auth, kong, db) | 5 (`auth db inbucket kong storage`) |

| # | Result | Evidence |
|---|---|---|
| 5 [post] | pass | `SUPABASE_PUBLISHABLE_KEY` vs the per-machine file: `match`; `SUPABASE_SECRET_KEY`: `match`; `DATABASE_URL` user `aibos_api`, password vs `AIBOS_API_DB_PASSWORD`: `match`. Every other `.env` line equals `.env.example`'s (`diff` empty). `.env` and `supabase/.env.local` mode 600; dir 700, both secret files 600. Second checkout: a `git worktree` was not allowed, so a scratch `ENV_FILE` with stale values and a `FOO=bar` line. `make status` read it, changed nothing (`cmp` identical) and printed `STACK: up`. Then one `ENV_FILE=<scratch> make up` (no restart: "Stack is already running; not restarting it.", container ids identical, exit 0): `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_SECRET_KEY`, `DATABASE_URL` equal this worktree's: `match` x4; `FOO=bar` kept; mode 600; 0 value hits in the output; this worktree's `.env` byte-identical. |
| 6 [post] | pass | No `AIBOS_STACK_*` in the shell. `pnpm exec supabase --agent no migration list` exit 0 (3 migrations); `migration up`: `Local database is up to date.`, exit 0; 0 value hits in both. `supabase/.env.local` (holds only `AIBOS_STACK_SIGNING_KEYS_PATH`) **was needed**: moved aside, `migration list` exits 1 (`failed to read signing keys`); put back, mode 600. Needs Node 24: under Node 20 the repo's pnpm shim fails in corepack (unrelated to T020). |
| 7 [post] | pass | JWKS: 1 key, `ES256`, `kid` equals the file's (`True`), is not the demo `kid` (`False`). |
| 8 [post] | pass (approved deviation: Auth 403) | See the table. The saved demo-key token: 403 `bad_jwt` at Auth, 401 at the API. A fresh token: 200 at both. Caveat: the API was started after the restart, so this does not show the 300 s key-cache expiry on a long-running API. |
| 9 [post] | pass for the secret-key half; publishable-key half = recorded deviation | Default keys taken from the CLI binary with `grep -ao` into scratch files. Default secret keys (2 candidates) at `/storage/v1/bucket`: **400**, at `/auth/v1/admin/users`: **401**; the per-machine secret key: **200** and **200**. HS256 `service_role` JWT signed with the default JWT secret (PyJWT from the venv): `/auth/v1/admin/users` **403**, Storage **400**. Default publishable keys (4 candidates) at `/auth/v1/settings`: **200**, and 200 with no key at all (Kong does not check `apikey` on Auth routes): the deviation. None of the default keys equals a per-machine one (`grep -cxFf` 0). |
| 12 [post] | pass | `docker logs supabase_db_ai_recepcionist \| grep -cFf pw`: **0**; all five values against each of the 5 containers' logs: **0**. `select query from extensions.pg_stat_statements` (4903 rows; 24 mention "password", none in clear): `grep -cFf pw` **0**. `DATABASE_URL` from `.env` connects as `aibos_api`; the old `aibos_api_local`: `FATAL: password authentication failed`. API `/health`: `{"status":"ok","database":"ok"}`. `make integration` ran inside `make verify`: 143 passed, 1 skipped. The argv half was proved on the probe ([pre]), not repeated. |
| 14 [post] | pass | Containers `auth db inbucket kong storage`; `/rest/v1/` **503**, `/graphql/v1` **503**; `supabase/config.jsonc` has `api.enabled false` (line 13) and `auto_expose_new_tables false` (line 32); Auth `/auth/v1/health` 200, Storage with the per-machine secret key 200, mail catcher `/api/v1/info` 200. |
| 15 [post] | pass | No `supabase_studio_`, `supabase_pg_meta_` or `supabase_rest_` container (stopped ones included); Studio port 54323 `000`; Kong `/pg/` **503**. |
| 17 [post] | pass | `make status`: `ok` for secrets, postgres, data api, auth, keys, storage, mailpit, off; no `WARN studio`; `STACK: up`, exit 0; 0 value hits; nothing created in `~/.config/aibos` (`find -newer` 0). There is no `db` line (moved out with S3/S10). |
| 22 [post] | pass | `minimum_password_length` 8. Sign-up with 7 characters: **422** `weak_password` ("Password should be at least 8 characters."). `PUT /auth/v1/user` with 7: **422** `weak_password`. `PUT` with 8: **200**. Sign-up with 8: **200** (twice). The before user (6-character password, made on the old config): `grant_type=password` **200** with an access token. |
| S1 [post] | pass | SigV4 ListBuckets, region `local`, the CLI's built-in S3 key pair taken from the CLI binary into a mode-600 file (never printed): **HTTP 404**. `supabase status -o env` no longer prints the S3 keys (S3 is off), so the binary was the source. |
| Data survival | pass | Migrations: max `20261128115733`, 3 rows, same as before. Users: a user created before the restart exists afterwards and signs in with its old password; the "before" count file said 0 because that user was made after the count. |
| 20 [post] | pass | `pytest tests/integration/test_stack_surface.py`: **3 passed** (3 failed on the old stack in the [now] run). `make verify`: doctor, lint ("All checks passed!"), typecheck, imports, unit (415 passed; api-contracts 5, ui 7, web 125), secrets ("no leaks found"), integration (**143 passed, 1 skipped**), `SKIP tenant isolation … T009`, contract-check, `SKIP LLM replay … T104`, build, **`RESULT: pass`**; 0 value hits in its output. |
| 10, 11, 23 | out of scope | Moved out or dropped by the owner. |

**Two things the brief did not list.**
1. A scratch env file holding stale values and an unrelated `FOO=bar` line, passed as `ENV_FILE` to `make up` on the
   healthy stack: it rewrote exactly the four lines, kept `FOO=bar`, left this worktree's `.env` byte-identical and
   restarted nothing.
2. `supabase/.env.local` moved aside: `migration list` fails with "failed to read signing keys", so the file is
   needed, as the brief assumed. Put back (mode 600).

**Teardown.** The API process was stopped (port 8047 free). Throwaway users deleted through
`docker exec supabase_db_ai_recepcionist psql -U postgres …`: `delete from auth.users where email = <before user> or
email like 't020post%@example.test'`, 3 rows; `auth.users` is 0 and there are 0 `t020%` users. Scratch token and S3 key
files removed. I did not restart anything on the shared stack; the one `make up` I ran (scratch `ENV_FILE`) kept the same
container ids.

**Not verified.** CI-log checks of criteria 4 and 20 (no pull request yet); criterion 8's 300 s key-cache expiry on a
long-running API; criterion 12's argv half after the restart (probe only); the HS256 `test_identity.py` test still
skips, so the default-JWT-secret closure rests on the manual check in criterion 9.

Definition of done after the restart: every in-scope criterion is shown working except the CI-log items;
`make verify` is `RESULT: pass` on the shared stack (SKIP stages are not passes); `test_stack_surface.py` 3 passed. Not
met yet: the pull request merged with green CI, and the Outcome section.

### CI evidence (orchestrator task session, criteria 4 and 20)

- PR https://github.com/giladmeidan/ai_recepcionist/pull/29. The `verify` job is green on 02252ae:
  https://github.com/giladmeidan/ai_recepcionist/actions/runs/46174317149. The last code change
  is 7a05dc3; later commits touch only the task file.
- The runner generated fresh secrets with nothing from GitHub secrets. The log shows
  `note created /home/runner/.config/aibos (mode 700)`, both files at mode 600, and `STACK: up`.
  `test_stack_script.py` gave 13 passed, `test_stack_surface.py` 3 passed, and the run ended
  `RESULT: pass`.
- Criterion 4, CI log: `gh run view 46174317149 --log` (744 lines). `grep -cE
  'sb_secret_[A-Za-z0-9]'` = 0, `sb_publishable_[A-Za-z0-9]` = 0, `eyJ[A-Za-z0-9_-]{20,}` = 0.
- Criterion 21: `git diff --name-only origin/main...HEAD` lists no `supabase/migrations`, `Makefile`,
  `.github`, `apps/`, `core/` or `conftest.py` path.
- GitGuardian fails on the known T006 `postgres:postgres` test value in `test_auth_context.py`
  (commit 765bd02 restored it after c00e169 removed it). That file has no net diff against `main`.

---

## Outcome — written by the orchestrator

- Merged as: pull request #29, squash-merged by the orchestrator. Before the merge it brought in `origin/main` (T028 #28, T030 #27 and the rest), ran `make verify` itself on the merged head on the restarted shared stack, and checked a green `verify` run on the final head.
- Restart: on 2026-11-28, in the orchestrator's window, with T019 paused and nothing else on the stack. T020's session ran `make down`, then `make up` from the T020 worktree. Result: `STACK: up`, every line ok, no wipe (the data survived).
  - Containers: 8 before, 5 after (no PostgREST, Studio or pg_meta).
  - Signing key: the demo kid before, one per-machine ES256 key after.
  - A demo-key token: Auth 200 before, 403 after.
  - Storage's S3 protocol: 200 before, 404 after.
  - The [post] criteria all pass (Verification, 4cc7010).
- Owner decisions:
  - Q1: the per-machine `postgres` password is not possible with CLI 3.4.0, so `postgres` stays postgres/postgres on localhost-only ports, with a follow-up row. The owner was told that `supabase_admin` and the service roles also accept it.
  - Q2: a wipe was allowed and not needed.
  - The minimum password length is 8 (from T028).
  - The S3 protocol off is an approved scope addition from the review (S1).
- Split: S3, S10, the `db` health line and criteria 10 and 11 → T039 (size rule).
- Follow-up tasks created:
  - T039: stack.sh hardening as `supabase_admin`. **High priority**: on a fresh volume, `app.settings.jwt_secret` holds the per-machine secret and every role can read it.
  - T040: the per-machine `postgres` password.
  - T041: `supabase_functions` writable by `authenticated`.
  - T042: the HS256 test reads the per-machine secret.
- Docs changed: `docs/references/supabase-local.md`, `docs/runbooks/local-stack.md` (new), the README rows, `.env.example` (comment only).

### Outcome draft (task session; the orchestrator moves these onto the board and into the handoff)

Proposed follow-up rows:
- **stack.sh hardening as `supabase_admin`.** S3 (`supabase_admin` default privileges in `public`),
  S10 (`app.settings.jwt_secret`, reset as `supabase_admin`), the `db` health line, and
  criteria 10 and 11 with 2 tests. Starting point: commit c00e169, where the statements work. Also
  check whether a new volume stores the per-machine secret in `app.settings.jwt_secret`
  (review R8 and S8). `security`.
- **Per-machine `postgres` password.** Re-check it on the next Supabase CLI upgrade, or try a
  `pg_hba` route. Cover `supabase_admin` and the other service roles that accept `postgres` from
  the host (review S2). `security`.
- **`supabase_functions.hooks` and `.migrations` writable by `authenticated`** (Q5, from a T006
  note). `security`.
- **`test_identity.py` HS256 test** reads the per-machine JWT secret instead of skipping (brief,
  Out of scope).

Proposed handoff lines:
- The shared stack runs the T020 config since 2026-11-28. The restart was `make down`, then
  `make up` from the T020 worktree, with no wipe. The per-machine secrets are in
  `~/.config/aibos/stack-ai_recepcionist.env` and `-signing-keys.json`.
- Every worktree must contain T020 before its next `make up`, `make down` or `make verify`.
  `make up` in a pre-T020 checkout with any container stopped puts the stack back on the old config,
  with the public demo key trusted, PostgREST on and the `aibos_api` password reset. After `main`
  is brought in: `make up`, then restart the API, worker or web dev server.
- Never start the stack with a bare `supabase start`. Use `make up`; `env()` needs the per-machine
  values in the environment.
- PostgREST, Studio, pg_meta and Storage's S3 protocol are off. To turn Studio on for a while, follow
  `docs/runbooks/local-stack.md`.
- The GitGuardian note: the `aibos_api_local` hit in `scripts/stack.sh` is gone, because the
  password is per machine now. The `postgres:postgres` hit in `test_auth_context.py` stays.
- Residual (owner accepted): `postgres`, `supabase_admin` and the service roles still accept
  `postgres` from the host, so a local process can reach superuser. T020 closes the HTTP paths.
  Docker's ports stay bound to localhost.
