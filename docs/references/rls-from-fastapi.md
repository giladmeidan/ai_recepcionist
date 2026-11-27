# Postgres RLS from a FastAPI backend that connects directly to Supabase Postgres

Last verified: 2026-11-27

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

## Recommended approach for this project
- Verify the Supabase JWT in a FastAPI dependency with PyJWT + `PyJWKClient` (ES256/RS256 only, `audience="authenticated"`, require `exp`/`sub`); never accept `alg` from the token; avoid local HS256 verification.
- Per request, open ONE transaction and run first: `SET LOCAL ROLE authenticated` and `select set_config('request.jwt.claims', :claims_json, true)`; also set `request.jwt.claim.sub` (local) as a belt-and-braces until `\sf auth.uid` confirms the current body. Use bind params for the JSON, never string-format.
- Shape (SQLAlchemy async): `async with session.begin(): await session.execute(text("select set_config('request.jwt.claims', :c, true), set_config('role','authenticated',true)"), {"c": json.dumps(claims)})` (or `SET LOCAL ROLE authenticated` as a literal statement; `SET` cannot take bind params). Run all queries inside that same `begin()` block.
- Connect as a dedicated login role (NOLOGIN-free, NOBYPASSRLS, not table owner) that is a member of `authenticated` with SET allowed; use `postgres`/owner only for migrations. Keep a separate privileged engine for background jobs, never reachable from request handlers.
- Prefer direct 5432 or session-mode pooler for a long-lived API (prepared statements OK); if using transaction mode (6543), set `prepare_threshold=None` and keep all state transaction-local.
- Policies: `to authenticated using (business_id in (select private.user_business_ids()))` where the helper is `security definer`, `set search_path = ''`, `stable`, and uses `(select auth.uid())`; index `(user_id, business_id)` and `business_id` on every tenant table. Add `FORCE ROW LEVEL SECURITY` if the app role could ever own tables.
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
- The CURRENT body of `auth.uid()`/`auth.jwt()` (whether it reads `request.jwt.claims` JSON, falls back to legacy `request.jwt.claim.sub`, or both). Only an old init script and indirect docs evidence were fetched; run `\sf auth.uid` on the project and test.
- `BYPASSRLS` attribute of `authenticator`, `authenticated`, `anon` (roles page does not state it).
- That RLS uses current role (not session user) after SET ROLE: standard Postgres behaviour, but not confirmed on a page fetched today.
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
