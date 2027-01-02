# Runbook: the local Supabase stack

Last verified: 2026-11-28 (T020 and T039, CLI 3.4.0, on probe stacks). Reference for the CLI itself:
`docs/references/supabase-local.md`.

## What runs, and what does not

`make up` runs Postgres, Auth, Storage, Kong (the gateway) and the mail catcher. Off: the Data API
(PostgREST), Studio, pg_meta, Storage's S3 endpoint, realtime, edge runtime, analytics, the pooler.
`make status` prints one line per check and ends `STACK: up`, or `STACK: unhealthy` with the reason.

## The second stack (T391)

The same stack once more beside the main one, for tests: Supabase project `aibos_second`, every port 2000 higher (`56321` gateway, `56322`
Postgres, `56324` mail, `56328` files), with its own data, keys (`~/.config/aibos/*-aibos_second*`) and containers. `scripts/stacks.txt` lists both.
`supabase/config.jsonc` is never edited for it: the CLI takes the other name and ports from its `SUPABASE_*` overrides.

- **Use it in a worktree:** take its slot (workflow.md, "Working in parallel"), then `make up STACK=second`. That writes the second stack's addresses and
  `AIBOS_STACK=second` into that worktree's `.env`, and its name and ports into `supabase/.env.local`, so tests, evals and a manual `supabase migration up` all follow.
  Later `make up` and `make status` there need no `STACK`. `make status` names the stack in its first line.
- **Back to the main one:** `make up STACK=main` in that worktree.
- **The first start ever** applies the migrations of the checkout it runs in, so do it from one that is on `main`. Afterwards, when `main` has a new
  migration: `pnpm exec supabase --agent no migration up` in a worktree that uses it. Never an unmerged one: tests make throwaway databases for those.
- **Not in the main checkout:** the owner's app runs there and would show an empty database, so `make up` refuses (T393). A clone counts as one,
  also on a cloud machine: use `git worktree add`. `make start` has fixed ports (3000, 8010) and Google returns to 3000, so one app runs at a time.
