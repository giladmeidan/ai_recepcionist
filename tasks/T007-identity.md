---
id: T007
title: Identity API
group: phase-0
track:
tags: security, ui
depends: T006 (T004 is needed only by the web part, T028)
touches:
status: done
lane:
branch: task/T007-identity
pr: 23
done: 2026-11-28
waits:
spend:
---
# T007 — Identity API: JWT verification, `UserContext`, `GET /v1/me`, startup role guard

| | |
|---|---|
| Phase | 0 — Foundation (M0) |
| Tags | `security` (the `ui` part moves to T028 if the split below is accepted) |
| Depends on | T006 (T004 is needed only by the web part, T028) |
| Branch | `task/T007-identity` |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by `planner`

### This brief proposes a split

The board row is too big for one pull request (about 400 changed lines, workflow.md "Sizing and
slicing"). The API half alone is about 250 lines of code plus about 300 lines of tests. The web
half is about the same size again, and password recovery (product plan WS-1) is a third piece.
**This brief covers the API half only.** The web half and password recovery are proposed as new
rows T028 and T029, at the end of this brief ("Proposed split"). The inherited web requirements
from T015 and T018 go to T028, written there as acceptance criteria so none are lost. If the
orchestrator or the owner rejects the split, those criteria (W1–W12) join this brief, the tag
`ui` returns, and `ux-reviewer` joins the panel.

Why the API goes first: the web half calls `GET /v1/me` through the generated types in
`packages/api-contracts`. The workflow's rule is "contract first, then web" (workflow.md
"Working in parallel", rule 3).

### Goal

The API accepts a Supabase access token, checks it fully on the server, and serves the caller's
requests only through `identity.user_session_scope`, so Postgres sees the right user with RLS on.
The API also refuses to run on a database login that could bypass RLS. This serves the Phase 0
exit criterion "the owner signs up, creates a business and sees the dashboard". T008 (businesses)
and T028 (sign-in screens) build on this check. It also closes T006's open finding S2.

### In scope

- **Settings.** A required `SUPABASE_URL` in `aibos_api.core.settings.Settings`. The token issuer
  (`<SUPABASE_URL>/auth/v1`) and the JWKS URL (`<SUPABASE_URL>/auth/v1/.well-known/jwks.json`) are
  derived from it. `make up` already writes `SUPABASE_URL` into the root `.env`
  (`scripts/stack.sh:425`). No other `SUPABASE_*` key is declared.
- **Token check** (private, `modules/identity/_jwt.py`). PyJWT with its `PyJWKClient`, accepting
  `ES256` only. Local Auth signs user tokens with ES256 and a `kid`
  (`docs/references/supabase-local.md`, "Verified on the installed CLI"). The check covers the
  signature, `exp`, `iat`/`nbf` with a small leeway, `aud == "authenticated"`, `iss`,
  `role == "authenticated"`, `sub` as a UUID, and `is_anonymous` (must not be true). The key
  source can be swapped: real runs fetch the JWKS URL, unit tests pass a fixed key set made from
  a test key (the fake).
- **`UserContext` built from the verified token.** `user_id` is `sub`. `claims` holds only an
  allowlist of the verified claims: `aud`, `exp`, `iat`, `iss`, `role`, `email`, `phone`,
  `session_id`, `aal`, `amr`, `is_anonymous`, `app_metadata`. `user_metadata` is never passed on:
  the user can edit it, so no policy may ever read it through `auth.jwt()`
  (`docs/references/rls-from-fastapi.md`: "`user_metadata` is editable (never for authz)").
- **FastAPI dependencies** in `modules/identity/service.py`:
  - `get_current_user`, which reads `Authorization: Bearer <token>`, verifies it and returns a
    `UserContext`;
  - `get_user_session` and `UserSessionDep = Annotated[AsyncSession, Depends(get_user_session,
    scope="function")]`, which open `user_session_scope(factory, context)` on the app's session
    factory. `scope="function"` makes the commit happen before the response is sent, the same
    reason `SessionDep` uses it (`core/db.py` docstring).
- **One route:** `GET /v1/me` in `modules/identity/router.py`, included by `app.py`. It returns
  `{"id": <uuid>, "email": <string or null>}`, read inside the user scope with
  `select auth.uid(), auth.jwt() ->> 'email'`. That read proves the database sees the caller. The
  response model goes in `modules/identity/schemas.py`.
- **Two new error codes** in `core/errors.py`:
  - `unauthenticated` (401, with header `WWW-Authenticate: Bearer`, one fixed message whatever
    the failure);
  - `auth_unavailable` (503: the JWKS could not be fetched and no cached key matches).
- **Startup role guard (T006 S2)** in `core/db.py` plus the lifespan in `app.py`. A
  check, `select ... from pg_roles where rolname = current_user`, refuses a login that is a
  superuser, has BYPASSRLS, or can `SET ROLE` to a role that has either (for example
  `authenticator`, which can become `service_role`). The check runs on every new physical
  connection, through SQLAlchemy's `connect` pool event on `engine.sync_engine`, and once in the
  lifespan:
  - Database reachable and the role bypasses: the app refuses to start.
  - Database unreachable: the app starts as today, because T014 promises that `/health` reports
    a down database. The connect-time check then refuses each later connection.
- **Generated contracts.** `make contracts` and the regenerated `packages/api-contracts`, with
  `/v1/me`, its explicit `401` and `503` `ErrorEnvelope` responses and a bearer security scheme.
- **Docs this makes untrue or incomplete:**
  - `apps/api/README.md`: the settings table, routes, error codes, the rule "user routes take
    `UserSessionDep`", and the startup guard;
  - the `.env.example` comment on `SUPABASE_URL`;
  - `docs/references/supabase-local.md`: replace the "Not verified" item about user tokens with
    what a real local token holds: `iss`, `alg`, `kid`, the claim names and the clock skew seen.

### Out of scope

- All web work: sign-up, sign-in and sign-out screens, `@supabase/ssr`, the session refresh in
  `apps/web/src/proxy.ts`, the account page, and the T015 and T018 requirements (proposed T028).
- Password recovery (proposed T029).
- Businesses, members, roles, `POST /v1/businesses`, and a statement timeout for user
  transactions (T008).
- The tenant-isolation harness (T009) and Playwright (T013).
- Any migration, any change to `supabase/config.jsonc`, and any stack restart. T020 owns
  `jwt_secret`, PostgREST and the rest of the stack access surface.
- Checking at the API whether a session was revoked. A signed-out user's access token stays
  valid until `exp`, at most `jwt_expiry` = 3600 s (Open question 5).
- MFA and `aal` enforcement (M4). Accepting RS256 or a hosted JWKS. Requiring `https` outside
  `APP_ENV=local` (M4 list in `HANDOFF.md`).
- A user-profile table, a display name, or a UI-language preference (Open question 4).
- Rate limiting, CORS (T028 calls the API from the server), and mapping a database outage on a
  user route to 503. Today an unexpected database error on `/v1/me` gives `internal_error` (500)
  with the envelope, which is acceptable for now.
- `.claude/` files. The proposed rule line for `.claude/rules/api.md` goes in the Outcome draft
  for the orchestrator.

### Acceptance criteria

Unit tests are hermetic: no network, no `.env`, and a key set built from a test EC P-256 key.
Integration tests run against the local stack, which must be running (`make up`).

**Config**

1. `Settings` needs `SUPABASE_URL`, and refuses each bad value with a message that names
   `SUPABASE_URL` and never contains the value:
   - missing or empty (the message also says "make up");
   - a scheme that is not `http` or `https`;
   - userinfo (`http://u:p@host`);
   - a query or a fragment;
   - a path other than empty or `/`.

   Checked by unit tests in `apps/api/tests/test_settings.py`, with `SUPABASE_URL` added to the
   hermetic environment scrub in `apps/api/tests/conftest.py`. The derived issuer and JWKS URL
   are asserted for `http://127.0.0.1:54321` and for `http://127.0.0.1:54321/`, with no doubled
   slash.
2. The API declares no Supabase secret: `grep -rnE "SUPABASE_SECRET_KEY|secret_key|SERVICE_ROLE"
   apps/api/src` prints nothing. Invariant 3: no user path holds the service-role key.

**Token check: happy path**

3. A token signed with the test key (ES256, known `kid`, `aud` `authenticated`, the right `iss`,
   `role` `authenticated`, a UUID `sub`, `exp` in the future) gives a `UserContext` with
   `user_id == UUID(sub)`. Its `claims` hold only the allowlisted keys: a token with
   `user_metadata` (even a large one) gives claims without it.

**Token check: unhappy paths.** Each case below gives 401 with `error.code` `unauthenticated`,
the header `WWW-Authenticate: Bearer`, and the same fixed message, which never says which check
failed. Parametrized unit tests run each case through `GET /v1/me` on an app whose database URL
cannot be reached.

4. **Header shape:**
   - no `Authorization` header;
   - a scheme other than `Bearer` (`Basic ...`, `Token ...`);
   - `Bearer` with no token, or with two tokens;
   - a token that is not three base64url segments;
   - a token longer than 16 KiB, refused before any signature check.
5. **Algorithm and key:**
   - `alg: none`;
   - HS256 signed with any shared secret (the algorithm-confusion attack; the local `ANON_KEY` is
     such a token);
   - ES384 or RS256;
   - a valid-looking ES256 token signed by a different key that carries the known `kid`;
   - a `kid` that is still unknown after a refetch;
   - a header with no `kid`.
6. **Claims:**
   - `exp` in the past beyond the leeway (and one second inside the leeway is accepted);
   - `nbf` or `iat` in the future beyond the leeway;
   - `exp`, `sub`, `aud` or `iss` missing;
   - `aud` of `anon`, or a list without `authenticated`;
   - `iss` naming another host, the other scheme, or a trailing-slash variant;
   - `role` of `anon` or `service_role`;
   - `is_anonymous: true`;
   - a `sub` that is not a UUID;
   - a payload edited after signing (`sub` swapped for another UUID, signature kept).
7. **Before any database work:** with the database unreachable, every case in criteria 4–6 still
   gives 401, never 503 or 500. Token checks happen before a connection is taken.

**The key fetch**

8. A fetch of the JWKS never runs on the event loop (it runs in a thread, or the builder shows
   another way that does not block), and it times out within 3 s. A test shows this with a key
   source that sleeps: a second request on the same loop is not held up.
9. Fetches are bounded. The key set is cached, and an unknown `kid` triggers at most one refetch
   per cooldown of at least 30 s, however many requests carry unknown `kid`s. A unit test sends
   50 tokens with random `kid`s and counts at most one extra fetch. PyJWT's own
   `cooldown_duration` may do this; confirm it exists in the pinned version.
10. JWKS unreachable and no cached key → 503 `auth_unavailable` within 5 s. It is not 401, so the
    web app will not sign a user out because Auth is down. The app starts while Auth is down,
    because nothing is fetched at startup, and `/health` is unaffected.

**Logs**

11. No log line contains the token, any of its three segments, the `Authorization` value or the
    email. This is checked with the `logged` fixture on a success and on at least the expired,
    bad-signature and unknown-`kid` failures. A failure logs one line with the exception class
    name only (for example `ExpiredSignatureError`).

**Route and scope**

12. `GET /v1/me` with a real token from local Auth returns 200
    `{"id": "<the user's id>", "email": "<the email signed up with>"}`. Both values are read from
    the database inside `user_session_scope` (`auth.uid()`, `auth.jwt() ->> 'email'`), not copied
    from the token in Python. Integration test: sign up one throwaway user through local Auth
    (`POST <SUPABASE_URL>/auth/v1/signup` with the publishable key; confirmations are off
    locally), then call the app with the real JWKS.
13. Wrong user, with two real local users A and B:
    - A's token gives A's id and B's gives B's;
    - A's token with B's id put into the payload (signature kept) gives 401;
    - concurrent requests from A and B, on an engine with `pool_size=1`, each get their own id.

    "Wrong business" has no table to test until T008. That task and T009 carry it.
14. Other bearer values give 401: the local publishable key (`sb_publishable_...`) and a
    random string.
15. User routes are served only through `user_session_scope`. A unit test walks `app.routes`:
    every route except `GET /health` has `get_user_session` in its dependency tree, and no route
    except `/health` has `get_session` (`SessionDep`). The test proves itself by failing on two
    planted probe routes, one with no user dependency and one using `SessionDep`.
16. `UserContext` is built only from a verified token. In `apps/api/src`,
    `grep -rn "UserContext(" apps/api/src` shows one construction site, in identity's
    verification path. Tests may construct it freely.
17. Leftovers: the integration tests delete the users they created, through the `admin_sql`
    fixture (`delete from auth.users where email like 't007-%'`). After a run,
    `select count(*) from auth.users where email like 't007-%'` is 0. Each run makes at most two
    sign-ups: local Auth allows 30 sign-ups and sign-ins per 5 minutes per IP
    (`supabase/config.jsonc`, `rate_limit.sign_in_sign_ups`), and `make verify` runs often.

**Startup role guard (T006 S2)**

18. With `DATABASE_URL` as `aibos_api`, the app starts and serves (`/health` 200, `/v1/me` 200).
19. With `DATABASE_URL` as a login role that is a superuser or has BYPASSRLS, and the database
    reachable, `create_app` plus the lifespan refuses to start: it raises before serving any
    request. The message says the role can bypass Row-Level Security and says "make up". It may
    name the role. It never contains the URL or the password.
    - Integration test: use a throwaway login role created and dropped through `admin_sql`, if
      Postgres lets `postgres` create a BYPASSRLS role. Otherwise use the local `postgres` URL,
      as T006's `test_the_suite_refuses_a_superuser_connection` does, and record why in the
      build log.
    - The "can `SET ROLE` to a bypass role" branch is covered by a unit test of the decision on
      fixed rows, and by an integration test if a throwaway role with such a membership can be
      made through `admin_sql`.
20. With the same bypass URL but the database unreachable at startup, the app starts. Once the
    database is reachable, the first new connection is refused by the connect-time check:
    - `/health` returns 503 `database_unavailable`, not 200;
    - no route returns data.

    The check runs once per new physical connection, not once per transaction: 20 transactions
    on a pool of one run it once (a counter, or `pg_stat_statements` if it is available).
21. The decision query works as `aibos_api`, which can read `pg_roles` and call `pg_has_role`.
    It returns "no bypass" for `aibos_api` on the local stack. Confirm that
    `pg_has_role(..., 'SET')` is accepted on Postgres 17.12 and paste the output.

**Contract and gate**

22. `make contracts` regenerates `packages/api-contracts`. `/v1/me` appears with its 200 schema,
    explicit `401` and `503` `ErrorEnvelope` responses, the app-level `default` `ErrorEnvelope`
    and a bearer security scheme. `make contract-check` and `apps/api/tests/test_openapi.py`
    pass. The operation ID is the handler's name.
23. `make verify` ends with `RESULT: pass`, and the integration stage lists the new tests.
    CI is green on the pull request (`gh pr checks <N>`).
24. Docs: `apps/api/README.md` describes `SUPABASE_URL`, `GET /v1/me`, `unauthenticated` and
    `auth_unavailable`, `UserSessionDep`, and the startup guard. `docs/references/supabase-local.md`
    records what a real local token holds (`iss` value, `alg`, `kid` present, claim names) in
    place of the matching "Not verified" item. `.env.example` says the API reads `SUPABASE_URL`.

### Files likely touched

- `apps/api/pyproject.toml`: add `pyjwt[crypto]>=2.15,<2.16`. This pulls in `cryptography`, free,
  with no account needed.
- `uv.lock`
- `apps/api/src/aibos_api/core/settings.py`: `supabase_url`, plus the derived issuer and JWKS URL
- `apps/api/src/aibos_api/core/errors.py`: `UNAUTHENTICATED`, `AUTH_UNAVAILABLE`
- `apps/api/src/aibos_api/core/db.py`: the role check and the `connect` event
- `apps/api/src/aibos_api/app.py`: the lifespan role check, the token checker on `app.state`, and
  the identity router
- `apps/api/src/aibos_api/modules/identity/_jwt.py` (new)
- `apps/api/src/aibos_api/modules/identity/service.py`: `get_current_user`, `get_user_session`,
  `UserSessionDep`
- `apps/api/src/aibos_api/modules/identity/router.py` (new)
- `apps/api/src/aibos_api/modules/identity/schemas.py` (new)
- `apps/api/tests/conftest.py`: scrub `SUPABASE_URL`, and a default in `make_settings`
- `apps/api/tests/test_settings.py`
- `apps/api/tests/test_identity_tokens.py` (new; criteria 3–11)
- `apps/api/tests/test_user_routes.py` (new; criterion 15)
- `apps/api/tests/test_db.py`: the role decision on fixed rows
- `tests/integration/test_identity.py` (new; criteria 12–14, 17–21)
- `tests/integration/conftest.py`: a fixture for a throwaway local Auth user, if shared
- `packages/api-contracts/openapi.json`, `packages/api-contracts/src/schema.ts` (generated)
- `apps/api/README.md`, `.env.example` (comment only), `docs/references/supabase-local.md`

Not touched: `apps/web/**`, `supabase/**`, `scripts/**`, `Makefile`, `.github/**`, `.claude/**`,
`tasks/BOARD.md`, `HANDOFF.md`. This task can run in parallel with any task that does not touch
`apps/api` or `packages/api-contracts`, and it writes no migration.

### Test plan

- **Unit** (`apps/api/tests`, hermetic): settings validation (criterion 1); the token-check
  table (3–7), one parametrized test per family, with tokens minted in the test from an EC P-256
  key made with `cryptography`; the key source (8–10), with a fake source that counts fetches,
  sleeps or fails; log hygiene (11); the route walk with its self-test (15); the role decision on
  fixed rows (19's `SET ROLE` branch).
- **Integration** (`tests/integration`, real local Auth and Postgres as `aibos_api`): a real
  sign-up token through `/v1/me` (12); two users, a tampered token and concurrent requests on a
  pool of one (13); the publishable key as bearer (14); cleanup (17); startup refusal and
  start-then-refuse with a bypass login (18–20); the decision query as `aibos_api` (21). Drive
  the app with `httpx.ASGITransport` (httpx is already a dev dependency) or `TestClient`, with the
  lifespan run so the guard executes.
- **Contract:** `make contracts`, then `make contract-check` and `test_openapi.py` (22).
- **Tenant isolation:** none yet. No tenant table exists; T009 builds the harness.
- **E2E:** none (T013).
- Each new check has at least one test that would fail without it. For criteria 9, 15 and 20,
  show that in the build log: comment the guard out, then paste the failing output.

### Review panel

- `reviewer`: always. Brief met, scope (the split), simplicity of the checker and the guard.
- `security-reviewer`: required (tag `security`). Token checks, algorithm confusion, JWKS abuse,
  claims reaching `request.jwt.claims`, the bypass-role guard, log hygiene (invariant 3).
- `qa-reviewer`: required (tag `security`). Every unhappy path in criteria 4–10 and 19–20 needs a
  test at the right layer that would fail, and the integration tests must not flake on clock skew
  or on the sign-up rate limit.
- `ux-reviewer` is not on the panel: this half has no screen. It joins if the split is rejected.

### Risks and invariants at stake

- **Invariant 3 (no user path on a bypass role).** The guard is the API's own check. The test
  suite's guard (`refuse_a_bypass_connection`) protects only the tests.
- **ADR-017 Decision 2.** `sub` and `role` in the claims always become the caller's id and
  `authenticated` (`_auth_context.py`). Do not change that statement. Pass only the allowlisted
  claims, so the 8 KB cap on `UserContext` claims cannot be reached by a large `user_metadata`,
  and so no policy can read user-editable data.
- **Algorithm confusion.** Never take the algorithm list from the token. Pass `algorithms=["ES256"]`
  explicitly (`docs/references/rls-from-fastapi.md`; PyJWT docs). The local stack also has an
  HS256 `JWT_SECRET` and an HS256 `ANON_KEY`. An HS256 token must always be refused, however it
  was signed.
- **JWKS abuse.** Forged `kid`s must not turn every request into a fetch from Auth (criterion 9).
  `PyJWKClient` fetches synchronously with `urllib`, so do not call it straight from an async
  route (criterion 8).
- **Clock skew.** The Docker Desktop VM clock and the host clock can differ by a few seconds. A
  fresh token's `iat` can then look a little in the future, and PyJWT checks `iat`. Pick a
  leeway of at most 30 s, give the reason, and test both sides of it (criterion 6).
- **Shared stack.** Tests create their own users with random emails and delete them
  (criterion 17). They never assume an empty `auth.users`. They stay under the sign-up rate limit.
- **T014's promise.** The app starts while the database is down, and `/health` reports it.
  The guard must not break that (criterion 20).
- **Generated files.** Another task that changes routes conflicts in `packages/api-contracts`.
  Whichever merges second regenerates them (workflow.md).
- **Stale tokens.** Sign-out on the web does not revoke an access token at the API until `exp`
  (at most 1 h locally). Accepted for M0 if Open question 5 is answered that way.
- **Versions to confirm when installing:** PyJWT 2.15.1 is the latest on PyPI (checked
  2026-11-28). Check its `PyJWKClient` signature, including `cooldown_duration` and `timeout`,
  against the installed code, not the docs page alone.

### Read first

- `CLAUDE.md`, and `docs/architecture/overview.md` §2 (`apps/api` may and may not), §3 (identity
  imports nothing) and §6 (invariant 3)
- `docs/decisions/ADR-017-rls-app-role-and-transaction-auth-context.md`, all of it
- `docs/references/rls-from-fastapi.md`: JWT fields, PyJWT, and "Recommended approach"
- `docs/references/supabase-local.md`: "Verified on the installed CLI" (ES256, `kid`, the JWKS
  URL) and "Not verified"
- `apps/api/README.md`: database session, error envelope, OpenAPI, modules
- `apps/api/src/aibos_api/modules/identity/service.py` and `_auth_context.py`
- `apps/api/src/aibos_api/core/db.py`, `core/health.py`, `core/errors.py`, `core/openapi.py`,
  `app.py`
- `tests/integration/conftest.py` (`admin_sql`) and `tests/integration/test_auth_context.py`
  (`refuse_a_bypass_connection`, the guard self-test)
- `tasks/T006-rls-spike.md`: Review Security S2, S5 and S7, and the Outcome
- `.claude/rules/api.md`
- PyJWT API page: https://pyjwt.readthedocs.io/en/stable/api.html (`PyJWKClient`, `jwt.decode`)
- Facts checked while planning (2026-11-28):
  - The local `GET /auth/v1/.well-known/openid-configuration` reports `issuer`
    `http://127.0.0.1:54321/auth/v1`.
  - The JWKS holds one `ES256` P-256 key with a `kid`.
  - The same document lists `HS256` among `id_token_signing_alg_values_supported`, which is one
    more reason to pin `ES256`.
  - The `iss` of a real user access token was not checked, because I did not sign up a user on
    the shared stack. Criterion 12 checks it.

### Open questions

Work can start around all of these with the recommended defaults once the owner approves the
brief. Questions 1 and 3 change board rows, not this task's code.

1. **Split (orchestrator, then owner).** T007 = this API half. T028 = web sign-up, sign-in,
   sign-out, session refresh and the account page, carrying the T015 and T018 requirements.
   T029 = password recovery. *Recommended: accept.* T008's create-business screen also needs
   sign-in, so T008 should depend on T007 and T028.
2. **Sign-in methods (owner).** The product plan says "Sign-up, login, password recovery and
   sessions through Supabase Auth" (WS-1) and names no method. Password recovery implies
   passwords. *Recommended: email and password only.* No magic link, no Google or other OAuth,
   no phone. This task is unaffected, because any Supabase method yields the same access token.
3. **Password recovery in Phase 0 (owner).** WS-1 tags password recovery M0, but the T007 board
   row does not mention it. *Recommended: yes, as T029, after T028.* Local recovery emails land
   in the stack's Mailpit (free, no account). Note for T029:
   - `auth.additional_redirect_urls` in `supabase/config.jsonc` is `https://127.0.0.1:3000` while
     the site is `http://`.
   - Changing it needs an orchestrator-scheduled stack restart.
4. **What "user profile" holds (owner).** The product plan keeps identities in Supabase
   `auth.users` (§9.1) and defines no user-profile entity. WS-4 is the *business* profile (T008).
   *Recommended: `GET /v1/me` returns `id` and `email` only, with no table and no display name,
   until a screen needs more.* A profile table would add the `schema` tag and a migration.
5. **Tokens after sign-out (owner, security posture).** The API checks tokens locally against
   the JWKS, so a signed-out token stays valid until it expires. That is 3600 s locally
   (`jwt_expiry`). Checking the session on every request would mean a call to Auth or read access
   to the `auth` schema; both were rejected (see the next section). *Recommended: accept for M0;
   revisit expiry at M4.*
6. **Email confirmation (owner, mostly for T028).** It is off locally
   (`auth.email.enable_confirmations: false`), so anyone can sign up with any address. *Recommended:
   keep it off through M2, because a local stack has no real inbox; turn it on at M4.*

Decisions this brief makes, so the owner can object:
- A token the API cannot check because Auth is unreachable gets 503 `auth_unavailable`, not 401.
- `user_metadata` never reaches the database context.
- ES256 is the only algorithm accepted.

### Simpler options considered and rejected

- **Call `GET /auth/v1/user` on every request instead of checking the token locally.** It is
  simpler to write, and it would catch revoked sessions. It adds a network round trip to every
  request and makes every request fail when Auth is down. Supabase recommends JWKS checks for
  asymmetric keys (`rls-from-fastapi.md`).
- **Check the role only in the lifespan.** One query, but if the API starts while the database
  is down, a bypass login is used unchecked later. The `connect` event costs one query per new
  physical connection.
- **Check the role on every transaction.** It covers the same gap, but adds a statement to every
  request.

### Owner approval

Needed: yes. The task is tagged `security`, and the brief proposes a split that adds two board
rows. · Given on: 2026-11-28, by the owner in chat ("Approve as written"): brief, split and the recommended defaults for open questions 1–6.

### Proposed split (for the orchestrator; not this task's work)

Proposed board rows (numbers are the orchestrator's to assign; T028 and T029 are the next free
ones):

- **T007** (this row, narrowed): "Identity API: JWT verification against the local JWKS (ES256
  only), `UserContext` from the verified JWT, `UserSessionDep` so user routes are served only
  through `identity.user_session_scope`, `GET /v1/me`; from T006: the API refuses to start when
  `DATABASE_URL` connects as a superuser or a BYPASSRLS role (S2) (split: web → T028, password
  recovery → T029)" | `security` | T006 | `apps/api`, `tests/integration`,
  `packages/api-contracts` | planned
