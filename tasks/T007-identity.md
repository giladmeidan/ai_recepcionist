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
### Decisions and deviations from the brief
### `make verify` output
### Not done / open questions

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA, UI/UX, Evals, …), each with its own table and
verdict. The orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

---

## Verification — written by `verifier`

Per acceptance criterion: the command or steps, and the actual output.

Definition-of-done lines not met:

---

## Outcome — written by the orchestrator

- Merged as:
- Follow-up tasks created:
- Docs, rules or skills changed because of what we learned:
