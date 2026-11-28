# Runbook: the local Supabase stack

Last verified: 2026-11-28 (T020, CLI 3.4.0, on a probe stack). Reference for the CLI itself:
`docs/references/supabase-local.md`.

## What runs, and what does not

`make up` runs Postgres, Auth, Storage, Kong (the gateway) and the mail catcher. Off: the Data API
(PostgREST), Studio, pg_meta, Storage's S3 endpoint, realtime, edge runtime, analytics, the pooler.
`make status` prints one line per check and ends `STACK: up`, or `STACK: unhealthy` with the reason.

## What is protected, and what is not

- **Closed (T020):** the HTTP paths. The JWT secret, the publishable and secret keys, the signing key and
  the `aibos_api` password are per machine, not the CLI's public defaults. Studio, the Data API and the
  S3 endpoint are off.
- **Not closed: local-process access, and a LAN host when Docker binds all interfaces.** The `postgres`
  password is **not** per machine. `postgres`, `supabase_admin` (a superuser) and the service roles
  (`supabase_auth_admin`, `supabase_storage_admin`, `authenticator`) all accept the password `postgres`
  from the host (CLI 3.4.0 cannot change it: `docs/references/supabase-local.md`, F5). A local process
  can become superuser and read the per-machine JWT secret from the database container's environment
  (`/proc/1/environ`). Docker's ports must stay bound to localhost (README, "Local network exposure");
  `make status` prints `WARN exposed` otherwise. Treat anything that runs as you on this computer as trusted.

## Per-machine secrets

The CLI's built-in JWT secret, API keys, signing key and S3 keys are public, and so was the old
`aibos_api` password. Since T020 each machine has its own (not the S3 keys: that endpoint is off).
`make up` makes them the first time and never changes or repairs an existing file.

- Where: `~/.config/aibos/` (mode 700, owned by you, not a symlink), two files per `project_id` (mode 600,
  regular files):
  - `stack-<project_id>.env`: four values: `AIBOS_STACK_JWT_SECRET`, `AIBOS_STACK_PUBLISHABLE_KEY`,
    `AIBOS_STACK_SECRET_KEY` and `AIBOS_API_DB_PASSWORD` (the `aibos_api` role, used in `DATABASE_URL`).
  - `stack-<project_id>-signing-keys.json`: one ES256 private key, the key Auth signs user tokens with.
- Why outside the checkout: every clone and worktree shares one stack per `project_id`, so the secrets
  are per machine. `AIBOS_SECRETS_DIR` points the script somewhere else (tests). Do not leave it set in a
  shell: `make up` would then write that directory's signing key path into `supabase/.env.local`.
- How the stack gets them: `supabase/config.jsonc` names them with `env(...)`. `scripts/stack.sh`
  puts them in the environment of every `supabase` call. No value is ever on a command line.
- How worktrees get them: `make up` in a worktree writes the four Supabase lines of its `.env`
  (the keys and `DATABASE_URL`; the file is set to mode 600, with a printed note) and one line of the
  git-ignored `supabase/.env.local` (the signing key path; the file is mode 600, any other line in it is
  kept, a symlink there is refused). That line is what makes a manual
  `pnpm exec supabase --agent no migration up` work. Run `make up` in every worktree. It does not
  restart a healthy stack.
- Never run `supabase start` or `supabase gen signing-key` by hand in a checkout: the first starts with
  placeholders or fails, and the second can overwrite the signing key file. Use `make up`. Manual
  `migration up` and `migration list` are fine.
- Never print or paste a value. To compare two values, print `match` or `differ`.

### A file is bad

`make up` stops with `STACK: fail - <file> ...` and does not touch `.env`, `supabase/.env.local` or the
stack. Bad means: a symlink, not a regular file, a missing key, an empty or malformed value, a signing
key file that is not a JSON array with one ES256 key that has a private part, or a directory that is a
symlink or belongs to someone else. `make status` shows the same as `FAIL secrets`.

### A file is missing

`make up` **creates** a file that is missing (it never overwrites one that exists), prints
`note  created <file>`, and, when a stack is already running, a second note that the stack was started
with other values. The new values do not match the running stack: `make status` then shows `FAIL storage`
(HTTP 400) and `FAIL keys`, and the stack needs the restart below. Restore the missing file from a backup
instead if you have one. If only one of the two files is lost, delete the other as well, so that both
are new and agree with each other.

### Rotating or recovering a lost file

Delete **both** files, `make down && make up`, then `make up` in every worktree and restart the API and
the web dev server. Local data is kept; every signed-in session ends.

## Restart

Needed when `make status` says `restart it with make down && make up`, or after any change to
`supabase/config.jsonc`. In this project the orchestrator schedules it, because every worktree uses
the stack. Data is kept; no wipe is needed (`supabase-local.md`, F5).

1. Say that the stack is down for about a minute.
2. `make down` (data is kept), then `make up` from a checkout that has this runbook.
3. In every other worktree: `make up`, then restart the running API, worker and web dev server, and
   `pnpm exec supabase --agent no migration up` when it has pending migrations.

### Rule: never run `make up` or `make down` from a checkout without T020

A pre-T020 checkout cannot be stopped from doing damage, and was rehearsed on a probe (T020 build log,
fix pass, Q2). With every container running, its `status` and `up` print `FAIL api`, `FAIL studio` and
`STACK: unhealthy`, and change nothing. **With one container stopped**, its `up` runs `supabase stop` and
`start` on the old config: the CLI's public signing key is trusted again, PostgREST and Studio are back, the
`aibos_api` password is reset to the old test value, and the old keys are written to that checkout's
`.env` (to the shared file when `.env` is a symlink). Its own message even says to run `make down && make up`.
Rule: until a worktree has T020 (`main` brought in), do not run `make up`, `make down` or `make verify`
in it. To recover from a T020 checkout: `make down && make up`, then `make up` in every worktree.
A T020 `make up` on a stack that still runs the old config with a stopped container also restarts it, on
the new config: that is the scheduled restart, so do not run it early.

## Studio on, then off

Studio and pg_meta give SQL access with no login on a published port, so they are off. To use Studio:

1. Set `studio.enabled` to `true` in the main checkout's `supabase/config.jsonc`. Do not commit it.
2. `make down && make up` (scheduled with the orchestrator).
3. Use Studio at `http://127.0.0.1:54323`. Every checkout's `make status` prints `WARN studio`
   meanwhile; it does not make the stack unhealthy.
4. Revert the line and restart again.

## Passwords

`aibos_api` has a per-machine password: `make up` sets it on every run of a healthy stack, without the
clear text reaching a command line, the Postgres log or `pg_stat_statements` (each run logs a new SCRAM
verifier, which is not a password). `postgres` stays `postgres`/`postgres` (see "What is protected").
Tests that need the owner use `docker exec ... psql -U postgres` over the container's socket.

## Other

- Port conflicts: ports come from `supabase/config.jsonc`.
- `make status` creates nothing. `make up` creates the directory and files only when they are missing.