- **T028**: "Identity web: sign-up, sign-in and sign-out with email and password through
  Supabase Auth (`@supabase/ssr`), session refresh in the proxy, account page from `GET /v1/me`;
  from T015: the session refresh goes after the proxy's early returns, is safe to run twice, and
  is not the auth gate (pages and route handlers check the session on the server); from T018: any
  path-based decision in the proxy uses next-intl's decoded and sanitized form (or the rewrite
  target), never the raw `request.nextUrl.pathname` (`/%65n/orders` is served as `/en/orders`)" |
  `security` `ui` | T007, T004 | `apps/web` | todo
- **T029**: "Password recovery (WS-1): forgot-password form, emailed link (local Mailpit),
  callback route handler, set-new-password page; the same answer whether or not the email exists;
  fix `auth.additional_redirect_urls` (`https://127.0.0.1:3000`); needs an orchestrator-scheduled
  stack restart" | `security` `ui` | T028 | `apps/web`, `supabase/config.jsonc` | todo
- **T008**: Depends on becomes "T007, T028".

Draft acceptance criteria for T028. They carry the inherited requirements, so that T028's
planner starts from them:

- W1 (T015, "after the early returns"): requests for `/x.png`, `/robots.txt`, `/en/x.json`,
  `/%ZZ` and `/%00` carrying a session cookie make no Supabase Auth call and set no auth cookie.
  This is a unit test of `src/proxy.ts` with a stubbed Supabase client that counts calls.
- W2 (T015, "safe to run twice"): running the proxy twice on the same request, as Next does for
  one-segment static-file paths (`apps/web/README.md`), leaves one valid session and signs
  nobody out. Unit test with a session close to expiry; the test notes Auth's
  `refresh_token_reuse_interval` of 10 s.
- W3 (T015, "not the auth gate"):
  - The account page checks the session on the server (`getClaims()`, never `getSession()` for
    the check). With no session, or a forged or expired cookie, it redirects to the sign-in page
    of the same locale, even when the proxy's refresh did not run. Shown by a test of the guard
    without the proxy, and by curl.
  - Every route handler that needs a user checks the session the same way.
  - The proxy makes no allow-or-deny decision.
- W4 (T018, "decoded path"): `curl -sI http://127.0.0.1:3000/%65n/account` with no session
  redirects to `/en/sign-in`, exactly like `/en/account`. Any path-based branch added to the
  proxy takes next-intl's decoded and sanitized path, or the rewrite target. A unit test feeds
  `/%65n/account` and `/en/account` and gets the same decision. If the proxy has no path-based
  branch, the test or a grep shows that `request.nextUrl.pathname` feeds only the malformed-path
  and static-file steps.
- W5: refreshed auth cookies survive next-intl's rewrite (`/` to `/he`) and redirect responses.
  Supabase cookies, and `cache-control`, `expires` and `pragma`, are copied onto the response
  next-intl returns (`docs/references/web-i18n-rtl.md`).
- W6: sign-up, sign-in and sign-out with email and password, as server actions. Errors are
  translated by error code in `he` and `en`: wrong credentials, email taken, weak password, Auth
  down. Sign-in failure never says whether the email exists. A `next` return path is accepted
  only as a same-origin relative path; `//evil.example` and `https://...` are ignored.
- W7: the account page shows `id` and `email` from `GET /v1/me`, called on the server with the
  access token and typed by `packages/api-contracts`. The API's 401 sends the user to sign-in.
  The API's 503 or 500, or an unreachable API, shows the localized error state.
- W8: the web's root-env allowlist gains only `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY` and the
  API's base URL. A test asserts that `SUPABASE_SECRET_KEY` is not on the allowlist, and after
  `next build`, `grep -r sb_secret_ apps/web/.next` finds nothing.
- W9: the sign-up, sign-in and account pages render under `[locale]`, which has
  `dynamicParams = false`, in `he` (RTL) and `en`, at phone and desktop widths, with loading and
  error states, labelled fields, a keyboard path and screenshots. The Hebrew copy is drafted and
  marked for the owner.
- W10: new npm dependencies (`@supabase/ssr` 0.12.7 and `@supabase/supabase-js` 2.x) are pinned
  exactly and are older than pnpm's release-age cooldown (`HANDOFF.md`: pinned back, not
  excepted).
- W11: `make verify` passes, including `next build`.
- W12: open question for T028: raise `auth.minimum_password_length` from 6 to 8 (Supabase's own
  recommendation in `config.jsonc`). That needs a stack restart.
- T028 panel: `reviewer`, `security-reviewer`, `qa-reviewer`, `ux-reviewer`.

---

## Build log — written by `builder`

### What was built

Four commits on `task/T007-identity` (after the brief and approval commits):

1. `c83c456` settings and dependency. `apps/api/pyproject.toml` and `uv.lock`: `pyjwt[crypto]>=2.15,<2.16`
   (resolved: pyjwt 2.15.1, cryptography 50.0.2). `core/settings.py`: required `SUPABASE_URL`
   (bare http(s) origin; message names the variable, never the value; "make up" when missing),
   `supabase_issuer` and `supabase_jwks_url` properties (no doubled slash). `tests/conftest.py`
   scrubs `SUPABASE_URL` and gives `make_settings` a default; `tests/test_settings.py` has the
   criterion 1 tests and the existing tests were given a `SUPABASE_URL`.
