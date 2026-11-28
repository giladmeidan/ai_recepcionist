# Runbook: the local Supabase stack

Last verified: 2026-11-28 (T020, CLI 3.4.0, on a probe stack). Reference for the CLI itself:
`docs/references/supabase-local.md`.

## What runs, and what does not

`make up` runs Postgres, Auth, Storage, Kong (the gateway) and the mail catcher. Off: the Data API
(PostgREST), Studio, pg_meta, realtime, edge runtime, analytics, the pooler. `make status` prints
one line per check and ends `STACK: up`, or `STACK: unhealthy` with the reason.

## Per-machine secrets

The CLI's built-in JWT secret, API keys and signing key are public, and so was the old
`aibos_api` password. Since T020 each machine has its own. `make up` makes them the
first time and never changes them afterwards.

- Where: `~/.config/aibos/` (mode 700), two files per `project_id` (mode 600, regular files):
  - `stack-<project_id>.env`: four values: `AIBOS_STACK_JWT_SECRET`, `AIBOS_STACK_PUBLISHABLE_KEY`,
    `AIBOS_STACK_SECRET_KEY` and `AIBOS_API_DB_PASSWORD` (the `aibos_api` role, used in `DATABASE_URL`).
  - `stack-<project_id>-signing-keys.json`: one ES256 private key, the key Auth signs user tokens with.
- Why outside the checkout: every clone and worktree shares one stack per `project_id`, so the secrets
  are per machine. `AIBOS_SECRETS_DIR` points the script somewhere else (tests).
- How the stack gets them: `supabase/config.jsonc` names them with `env(...)`. `scripts/stack.sh`
  puts them in the environment of every `supabase` call. Nothing is on a command line.
- How worktrees get them: `make up` in a worktree writes the four Supabase lines of its `.env`
  (the keys and `DATABASE_URL`) and a git-ignored `supabase/.env.local`, which is what makes a
  manual `pnpm exec supabase --agent no migration up` work. Run `make up` in every worktree. It does
  not restart a healthy stack.
- Never run `supabase start` or `supabase gen signing-key` by hand in a checkout: without the values
  in the environment the first starts with placeholders or fails, and the second can overwrite the
  signing key file. Use `make up`. Manual `migration up` and `migration list` are fine.
- Never print or paste a value. To compare two values, print `match` or `differ`.

### A file is bad or missing

`make up` stops with `STACK: fail - <file> ...` and does not touch `.env` or the stack. It never
repairs or overwrites a file. Restore the file from a backup. If it is lost: delete **both** files,
run `make down && make up` (a stack that was started with the old values refuses the new ones until
it restarts), then `make up` in every worktree. Local data is kept, but every signed-in session ends.

### Rotating

Same as a lost file: delete both files, `make down && make up`, then `make up` in every worktree and
restart the API and the web dev server.

## Restart

Needed when `make status` says `the stack still runs the old config`, or after any change to
`supabase/config.jsonc`. In this project the orchestrator schedules it, because every worktree uses
the stack.

1. Say that the stack is down for about a minute.
2. `make down` (data is kept), then `make up` from a checkout that has this runbook.
3. In every other worktree: `make up`, then restart the running API, worker and web dev server, and
   `pnpm exec supabase --agent no migration up` when it has pending migrations.

A checkout from before T020 must not run `make up` or `make down`: it would start the old config with
the public keys and PostgREST. `make status` in a T020 checkout shows that as `FAIL keys` and
`FAIL data api`.

## Studio on, then off

Studio and pg_meta give SQL access with no login on a published port, so they are off. To use Studio:

1. Set `studio.enabled` to `true` in the main checkout's `supabase/config.jsonc`. Do not commit it.
2. `make down && make up` (scheduled with the orchestrator).
3. Use Studio at `http://127.0.0.1:54323`. Every checkout's `make status` prints `WARN studio`
   meanwhile; it does not make the stack unhealthy.
4. Revert the line and restart again.

## Passwords

`aibos_api` has a per-machine password: `make up` sets it on every run of a healthy stack, without the
clear text reaching a command line, the Postgres log or `pg_stat_statements`. `postgres` stays
`postgres`/`postgres`: CLI 3.4.0 cannot give it another password (`docs/references/supabase-local.md`,
F5), so keep Docker's port binding on localhost (README, "Local network exposure"). Tests that need
the owner use `docker exec ... psql -U postgres` over the container's socket.

## Other

- Port conflicts: ports come from `supabase/config.jsonc`.
- `make status` creates nothing. `make up` creates the directory and files only when they are missing.