- **A key for paid tests** is not copied: a worktree's `.env` gets it from the owner, whichever stack it uses.
- **Memory on the Mac** (16 GB, Docker's limit 7.75 GiB; 2 January 2027, at 6618a087): idle, 393 MiB for the second stack just after its first start and 752 MiB for the
  main one after five days. Busy, `make integration INTEGRATION_GROUP=sources` on the second beside a full suite on the main one: 456 passed, 2 skipped, 3 min 23 s; at most 474
  and 824 MiB, Docker never under 4.6 GiB free and its swap unused, macOS at least 38% free. The full suite's integration stage passed beside it (5,392 passed, 10 skipped, 41 min). So a short group beside a full suite is fine. **Not measured:** two long runs, the
  full suite's worker, receptionist and isolation tests, or the app, browser tests or a paid test running too. A cloud machine: about 400 MB for each idle stack.
- **Stop it:** the owner runs `make down STACK=second`; data is kept. A hook refuses it to an agent, like the main one.

## The file server for documents (T378)

Uploaded documents do not go to Supabase. `make up` also runs an S3 server of our own, Versity S3 Gateway, in the
container `aibos_storage_<project_id>` on `127.0.0.1:54328`, with the bucket `documents`; its image is named in
`scripts/storage-images.txt` (about 125 MB, downloaded once). `make down` removes the container and keeps its two
volumes (`..._data` the files, `..._iam` the users).

- **Keys:** `~/.config/aibos/storage-<project_id>.env` (mode 600, made once): the server's root pair, the API's pair
  (may only write) and the worker's pair (may only read and delete). `make up` writes `STORAGE_ENDPOINT_URL`,
  `STORAGE_REGION`, `STORAGE_BUCKET`, `STORAGE_UPLOAD_KEY_ID`, `STORAGE_UPLOAD_KEY_SECRET`, `STORAGE_READ_KEY_ID` and
  `STORAGE_READ_KEY_SECRET` into `.env`; the root pair stays out. Restart the API and the worker after they change.
- **The `files` line** of `make status` checks the container, both keys' rights, the bucket's policy and an upload from
  the app's origin. A `FAIL` there ends unhealthy but never restarts or holds back Supabase; its text says what to do,
  usually `make up`.
- Port 54328 in use: free it and run `make up`. curl older than 7.86 (macOS 13): `brew install curl`, first on `PATH`.
- A bad or lost key file: restore it, or delete it and run `make up` (new keys; stored files are kept).

## What is protected, and what is not

- **Closed (T020):** the HTTP paths. The JWT secret, the publishable and secret keys, the signing key and
  the `aibos_api` password are per machine, not the CLI's public defaults. Studio, the Data API and the
  S3 endpoint are off.
- **Closed (T039):** the database cannot hand out the JWT secret to sessions opened after `make up` has
  hardened it. `app.settings.jwt_secret` is removed and `supabase_admin`'s default grants in `public` to
  `anon`, `authenticated` and `service_role` are revoked, so SQL as `aibos_api` in a new session does not
  read a signing key. The `db` line of `make status` checks both. Sessions opened earlier keep the old value
  (see "The `db` line").
- **Not closed: local-process access, and a LAN host when Docker binds all interfaces.** The `postgres`
  password is **not** per machine. `postgres`, `supabase_admin` (a superuser) and the service roles
  (`supabase_auth_admin`, `supabase_storage_admin`, `authenticator`) all accept the password `postgres`
  from the host (CLI 3.4.0 cannot change it: `docs/references/supabase-local.md`, F5). A local process
  can become superuser and read the per-machine JWT secret from the database container's environment
  (`/proc/1/environ`). Docker's ports must stay bound to localhost (README, "Local network exposure");
  `make status` prints `WARN exposed` otherwise. Treat anything that runs as you on this computer as trusted.

## The `db` line (T039)

`make status` prints `ok db` when the database holds no `app.settings.jwt_secret` setting (the CLI writes the
per-machine JWT secret there when it creates a volume) and `supabase_admin`'s default privileges in `public`
grant nothing to `anon`, `authenticated` or `service_role`. It reads counts and never prints a value.
`FAIL db` names which part is still there.

- **Fix: `make up`. No restart.** When `db` is the only failing line, `make up` does not restart anything: it
  opens one `supabase_admin` session over the db container's socket, runs four fixed statements, prints
  `note  hardened the database: ...` and checks again. On any other failing line it changes nothing and
  ends unhealthy: on a first start, if another service is still starting, hardening waits for the next
  `make up` (CI and a new machine usually harden in the first run).
- **Open sessions keep the old value until they reconnect.** The setting is a database default for new
  sessions, so a pooled API or worker connection opened before `make up` still reads it. On a volume
  created after T020 (a new machine, CI) that value is this machine's own JWT secret, a signing key:
  restart the API and the worker after the first `make up` that prints the hardening note. On an older
  volume (the shared stack) the value is the CLI's old public default and nothing trusts it.
- **`make up` ends `STACK: fail - could not harden ...`:** the `supabase_admin` session failed. Its first
  lines are printed above the message (no value in them). Check that the db container runs
  (`docker ps`) and that `psql -U supabase_admin -d postgres` works inside it (the same `docker exec -i`
  as below), then run `make up` again.
- **`make up` printed the hardening note and `FAIL db` stays** (`make up cannot remove it`): a copy of the
  setting is outside database `postgres`, or set for one role, or the default grants are not the ones in
  `public`. List them by name, never by value:

  ```sh
  docker exec -i supabase_db_<project_id> psql -U supabase_admin -d postgres -X <<'SQL'
  select coalesce(d.datname, '<all databases>') as database, coalesce(r.rolname, '<all roles>') as role,
         split_part(c, '=', 1) as setting
  from pg_db_role_setting s
  left join pg_database d on d.oid = s.setdatabase
  left join pg_roles r on r.oid = s.setrole, unnest(s.setconfig) c
  where c like 'app.settings.jwt_secret=%';
  SQL
  ```

  Remove each row you find, as `supabase_admin` through the same `docker exec`:
  `alter role <role> reset "app.settings.jwt_secret";` (all databases),
  `alter role <role> in database <db> reset "app.settings.jwt_secret";` (one database),
  `alter database <db> reset "app.settings.jwt_secret";` (all roles of a database other than `postgres`).
  `make up` does not do this: it is meant to run only fixed statements for database `postgres`. Then
  `make status`. A leftover grant is read from `pg_default_acl` (`pg_get_userbyid(defaclrole)`,
  `defaclnamespace::regnamespace`, `defaclobjtype`, `defaclacl::text`: grants only, no value).
- A pre-T039 checkout's `make up` does not undo it. Only a new volume (or, most likely, `supabase db reset`:
  not verified) brings the setting back, and the next T039 `make up` removes it again.
- Not covered by `make up` (residuals, `docs/references/supabase-local.md`): PUBLIC's EXECUTE on functions
  `supabase_admin` creates, and its default grants to `anon`, `authenticated` and `service_role` in
  `graphql`, `graphql_public` and `supabase_functions`. These are reachable by any SQL as `aibos_api` that
  runs `SET ROLE authenticated` (ADR-017), not only through PostgREST. The owner re-confirmed the residual
  on 2026-11-28 (T041 is widened to cover them).

## Per-machine secrets