2. `0bf39e4` the token check and the route.
   - `modules/identity/_jwt.py` (new): `TokenVerifier` (ES256 only, header checks, PyJWT decode with
     `require`, `strict_aud`, `iss`, leeway, then `role`, `is_anonymous`, `sub` as a 36-character
     UUID; claims allowlist), `JwksKeySource` (first version on PyJWT's `PyJWKClient`; rewritten in the fix pass), `KeySource` protocol (the swap point),
     `TokenInvalid` (carries a loggable reason) and `KeysUnavailable`.
   - `modules/identity/service.py`: `get_current_user` (the one `UserContext` construction site),
     `get_user_session`, `UserSessionDep`, `create_token_verifier`. The check runs in a thread under a
     4 s deadline.
   - `modules/identity/router.py`, `schemas.py` (new): `GET /v1/me` (`get_me`) reads
     `auth.uid()` and `auth.jwt() ->> 'email'` inside the user scope.
   - `core/errors.py`: `unauthenticated` and `auth_unavailable`; `AppError` takes optional headers.
     `core/openapi.py`: `AUTH_RESPONSES`. `app.py`: the verifier on `app.state`, the identity router.
   - Tests: `test_identity_tokens.py` (criteria 3 to 11), `test_user_routes.py` (2, 15, 16).
3. `12554ec` the role guard (T006 S2). `core/db.py`: `RoleFacts`, `bypass_refusal` (the decision),
   `refuse_bypass_role` (the `connect` event, one query per new physical connection),
   `guard_against_bypass_role(engine)` (called by `create_engine`), `check_role_at_startup`,
   `UnsafeDatabaseRole`. `app.py` lifespan calls the startup check; `core/health.py` maps
   `UnsafeDatabaseRole` to 503 `database_unavailable`. Tests: `apps/api/tests/test_db.py` (decision
   on fixed rows, wiring) and `tests/integration/test_identity.py` (criteria 12 to 14, 18 to 21) with
   fixtures in `tests/integration/conftest.py` (`auth_users`, `publishable_key`).
4. `5139f8a` `make contracts` output (`/v1/me`, explicit 401 and 503, `HTTPBearer` scheme, the two
   new error codes), `test_openapi.py` addition, `apps/api/README.md`, `.env.example` (comment),
   `docs/references/supabase-local.md` (real token facts; the "Not verified" item narrowed).

Evidence that the guards are tested (criteria 9, 15, 20; each check was put back afterwards):

- Criterion 9, cooldown off (`cooldown_duration=0` in `JwksKeySource`):
  `test_token_unknown_kids_trigger_at_most_one_refetch_per_cooldown` fails with
  `assert 51 <= 2 ... _CountingFetch ... .calls` (one fetch for the real key plus 50 for 50 random
  `kid`s). With the cooldown on it passes (1 fetch, then none).
- Criterion 15, `get_me` changed to take `SessionDep` instead of `UserSessionDep`:
  `test_user_routes_every_route_but_health_is_served_through_the_user_scope` fails with
  `Left contains 2 more items, first extra item: 'GET /v1/me: no get_user_session'` (the other item
  is the `SessionDep` one). The two probe-route tests show the walk fails on a route with no user
  dependency and on one using `SessionDep`, and on one that takes it two levels down.
- Criterion 20, `guard_against_bypass_role(engine)` commented out in `create_engine`: 4 tests fail,
  among them `test_identity_database_down_at_startup_the_app_starts_then_refuses` with
  `assert 200 == 503` (`/health` answers 200 on a BYPASSRLS login), the two start-refusal tests
  (the app starts), and `test_role_guard_every_engine_the_app_creates_has_the_connect_check`.
  `test_identity_the_role_check_runs_once_per_connection_not_per_transaction` shows 20 transactions
  on a pool of one run the check once (a counter wrapped around `refuse_bypass_role`).

Criterion 21: as `aibos_api` on Postgres 17.12 the decision query returns
`('aibos_api', False, False, False)` (printed by
`test_identity_the_role_query_runs_as_aibos_api_and_says_no_bypass`), so `pg_has_role(..., 'SET')` is
accepted. Criterion 2: `grep -rnE "SUPABASE_SECRET_KEY|secret_key|SERVICE_ROLE" apps/api/src`
prints nothing (exit 1), and a unit test does the same check.

### Decisions and deviations from the brief

- **Leeway is 10 s** (brief: at most 30 s, give the reason). The Docker Desktop VM and the host clock
  can differ by a few seconds and PyJWT checks `iat`; a real token seen on this machine was 0.25 s
  old when read. 10 s keeps an expired token from being usable for long. Tests cover both sides
  (9 s inside accepted, 12 s past refused; `iat` 9 s ahead accepted, 15 s ahead refused).
- **The whole check runs in a thread** (`asyncio.to_thread`), not only the key fetch, under a 4 s
  `asyncio.wait_for` deadline, so 503 comes within 5 s even if the fetch stalls (the thread itself
  may linger until its own 3 s timeout).
- **Key source (rewritten in the fix pass, see below):** the first version wrapped PyJWT's
  `PyJWKClient` with a 5 s back-off after a failed fetch. The review showed that only connection
  errors were covered. The key source is now our own (`JwksKeySource`): every fetch failure is one
  503 with the back-off (an empty key set gave 503 and a non-object body gave 401 before; both are
  503 now), known keys are served from our own copy without waiting, and the copy lasts 300 s as
  before (after that, with Auth down, even a known `kid` gives 503 until Auth is back).
- **`UserContext` validation failure gives 401** (`BadClaims` in the log): a verified token whose
  allowlisted claims are larger than 8 KB or not JSON (for example a huge `app_metadata`) is not served.
- **Criterion 16 wording:** `grep -rn "UserContext(" apps/api/src` shows two lines, the class
  definition `class UserContext(BaseModel)` and the one construction in `get_current_user`. The unit
  test excludes the class line and asserts exactly one site, in `identity/service.py`.
- **Files outside the brief's list, each needed:** `core/health.py` (a refused connection must be a
  503 there, criterion 20); `core/openapi.py` (`AUTH_RESPONSES`, so later user routes declare 401 and
  503 the same way); `packages/api-contracts/scripts/contracts.py` (the placeholder environment for the
  offline export gained `SUPABASE_URL=http://127.0.0.1:1`, otherwise `make contracts` fails without a
  `.env`; the app it builds is never started); `apps/api/tests/test_openapi.py` (a test for the new
  route's declarations, criterion 22). `AppError` also gained an optional `headers` argument, for
  `WWW-Authenticate`.
- **Wording kept out of `core/db.py` on purpose:** the existing source scan
  (`test_source_sets_no_session_level_auth_state`) flags the words "SET ROLE" anywhere in
  `apps/*/src`, comments included, so the guard's comments and message say "switch role".
- **Route walk uses `fastapi.routing.iter_route_contexts`:** in FastAPI 0.165 `app.routes` holds lazy
  `_IncludedRouter` objects, so the walk resolves each route with the dependencies it gets from the
  routers it was included through.
- **Criterion 19, role used:** `postgres` here is not a superuser but does have BYPASSRLS and can
  create roles with it, so the integration tests create throwaway login roles through `admin_sql`
  (one with `BYPASSRLS`, one that is a member of a `BYPASSRLS` role with `SET` allowed) and drop them
  afterwards. The superuser branch has no integration test (`postgres` cannot create a superuser); the
  decision on fixed rows covers it. The integration tests check roles and users are gone after a run
  (0 `t007-` users, 0 `t007_` roles, checked by hand after `make verify`).
- **Criterion 17, sign-ups:** a run makes exactly two (the session fixture `auth_users`, made on first
  use). Separately, one extra sign-up was made by hand while building to read a real token for
  `supabase-local.md`; that user was deleted.
- **`python-dotenv`** is imported by `tests/integration/conftest.py` to read `.env`. It is already
  installed as a dependency of pydantic-settings; nothing new was declared.
- **Real token facts** (criterion 24) are in `docs/references/supabase-local.md`: `iss`
  `http://127.0.0.1:54321/auth/v1`, `alg` ES256, `kid` present, `aud` a string, no `nbf`, and the claim
  names.
- CI: not run. The branch was not pushed, as instructed, so `gh pr checks` is for the orchestrator.

### `make verify` output

Trimmed to the stage lines (full run is green; two consecutive runs passed):

```
$ make verify
== doctor ==
== lint ==
All checks passed!
== typecheck ==
Success: no issues found in 52 source files
== imports ==
Contracts: 16 kept, 0 broken.
== test ==
======================= 349 passed, 1 warning in 34.12s ========================
packages/api-contracts test:       Tests  5 passed (5)
packages/ui test:       Tests  7 passed (7)
apps/web test:       Tests  125 passed (125)
== secrets ==
== integration ==
Success: no issues found in 5 source files
======================= 127 passed, 1 warning in 39.54s ========================
   (tests/integration/test_identity.py: 13 tests)
== tenant isolation ==
SKIP tenant isolation - not implemented yet, delivered by T009
== contract-check ==
contract-check: in sync (openapi.json, src/schema.ts)
== LLM replay ==
SKIP LLM replay - not implemented yet, delivered by T104
== build ==
RESULT: pass
```

### Not done / open questions

- CI on the pull request (criterion 23, `gh pr checks`): not done, no push. Local `make verify` passes.
- Two stages still print `SKIP` (tenant isolation T009, LLM replay T104); they are not passes.
- "Wrong business" has no table until T008, as the brief says.
- Proposed line for `.claude/rules/api.md` (not edited; for the orchestrator): "A route that serves a
  signed-in user takes `UserSessionDep` (identity) and declares `responses=AUTH_RESPONSES`; it never
  takes `SessionDep`, and `UserContext` is built only from a verified token. `tests/test_user_routes.py`
  fails a route that breaks this."
- Follow-up worth a row: mapping a database outage on a user route to 503 (today `internal_error`,
  as the brief says is acceptable); a stale-key fallback in the key source if Auth outages longer
  than 5 minutes matter.

### Fix pass

Commits: `b5b0c25` (key source and token tests), `ca66425` (integration tests and the session
scan), `85d32bb` (docs), and the commit that holds this subsection.

| Finding | Fixed in | What changed |
|---|---|---|
| C1, S1, S2 | `b5b0c25` | `_jwt.py`: `PyJWKClient` is gone; `JwksKeySource` is our own. Any fetch or parse failure (refused, timeout, reset, HTTP error, redirect, not JSON, not an object, empty or no ES256 key, over 64 KiB) is one `KeysUnavailable` (503) with a 5 s back-off and no URL or body text kept. Known `kid`s are answered from our own copy without waiting; one fetch at a time, a caller that finds one running gets 503 at once; the fetch has a 2 s per-operation timeout, a 3 s total deadline and a 64 KiB cap. Tests in the new `test_identity_keys.py`: 13 bad-response kinds over a raw TCP server each give 503 and exactly 1 request for 20 lookups; 3 of them at the route (503, never 401 or 500); a trickling server plus a forged `kid` does not delay a known `kid` (under 0.1 s) nor queue a second unknown `kid`. |
| Q1 | `ca66425` | `auth_users` deletes only addresses carrying this run's tag, sweeps only users older than 1 hour, and asserts on the same filter. Two runs at once both passed and left 0 users. |
| Q2 | `b5b0c25` | `test_token_me_returns_what_the_database_says_not_what_the_token_says`: the fake row differs from the token; the SQL must hold `auth.uid()` and `auth.jwt()`. |
| C2 | `b5b0c25` | `lifespan_seconds` and the class attribute are gone; cooldown and lifetime are module constants that the logic reads, and the tests assert on them and on behaviour (a fake clock; 0 cooldown fails the 50-kid test, `assert 51 <= 2` as before). |
| C3 | `b5b0c25` | `str(UUID(sub)) != sub` refuses `----` plus hex, braces and upper case (cases added); the redundant `isascii()` is dropped (the shape regex allows only ASCII). |
| C4 | `85d32bb` | `docs/plan/mvp_dev_plan.md` (risk row: ES256 only; T007 row narrowed; T028 and T029 rows added), `apps/web/README.md` (T007 to T028, four places). |
| C5 | `85d32bb` | README says the guard covers the API's SQLAlchemy engine and that the worker's queue pool is not checked yet (T019). |
| C6 | `85d32bb` | README says `SUPABASE_URL` must be the value `make up` writes (the issuer is matched exactly; `localhost` is a different issuer). |
| Q3 | `b5b0c25` | Both case lists are one parametrized test each, with the expected logged reason; added: a 129-character `kid`, `aud: ["authenticated"]` (refused: a list is not accepted), numeric `kid`, upper-case `sub`, `0` and `"false"` for `is_anonymous`. Mutations run: `strict_aud` off, the `kid` length cap removed, the 5 s back-off removed, the loose `is_anonymous` test each turn a named test red. The empty-key-set case is in the bad-response table (503), which replaces the dropped `PyJWKSetError` mapping. |
| Q4 | `b5b0c25` | Leeway boundary tests use 3 s inside and 2 s beyond, for `exp`, `iat` and `nbf`. |
| Q5 | `b5b0c25` | `test_keys_a_server_that_never_answers_...`: a server that accepts and stays silent; 503 in under 3 s with the shipped constants, and the server sees the client close. Removing the socket timeout turns it red (the run took 12 s and failed). |
| Q6 | `b5b0c25` | Auth down after a successful fetch (known `kid` still served for its 300 s, then 503), rotation after the cooldown (one more fetch), and the bad-body table. The empty-key-set claim in this log is corrected above. |
| Q7 | `ca66425` | `me.status_code in (500, 503)`, `/health` exactly 503 `database_unavailable`, and a control app with the normal login through the same proxy returns `/health` 200. |
| Q8 | `ca66425` | `sign_up` compares the token's `iat` to the host clock and fails with "clock skew ... restart Docker Desktop". Not exercised by a test (it needs a skewed Docker clock); it passes on this machine. |
| Q9 | `b5b0c25`, `ca66425` | `BadClaims` (`app_metadata` over 8 KB gives 401 and logs `BadClaims`); lower-case and upper-case `bearer` accepted (RFC 7235), a trailing space is trimmed by the HTTP layer; two `Authorization` headers are refused (a code change, tested in three orders); the startup-refusal exception chain holds no URL or password; HS256 signed with the stack's real `JWT_SECRET` is in the integration file but **skips** here, because `make up` does not write `JWT_SECRET` and it is not in the environment (the skip says so). |
| S4 | `ca66425` | `test_user_routes.py`: `session_scope(`, `session_factory` and `state.engine` may appear only in `core/db.py`, `core/health.py`, `app.py` and `modules/identity/service.py` (the scopes' definition, the one open route, the lifespan, the user scope); a planted file proves the scan can fail. |
| S5 | `b5b0c25` | `is_anonymous` must be absent or exactly `false`; `true`, `0`, `"true"` and `"false"` are refused (tested). |
| S3, S6, S7 | not for the builder | Board and brief notes, as the coordinator said. |

One lint note: `_jwt.py` has one `# noqa: BLE001` on the `except Exception` around the fetch.
That catch is the point of C1 (every failure is the same 503), so the broad catch is on purpose;
the repository's ruff run flagged it.

`make verify` after the fix pass:

```
$ make verify
== doctor ==
== lint ==
All checks passed!
== typecheck ==
Success: no issues found in 53 source files
== imports ==
Contracts: 16 kept, 0 broken.
== test ==
======================= 415 passed, 1 warning in 38.06s ========================
packages/api-contracts test:       Tests  5 passed (5)
packages/ui test:       Tests  7 passed (7)
apps/web test:       Tests  125 passed (125)
== secrets ==
== integration ==
Success: no issues found in 5 source files
================== 127 passed, 1 skipped, 1 warning in 12.37s ==================
== tenant isolation ==
SKIP tenant isolation - not implemented yet, delivered by T009
== contract-check ==
contract-check: in sync (openapi.json, src/schema.ts)
== LLM replay ==
SKIP LLM replay - not implemented yet, delivered by T104
== build ==
RESULT: pass
```

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA, UI/UX, Evals, …), each with its own table and
verdict. The orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

### Code — `reviewer`

Reviewed `git diff fed55de..9da7ee3` against the brief, overview §2, §3 and §6, and ADR-017. I ran
the unit files for this task (`test_identity_tokens`, `test_user_routes`, `test_db`, `test_settings`,
`test_openapi`: 141 passed) and `tests/integration/test_identity.py` against the local stack
(13 passed). I also probed `JwksKeySource` against a local HTTP server that served bad bodies (see C1).
The split was held: no `apps/web`, `supabase/`, `.claude/` or migration changes. The builder's
deviations were checked: the 10 s leeway, the whole check in a thread, the 5 s back-off, the
`PyJWKClientError` mapping, the files outside the list (`core/health.py`, `core/openapi.py`,
`contracts.py`, `test_openapi.py`) and `iter_route_contexts`. Each one is needed and explained.
The `BOARD.md` edits are the orchestrator's approval commit (`8e40fe9`). No new env var besides
`SUPABASE_URL`, and no new dependency besides `pyjwt[crypto]`.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| C1 | major | `apps/api/src/aibos_api/modules/identity/_jwt.py:97-110`, `:132-138` | The back-off and the 503 mapping cover only `PyJWKClientConnectionError`. Every other way the JWKS fetch can go wrong is caught too narrowly, or not at all, inside `PyJWKClient.fetch_data`. A body that is not JSON (`json.load` raises `JSONDecodeError`) escapes as a 500. A connection reset while the body is read (`ConnectionResetError`, an `OSError` but not a `URLError`) also escapes raw. JSON that is not an object raises `PyJWKClientError` and becomes a **401**, which is the sign-out-because-Auth-is-down outcome that criterion 10 exists to prevent. An empty key set raises `PyJWKSetError` inside the cache `put` and gives 503. In none of these cases is `failed_at` set, and nothing is cached. So every request does a network fetch, one after another under PyJWT's `_client_lock`. That breaks the "fetches are bounded" intent of criteria 9 and 10. | A local server answers the JWKS URL with 200 and the body shown; 5 `verify` calls each time: `<html>…` gives `JSONDecodeError` ×5 (500 at the route) and 5 fetches. `{"keys": []}` gives `KeysUnavailable` ×5 and 5 fetches. `[1,2]` gives `TokenInvalid` ×5 (401) and 5 fetches. |  fixed in b5b0c25 (orchestrator checked: own `JwksKeySource`, every fetch/parse failure → `KeysUnavailable` + 5 s back-off, `test_identity_keys.py`) |
| | | | **Fix:** in `_Client.fetch_data`, catch `Exception` around `super().fetch_data()`, set `failed_at`, and raise `jwt.PyJWKClientConnectionError("fetch failed") from None`. That puts all of these on the 503 path with the 5 s back-off. Add a unit test parametrized over the bodies `b"<html>"`, `b"[1,2]"` and `b'{"keys": []}'`, plus a fetch that raises `ConnectionResetError`. Each case asserts 503 `auth_unavailable` and exactly 1 fetch over 20 requests. | | |
| C2 | minor | `apps/api/tests/test_identity_tokens.py:493-494`; `_jwt.py:121`, `:123` | `test_token_the_refetch_cooldown_is_at_least_30_seconds` reads the class attribute `JwksKeySource.cooldown_seconds`. It does not read the value the client was given. Passing `cooldown_duration=0` to `_Client` in `__init__` leaves this test green, and only the counting test catches it. The class attribute and the `lifespan_seconds` parameter (never passed by any caller) add surface with one user. | Edit `_jwt.py:129` to `cooldown_duration=0`: this test still passes. **Fix:** assert `JwksKeySource(url)._client.cooldown_duration >= 30`, pass `REFETCH_COOLDOWN_SECONDS` directly, and drop the `cooldown_seconds` attribute and the `lifespan_seconds` parameter (use `lifespan=300` with a comment). | |
| C3 | minor | `apps/api/src/aibos_api/modules/identity/_jwt.py:191-194`, `:156` | The `sub` canonical-form check `len(sub) != 36`, with its trailing comment, is formatted awkwardly. It is also not exact: `UUID()` drops every dash, so `"----"` plus 32 hex digits (36 characters) passes. That is harmless here, because Auth signs `sub`, but the comment claims more than the code does. `token.isascii()` adds nothing: `_TOKEN_SHAPE` already allows only ASCII. | `TokenVerifier.verify` on a token whose `sub` is `"----" + uuid4().hex` returns a `VerifiedToken`, which the comment says should not happen. **Fix:** replace lines 191-194 with `if str(user_id) != sub: raise TokenInvalid("BadSubject")`. This is one exact check, and Supabase emits lowercase canonical ids. Drop `or not token.isascii()`. | |
| C4 | minor | `docs/plan/mvp_dev_plan.md:46`, `:73`; `apps/web/README.md:8`, `:31`, `:79`, `:91` | Docs this task made untrue. The dev plan's risk row still says the mitigation is "Verify tokens via JWKS with an HS256 fallback behind a setting". The approved design is ES256 only, with no HS256 path and no setting. The dev plan's T007 row still says web sign-up, login and user profile. `apps/web/README.md` says four times that "T007" adds sign-in and the proxy's session refresh; those are now T028. | `grep -n "HS256 fallback" docs/plan/mvp_dev_plan.md` and `grep -n T007 apps/web/README.md`. **Fix:** in this PR, change the dev-plan risk line to "ES256 via JWKS only, no HS256 path (T007)", and narrow its T007 row and add T028 and T029 (or have the orchestrator do it at merge). `apps/web/**` is off-limits to this brief, so either the orchestrator replaces "T007" with "T028" in `apps/web/README.md` at merge, or the line goes into T028's brief as a first step. | |
| C5 | minor | `apps/api/README.md:94-103`; `apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py:217-223` | The README says "The API refuses to run on a login that can bypass RLS … Every new physical connection runs one query", but the guard covers only the SQLAlchemy engine. The queue adapter's worker pool (`PsycopgConnector` on the same `DATABASE_URL`) opens connections with no check. This does not breach invariant 3 today: the worker serves no user, and enqueue goes through the guarded engine's session. But the README promises more than the code does, and T006 S2's "fails open" risk is still there in the worker. | Point `DATABASE_URL` at a BYPASSRLS login and open `ProcrastinateJobQueue` on the worker side: it connects without refusing. **Fix:** reword the README so the guard is described as covering "every connection of the API's engine (`create_engine`); the worker's queue pool is not checked yet". Add the pool check (a `configure` callback that runs `_ROLE_QUERY` and `bypass_refusal`) to T025 or a new row. | |
| C6 | minor | `apps/api/src/aibos_api/core/settings.py:80-101`; `apps/api/README.md` (`SUPABASE_URL` paragraph) | The issuer is derived from `SUPABASE_URL` exactly as typed, but Auth puts its own external URL in `iss`. `SUPABASE_URL=http://localhost:54321` (or `http://LOCALHOST:54321`) passes validation. Every real token is then refused with 401, and the only clue is `InvalidIssuerError` in the log. | Set `SUPABASE_URL=http://localhost:54321` with the local stack running and call `/v1/me` with a real token: 401. **Fix:** one README sentence: "must be the address Auth uses in `iss`, the value `make up` writes (`http://127.0.0.1:54321`); `localhost` is a different issuer". No code change needed for M0. | |

Verdict: changes needed (C1).

### Tests — qa-reviewer

What I did. Read all new test files against the brief and `testing.md`. Ran the new unit files
(`test_identity_tokens`, `test_user_routes`, `test_db`: 69 passed) and
`tests/integration/test_identity.py` against the local stack (13 passed; 0 `t007-` users and 0
`t007%` roles left afterwards). Then I copied `apps/api` to a scratch dir and mutated the source one
line at a time to see which tests go red (the worktree itself was not touched).

Checked and sound:
- Criteria 4, 5, 6, 7: caught by mutation. Removing the `iss` check, the `aud` check, the `require`
  list, the 16 KiB cap, the `alg` check, the `sub` length check, `is_anonymous`, the allowlist filter,
  `WWW-Authenticate`, the `KeysUnavailable` mapping, or the `TimeoutError` mapping each turns a test
  red. Parametrized cases run through `GET /v1/me` on an unreachable database, so a refusal that
  took a connection first would show as 500/503.
- Criterion 8: replacing `asyncio.to_thread` with a direct call fails
  `test_token_a_slow_key_fetch_does_not_hold_up_another_request`. Margin is 0.4 s vs 0.6 s sleep,
  fine on a loaded laptop because the quick path is `/health` with the database check overridden.
- Criterion 9: reproduced the builder's evidence two ways. `cooldown_duration=0` and
  `cache_jwk_set=False` both fail the 50-random-`kid` test. Credible.
- Criterion 15: the walk plus three probe routes is a real self-test. Criterion 20 and 19: the
  guard's removal evidence is credible (the `/health` 200-vs-503 flip cannot come from the proxy
  alone); the throwaway BYPASSRLS and "member of a BYPASSRLS role with SET" logins are real
  integration tests at the right layer; the superuser branch is covered on fixed rows only, which
  the build log explains.
- Gate: new files are under `testpaths` and `tests/integration`, so `make verify` collects them.
  The sign-up count is two per run (15 runs per 5-minute window), integration tests use no sleeps
  and no real model or third-party network.

| # | Severity | Where | What is missing or weak | Input that slips through | Status |
|---|---|---|---|---|---|
| Q1 | major | `tests/integration/conftest.py:279-293` (`auth_users`) | Shared-stack safety. The session fixture runs `delete from auth.users where email like 't007-%'` at the start and again at the end, then asserts the count is 0. Any second run on the same stack at the same time (a second worktree, or the panel agents running the suite in parallel, which is the normal case here) has its two users deleted from under it. Today `/v1/me` does not read `auth.users`, so the visible failure is the teardown assertion `left == ["0"]` (a run's users created between the other run's delete and its count), an error at teardown on a green run. Once T008 adds rows that reference `auth.users`, the same fixture will break the other run's tests mid-flight (foreign-key errors, lost memberships). Cleanup must be by ID, per `testing.md` ("isolate by ID"). | Run `uv run pytest tests/integration/test_identity.py` in two shells at once: the second run's teardown can fail on `left == ["0"]`, and its users are removed while its tests still run. |  fixed in ca66425 (orchestrator checked: `auth_users` deletes and counts only this run's tagged users; sweeps only >1 h old) |
| | | | **Fix:** delete only this run's users (`where id in (<the two ids>)`, or `email like 't007-%-<run>@example.com'`). If a stale sweep is wanted, restrict it to users older than 1 hour (`created_at < now() - interval '1 hour'`). Make the final assertion check the same filter. Same for roles: sweep `t007_%` roles older than a run only, or leave them to the per-test `drop role`. | | |
| Q2 | major | `apps/api/tests/test_identity_tokens.py:189-204`, `:207-231`; `tests/integration/test_identity.py:61-67` | Criterion 12 says `id` and `email` are read from the database, "not copied from the token in Python". Nothing proves that. `_RecordingSession` answers `(USER_ID, "someone@example.com")`, the same values the token carries, and the integration test compares to the sign-up values, which the token also carries. | Mutation run: `get_me` returning `MeResponse(id=user.user_id, email=user.claims.get("email"))` with no query passes every test. |  fixed in b5b0c25 (orchestrator checked: fake row differs from the token at `test_identity_tokens.py:210`) |
| | | | **Fix:** a unit test whose fake session returns values that differ from the token's (id `OTHER_ID`, email `db@example.com`), asserting the response equals the fake's row, and that the executed SQL contains `auth.uid()` and `auth.jwt()`. | | |
| Q3 | minor | `apps/api/tests/test_identity_tokens.py:361-369`; `:332-358` | The 22 claim cases and 9 key cases each assert only "401 plus fixed message". The reason is not checked, so a case that 401s for the wrong reason (a minting bug, a typo in a claim name) still passes, and a single `for` loop in one test stops at the first failing case and hides the rest. The reason is already logged (`error` field), so it is cheap to assert. | Mutations that survive: `strict_aud` set to False (a list `aud` that contains `authenticated`, not tested at all); the `MAX_KID_CHARS` cap removed (no oversized-`kid` case); `PyJWKSetError` dropped from the `KeysUnavailable` mapping (no empty-key-set test). | |
| | | | **Fix:** parametrize both dicts (one test id per case), pair each with the expected log reason (`ExpiredSignatureError`, `InvalidIssuerError`, `MissingRequiredClaimError`, `WrongRole`, `AnonymousUser`, `BadSubject`, `WrongAlgorithm`, `InvalidSignatureError`, `UnknownKeyId`, `MissingKeyId`) and assert it from `logged()`. Add: a 129-character `kid`, and `aud: ["authenticated"]` (decide and pin whether a list is accepted). | | |
| Q4 | minor | `apps/api/tests/test_identity_tokens.py:372-384` | Boundary flake. The "one second inside the leeway" case sets `exp = int(time.time()) - (LEEWAY - 1)`, so the real margin is `1 - frac(now)` seconds minus the time to sign and decode. When the test starts in the last few milliseconds of a wall-clock second, the token is already past the leeway. About 0.3% of runs, never reproducible. | `exp = floor(now) - 9` with the clock at `floor(now) + 0.999`. | |
| | | | **Fix:** use `LEEWAY_SECONDS - 3` (the beyond-leeway case already uses `+2`; keep the two sides symmetric), or freeze time by monkeypatching `time.time`/PyJWT's clock. Same idea for `nbf`: add an `nbf` just inside the leeway, which is not tested today (only `iat`). | | |
| Q5 | minor | `apps/api/tests/test_identity_tokens.py:500-516`; `_jwt.py:128`; `service.py:43` | Criterion 10 and the 3 s / 5 s limits have no test with a server that accepts and never answers. The 503 test uses port 1 (refused at once). The deadline test overrides `VERIFY_DEADLINE_SECONDS` to 0.2, so the shipped 4.0 is never exercised. Mutation run: removing `timeout=JWKS_TIMEOUT_SECONDS` from `_Client(...)` passes all tests; so does `VERIFY_DEADLINE_SECONDS = 400.0`. A stalled Auth would hang the request for up to 400 s and no test notices. | A JWKS host that completes the TCP handshake and sends nothing. I checked the code with such a server: it gives 503 after 3.01 s today, so the behaviour is right, it is just unprotected. | |
| | | | **Fix:** one unit test with a `socket`/`http.server` listener that sleeps 8 s: real `JwksKeySource`, real `VERIFY_DEADLINE_SECONDS`, assert 503 `auth_unavailable` and elapsed `< 5`. It takes about 3 s; mark it so it is not repeated, or lower `JWKS_TIMEOUT_SECONDS` via monkeypatch to 0.3 s and assert the thread ends (this also pins that the timeout reaches the client). | | |
| Q6 | minor | `apps/api/tests/test_identity_tokens.py:500-565` (gaps the builder admitted, one wrongly described) | Three key-source cases are untested: (a) a malformed or non-object JWKS body: I probed it, and `200` with `<html>` gives an unhandled `JSONDecodeError` (500 at the route), `[]` gives 401. The reviewer's C1 covers the code; the test should come with its fix. (b) The build log says an empty key set "gives 401". It actually gives `KeysUnavailable` (503): `{"keys":[]}` and `{}` both do; only a non-object body gives 401. The log's description is wrong, and no test pins either answer. (c) Auth down **after** a successful fetch: a known `kid` should still verify from the cache within its lifetime. A refetch after a cooldown has passed (the rotation path) is not exercised: nothing checks that the cooldown ever ends. | (a) JWKS URL answers 200 with HTML. (c) Succeed once, then make the fetch raise: no test says what happens next. | |
| | | | **Fix:** parametrized key-source test for the bad bodies (with C1's fix: 503 and one fetch per 5 s); a test that fetches once, fails after, and still verifies a known `kid`; a rotation test that monkeypatches `time.monotonic` forward 31 s and shows a new `kid` is then found with exactly one more fetch. | | |
| Q7 | minor | `tests/integration/test_identity.py:253-272` | The start-then-refuse test ends with `me.status_code != 200` plus "the id is not in the body". That also passes on a 401, a 404 or a proxy failure. And nothing shows the proxy itself works: a broken proxy gives the same two 503s. | Proxy that forwards nothing: the test passes for the wrong reason (the mutation evidence in the build log does flip it, but the test alone does not show it). | |
| | | | **Fix:** assert `me.status_code in (500, 503)`; add a control in the same test: a second app with the `aibos_api` login through the same proxy returns `/health` 200. | | |
| Q8 | minor | `tests/integration/conftest.py:257-271`; `tests/integration/test_identity.py` (all tests with `auth_users`) | Clock skew. Leeway is 10 s, and the Docker Desktop VM clock drifts by minutes after the laptop sleeps (a known Docker Desktop issue). The real token's `iat` then lies more than 10 s ahead, and every integration test that uses a real token fails with a bare `401` and no hint. The builder saw 0.25 s on one machine only. | Suspend the laptop, resume, run `make verify`: `assert 401 == 200` in `test_identity_me_returns_the_database_view_of_a_real_user` and in the 20-request concurrency test. | |
| | | | **Fix:** in `sign_up`, compare the token's `iat` to `time.time()` and fail with a clear message ("Docker clock is N s off the host; restart Docker Desktop") when the gap exceeds the leeway. Do not widen the leeway. | | |
| Q9 | minor | `apps/api/tests/test_identity_tokens.py:259-273`; `tests/integration/test_identity.py:86-103` | Smaller gaps. (1) The HS256 case uses an invented secret, not the stack's real `ANON_KEY`/`JWT_SECRET` token that the brief names; both are refused for the same reason, so only a note. (2) Header cases miss lower-case `bearer abc.def.ghi` with a valid token, two `Authorization` headers, and a token with leading/trailing whitespace; pin whatever the behaviour is. (3) `test_identity_the_app_refuses_to_start_on_a_bypassrls_login` checks the message only, not `excinfo.value.__cause__`/`__context__` for the URL or password. (4) No test for `BadClaims` (a validly signed token whose `app_metadata` is over 8 KB gives 401): mutating `except ValidationError` to something else keeps everything green. | Mutation: `except ValidationError:` -> `except ZeroDivisionError:` in `get_current_user`; 69 passed. | |
| | | | **Fix:** (4) is the one worth adding: mint with `app_metadata={"x": "y" * 9000}`, assert 401 plus the logged reason `BadClaims`. The rest are one-line cases. | | |

Not a finding: the superuser branch has no integration test (`postgres` here cannot make a
superuser), covered by the fixed-rows decision test; "wrong business" has no table until T008.

Verdict: changes needed (Q1, Q2).

### Security — `security-reviewer`

Reviewed `git diff fed55de..9da7ee3` against ADR-017, `docs/references/rls-from-fastapi.md`,
overview §6 and the brief, and read PyJWT 2.15.1's installed `jwks_client.py`. What I ran:

- The unit files `test_identity_tokens`, `test_user_routes`, `test_db` and `test_settings`
  (125 passed), and `tests/integration/test_identity.py` on the local stack (13 passed).
- `grep -rnE "SUPABASE_SECRET_KEY|secret_key|SERVICE_ROLE" apps/api/src` prints nothing.
- Probes in the session scratchpad: a header with 6 100 levels of nested JSON in a 16 KiB
  token gives `DecodeError` and a 401, not a 500. `/v1/me` against a local JWKS server that
  serves bad bodies (the same result as C1: 20 fetches for 20 requests). A JWKS server that
  answers slowly (S1).

**Checked and sound:**

- **Algorithm.** `ES256` is pinned twice: on the header before any key lookup, and in
  `jwt.decode(algorithms=[...])`. HS256 is refused even when signed with the verifying key's
  bytes; `alg: none` is refused.
- **Key choice.** `kid` is required and at most 128 characters. Keys are chosen by `kid` alone;
  `jku`, `x5u` and `jwk` in the header are ignored.
- **Claims.** `require` covers `exp`, `iat`, `sub`, `aud` and `iss`. `strict_aud` refuses a list
  `aud`. `iss` must match exactly. The leeway is 10 s. The 16 KiB cap and the shape check run
  before any parse.
- **JWKS fetch.** The URL comes from settings only. PyJWT 2.15.1 follows no redirect
  (`_NoRedirectHandler`) and accepts only http(s). Nothing is fetched at startup.
- **Claims sent to the database.** `user_metadata` never reaches `request.jwt.claims`. `sub` and
  `role` are always overwritten (`_auth_context.py:53`).
- **Error answers and logs.** 401 and 503 each use one fixed message. Logs carry only exception
  class names.
- **User routes.** `UserContext` has one construction site.
- **Role guard.** It runs on every new connection of the SQLAlchemy engine and fails closed. If
  the role row is missing, the check refuses. A database error inside the check fails that
  connection. `UnsafeDatabaseRole` maps to 503 on `/health` and to a 500 with no data on
  `/v1/me`. Its message names the role only.
- **`pg_has_role(..., 'SET')`.** This is the right test: role attributes are never inherited, so
  only a `SET`-reachable superuser or BYPASSRLS role matters.
- **Service-role key.** No user path holds it.

| # | Severity | Where | Attack or failure | Fix | Status |
|---|---|---|---|---|---|
| S1 | minor | `apps/api/src/aibos_api/modules/identity/_jwt.py:132-134` (through PyJWT `jwks_client.py:277-298`), `:128` | **One forged-`kid` request blocks every user while Auth is slow.** PyJWT's `get_signing_key` holds `_client_lock` for the whole forced refetch. Every other lookup waits behind it, even one for the known `kid` whose key is already cached. `timeout=3` is per socket operation, not a total, so a JWKS response that trickles in keeps the lock held well past 3 s. **Attack:** while Auth is degraded (slow, not refusing connections; its public sign-up and sign-in endpoints can be loaded by anyone), send one token with a random `kid` every 30 s. Every real user then gets 503 at the 4 s deadline, though their key is cached and valid. Threads already started cannot be cancelled by `wait_for`, so they pile up in the default executor (`min(32, cpu+4)`). **Proof:** a local JWKS server serves the first fetch normally, then sends one byte every 2 s. With the cooldown elapsed, a forged-`kid` lookup started first, then a cached `good`-kid lookup: `forged done KeysUnavailable at 12.0s` / `cached legit key lookup returned at 12.0s`. | Serve known `kid`s without waiting on a fetch: keep our own `kid -> key` dict, read it with no lock or a short one, and swap it in whole after a fetch. Do the refetch single-flight, outside the lookup path. A request for an unknown `kid` that finds a fetch in flight gets `UnknownKeyId` (401) or 503 at once, never a wait. Bound the fetch by a total wall-clock deadline (for example `httpx` with `timeout` and a total limit, or a monotonic check while reading) and a response size cap (for example 64 KiB; `json.load` reads an unbounded body). Test: a fake fetch that sleeps 10 s under a forced refetch, while a known-`kid` request on another thread returns within 100 ms. Fold this into the C1 fix, since both rewrite `_Client` and `JwksKeySource`. |  fixed in b5b0c25 (orchestrator checked: known `kid`s served from our own copy with no lock; single-flight refetch, `wait=False` while keys are fresh; 3 s total deadline, 64 KiB cap) |
| S2 | minor | (agrees with C1) `_jwt.py:97-110`, `:132-138` | Security view of C1: with Auth answering 200 with a bad body, the fetch bound in criteria 9 and 10 is gone (20 fetches for 20 requests, reproduced). The 401 for `[]` is the "sign everyone out because Auth broke" outcome. Not attacker-triggerable while the endpoint is trusted, so not a blocker. | As C1. Also make sure the catch-all keeps the redacted form: `raise jwt.PyJWKClientConnectionError(...) from None` with no URL or body text, because PyJWT's own message embeds the URL and the error. |  fixed in b5b0c25 (orchestrator checked: `raise KeysUnavailable from None`, only the exception class is logged) |
| S3 | minor | (agrees with C5) `apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py:218` | The worker's pool, used by `apps/workers/src/aibos_workers/worker.py`, logs in with the same `DATABASE_URL` and skips the bypass-role check. T019 makes that worker runnable and gives it business-scoped sessions (`BusinessScope`), so a BYPASSRLS URL would then serve tenant work across businesses unchecked. | Besides C5's README change: add to T019's brief that the worker runs the same decision (`_ROLE_QUERY` and `bypass_refusal`) on each new pool connection (`psycopg_pool` `configure=` callback) and at startup, with the same two integration tests. | |
| S4 | minor | `apps/api/tests/test_user_routes.py:29-47` | Criterion 15's walk checks only the dependency tree. A route that takes `UserSessionDep` but, in its body, opens `session_scope(request.app.state.session_factory)` or uses `request.app.state.engine` gets a context-free session. The walk passes it, so the "only path" rule is not enforced. With today's grants that session gets "permission denied" on tenant tables (ADR-017), so this does not bypass RLS. It does bypass the rule, and it would read any table later granted to `aibos_api`. | Add a source scan next to `test_user_routes_the_api_source_names_no_supabase_secret`: `session_scope(`, `session_factory` and `app.state.engine` may appear only in `core/db.py`, `core/health.py`, `app.py` and `modules/identity/service.py`. Plant a probe file to show the scan can fail. | |
| S5 | note | `_jwt.py:184` | `payload.get("is_anonymous") not in (None, False)` accepts `0` and `0.0`, because `0 == False` in Python. Not exploitable: the claim is signed, and Auth emits a boolean. | `if payload.get("is_anonymous", False) is not False: raise TokenInvalid("AnonymousUser")`. | |
| S6 | note | `_jwt.py:44-57` (`email`, `phone` in the allowlist) | **For T008 and T009:** local confirmations are off (Open question 6), so anyone can sign up as any email address, and `auth.jwt() ->> 'email'` holds it. A T008 invitation or membership policy that matches on the email claim would let an attacker join another business by signing up with the invitee's address. | Add a line to `docs/references/rls-from-fastapi.md` or `.claude/rules/database.md`: never authorize on `auth.jwt() ->> 'email'` or `phone`; match invitations by a server-issued token; authorize by `auth.uid()` only. | |
| S7 | note | `apps/api/src/aibos_api/core/db.py:73-78` | The guard does not cover table ownership. An owner bypasses RLS unless the table has `FORCE ROW LEVEL SECURITY`. That is safe today, because ADR-017 makes `FORCE` the default and `postgres` owns everything. | T009's harness should assert `relforcerowsecurity` on every table with `business_id`, and assert that no table is owned by `aibos_api`, `authenticated` or a role either can switch to. | |

Verdict: changes needed. No blocker or major from security. S1 (fold it into the C1 fix) and S4
should be fixed in this pull request. S3 and S6 go into the T019 and T008 briefs. S5 and S7 are
optional.

---

## Verification — written by `verifier`

Head `8ff3d3b`, branch `task/T007-identity`, worktree `.claude/worktrees/T007-identity`, verified
2026-11-28 on the local stack (`make up` already run; not restarted). Node 24 via `nvm use`
(a shell on Node 20 fails `make doctor`, so run the gate under Node 24).

### 1. `make verify`

```
$ make verify
== doctor == (ok)
== lint ==        All checks passed!
== typecheck ==   Success: no issues found in 53 source files
== imports ==     (import-boundary contracts kept)
== test ==        415 passed, 1 warning in 37.85s   (api/workers); packages/api-contracts 5 passed; packages/ui 7 passed; apps/web 125 passed
== secrets ==     no leaks found (51 commits scanned)
== integration == mypy: Success: no issues found in 5 source files
                  127 passed, 1 skipped, 1 warning in 12.73s
== tenant isolation ==  SKIP tenant isolation - not implemented yet, delivered by T009   (SKIP, not a pass)
== contract-check ==     contract-check: in sync (openapi.json, src/schema.ts)
== LLM replay ==         SKIP LLM replay - not implemented yet, delivered by T104        (SKIP, not a pass)
== build ==       next build ok
RESULT: pass
```

The one integration skip is `test_identity_an_hs256_token_signed_with_the_stacks_real_jwt_secret_is_refused`
("JWT_SECRET is not in the environment or .env"). I ran that check by hand instead (section 3), so
it is covered, but the automated test never runs in `make verify`.

`git status` and `git diff` were empty after the gate and after the show-it-fails runs below.

### 2. Criteria

| # | Verdict | Evidence |
|---|---|---|
| 1 | PASS | `test_settings.py::test_settings_supabase_url_*` (missing, empty with "make up", 14 bad-value cases never printed, issuer/JWKS derivation with and without trailing slash x4). In the 415-pass unit run. |
| 2 | PASS | `grep -rnE "SUPABASE_SECRET_KEY|secret_key|SERVICE_ROLE" apps/api/src` prints nothing (exit 1). Also `test_user_routes_the_api_source_names_no_supabase_secret`, `test_settings_source_declares_no_secret_key_fields`. |
| 3 | PASS | `test_token_a_valid_token_gives_the_user_id_and_only_allowlisted_claims`, `test_token_the_database_context_never_carries_user_metadata`, `test_token_claims_the_allowlist_has_no_user_editable_claim`. |
| 4 | PASS | `test_token_a_bad_header_shape_is_refused_with_the_fixed_401` (12 cases), `test_token_a_too_long_token_is_refused_before_any_key_lookup`, `test_token_two_authorization_headers_are_refused`, `test_token_the_bearer_scheme_is_case_insensitive_and_a_stray_space_is_trimmed`. Live: no header and `Bearer ` with an empty token gave 401 `unauthenticated` + `www-authenticate: Bearer`. |
| 5 | PASS | `test_token_a_refused_token_is_the_fixed_401_with_its_reason_logged` (38 parametrized cases: none, HS256, ES384/RS256, other key with the known `kid`, unknown/absent `kid`), `test_token_a_hs256_token_is_refused_even_when_signed_with_the_verifying_key_bytes`. Live (section 3): HS256 signed with the stack's real JWT secret, two variants, both 401 `WrongAlgorithm`. |
| 6 | PASS | Same 38-case test (exp/nbf/iat, missing claims, aud, iss variants, role, is_anonymous, sub, edited payload) and `test_token_the_leeway_boundary_on_exp_iat_and_nbf` (inside leeway accepted, beyond refused). Live: payload with `sub` swapped, signature kept, gave 401 `InvalidSignatureError`. Note: leeway is 10 s (brief said small, builder documented it). |
| 7 | PASS | `test_token_every_refusal_is_a_401_while_the_database_is_unreachable`: every case in 4-6 is 401 on an unreachable database. |
| 8 | PASS | `test_token_a_slow_key_fetch_does_not_hold_up_another_request`, `test_token_a_key_check_that_outlasts_the_deadline_is_a_503`, `test_keys_a_server_that_never_answers_gives_503_within_the_timeout_and_is_dropped`. Live: with the JWKS server sleeping 12 s, a forged `kid` got 503 after 2.0 s while three known-`kid` requests in the same window got 200 in 4-6 ms. |
| 9 | PASS | Show-it-fails done by me: `REFETCH_COOLDOWN_SECONDS = 30.0` set to `0.0` in `_jwt.py` gave `3 failed, 24 passed`: `test_keys_unknown_kids_make_no_refetch_inside_the_cooldown` (`assert 51 <= 2 ... .calls`), `test_keys_the_cooldown_is_at_least_30_seconds` (`assert 0.0 >= 30`), `test_keys_a_rotated_key_is_found_after_the_cooldown_with_one_more_fetch` (`DID NOT RAISE TokenInvalid`). File restored with `git checkout`, `git diff` empty. Cooldown is the code's own (PyJWT client was replaced in the fix pass). |
| 10 | PASS | `test_token_keys_that_cannot_be_fetched_give_503_within_5_seconds`, `test_keys_a_bad_fetch_gives_503_at_the_route_never_401_or_500` (3), `test_keys_after_their_lifetime_with_auth_down_nothing_can_be_said`. Live: API started against a JWKS URL that answers HTML: app started, `/health` 200, `/v1/me` 503 `auth_unavailable`. |
| 11 | PASS | `test_token_logs_hold_nothing_of_the_token_on_each_kind_of_failure`, `test_token_logs_hold_nothing_of_the_token_or_the_email_on_success`. Live: the API log of the real run holds 0 matches for the token, its header/payload/signature segments, `eyJ`, `Bearer`, the email or `example.test`; failures log `InvalidSignatureError`, `MalformedToken`, `WrongAlgorithm` only. |
| 12 | PASS | `tests/integration/test_identity.py::test_identity_me_returns_the_database_view_of_a_real_user` (passed), plus `test_token_me_returns_what_the_database_says_not_what_the_token_says` (Q2). Live: real sign-up token, `GET /v1/me` gave `200 {"id":"c7586b3f-...-9d02b1122f8f","email":"t007-verifier-1795881638@example.test"}` and the id equalled the `user.id` from the sign-up response. |
| 13 | PASS | `test_identity_each_user_gets_their_own_id`, `test_identity_a_token_with_another_users_id_put_in_the_payload_is_refused`, `test_identity_concurrent_users_on_a_pool_of_one_each_get_their_own_id` (all passed). |
| 14 | PASS | `test_identity_other_bearer_values_are_refused[publishable-key]` and `[random-string]` passed. Live: the publishable key as bearer gave 401 `MalformedToken`. A forged HS256 "anon-style" token signed with the real stack secret gave 401 `WrongAlgorithm`. The legacy `ANON_KEY` itself could not be read (`supabase status` fails from this worktree because the CLI derives another project id), so the HS256 anon token I minted with the same secret stands in. |
| 15 | PASS | Show-it-fails done by me: `get_me` switched to `SessionDep` (import alias in `router.py`) gave `1 failed, 8 passed`: `test_user_routes_every_route_but_health_is_served_through_the_user_scope` with `Left contains 2 more items, first extra item: 'GET /v1/me: no get_user_session'`. Restored, `git diff` empty. The probe-route tests (`..._walk_fails_on_a_route_with_no_user_dependency`, `..._using_the_plain_session`, `..._two_levels_down`) pass. |
| 16 | PASS | `grep -rn "UserContext(" apps/api/src` shows the class definition (`service.py:60`) and one construction (`service.py:146`). `test_user_routes_user_context_is_built_in_one_place_in_the_source`. |
| 17 | PASS (with a deviation) | After the full gate, after two integration runs started at the same time (both `13 passed, 1 skipped`), and after my live run, `select count(*) from auth.users where email like 't007-%'` is 0 and `pg_roles like 't007\_%'` is 0. Deviation from the brief's wording: the fixture (Q1 fix) deletes only addresses with this run's random tag, and sweeps `t007-%` users only when older than an hour, so two runs do not delete each other's users. Two sign-ups per run. |
| 18 | PASS | `test_identity_the_app_as_aibos_api_starts_and_serves_health` and criterion 12 (`/v1/me` 200). Live: `/health` `{"status":"ok","database":"ok"}`. |
| 19 | PASS | `test_identity_the_app_refuses_to_start_on_a_bypassrls_login`, `test_identity_the_app_refuses_a_login_that_can_set_role_to_a_bypass_role` (throwaway roles via `admin_sql`), `test_role_guard_each_way_to_bypass_rls_is_refused` (4 fixed rows), `test_role_guard_the_app_refuses_to_start_when_the_check_refuses`. Messages checked by those tests for URL/password absence and "make up". |
| 20 | PASS | Show-it-fails done by me: `guard_against_bypass_role(engine)` in `create_engine` replaced by `pass` gave `4 failed, 40 passed, 1 skipped`: `test_role_guard_every_engine_the_app_creates_has_the_connect_check`, `test_identity_the_app_refuses_to_start_on_a_bypassrls_login`, `test_identity_the_app_refuses_a_login_that_can_set_role_to_a_bypass_role`, `test_identity_database_down_at_startup_the_app_starts_then_refuses` (`assert 200 == 503`). Restored, `git diff` empty. Once-per-connection: `test_identity_the_role_check_runs_once_per_connection_not_per_transaction` passed. |
| 21 | PASS | `test_identity_the_role_query_runs_as_aibos_api_and_says_no_bypass` passed (builder's log pastes `('aibos_api', False, False, False)` on Postgres 17.12, which shows `pg_has_role(..., 'SET')` is accepted). I did not re-print the row myself. |
| 22 | PASS | `make contracts` left `git status` empty; `make contract-check`: `in sync`. `openapi.json`: `/v1/me` operationId `get_me`, responses `200, 401, 503, default`, the last three `$ref ErrorEnvelope`, `securitySchemes.HTTPBearer {type http, scheme bearer, bearerFormat JWT}`. `test_openapi.py::test_the_identity_route_declares_its_errors_and_a_bearer_scheme` passed. |
| 23 | PASS (gate) / NOT VERIFIED (CI pending) | `make verify` ends `RESULT: pass` and integration lists the new tests (`test_identity.py`: 13 passed, 1 skipped). CI on the pull request cannot be checked: no PR exists yet. Orchestrator to fill `gh pr checks <N>`. |
| 24 | PASS | README: `SUPABASE_URL` row and paragraph, `/v1/me`, `unauthenticated`, `auth_unavailable`, `UserSessionDep`, startup guard (and its limit: the worker's queue pool is not checked, T019). `docs/references/supabase-local.md:41` records `iss` `http://127.0.0.1:54321/auth/v1`, `alg` ES256, `kid` UUID matching the JWKS, claim names, no `nbf`, 0.25 s skew. `.env.example` line 11-12: "The API reads SUPABASE_URL ...". |

Totals: 23 PASS, 0 FAIL, 1 NOT VERIFIED (23, CI part only).

### 3. Real API run (uvicorn on 127.0.0.1:8010, real local Auth and Postgres as `aibos_api`)

```
sign-up (POST $SUPABASE_URL/auth/v1/signup, publishable key) -> user c7586b3f-5c99-4b17-8942-9d02b1122f8f
GET /v1/me, real token       -> 200 {"id":"c7586b3f-5c99-4b17-8942-9d02b1122f8f","email":"t007-verifier-1795881638@example.test"}
GET /v1/me, payload sub swapped, signature kept
                             -> 401 www-authenticate: Bearer
                                {"error":{"code":"unauthenticated","message":"Authentication is required.","request_id":"..."}}
GET /v1/me, no header                                  -> 401 same body, www-authenticate: Bearer
GET /v1/me, publishable key as bearer                  -> 401 same body, www-authenticate: Bearer
GET /v1/me, HS256 "anon" token signed with the stack's real JWT secret    -> 401 same, www-authenticate: Bearer
GET /v1/me, HS256 copy of the user's claims signed with the real secret   -> 401 same, www-authenticate: Bearer
```

Server log reasons (class names only): `InvalidSignatureError`, `MalformedToken`, `WrongAlgorithm` x3.
The legacy ANON_KEY value could not be read (see criterion 14), so "ANON key" is the HS256 stand-in above.
Cleanup: `delete from auth.users where email like 't007-verifier-%'` removed 1 row; afterwards 0 `t007-%`
users and 0 `t007_%` roles. API process stopped. The API was started against the repo `.env`; the token and
email do not appear anywhere in the log file (counts above, criterion 11).

### 4. Review majors and S1, behaviour as fixed

A scratch JWKS server (outside the repo, scratchpad) on 127.0.0.1:9911, the API started with `SUPABASE_URL` pointed at it:

- C1: the server answers `200 text/html` `<html>oops</html>`. Six requests with an ES256 token: `503 503 503 503 503 503`
  (first 21 ms, the rest about 1 ms), server hit count = 1 (not 6). Body `auth_unavailable`. `/health` stays 200.
- S1: server switched to good keys, known-`kid` token -> 200 (hits 2). After 32 s (cooldown) the server was made to
  sleep 12 s; one forged-`kid` request -> 503 after 2.0 s; three known-`kid` requests started 0.3 s into it -> 200 in
  6 ms, 4 ms, 4 ms (not held up). A second forged `kid` right afterwards -> 503 in 2 ms with no new fetch
  (hits 3 total: html, good, one slow).
- Q1: two `tests/integration/test_identity.py` runs started together: both `13 passed, 1 skipped`, 0 `t007-` users left.
- Q2: `test_token_me_returns_what_the_database_says_not_what_the_token_says` is in the passing unit run.
- Scratch servers stopped; ports 8010, 8011, 9911 free.

### 5. Things the brief did not list

1. An HS256 token signed with the stack's real `JWT_SECRET` (read from the local Auth container env), both an anon-style
   token and a copy of a real user's claims: both 401 `WrongAlgorithm`. This is the check the skipped integration test
   would do.
2. `Authorization: Bearer ` with an empty token and the JWKS endpoint serving HTML then slow (section 4): fixed 401 and
   fixed 503, no 500, no extra fetches.

### Findings for the orchestrator (none block the criteria)

- `make verify` needs Node 24 and pnpm; run it after `nvm use` (a plain shell on Node 20 fails `doctor`).
- The automated HS256-with-real-secret test skips in the gate because `JWT_SECRET` is not in `.env`. Covered by hand here.
- Review section Status column is filled only for C1, Q1, Q2, S1, S2; the build log's fix map shows C2-C6, Q3-Q9, S4, S5 as
  fixed in `b5b0c25`, `85d32bb`, `ca66425`; S3, S6, S7 are for T019, T008, T009 briefs. I did not re-test each minor beyond the gate.
- Criterion 17's literal SQL (`like 't007-%'` delete) differs from what the fixture now does (tag-scoped, see row 17). The
  after-run count is 0 either way.

Definition-of-done lines not met:
- "Pull request merged with green CI ... board row moved to `done`; task file has its Outcome section": not yet, no PR (orchestrator).
- "No open blocker or major finding": no open major in the section (C1, Q1, Q2 fixed and re-checked above). Minor findings
  S3, S6, S7 still need to become board rows or brief lines (orchestrator).
- `security` tag: "wrong business" case has no table until T008/T009 (brief says so). Wrong-user case is verified.
- All other applicable lines (tests for new behaviour, docs updated, nothing outside scope: diff touches only the brief's files plus
  `core/health.py`, `core/openapi.py`, `contracts.py`, `test_openapi.py`, `docs/plan/mvp_dev_plan.md`, `apps/web/README.md`,
  all explained in the build log; no secrets; gitleaks clean) are met.

---

## Outcome — written by the orchestrator

- Merged as: pull request #23, squash-merged by the orchestrator after `origin/main` (#22, docs only) was merged in, with `make verify` on the final head and a green `verify` run on that head (5e64990): https://github.com/giladmeidan/ai_recepcionist/actions/runs/46163297099. Merge commit 24c912a. Branch, worktree and local branch removed.
- Split (owner approved 2026-11-28): web sign-up, sign-in, sign-out, session refresh and account page → T028 (draft criteria W1–W12 in "Proposed split"); password recovery → T029. T008 now depends on T007 and T028.
- Review: one round. 3 majors (C1, Q1, Q2) fixed in the fix pass and checked by the orchestrator against the code; S1 and S2 folded into C1's fix; the minors are mapped to commits in the Build log "Fix pass".
- Follow-up tasks created or extended:
  - T030 (new): database outage on a user route → 503; serving known keys past their lifetime while Auth is down; a test for the clock-skew message (Q8).
  - T019: the worker's queue pool runs the same bypass-role check (S3, C5).
  - T008: never authorize on the email or phone claim (S6).
  - T009: assert `FORCE ROW LEVEL SECURITY` and table owners (S7).
- Not verified in the gate: `test_identity_an_hs256_token_signed_with_the_stacks_real_jwt_secret_is_refused` skips because `make up` does not write `JWT_SECRET`; the verifier ran the same attack by hand (401).
- Docs, rules or skills changed because of what we learned:
  - `.claude/rules/api.md`: user routes take `UserSessionDep` and `AUTH_RESPONSES`, never `SessionDep`; `UserContext` only from a verified token.
  - `docs/plan/mvp_dev_plan.md`: ES256 only, no HS256 fallback; T007 narrowed, T028 and T029 added.
  - `HANDOFF.md`: `supabase status` fails in a worktree (the CLI derives the project id from the folder name).
