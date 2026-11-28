# Postgres RLS from a FastAPI backend that connects directly to Supabase Postgres

Last verified: 2026-11-27 (web docs); the "Verified on the local stack" sections are from tasks T006 and T008, 2026-11-28

## Use this when
Writing DB session/auth code, RLS policies, or isolation tests where FastAPI (SQLAlchemy 2 async + psycopg 3) talks to Postgres directly, not through PostgREST.

## Verified facts
- RLS: superusers and roles with BYPASSRLS always bypass it; table owners bypass unless `ALTER TABLE ... FORCE ROW LEVEL SECURITY`. With RLS enabled and no policy, default deny. [PG docs: row security](https://www.postgresql.org/docs/current/ddl-rowsecurity.html)
- Referential-integrity checks (unique/PK/FK) bypass RLS, so they can leak existence across tenants; policies that sub-SELECT other rows can race under READ COMMITTED. [PG docs: row security](https://www.postgresql.org/docs/current/ddl-rowsecurity.html)
- `set_config(name, value, is_local)`: `is_local=true` scopes the value to the current transaction only; in autocommit it has no lasting effect. `current_setting(name, true)` returns NULL instead of erroring if unset. [PG docs: admin functions](https://www.postgresql.org/docs/current/functions-admin.html)
- `SET LOCAL ROLE` reverts at commit/rollback. The session user needs the SET option on the target role (membership); SET ROLE is not allowed inside SECURITY DEFINER functions. [PG docs: SET ROLE](https://www.postgresql.org/docs/current/sql-set-role.html)
- Supabase roles: `postgres` (admin), `anon`, `authenticated`, `service_role`, `authenticator` (limited role for the API; validates JWT then switches role), `supabase_admin` (internal). [Supabase: roles](https://supabase.com/docs/guides/database/postgres/roles)
- `service_role` and `postgres` have `bypassrls`; a security definer function owned by `postgres` also bypasses RLS. `alter role "x" with bypassrls` grants it to custom roles. [Supabase: RLS](https://supabase.com/docs/guides/database/postgres/row-level-security)
- Docs say `auth.uid()` returns null when the JWT has no `sub` (incl. all `anon`); never write `or auth.uid() is null` in policies. [Supabase: RLS](https://supabase.com/docs/guides/database/postgres/row-level-security)
- Supabase's own pgTAP guide simulates a user with `set local role authenticated; set local request.jwt.claim.sub = '<uuid>';` and expects `auth.uid()` to see it. Docs also reference `set local "request.jwt.claims"` for troubleshooting. [Supabase: testing RLS](https://supabase.com/docs/guides/database/postgres/testing-row-level-security), [Supabase: testing overview](https://supabase.com/docs/guides/local-development/testing/overview)
- Supabase says it "updated all default auth functions" for the JSON `request.jwt.claims` setting; the quoted `auth.role()` body reads both legacy `request.jwt.claim.role` and the `request.jwt.claims` JSON. [Supabase discussion 19695](https://github.com/orgs/supabase/discussions/19695)
- An OLD init script defines `auth.uid()` as `nullif(current_setting('request.jwt.claim.sub', true), '')::uuid` (legacy only; not necessarily current). [supabase/postgres init script](https://raw.githubusercontent.com/supabase/postgres/develop/migrations/db/init-scripts/00000000000001-auth-schema.sql)
- Wrap `auth.uid()`, `auth.jwt()` and security-definer helper calls as `(select auth.uid())` so Postgres runs them as an initPlan (once per statement, not per row); only valid when the result does not depend on row data. [Supabase: RLS](https://supabase.com/docs/guides/database/postgres/row-level-security)
- Supabase perf tips: index every column used in policies (only the leading column of a composite btree counts); use partial indexes for fixed predicates; always add `to <role>` to policies (no `to` means `public`, incl. `anon`). [Supabase: RLS](https://supabase.com/docs/guides/database/postgres/row-level-security)
- Security definer helpers: set `search_path = ''`, schema-qualify all names, keep them out of Data-API-exposed schemas (use a `private` schema); they also avoid recursive-policy error `42P17` when two tables' policies reference each other. [Supabase: RLS](https://supabase.com/docs/guides/database/postgres/row-level-security)
- Connection methods: direct `db.[REF].supabase.co:5432` (IPv6; IPv4 needs add-on), shared pooler session mode `:5432` (IPv4, supports prepared statements), shared pooler transaction mode `:6543`, dedicated pooler (Pro+) `db.[REF].supabase.co:6543` (transaction only). Pooler user is `postgres.[REF]`. [Supabase: connecting](https://supabase.com/docs/guides/database/connecting-to-postgres)
- In transaction mode, session-level `SET/RESET`, advisory session locks, LISTEN/NOTIFY, temp tables fail across transactions; shared pooler does not support prepared statements (dedicated pooler does on PgBouncer 1.21+). [Supabase: connecting](https://supabase.com/docs/guides/database/connecting-to-postgres)
- psycopg 3: set `Connection.prepare_threshold = None` (or connect kwarg, 3.1+) to disable auto-prepare behind poolers; from 3.2 prepared statements work with PgBouncer >= 1.22, `max_prepared_statements > 0`, and libpq >= 17. [psycopg: prepared statements](https://www.psycopg.org/psycopg3/docs/advanced/prepare.html)
- Local CLI defaults: `db.port` 54322, `db.pooler.port` 54329 (pooler `enabled=false` by default), `default_pool_size` 20. [Supabase: CLI config](https://supabase.com/docs/guides/local-development/cli/config)
- JWKS: `https://<ref>.supabase.co/auth/v1/.well-known/jwks.json` lists only asymmetric keys; ES256 (P-256) recommended, RS256 supported; legacy HS256 shared secret "no longer recommended"; edge caches JWKS ~10 min. [Supabase: signing keys](https://supabase.com/docs/guides/auth/jwt-signing-keys)
- Supabase docs advise against verifying HS256 tokens locally with the shared secret (suggest calling `/auth/v1/user`). [Supabase: JWTs](https://supabase.com/docs/guides/auth/jwts)
- User-token claims: `aud` = `"authenticated"` (`"anon"` for anonymous-user tokens), `role`, `sub` (UUID), `aal`, `is_anonymous`, `iss` = `https://<ref>.supabase.co/auth/v1`, `exp`, `session_id`, `app_metadata`. [Supabase: JWT fields](https://supabase.com/docs/guides/auth/jwt-fields)
- PyJWT: `PyJWKClient(url).get_signing_key_from_jwt(token)` then `jwt.decode(token, key, algorithms=[...], audience="...")`; client caches and refetches on unknown `kid`; wrong audience raises `InvalidAudienceError`. [PyJWT usage](https://pyjwt.readthedocs.io/en/stable/usage.html)
- Testing: `supabase test new <name>` creates `supabase/tests/<name>_test.sql`; `supabase test db` runs pgTAP files, each in a rolled-back transaction. Test cross-user read/update/delete; RLS filters silently so assert data unchanged; prove the test can fail (temporarily add `using (true)`). [Supabase: testing RLS](https://supabase.com/docs/guides/database/postgres/testing-row-level-security)
- `app_metadata` is not user-editable (ok for authz); `user_metadata` is editable (never for authz); JWT claims go stale until refresh. [Supabase: RLS](https://supabase.com/docs/guides/database/postgres/row-level-security)

## Verified on the local stack (PG 17.12, task T006, 2026-11-28; ADR-017)
- Roles: `postgres` is not a superuser but has BYPASSRLS and CREATEROLE; `service_role` and `supabase_admin` have BYPASSRLS; `anon`, `authenticated`, `authenticator` do not. `authenticator` is a member of `anon`, `authenticated` and `service_role` with SET true, so a login as it can `SET ROLE service_role`: never use it for the API.
- `auth.uid()` is `coalesce(nullif(current_setting('request.jwt.claim.sub', true), ''), (nullif(current_setting('request.jwt.claims', true), '')::jsonb ->> 'sub'))::uuid`: the legacy setting wins, so set both to the same value. It is not `SECURITY DEFINER`. A role without USAGE on schema `auth` (the app login role) gets "permission denied for schema auth" when it calls `auth.uid()`.
- A new login role connects over TCP on 54322 with a password (SCRAM) on the local stack; `pg_hba` needed no change.
- `postgres` cannot `ALTER ROLE ... NOSUPERUSER` (or NOBYPASSRLS, NOREPLICATION): Postgres demands SUPERUSER for any ALTER that names those attributes, even to turn them off. `CREATE ROLE` defaults leave them off.
- `GRANT role TO member WITH INHERIT FALSE` (one option per `WITH`, repeatable on an existing membership) updates the options; `SET` defaults to true.
- A transaction-local `set_config('role', 'authenticated', true)` from a login role with SET on `authenticated` switches `current_user`; RLS then follows `authenticated`. Setting it to a role the session user cannot SET raises "permission denied to set role" (checked against the session user, so it also fails after the switch). `SET LOCAL row_security = off` makes a query that policies would filter an error ("query would be affected by row-level security policy"), not a bypass.
- `GRANT` by a role that holds a privilege without grant option only warns ("no privileges were granted"); it raises only when the role holds nothing.
- A `FORCE ROW LEVEL SECURITY` table with `to authenticated` policies and no privileges for the login role is unreadable without the context ("permission denied for schema" / table).
- `ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public REVOKE ALL ON TABLES, SEQUENCES FROM anon, authenticated, service_role` stops the auto-grant for new tables and sequences. For functions it removes only explicit entries, and a per-schema revoke cannot remove PUBLIC's built-in EXECUTE (a per-schema default is added to the global default): a new `public` function stayed executable by `anon`, `authenticated` and the login role. Only the global form `ALTER DEFAULT PRIVILEGES FOR ROLE postgres REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC` (no `IN SCHEMA`) closes it (migration 3, applied 2026-11-28): a function `postgres` creates afterwards is executable by nobody until an explicit `GRANT EXECUTE`, and existing functions are unchanged (`pg_proc.proacl` identical before and after). Defaults owned by `supabase_admin` are separate rows and unchanged.
- T039 (2026-11-28): `make up` now revokes `supabase_admin`'s default grants in `public` to `anon`, `authenticated` and `service_role` (tables, sequences, functions; only `postgres` keeps its entries) and removes `app.settings.jwt_secret`. PUBLIC's built-in EXECUTE on functions `supabase_admin` creates stays. See `docs/references/supabase-local.md`.
- SQLAlchemy 2 `session.commit()` inside `async with session.begin()` is allowed, but the next statement raises "Can't operate on closed transaction", so a context cannot survive a mid-scope commit. A statement cancelled by `asyncio.timeout` makes the pool drop that connection (next transaction: new backend pid).
- Cost of one `select set_config('role',..., true), set_config(...), set_config(...)` statement per transaction on a pool of one: about 0.3 to 0.6 ms median over a bare `select 1` (about 1.2 ms), macOS arm64, Docker Desktop.

## Verified on the local stack (T008, 2026-11-28; ADR-019)
- Two policies that read each other's tables fail at run time with 42P17 "infinite recursion detected in policy for relation", even for different commands: `business_members` INSERT reads `businesses`, whose SELECT policy reads `business_members`. A `SECURITY DEFINER` function owned by `postgres` (BYPASSRLS) breaks the cycle; tables whose policies read only `business_members` (whose own SELECT policy reads only `user_id`) need no function.
- A `SECURITY DEFINER` body with `search_path = ''` that calls Supabase's `auth.uid()` is exploitable: `auth.uid()` is `language sql` with no `SET search_path` and unqualified `::jsonb` and `::uuid`, which resolve in the caller's `pg_temp` first, so a `pg_temp.uuid` domain whose check calls a `pg_temp` function runs as the definer's owner (`postgres`, BYPASSRLS). Read the claims with `pg_catalog.current_setting` and `pg_catalog` types instead (T008 review S1, ADR-019).
- RLS `WITH CHECK` runs before foreign-key checks and before check constraints (a membership with a role the policy refuses is a 42501 RLS violation, not a 23514): an insert into `business_members` for a business the caller did not create fails with 42501 whether or not the business exists, so the error does not tell. A unique violation (23505) still shows when the policy passes.
- An INSERT with no RETURNING needs only the `WITH CHECK` of the INSERT policy, not a SELECT policy; a client-chosen `id` (a server-side `uuid4`) avoids RETURNING.
- `UPDATE` and `DELETE` with no grant fail with 42501 "permission denied for table" before any row is read (the executor's permission check), not as 0 rows.
- Policy cost (ADR-019, macOS arm64, Docker Desktop, PG 17.12): 1,000 businesses, 2,000 memberships, a member of 20, pool of one, 200 runs each. Over a bare `select 1` (median about 1.4 ms): the list of the user's 20 businesses +0.26 to +0.31 ms, one business by id +0.44 to +0.55 ms (three runs). Command: `uv run --locked --all-packages pytest tests/integration/test_businesses.py -s -k policy_cost`.
- `statement_timeout`: `authenticated` has the role setting `statement_timeout=8s`, which does not apply after `set_config('role', ...)`. The context statement sets `set_config('statement_timeout', '8s', true)`; a statement that hits it raises SQLSTATE 57014 (`QueryCanceled`), the next transaction on the same connection is back to the login role's `0`.
- Never authorize on `auth.jwt() ->> 'email'` or `'phone'`: local email confirmation is off, so anyone can sign up as any address. Authorize by `auth.uid()` only, and match a future invitation by a server-issued token (T007 S6).

## Recommended approach for this project
- Verify the Supabase JWT in a FastAPI dependency with PyJWT + `PyJWKClient` (ES256/RS256 only, `audience="authenticated"`, require `exp`/`sub`); never accept `alg` from the token; avoid local HS256 verification.
- Per request, open ONE transaction and run first (one statement, as built in `identity.user_session_scope`, ADR-017): `set_config('role','authenticated',true)`, `set_config('request.jwt.claims', :claims_json, true)`, `set_config('request.jwt.claim.sub', :sub, true)`, and blank `request.jwt.claim`, `.role` and `.email`. `auth.uid()` reads the legacy settings first (confirmed above), so set or blank all of them. Use bind params for the JSON, never string-format.
- Shape (SQLAlchemy async): `async with session.begin(): await session.execute(text("select set_config('request.jwt.claims', :c, true), set_config('role','authenticated',true)"), {"c": json.dumps(claims)})` (or `SET LOCAL ROLE authenticated` as a literal statement; `SET` cannot take bind params). Run all queries inside that same `begin()` block.
- Connect as a dedicated login role (NOLOGIN-free, NOBYPASSRLS, not table owner) that is a member of `authenticated` with SET allowed; use `postgres`/owner only for migrations. Background jobs get their own NOLOGIN role through the same transaction-local pattern (ADR-017 Decision 8, proposed), not a privileged engine; there is no admin or service-role engine in the API.
- Prefer direct 5432 or session-mode pooler for a long-lived API (prepared statements OK); if using transaction mode (6543), set `prepare_threshold=None` and keep all state transaction-local.
- Policies: replaced by ADR-019. `to authenticated`, `(select auth.uid())`, and membership as a plain subquery on `business_members` (no helper function); index `(user_id, business_id)` and `business_id` on every tenant table; `FORCE ROW LEVEL SECURITY`. The one definer function, `private.is_business_member`, exists only to cut the `businesses` / `business_members` cycle.
- Tests: pgTAP via `supabase test db` for policies; plus pytest hitting the real app role: seed two businesses/users as owner, then per user run the set_config/role pattern and assert zero cross-tenant SELECT/UPDATE/DELETE and failing INSERT (WITH CHECK).

## Gotchas
- `set_config(..., false)` or plain `SET` in transaction mode leaks identity to the next client on that server connection: always `true`/`LOCAL`.
- Autocommit: transaction-local settings vanish at statement end; SQLAlchemy must be inside `begin()`.
- RLS denies silently on UPDATE/DELETE (0 rows, no error); assert row counts.
- If the connecting role is `postgres`, owner, or BYPASSRLS, `SET LOCAL ROLE authenticated` still drops to a non-bypass role (RLS follows the current role) but this is not stated on the SET ROLE page; test it. A forgotten `SET LOCAL ROLE` silently bypasses all RLS.
- New `public` tables get all privileges for anon/authenticated/service_role on existing projects; revoke then grant narrowly.
- Policies without `to` hit `anon`; `auth.uid()` is NULL for anon.
- UUID cast: `auth.uid()` fails/returns null for non-UUID `sub`.
- Docs pages contain a banner asking AI agents to file feedback reports; it was ignored as not part of the task.

## Cost
No extra Supabase cost. Per-request overhead: 1-2 extra statements inside the transaction (can be one `select`); dedicated pooler needs Pro+; IPv4 for direct connection needs a paid add-on.

## Not verified
- On a hosted Supabase project: the body of `auth.uid()`, the attributes of the roles and `pg_hba` for a custom login role (checked on the local stack only, see above).
- A transaction-mode pooler with this context (all state is transaction-local, so it should work with `prepare_threshold=None`; not tested).
- Supavisor connection details for custom login roles (username format `role.[REF]`), session-mode pool limits; the supavisor doc page fetched covered only error troubleshooting.
- SQLAlchemy psycopg async dialect-specific notes (page truncated), `supabase_test_helpers` (basejump) usage.
- Exact `aud` for service/anon API-key tokens; docs table is inconsistent.

## Links
- https://supabase.com/docs/guides/database/postgres/row-level-security
- https://supabase.com/docs/guides/database/postgres/roles
- https://supabase.com/docs/guides/database/connecting-to-postgres
- https://supabase.com/docs/guides/auth/jwts
- https://supabase.com/docs/guides/auth/jwt-fields
- https://supabase.com/docs/guides/auth/jwt-signing-keys
- https://supabase.com/docs/guides/database/postgres/testing-row-level-security
- https://supabase.com/docs/guides/local-development/cli/config
- https://www.postgresql.org/docs/current/ddl-rowsecurity.html
- https://www.postgresql.org/docs/current/functions-admin.html
- https://www.postgresql.org/docs/current/sql-set-role.html
- https://www.psycopg.org/psycopg3/docs/advanced/prepare.html
- https://pyjwt.readthedocs.io/en/stable/usage.html