The CLI's built-in JWT secret, API keys, signing key and S3 keys are public, and so was the old
`aibos_api` password. Since T020 each machine has its own (not Supabase's S3 keys: that endpoint is off; the file server's keys are above).
`make up` makes them the first time and never changes or repairs an existing file.

- Where: `~/.config/aibos/` (mode 700, owned by you, not a symlink), two files per `project_id` (mode 600,
  regular files):
  - `stack-<project_id>.env`: four values: `AIBOS_STACK_JWT_SECRET`, `AIBOS_STACK_PUBLISHABLE_KEY`,
    `AIBOS_STACK_SECRET_KEY` and `AIBOS_API_DB_PASSWORD` (the `aibos_api` role, used in `DATABASE_URL`).
  - `stack-<project_id>-signing-keys.json`: one ES256 private key, the key Auth signs user tokens with.
  - `worker-<project_id>.env` (T043, ADR-044): one value, `AIBOS_WORKER_DB_PASSWORD`, the password of the worker's own
    login `aibos_worker`. `make up` makes it once, only when the role exists in the database (after the T043 migration
    is applied; before it, one note and exit 0), sets it over stdin, and never rewrites it.
- Why outside the checkout: every clone and worktree shares one stack per `project_id`, so the secrets
  are per machine. `AIBOS_SECRETS_DIR` points the script somewhere else (tests). Do not leave it set in a
  shell: `make up` would then write that directory's signing key path into `supabase/.env.local`.
- How the stack gets them: `supabase/config.jsonc` names them with `env(...)`. `scripts/stack.sh`
  puts them in the environment of every `supabase` call. No value is ever on a command line.
- How worktrees get them: `make up` in a worktree writes the four Supabase lines of its `.env`
  (the keys and `DATABASE_URL`; the file is set to mode 600, with a printed note), a fifth,
  `WORKER_DATABASE_URL` (the worker's login, T043; masked in the output, written only when the role exists), and one line of the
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

Delete **both** files, `make down && make up` (the owner; see "Restart"), then `make up` in every worktree and restart the API and
the web dev server. Local data is kept; every signed-in session ends.

## Restart

Needed when `make status` says `restart it with make down && make up`, or after any change to
`supabase/config.jsonc`. The owner runs it, because every worktree uses the stack: a hook refuses
`make down` to an agent (T334). Data is kept; no wipe is needed (`supabase-local.md`, F5).

1. The session that needs it asks the owner in the inbox, as a `decision`, and does other work meanwhile. When the owner is ready it
   takes the slot (`python3 scripts/flow.py slot take migration --task T###`), so no migration runs during the restart,
   and releases it after step 3. The stack is down for about a minute.
2. The owner, in a terminal: `make down` (data is kept), then `make up` from a checkout that has this runbook.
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
in it. To recover, the owner runs `make down && make up` in a T020 checkout, then `make up` in every worktree.
A T020 `make up` on a stack that still runs the old config with a stopped container also restarts it, on
the new config: that is a restart too, so do not run it early.

## Studio on, then off

Studio and pg_meta give SQL access with no login on a published port, so they are off. To use Studio:

1. Set `studio.enabled` to `true` in the main checkout's `supabase/config.jsonc`. Do not commit it.
2. `make down && make up` (the owner; see "Restart").
3. Use Studio at `http://127.0.0.1:54323`. Every checkout's `make status` prints `WARN studio`
   meanwhile; it does not make the stack unhealthy.
4. Revert the line and restart again.

## The worker's login (T043)

`aibos_worker` is the job worker's own database login; the API's login (`aibos_api`) cannot become the job or the queue
role. Everything that runs jobs reads `WORKER_DATABASE_URL` from `.env`: the worker, the webhook listener, `make demo-salon`,
the billing scripts, and **`make eval`, even for a set that opens no job scope** (the eval runner builds its job engine
first). A worktree whose `.env` lacks it needs `make up` once the T043 migration is on the database; `make doctor` and
`make status` show whether it is set. The roles are cluster-wide: after the migration, older checkouts' workers cannot
become the queue role (bring `main` in), and `supabase db reset` fails at the older `queue_role` and `job_role` files
(`docs/process/gotchas.md`).

## Passwords

`aibos_api` has a per-machine password: `make up` sets it on every run of a healthy stack, without the
clear text reaching a command line, the Postgres log or `pg_stat_statements` (each run logs a new SCRAM
verifier, which is not a password). `postgres` stays `postgres`/`postgres` (see "What is protected").
Tests that need the owner use `docker exec ... psql -U postgres` over the container's socket.

## Other

- Port conflicts: ports come from `supabase/config.jsonc`.
- `make status` creates nothing. `make up` creates the directory and files only when they are missing.
