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

---

## Build log — written by `builder`

### What was built
### Decisions and deviations from the brief
### `make verify` output
### Not done / open questions

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA, …), each with its own table and verdict. The
orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

### Security — `security-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

### QA — `qa-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

---

## Verification — written by `verifier`

Per acceptance criterion: the command or steps, and the actual output. Mark each [now], [pre] or
[post].

Definition-of-done lines not met:

---

## Outcome — written by the orchestrator

- Merged as:
- Restart done on / by / result:
- Follow-up tasks created:
- Docs, rules or skills changed because of what we learned:
