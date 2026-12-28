---
id: T013
title: E2E harness (Playwright), `make e2e` in CI
group: phase-0
track:
tags: ui
depends: T008 (done: `POST /v1/businesses`), T012 (done: contracts), T031 (done: sign-up), T046 (done, #68: list and dashboard), T072 (done, #77: create page)
touches:
status: done
lane:
branch: task/T013-e2e-harness
pr: 80
done: 2026-12-02
waits:
spend:
---
# T013 — E2E harness: Playwright, the Phase 0 journey, and the folded-in browser checks

| | |
|---|---|
| Phase | 0 — Foundation (M0) |
| Tags | `ui` |
| Depends on | T008 (done: `POST /v1/businesses`), T012 (done: contracts), T031 (done: sign-up), T046 (done, #68: list and dashboard), T072 (done, #77: create page) |
| Branch | `task/T013-e2e-harness` (cut from `origin/main` 9e35436) |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by `planner`

This row merges five parts. Each part's draft criteria were read in its own task file:

| Part | Source | What it asks |
|---|---|---|
| T013 | dev plan Phase 0; T001 review #7 (`tasks/T001-repo-tooling.md` l. 575, 722); T005 open question 3 | Playwright. One journey: sign up → create business → dashboard in Hebrew RTL. Prettier-check `tests/`. `make e2e` in CI. |
| From T015 | `tasks/T015-web-edge-cases.md` l. 540, 750 (UX note 1) | The language switch shows a visible focus ring on Tab, checked with real key events. |
| From T018 | `tasks/T018-web-followups.md` l. 376, 452 (UX nit 2) | Decide whether the Hebrew not-found page's Tab order is acceptable in RTL: the switch (visually left) comes before Home (visually right). |
| From T024 | `tasks/T024-one-url-one-page.md` l. 513, 640, 783 | `/en//sign-in` → `/en/sign-in`. `/en/sign-in%20` and `/en/sign-in%E2%80%A8` are the localized 404 (`lang` en). `//evil.example` → 308 to `/evil.example`, which ends at the Hebrew 404. |
| From T072 QA-1 | `tasks/T072-create-business-page.md` l. 911, 1062, 1242 | The full create-error round trip in a real browser. The API answers 503, and the name, the chosen time zone and the chosen category are all kept. |

### Goal

`make e2e` runs a Playwright suite in a real Chromium against a real API, a real web build and the
local Supabase stack. The suite proves the Phase 0 journey works (sign up → create a business → see its
dashboard in Hebrew, right-to-left) and pins the four folded-in browser behaviours. CI runs it on every
pull request inside the required `verify` job. This is the last open piece of the Phase 0 exit
criterion: "On a clean clone: `make up`, `make verify` and `make e2e` all pass, locally and in CI."
It also covers the second exit criterion: "the owner signs up, creates a business and sees the dashboard
in Hebrew, right-to-left".

### Decisions this brief takes (with the simpler or rejected option named)

1. **`make e2e` is its own target, not a stage of `make verify`. CI runs it as a step of the same
   `verify` job, after `make verify`.**
   - *Why:*
     - `make verify` already takes about 7.5 min in CI (run 46726126513: the `make verify` step ran
       19:26:33–19:34:03), over the "about five minutes" target in `testing.md`. A browser stage would
       add a build, four servers and a browser on every laptop run, including API-only tasks.
     - The documents already separate the two. The exit criterion lists `make verify` and `make e2e`
       side by side. `testing.md` puts `make e2e` under "Other targets". `.claude/skills/verify/SKILL.md`
       says "`make verify` does not run browser tests … Use `make e2e` for a `ui` task". The phase-demo
       skill runs both.
     - Branch protection requires the `verify` check (the job). A step inside that job is therefore
       just as binding on merge as a verify stage.
   - *Rejected:*
     - e2e as stage 11 of `scripts/verify.sh` (one gate, but slower for every task, and every laptop
       verify would need Chromium and four free ports).
     - A separate CI job (it would need its own stack start, about 1 min more, and a second required
       check).
   - `scripts/verify.sh` is **not** changed. It has no `e2e` line today, so no `SKIP` disappears.
2. **Servers: Playwright's `webServer` array starts everything. The web app runs as a production build
   (`next start`), not `next dev`.** Four processes, all on `127.0.0.1`:
   - **API:** `uv run --locked --all-packages uvicorn --factory aibos_api.app:create_app`. Ready when
     `/health` answers 200. `/health` answers 503 when the database is down, so a stopped stack fails
     at start-up.
   - **web:** `next start`. `API_BASE_URL` points at that API.
   - **503 stub:** a ~20-line Node HTTP server. It answers `/v1/*` with 503 and the contract's
     `ErrorEnvelope` shape, and anything else with 200 (readiness).
   - **web-api-down:** a second `next start` of the same build, with `API_BASE_URL` pointing at the
     stub.
   - *Why `next start`:*
     - Two instances of one build can run side by side. Two `next dev` servers in one app directory
       are not something to rely on.
     - It is what users get.
     - T015 found that some behaviour differs between dev and start (the switch keeps the query after
       hydration under `next start`).
   - *Cost:* `make e2e` first runs `make build`, so it never tests a stale build. In CI that is a
     second build after `make verify`'s. Measure it and record it; do not optimise it in this task.
   - *Rejected:*
     - Expecting servers already running (stale code, and port guessing).
     - A hand-rolled `globalSetup` that spawns processes (it reimplements `webServer`: readiness,
       process-group kill, logs).
3. **The 503 for the round trip comes from the stub server, not from interception.** The create call
   is a server action. `apps/web/src/business/actions.ts` calls `createBusiness`
   (`apps/web/src/api/businesses.ts`) on the Next server, so `page.route()` never sees it. The web
   reads `API_BASE_URL` from the process environment first: `loadRootEnv` in `next.config.ts` never
   overrides a variable that is already set. A server started with `API_BASE_URL=<stub>` therefore
   gets a real HTTP 503. `createBusiness` maps 503 to `unavailable`, and the action shows
   `CreateBusiness.errorUnavailable` with the submitted values echoed back. The create page itself
   calls no API (only `requireUser`, which is Supabase), so the form renders normally on that server.
   *Rejected:* pointing `API_BASE_URL` at a closed port. That exercises the "no answer" branch, not the
   503 branch the row names.
4. **Sign-up needs no mail.** `supabase/config.jsonc` has `auth.email.enable_confirmations: false`
   (read only, it is T029's file), so `signUpAction` gets a session at once and redirects to `next`
   (default `/businesses`). Mailpit (54324) is not used. `?next=/businesses/new` passes `safeNextPath`.
   The round-trip test uses it to land straight on the create page.
5. **Ports:**
   - `make e2e` picks four free loopback ports with a tiny Node helper and passes them to Playwright
     as `E2E_API_PORT`, `E2E_WEB_PORT`, `E2E_STUB_PORT` and `E2E_WEB_DOWN_PORT`. A variable already
     set wins.
   - When the config is run directly, it falls back to fixed defaults away from `make start`'s 3000
     and 8010 (for example 3100, 3101, 8110, 8111).
   - Every `webServer` entry has `reuseExistingServer: false`. The docs say it "will throw if an
     existing process is listening", so a clash fails loudly and the suite never tests somebody
     else's server.
   - The web servers get `API_BASE_URL` explicitly. Otherwise the root `.env`'s `127.0.0.1:8010`
     could silently send the test to another worktree's `make start` API.
   - *Rejected:* fixed ports only. Simpler, but two worktrees running `make e2e` at once would collide.
6. **Users and cleanup follow `tests/integration/conftest.py` (`auth_users`, `run_admin_sql`).**
   - Every user the suite makes is `e2e-<name>-<run>@example.com`. `<run>` is a random hex tag made in
     `globalSetup` and passed to the tests through `process.env`, as Playwright documents.
   - `globalTeardown` runs `docker exec -i supabase_db_<project_id> psql -U postgres` (the `project_id`
     is read from `supabase/config.jsonc`). It first deletes
     `public.businesses where created_by in (…this run's users…)`, because `businesses.created_by`
     has no foreign key, so deleting a user would leave the business behind. Then it deletes this
     run's `auth.users`. `business_members`, `audit_events` and `llm_calls` cascade. Finally it
     asserts that zero rows are left.
   - `globalSetup` sweeps `e2e-%` users and their businesses older than one hour (killed runs).
   - No service-role or secret key is used anywhere. SQL is built only from the hex tag.
   - The suite makes **two** sign-ups per run. Local Auth allows 30 sign-ups and sign-ins per 5 min
     per IP (`auth.rate_limit.sign_in_sign_ups`), shared with the integration tests and other
     worktrees.
7. **Copy is read from the catalogues, never typed into a test.** A small helper loads
   `apps/web/messages/he.json` and `en.json` (read only) and returns a string by key, filling `{x}`.
   For rich-text keys (`Dashboard.title` has `<name></name>`) the helper substitutes the value and
   drops the tags. Business names and emails are test data, not copy.
8. **T018 Tab order: acceptable, and pinned by a test.** This is a recommendation for the panel and
   the orchestrator, not the owner (see Open questions 1).
   - On the Hebrew 404 the DOM order is the header (product name, which is not focusable, then the
     language switch at the header's end, which is the left in RTL), then `main` (Home, at the start,
     which is the right).
   - Focus therefore follows the reading order of an RTL page: the header row from right to left,
     then the next row from the right. That is the same order as every other page and the mirror of
     the English page, which T024's ux-reviewer called "sensible".
   - WCAG 2.4.3 asks for an order that preserves meaning. Changing it would mean a header that tabs
     differently on one page only.
   - The test records the decision. If the panel or the owner decides otherwise, that is an
     `apps/web` follow-up row; T013 cannot edit `apps/web`.
9. **Browser:**
   - Chromium only, headless, `@playwright/test` pinned exactly (latest on npm is 1.65.2, read
     2026-12-02), as a devDependency of the **root** `package.json`.
   - `tests/e2e` is not a pnpm workspace package. `scripts/check-workspace-scripts.mjs` would then
     demand a `test` script, which `make test` would run as a unit test.
   - `make setup` runs `playwright install chromium`, which installs Chromium and the headless shell.
     *Rejected:* `--only-shell`, which is smaller but breaks `--headed` and `--ui` debugging.
   - CI installs the Linux libraries with `playwright install-deps chromium` in its own step.
   - No browser cache. Playwright's CI page: "Caching browser binaries is not recommended". It also
     matches `github-actions.md`'s "no caches" rule.
   - `workers: 1`, `retries: 0`, `forbidOnly: true`.
   - `list` reporter only. The HTML reporter writes `playwright-report/` full of JS that `eslint .`
     would then lint, because ESLint's flat config does not read `.gitignore`.
   - Traces `retain-on-failure` under `tests/e2e/test-results/`, which `.gitignore` already ignores.
   - No CI artifact upload (no new action, and the "no artifacts" rule).

### In scope

1. **Harness** (`tests/e2e/`):
   - `playwright.config.ts`: the four `webServer` entries from Decision 2, `cwd` the repo root,
     start-up timeout about 120 s, `gracefulShutdown` SIGTERM. Ports and `baseURL`
     (`http://127.0.0.1:<E2E_WEB_PORT>`) come from the environment, as in Decision 5.
   - `tsconfig.json`: extends `../../tsconfig.base.json` and adds the `DOM` lib for
     `page.evaluate`.
   - Support modules: catalogue helper, sign-up helper, admin SQL with setup and teardown, the 503
     stub, and the free-port helper.
   - Four spec files, named `*.spec.ts` so vitest never picks them up.
   - Delete `tests/e2e/.gitkeep`.
2. **`Makefile`:**
   - `e2e` replaces the "not implemented" recipe. In order it:
     - checks that the stack is up (`sh scripts/stack.sh status`, quiet) and, if not, fails with a
       line naming `make up`;
     - checks that Playwright's Chromium is installed and, if not, fails with a line naming
       `make setup`;
     - runs `$(MAKE) build`;
     - picks the free ports;
     - runs `$(PNPM) exec playwright test -c tests/e2e/playwright.config.ts $(E2E_ARGS)`.
     `E2E_ARGS` lets you run one test, for example `make e2e E2E_ARGS='-g journey'`.
   - Update the `e2e` help text.
   - `setup`: add `$(PNPM) exec playwright install chromium`.
   - `typecheck`: add `$(PNPM) exec tsc -p tests/e2e`.
3. **`.prettierignore`:** remove the `tests/` line. `tests/` holds only `.py` and `.gitkeep` files
   today, so the only new prettier targets are the e2e TypeScript files. ESLint already lints
   `tests/`.
4. **`package.json`** (root) and **`pnpm-lock.yaml`:** add `@playwright/test` at an exact version. If
   pnpm 12 asks to approve a build script for a Playwright package, add it to `allowBuilds` in
   `pnpm-workspace.yaml` as `false` (browsers are installed explicitly) and say so in the build log.
5. **`.github/workflows/ci.yml`:** two steps, both `if: steps.changes.outputs.docs_only != 'true'`:
   - "Install Playwright's Linux libraries", after `make setup`;
   - `make e2e`, after `make verify`.
   No new `uses:`, no cache, no artifact, no secret, no `github.event.*` in `run:`. Update the header
   comment.
6. **The specs.** The acceptance criteria below give every assertion:
   - `journey.spec.ts` (T013);
   - `create-error.spec.ts` (T072 QA-1);
   - `keyboard.spec.ts` (T015 focus ring, T018 Tab order);
   - `urls.spec.ts` (T024).
7. **Docs:**
   - `docs/process/testing.md`:
     - fix line 25 and lines 40–42 (no longer "not implemented");
     - add an "End-to-end (T013)" section covering:
       - what `make e2e` starts, and why it is not a verify stage;
       - ports and `E2E_*_PORT`;
       - the stub;
       - users, prefix and cleanup;
       - how to run one test and open a trace (`pnpm exec playwright show-trace …`);
       - that a task touching `apps/web` or an API route the journey uses runs `make e2e` before
         review;
       - the CI step.
   - New `docs/references/playwright.md`, holding the facts the brief relies on (below), with links
     and today's date, plus its row in `docs/references/README.md`.
   - `docs/references/github-actions.md`: the "Use this when" line (T013 now adds the step) and the
     measured CI times in "Cost".
   - Root `README.md`: the `make e2e` row and the `make setup` row (installs Chromium).
   - `CLAUDE.md` line 93: `make e2e` is built.

### Out of scope

- Any change under `apps/web`, `apps/api`, `packages/` or `supabase/`, including test ids. T029 owns
  `apps/web` and `supabase/config.jsonc` in this batch. All selectors are roles, labels, names and
  `lang`/`dir`/`hreflang` attributes.
- `scripts/verify.sh` and `scripts/doctor.sh` (Decision 1).
- `docs/process/definition_of_done.md` and `workflow.md` (the orchestrator's). If the "run `make e2e`
  for web tasks" rule belongs in the definition of done, propose it in the Outcome draft.
- Phone-width and English-journey projects, Firefox and WebKit, screenshot baselines and visual
  regression, accessibility scanners (axe), and a load layer.
- Real-browser checks that other task files addressed to T013 but that are **not on the board row**.
  They are proposed as a follow-up row in the Outcome draft:
  - T046 QA-5: `/businesses/<random uuid>` is a real 404.
  - T072 QA-7: `/businesses/new` signed out is a real 307.
  - T072 QA-4: the double click creates one row, and a foreign `Origin` is refused.
- T031 N1 and T038 (the switcher's `?next=`) and T054 (dot segments): T038's row.
- Mail (Mailpit) and password recovery (T029).
- Uploading traces or reports from CI, and caching browsers in CI.
- `make demo` (phase-demo skill) and `make eval` (T108).
- Any real model call. The journey touches no LLM code. CI has no `ANTHROPIC_API_KEY` and must pass.

### Acceptance criteria

Run from the task worktree with the shared stack up. **Never run `make down`.** "Catalogue `X.y`" means
the string read from `apps/web/messages/<locale>.json` by the helper.

**Harness**

1. **The suite runs.** `make e2e`:
   - builds the web app;
   - starts the four servers;
   - prints one line per test (at least 10 tests over the four spec files);
   - prints `N passed`;
   - exits 0 (`echo $?` → `0`).
   The output no longer says "not implemented" and the exit is never 2.
2. **A failing test fails the target.** Temporarily delete `key={state.timeZone}` in
   `apps/web/src/components/create-business-form.tsx`. This is a local mutation only, never committed.
   `make e2e E2E_ARGS='-g "round trip"'` then exits non-zero, and the failure shows the select's value
   as `Asia/Jerusalem` instead of `Europe/London`. Restore the line and the same command passes.
   `git status --short apps/web` is empty afterwards. This is T072 QA-1's missing guard, shown to bite.
3. **No leftovers, pass or fail.**
   - After AC 1's run and after AC 2's failing run, `lsof -nP -iTCP:<each of the four ports> -sTCP:LISTEN`
     prints nothing.
   - `docker exec -i supabase_db_ai_recepcionist psql -U postgres -At -c "select count(*) from auth.users where email like 'e2e-%'"`
     prints `0`, unless another worktree's run is live at that moment; in that case show the count
     for this run's tag.
   - The same holds for `public.businesses` whose `created_by` is an `e2e-` user.
   - The teardown's own zero-count assertion is visible in the output.
   - Running `make e2e` twice in a row passes both times.
4. **Port clash fails loudly.** Hold a port, for example `python3 -m http.server 3199 --bind 127.0.0.1 &`,
   then run `E2E_WEB_PORT=3199 make e2e`. It exits non-zero with Playwright's "already used" error and
   runs no test against that server. Stop the holder afterwards.
5. **Missing browser names the fix.** `PLAYWRIGHT_BROWSERS_PATH=$(mktemp -d) make e2e` exits non-zero
   with a line that names `make setup`. `make setup` installs Chromium, and a second `make setup` does
   not download it again (output shown).
6. **Lint, format and types cover `tests/e2e`.**
   - `.prettierignore` no longer lists `tests/`.
   - Mis-indent one line of a spec: `make lint` fails at prettier naming the file. Restore it.
   - Add `const n: number = "x";` to a spec: `make typecheck` fails naming the file. Restore it.
   - No copy is typed into a test: `grep -rnP '\p{Hebrew}' tests/e2e` matches only test-data names
     (business names), each commented as test data.
7. **`make verify` passes and is unchanged.** `make verify` ends `RESULT: pass` with no `SKIP` line.
   `git diff origin/main -- scripts/verify.sh` is empty.
8. **CI.** The pull request's `verify` job runs the "Install Playwright's Linux libraries" and
   `make e2e` steps and is green. The `make e2e` step log shows the test list and `passed`. The run URL
   and the step durations (setup, OS libraries, verify, e2e) go in the task file. The workflow diff
   adds no `uses:`, `cache`, `secrets.` or `upload-artifact`. A docs-only pull request still skips
   both steps (reasoned from the `if:` lines; no extra run needed).

**The journey (T013)** — `journey.spec.ts`, Hebrew, desktop 1280 × 720

9. **Sign up → create → dashboard.**
   - **Home and sign-up.** Open `/`: `html` has `lang="he"` and `dir="rtl"`. Click the link named
     catalogue `Home.signUp`; the URL is `/sign-up`. Fill the fields labelled `SignIn.email` and
     `SignIn.password` with a fresh `e2e-journey-<run>@example.com` and a random password of at least
     8 characters, then press the button named `SignUp.submit`.
   - **The list.** The URL becomes `/businesses` with no locale prefix. The `h1` is `Businesses.title`,
     the empty-state text `Businesses.empty` is visible, and a link named `Businesses.createCta` is
     present. Click it.
   - **The create page.** On `/businesses/new` the `h1` is `CreateBusiness.title`, and the select
     labelled `CreateBusiness.timeZoneLabel` has the value `Asia/Jerusalem`. Fill the field labelled
     `CreateBusiness.nameLabel` with a Hebrew test name carrying the run tag, check the radio labelled
     `Categories.hair_salon`, then press the button named `CreateBusiness.submit`.
   - **The dashboard.** The URL matches `/businesses/<uuid>` with no locale prefix, and
     `page.reload()` answers 200.
     - `html` has `lang="he"` and `dir="rtl"`, and `main` has computed `direction: rtl`.
     - The `h1` text equals `Dashboard.title` with the name filled in.
     - The page shows `Asia/Jerusalem`, `Categories.hair_salon` and `Businesses.roleOwner`.
   - **Unhappy path inside the journey.** Before the valid submit, press `CreateBusiness.submit` with
     the name empty. The URL stays `/businesses/new` and `CreateBusiness.errorNameRequired` is
     visible. This is the empty-input case, and it is server-checked: the form is `noValidate`.

**The create-error round trip (from T072 QA-1)** — `create-error.spec.ts`, on the web-api-down server

10. **API 503 keeps everything.**
    - **Setup.** Open `<web-api-down>/sign-up?next=/businesses/new` and sign up a fresh
      `e2e-roundtrip-<run>@example.com`. The page lands on `/businesses/new`.
    - **The submit.** Type a test name. Choose `Europe/London` in the time-zone select, which is not
      the preselected zone, and check `Categories.nail_studio`, which is not the first category.
      Press submit.
    - **The result.** An element with `role="alert"` shows `CreateBusiness.errorUnavailable`, and the
      URL is still `/businesses/new`.
      - The name field's value equals the typed name.
      - The select's value is `Europe/London`.
      - The `nail_studio` radio is checked and the other four are not.
    - **Wrong business or user.** No business exists for this user afterwards (the stub took the
      call). Check with the teardown's SQL before deletion, or with a count in the test through the
      admin helper.

**Keyboard (from T015 and T018)** — `keyboard.spec.ts`

11. **The focus ring on the language switch (T015).**
    - **Which pages.** On `/` and on `/en?x=1`, press `Tab` (real key events via `page.keyboard`)
      until the link with `hreflang` set to the other locale has focus, at most 5 presses.
    - **The checks.** It is focused and matches `:focus-visible`. Its computed `outline-style` is
      `solid`, `outline-width` is `2px` and `outline-offset` is `2px`. Its `outline-color` equals the
      computed colour of the `--ring` token, resolved in the page rather than written in the test.
    - **The hostile case.** A mouse click on the switch does not count as keyboard focus. Do not
      assert it; it is browser policy.
12. **The Tab order on the Hebrew 404 (T018).** Open `/e2e-missing-<run>`. The response is 404, with
    `lang="he"` and `dir="rtl"`.
    - The first `Tab` focuses the link named `LocaleSwitch.names.en`.
    - The second focuses the link named `NotFound.home`.
    - The switch's bounding box is to the left of Home's (`x` smaller), which records the RTL layout
      the decision is about.
    - A comment in the test cites Decision 8 and this task file.

**URLs (from T024)** — `urls.spec.ts`

For the redirect checks, use Playwright's `request` with `maxRedirects: 0` on full URLs
(`http://127.0.0.1:<port>` + raw path; **never** a bare `//evil.example`, which a browser or `new URL`
reads as another host). For the final page, use `page.goto`. The build log shows once, with
`curl --path-as-is`, that the raw paths reach the server unchanged.

13. **`/en//sign-in`.**
    - `request`: status 308, with `location` `/en/sign-in`.
    - Browser: the final URL is `/en/sign-in` with status 200, `lang="en"`, and the `h1` is the
      English `SignIn.title`.
14. **`/en/sign-in%20` and `/en/sign-in%E2%80%A8`.** Each answers 404 (the `goto` response status),
    with `lang="en"`, `dir="ltr"`, the `h1` equal to the English `NotFound.title` and the `<title>`
    equal to `NotFound.pageTitle`.
15. **`//evil.example`.**
    - `request`: status 308, with `location` exactly `/evil.example` (a path that does not start with
      `//` and names no host).
    - Browser: the final URL's origin is the web server's own origin and its path is `/evil.example`.
      The status is 404, with `lang="he"` and `dir="rtl"`, and the `h1` is the Hebrew `NotFound.title`.

**Clean clone and docs**

16. **Clean clone.** In a fresh worktree of the branch head (`git worktree add …`), the commands
    `make setup`, `make up`, `make verify` and `make e2e` all pass. Paste each command's last lines
    and the total time of `make e2e`. `make up` is idempotent on the shared stack.
17. **Scope fence.** `git diff --stat origin/main -- apps packages supabase scripts/verify.sh` is
    empty.
18. **Docs.** `testing.md` describes `make e2e` as built (AC: `grep -n "not implemented" docs/process/testing.md`
    no longer matches `make e2e`). The new `docs/references/playwright.md` exists and is listed in
    `docs/references/README.md`. The `make e2e` rows in `README.md` and `CLAUDE.md` say it works.

### Facts the builder relies on (verified 2026-12-02; copy into `docs/references/playwright.md`)

- `@playwright/test` latest is 1.65.2 (`npm view @playwright/test version`). It needs Node ≥ 20.
- [webServer](https://playwright.dev/docs/test-webserver):
  - An array of servers is supported.
  - `url` is ready on "a 2xx, 3xx, 400, 401, 402, or 403". `port` is deprecated in favour of `url`.
  - `reuseExistingServer: false` "will throw if an existing process is listening on the port or url".
  - The default `timeout` is 60000.
  - `env` defaults to `process.env` plus `PLAYWRIGHT_TEST=1`. `cwd` defaults to the config's
    directory.
  - `stdout` defaults to `ignore` and `stderr` to `pipe`.
  - `gracefulShutdown` is SIGKILL of the process group unless set (for example
    `{ signal: 'SIGTERM', timeout: 500 }`).
- [CI](https://playwright.dev/docs/ci):
  - Use `playwright install --with-deps`.
  - "Caching browser binaries is not recommended", because restoring is as slow as downloading and OS
    dependencies are not cacheable.
  - Use `workers: 1` on CI.
  - Headless is the default.
- [Browsers](https://playwright.dev/docs/browsers):
  - `install chromium`, `install-deps chromium` and `install --with-deps chromium` all exist.
  - Headless uses a separate headless shell; `--only-shell` skips the full Chromium.
  - The cache is `~/Library/Caches/ms-playwright` (macOS) or `~/.cache/ms-playwright` (Linux).
  - `PLAYWRIGHT_BROWSERS_PATH` changes the location.
  - Chromium is about 281 MB on macOS.
- [Global setup](https://playwright.dev/docs/test-global-setup-teardown): `globalSetup` may set
  `process.env` values that tests read.
- **Not verified** (the builder confirms each and records it):
  - whether `globalTeardown` runs after failing tests (AC 3 shows it);
  - whether `install-deps` uses `sudo` by itself on the runner;
  - whether two `next start` processes of one build run side by side cleanly;
  - whether `request.get` sends `//evil.example` and `%E2%80%A8` unchanged (AC 13–15 build-log check).

### Files likely touched

- `tests/e2e/playwright.config.ts`, `tests/e2e/tsconfig.json`
- `tests/e2e/support/messages.ts`, `tests/e2e/support/auth.ts`, `tests/e2e/support/admin-sql.ts`,
  `tests/e2e/support/global-setup.ts`, `tests/e2e/support/global-teardown.ts`,
  `tests/e2e/support/api-503-stub.mjs`, `tests/e2e/support/free-ports.mjs`
- `tests/e2e/journey.spec.ts`, `tests/e2e/create-error.spec.ts`, `tests/e2e/keyboard.spec.ts`,
  `tests/e2e/urls.spec.ts`; delete `tests/e2e/.gitkeep`
- `Makefile`, `package.json`, `pnpm-lock.yaml`, `pnpm-workspace.yaml` (only if a build-script entry is
  needed), `.github/workflows/ci.yml`
- `.prettierignore` (one line) — outside the ownership list the orchestrator gave; see Open questions 2
- `docs/process/testing.md`, `docs/references/playwright.md` (new), `docs/references/README.md`,
  `docs/references/github-actions.md`, `README.md`, `CLAUDE.md` (one line) — the last five are
  outside the given list; see Open questions 2
- **Read only:** `apps/web/messages/he.json`, `apps/web/messages/en.json`, `supabase/config.jsonc`

### Size

About 420 to 480 changed lines without the lockfile:
- config and support: about 200;
- four specs: about 180;
- Makefile, CI and package files: about 30;
- docs: about 80.
That is at the top of one session, so the builder stops and reports if it grows. **Fallback split, if
needed:** this row keeps the harness, the journey and the round trip (T013 + T072 QA-1: AC 1–10 and
16–18). A new row takes `keyboard.spec.ts` and `urls.spec.ts` (from T015, T018 and T024: AC 11–15),
depending on T013. Do not split pre-emptively: the folded checks reuse the harness and are small.

### Test plan

- **Layer: end-to-end** (new). Real Chromium, real API, real Supabase Auth and Postgres, and
  production web builds.
  - Specs and their cases are as in AC 9–15.
  - Unhappy paths covered:
    - empty name (AC 9);
    - API 503 (AC 10);
    - the user who could not create gets no business (AC 10);
    - malformed URLs and an off-host spelling (AC 13–15);
    - port clash, missing browser and failing test (AC 2, 4, 5).
  - "Wrong user / wrong business" is the tenant-isolation suite's job and stays there. Here the only
    cross-user fact is that each test's user sees only its own data: the journey's list starts empty
    even though other runs' users exist.
- **Mutation evidence:** AC 2 (the select `key`). Optionally, also break one URL case by hand (for
  example expect `lang="he"` on `/en/sign-in%20`) to show the spec is red, then restore it.
- **Unit, integration, tenant isolation, contract and replay layers:** no change. `make verify` must
  stay green (AC 7).
- **No eval and no real model call.**
- **The `ui` definition-of-done lines:** this task builds no screen. "Works in Hebrew RTL and English,
  phone and desktop, screenshots" is not applicable. The verifier attaches the `make e2e` output
  instead. Optionally, add one Playwright screenshot of the dashboard reached by the journey, saved
  under `tasks/evidence/T013/`. "Keyboard reachable" is what AC 11–12 test.

### Review panel

- `reviewer`: always. It checks scope (no `apps/web`), simplicity (four servers, the stub, the port
  helper) and the Makefile/CI diff.
- `qa-reviewer`: required. The task adds a test layer. It checks that every spec would fail on the
  bug it names (AC 2's mutation, and that the URL specs assert status and `lang` rather than just
  "page loads"), and that cleanup and flakiness are handled (no sleeps, `retries: 0`).
- `ux-reviewer`: required by the `ui` tag. It owns the T018 Tab-order recommendation (Decision 8), the
  focus-ring assertion (AC 11) and the RTL assertions (AC 9, 12, 15), and checks that no copy is
  invented.
- `security-reviewer`: not required by the table, proposed for three reasons:
  - The CI workflow change on a **public** repo that runs fork pull requests (new apt installs, no
    secrets).
  - The test-side `docker exec … psql -U postgres` cleanup path, with SQL built only from a hex tag.
  - `//evil.example` (AC 15) is the only guard of the open-redirect behaviour after a Next upgrade
    (`HANDOFF.md` Known Issues).

### Risks and invariants at stake

- **Invariant 3 (no service-role key on a user path):**
  - The servers under test get only `API_BASE_URL` and the port added to the inherited environment.
  - Never pass `SUPABASE_SECRET_KEY` or `DATABASE_URL` to a web server.
  - Test cleanup uses the existing `docker exec` admin path, never the secret key.
- **Invariant 14 (no hard-coded user-facing strings; `he` and `en` render):** the tests read the
  catalogues and invent no Hebrew.
- **Shared stack:**
  - Never `make down`. Users are prefixed `e2e-` and tagged per run.
  - Cleanup covers both businesses and users.
  - The suite makes two sign-ups per run against the 30-per-5-min IP limit.
  - T029 needs an orchestrator-scheduled stack restart (`supabase/config.jsonc`). Do not run
    `make e2e` during that window. A restart mid-run shows up as a start-up or sign-up failure, not a
    flaky pass.
- **Coupling to parallel `apps/web` work:**
  - T029 adds password recovery (the sign-in page gains a link). The journey uses sign-up, and the
    selectors are roles and catalogue names.
  - T073 (sidebar) may later change the shell around the dashboard and the 404. AC 12's order test
    is the one most likely to need an update then, which is intended: it records a decision.
- **Next 16.4.6 behaviour** (`skipProxyUrlNormalize`, `globalNotFound`, the 308 for `//`): AC 13–15
  become the regression guard that `HANDOFF.md` asks for. The base URL must be `127.0.0.1`, not
  `localhost` (the `next.config.ts` comment).
- **Flakiness:**
  - The server-action forms work before hydration (plain POST) as well as after, so a click before
    hydration is still correct.
  - Use web-first assertions (`toHaveURL`, `toHaveValue`, `toBeChecked`), never fixed sleeps.
- **Stale build:** `make e2e` always runs `make build` first.
- **CI time** grows by roughly a build, a browser download and the suite (estimate 2–3 min). CI is
  free on this public repo. Record the measured numbers.
- **ESLint and test output:** the `list` reporter only. If `playwright-report/` ever appears,
  `eslint .` would lint it.

### Read first

- `CLAUDE.md`; `docs/process/testing.md` (all of "One command", "Evidence format"); `docs/process/workflow.md`
  ("The review panel", "One orchestrator, several task sessions")
- `docs/plan/mvp_dev_plan.md` Phase 0 exit criteria
- `docs/references/github-actions.md` (the no-caches, no-artifacts rules, pinned actions, cost);
  `docs/references/web-i18n-rtl.md` (Playwright lines 32–35, 58, 74; the T024 Gotchas lines)
- The five source task files in the table at the top, at the line numbers given
- `tests/integration/conftest.py` (`run_admin_sql`, `sign_up`, `auth_users`: the patterns to mirror)
- `apps/web/README.md` ("Sign-in, sessions…", "Sign-up (T031)") for `next`, cookies, `API_BASE_URL`
- `apps/web/src/business/actions.ts`, `apps/web/src/api/businesses.ts` (`createBusiness`),
  `apps/web/src/components/create-business-form.tsx`, `apps/web/src/app/global-not-found.tsx`,
  `apps/web/src/components/locale-switch.tsx`, `packages/ui/src/styles/globals.css` (`:focus-visible`)
- `scripts/start.sh` (how the API and web are started today), `scripts/verify.sh`, `Makefile`
- `docs/design/README.md`: no screen is built here. The screens this suite visits are sign-up (no
  design), the businesses list (no design), create business (`docs/design/screens/Onboarding.dc.html`)
  and the dashboard (`docs/design/screens/Overview.dc.html`, of which only the title and details card
  exist). No assertion is about look beyond direction and the focus ring.

### Open questions

None blocks the build. Items 1 to 3 are for the orchestrator. Per `workflow.md`, Tab order is not one
of the owner's items.

1. **T018 Tab order (Decision 8).** **Decided: acceptable as is (the language switch, then Home); orchestrator-chosen under owner delegation, 2026-12-02. No skip-link row now.** Recommended: acceptable as is, pinned by AC 12. The ux-reviewer
   confirms or disputes it in the one review round. If disputed, the orchestrator settles it. A
   change would be an `apps/web` row after T029.
2. **Files outside the ownership list given for this batch:** `.prettierignore` (required by the row's
   "prettier-check `tests/`"), `README.md`, `CLAUDE.md` (one line),
   `docs/references/playwright.md` (new), `docs/references/README.md` and
   `docs/references/github-actions.md`. None is T029's (`apps/web`, `supabase/config.jsonc`). Confirm
   that no other running session edits them.
3. **Real-browser checks addressed to T013 in other task files but not on the board row** (T046 QA-5,
   T072 QA-4 and QA-7). They are out of scope here; the follow-up row is proposed in the Outcome
   draft.

### Owner approval

Not needed:
- The tag is `ui` only. There is no `schema`, `security`, `paid` or `owner` tag and no scope change.
- `@playwright/test` and its Chromium are free downloads that need no account.
- CI minutes are free on this public repo, and the workflow gains no secret.
- No Hebrew copy is added or changed.

Given on: —

---

## Build log — written by `builder`

### What was built

Branch `task/T013-e2e-harness`, three commits on top of the brief (`f88f6b2` harness and specs, `58bad4b`
CI, `0dfdcd3` docs). Nothing under `apps/`, `packages/`, `supabase/` or `scripts/verify.sh` changed
(`git diff --stat origin/main -- apps packages supabase scripts/verify.sh` is empty).

- `tests/e2e/playwright.config.ts`: four `webServer` entries (API with `uvicorn`, a 503 stub, `next start`
  against the API, a second `next start` against the stub), `reuseExistingServer: false`, SIGTERM
  shutdown, `workers: 1`, `retries: 0`, `list` reporter, traces on failure, 1280 x 720 Chromium.
- `tests/e2e/support/`: `ports.ts`, `free-ports.mjs`, `api-503-stub.mjs`, `check-browser.mjs`,
  `messages.ts` (reads the catalogues), `admin-sql.ts` (`docker exec ... psql -U postgres`, run tag,
  cleanup), `global-setup.ts` (run tag, sweep of `e2e-` users older than an hour), `global-teardown.ts`
  (delete this run's businesses and users, assert zero), `auth.ts` (sign-up helper, Hebrew RTL check,
  `chooseCategory`). `tests/e2e/tsconfig.json`.
- Specs (11 tests): `journey.spec.ts` (1), `create-error.spec.ts` (1), `keyboard.spec.ts` (3: focus ring on
  `/` and on `/en?x=1`, Tab order on the Hebrew 404), `urls.spec.ts` (6: request and browser halves of
  `/en//sign-in` and of `//evil.example`, and the two malformed spellings).
- `Makefile`: `e2e` (stack check, Chromium check, `make build`, free ports, Playwright, `E2E_ARGS`),
  `setup` installs Chromium, `typecheck` runs `tsc -p tests/e2e`.
- `.prettierignore`, `package.json`, `pnpm-lock.yaml`, `.github/workflows/ci.yml` (two steps, no new
  `uses:`, cache, secret or artifact).
- Docs: `docs/process/testing.md`, new `docs/references/playwright.md` and its index row,
  `docs/references/github-actions.md`, `README.md`, `CLAUDE.md`.

Size: about 740 inserted lines without the lockfile (tests/e2e about 560 including comments, docs about
190, build files about 40), well over the brief's 480. I did not stop to split, because the work was
already done by the time I counted. The brief's fallback split (move `keyboard.spec.ts` and
`urls.spec.ts` to a new row) is still possible but would now cost a rebase.

### Decisions and deviations from the brief

1. **`@playwright/test` is pinned to 1.65.1, not 1.65.2.** 1.65.2 was published 2026-12-01 17:55 UTC;
   pnpm 12's release-age gate refused it and wrote three `minimumReleaseAgeExclude` entries into
   `pnpm-workspace.yaml`. I discarded that and used 1.65.1 (2026-11-13), which installs with no
   exception and leaves `pnpm-workspace.yaml` unchanged. No `allowBuilds` entry was needed either.
2. **`.prettierignore`: `tests/` was replaced by `apps/api/tests/llm/cassettes/`.** `tests/` as a
   gitignore-style pattern matched every `tests` folder at any depth. Removing it made prettier see two
   recorded model responses (`apps/api/tests/llm/cassettes/structured_output.json` and `tool_use.json`),
   and `prettier --check .` failed on them. Recorded provider data should not be reformatted, so I
   ignored that one directory with a comment and changed neither file. Everything else under any
   `tests/` folder (68 `.py`, 4 `.json`, `.gitkeep`) is either not a prettier file type or passes;
   `prettier --check .` ends `All matched files use Prettier code style!`.
3. **`tests/e2e/support/check-browser.mjs` (new, not in the brief's file list).** A 6-line script the
   Makefile calls to test whether Chromium is installed; it keeps the Makefile free of an inline
   `node -e` with quoting.
4. **`support/ports.ts` (new, not in the brief's file list)** holds the four ports and URLs, shared by
   the config and the specs, so the fallback defaults (8110, 3100, 8111, 3101) live in one place.
5. **The category toggle is clicked, not `check()`ed.** The radios are `sr-only`; `locator.check()` hung
   until the test timeout (found by the first run, shown by the trace). `chooseCategory` clicks the
   toggle's text and asserts `toBeChecked()` on the radio. No `apps/web` change was needed.
6. **The `urls` spec has six tests, not four.** The request half and the browser half of `/en//sign-in`
   and of `//evil.example` are separate tests, so a failure names which half broke, and the suite
   reaches 11 tests (AC 1 asks for at least 10).
7. **`.mjs` helpers import `process` and `console`** from `node:process` and `node:console`: ESLint's
   flat config declares no Node globals for `.mjs`, and I did not touch `eslint.config.mjs`.
8. **The CI log and timings (AC 8) are not available yet.** They come from the pull request's own run.
   `docs/references/github-actions.md` says so; the numbers still have to be filled in.
9. **AC 16 (clean-clone worktree) was not run.** The orchestrator's list for this session did not include
   it, and it needs a second `make verify` (about 7 minutes) and a fresh browser download. It is for the
   verifier.

**"Not verified" facts, each confirmed:**

- *`globalTeardown` after failing tests:* yes. The AC 2 mutation run failed its test and still printed
  `e2e cleanup: run 02ccbd9a: 0 users and 0 businesses left`. It does not run when a `webServer` fails
  to start (the port-clash run printed no cleanup line; no user was made).
- *`install-deps` and `sudo`:* from the installed source (`playwright-core` 1.65.1
  `lib/coreBundle.js` lines 33913 and 34038-34040), when the user is not root and `sudo` exists it runs
  the apt commands as `sudo -- sh -c ...`. Not yet run on a real runner; the CI run is the proof.
- *Two `next start` processes of one build side by side:* yes, on two ports, in every run. The stub
  server's 503 shows in the log as `[web] POST /v1/businesses failed: status=503 ... request_id=stub`.
- *`request.get` sends `//evil.example` and `%E2%80%A8` unchanged:* yes. Each spec asserts
  `response.url()` equals the URL it asked for. `curl --path-as-is` against a `next start` of the same
  build gave:

```
== /en//sign-in           HTTP/1.1 308 Permanent Redirect   location: /en/sign-in
== //evil.example         HTTP/1.1 308 Permanent Redirect   location: /evil.example
== /en/sign-in%E2%80%A8   HTTP/1.1 404 Not Found
== /en/sign-in%20         HTTP/1.1 404 Not Found
```

**Evidence for each acceptance criterion I ran** (all from this worktree, shared stack, never `make down`):

- **AC 1.** `make e2e` after the `next build` output and the `[WebServer]` lines:

```
Running 11 tests using 1 worker
  ✓   1 [chromium] › tests/e2e/create-error.spec.ts:10:1 › create error round trip: the API answers 503 and the form keeps everything (1.1s)
  ✓   2 [chromium] › tests/e2e/journey.spec.ts:8:1 › journey: sign up, create a business, see the dashboard in Hebrew RTL (1.2s)
  ✓   3 [chromium] › tests/e2e/keyboard.spec.ts:21:3 › keyboard: the language switch shows a focus ring on Tab (/) (129ms)
  ✓   4 [chromium] › tests/e2e/keyboard.spec.ts:21:3 › keyboard: the language switch shows a focus ring on Tab (/en?x=1) (128ms)
  ✓   5 [chromium] › tests/e2e/keyboard.spec.ts:53:1 › keyboard: Tab order on the Hebrew 404 is the language switch, then Home (152ms)
  ✓   6 [chromium] › tests/e2e/urls.spec.ts:9:1 › urls: /en//sign-in answers 308 to /en/sign-in (21ms)
  ✓   7 [chromium] › tests/e2e/urls.spec.ts:17:1 › urls: /en//sign-in ends at the English sign-in page (116ms)
  ✓   8 [chromium] › tests/e2e/urls.spec.ts:29:3 › urls: /en/sign-in with a trailing space is the English 404 (116ms)
  ✓   9 [chromium] › tests/e2e/urls.spec.ts:29:3 › urls: /en/sign-in with a line separator is the English 404 (110ms)
  ✓  10 [chromium] › tests/e2e/urls.spec.ts:39:1 › urls: //evil.example answers 308 to a path on this site (3ms)
  ✓  11 [chromium] › tests/e2e/urls.spec.ts:48:1 › urls: //evil.example stays on this site and ends at the Hebrew 404 (111ms)
e2e cleanup: run 4d143913: 0 users and 0 businesses left
  11 passed (7.0s)
echo $? -> 0
```

  Timing: the very first run (cold build, cold start) took 1 min 30 s. With the Next build cache warm,
  `make e2e` takes about 11 s (runs of 10.8 s and 11.7 s); the tests themselves take 5 to 7 s. These are
  laptop numbers; the CI numbers come from the pull request.
- **AC 2.** With `key={state.timeZone}` deleted locally (the file was copied aside and copied back),
  `make e2e E2E_ARGS='-g "round trip"'` exited 2 (make's code for a failed recipe; Playwright exited 1):

```
  ✘  1 [chromium] › tests/e2e/create-error.spec.ts:10:1 › create error round trip: ... (6.0s)
e2e cleanup: run 02ccbd9a: 0 users and 0 businesses left
    Error: expect(locator).toHaveValue(expected) failed
    Locator:  getByLabel('אזור זמן')
    Expected: "Europe/London"
    Received: "Asia/Jerusalem"
```

  After restoring, the same command: `1 passed (4.8s)`, exit 0. `git status --short apps/web` is empty.
- **AC 3.** After the failing run and after the passing run (ports fixed at 8181, 3181, 8182, 3182 for
  this check), `lsof -nP -iTCP:<port> -sTCP:LISTEN` printed nothing for all four. `select count(*) from
  auth.users where email like 'e2e-%'` printed `0`; the same for `public.businesses` whose `created_by` is
  an `e2e-` user, and for businesses named with the test names. The teardown line `e2e cleanup: run <tag>:
  0 users and 0 businesses left` is in every run above, failing or passing. Two runs in a row, both
  passed, exit 0 (`11 passed` each, runs `ac328ce0` and `347fdc5a`). The counts were `0, 0, 0` again
  afterwards; no other worktree's run was live.
- **AC 4.** With `python3 -m http.server 3199 --bind 127.0.0.1` held, `E2E_WEB_PORT=3199 make e2e` exited 2
  after the build with `Error: http://127.0.0.1:3199/ is already used, make sure that nothing is running
  on the port/url or set reuseExistingServer:true in config.webServer.` and no `Running N tests` line.
  The holder was stopped afterwards.
- **AC 5.** `PLAYWRIGHT_BROWSERS_PATH=<empty dir> make e2e` exited 2 with `e2e: Playwright's Chromium is not
  installed; run: make setup`. `make setup` with that path downloaded the headless shell (100.8 MiB shown)
  and left `chromium-1255`, `chromium_headless_shell-1255` and `ffmpeg-1013`; the second `make setup` ran
  `playwright install chromium` and printed no download. The temporary directory was removed.
- **AC 6.** `.prettierignore` no longer lists `tests/` (see Deviation 2). A mis-indented line in
  `urls.spec.ts` made `make lint` fail at `prettier --check .` with `[warn] tests/e2e/urls.spec.ts`.
  `const n: number = "x";` appended to the same file made `make typecheck` fail with
  `tests/e2e/urls.spec.ts(59,7): error TS2322: Type 'string' is not assignable to type 'number'.`
  Both were restored (`git status` clean after). `grep -rnP '\p{Hebrew}' tests/e2e` matches one line,
  `journey.spec.ts:10`, the Hebrew business name, commented as test data.
- **AC 7.** `make verify` ended `RESULT: pass`, no `SKIP` stage line (the one `SKIPPED [1]` is pytest's
  opt-in `LLM_RECORD` replay case inside stage 9, present before this task). `scripts/verify.sh` is
  unchanged. See below.
- **AC 9 to 15.** All 11 tests pass (above). Not mutation-tested: AC 11 to 15 beyond the AC 2 mutation.
- **AC 17.** `git diff --stat origin/main -- apps packages supabase scripts/verify.sh` is empty.
- **AC 18.** `grep -n "not implemented" docs/process/testing.md` no longer matches `make e2e`;
  `docs/references/playwright.md` exists and is in `docs/references/README.md`; `README.md` and
  `CLAUDE.md` say `make e2e` works.

**Cleanup evidence (the orchestrator's added check).** Every run's teardown deletes this run's businesses
first (`businesses.created_by` has no foreign key) and users second, then asserts zero rows. After the full
session of runs (about 10 runs, three of them failing or aborted before tests), the shared database held
0 `e2e-` users and 0 businesses created by `e2e-` users, and no business carrying either test name.

### `make verify` output

```
$ make verify
== doctor ==  == lint ==  == typecheck ==  == imports ==  == test ==  == secrets-guard ==  == secrets ==
== integration ==  == tenant-isolation ==  == contract-check ==  == llm-replay ==  == build ==
  test:             1032 passed, 1 skipped (pytest); vitest 5 + 110 + 1260 passed
  integration:      753 passed, 1 skipped, 1 warning
  llm-replay:       SKIPPED [1] apps/api/tests/llm/test_llm_replay.py:377: opt-in: LLM_RECORD=1 makes real calls
RESULT: pass
```

`typecheck` ran `tsc -p tests/e2e` as its last line. The full log is not committed; the stage list is the
exact order of `scripts/verify.sh`, which this task did not change.

### Not done / open questions

- **AC 8 (CI).** Not run: the branch is not pushed. The pull request's run must show the `Install
  Playwright's Linux libraries` and `make e2e` steps and their durations (setup, libraries, verify, e2e).
  `docs/references/github-actions.md` has the placeholder sentence; fill in the numbers once there is a run.
  `install-deps` is read from source, not yet seen on a runner.
- **AC 16 (clean clone).** Not run (see Deviation 9).
- **AC 11 to 15 beyond AC 2** have no mutation evidence. The qa-reviewer may ask for one. The assertions
  were written against the failures they name (status code, `lang`, `dir`, `<title>`, `location`, the
  focus ring's computed style and colour), but I did not break each one by hand.
- **T018 Tab order (Decision 8).** The test pins "switch first, then Home" on the Hebrew 404, as the
  brief recommended. It passed on the first run: the DOM order is as the brief described. Settling it is
  the ux-reviewer's and orchestrator's call.
- **Size** (see What was built): about 740 lines against a brief estimate of 480.
- **The `docs/references/playwright.md` "Not verified"** section lists the two facts that only the CI run
  can show.

### Fix pass

Two commits: `046b9ad` (tests and code) and `3579d3f` (docs). `make e2e` is now 13 tests (the two new
ones are the `///evil.example` and `/\evil.example` request checks).

| Finding | Fixed in | What changed |
|---|---|---|
| QA-1 | `046b9ad` | The journey selects `Europe/London` and the non-first category `barbershop`, and asserts both on the dashboard (and that `Asia/Jerusalem` and `hair_salon` are absent). The `Asia/Jerusalem` preselect on the create page is still checked. |
| QA-3 | `046b9ad` | `deleteWhere` deletes the businesses, counts those still owned by this run's users while the users still exist, deletes the users, counts them again, and returns the deleted counts and `left`. The teardown prints `removed <n> users and <n> businesses, 0 left` and throws if `left` is not 0. |
| QA-5 | `046b9ad` | The create-error comment now says the count is a belt for "the stub took the call" and covers neither the real API's 503 nor other users or businesses. |
| QA-6 | `3579d3f` | `testing.md`: one `make e2e` per worktree, and not alongside `make build` or `make verify` in it; a killed run's users are swept by the next run. |
| QA-7, UX nit | `046b9ad` | The `/en?x=1` case asserts the switch's `href` ends `?x=1`. |
| S1, C4 | `046b9ad`, `3579d3f` | Playwright merges `process.env` into a server's environment (`{ ...process.env, ...env }`), so deleting a key from `env` would do nothing. The web servers' command now runs under `env -u NAME ...` for `SUPABASE_SECRET_KEY`, `DATABASE_URL`, `ANTHROPIC_API_KEY`, `GOOGLE_OAUTH_CLIENT_SECRET`, `AIBOS_*` and any name matching SECRET, PASSWORD, TOKEN or API_KEY. `envWith` and its cast are gone. `playwright.md` states the merge fact. Proof below. |
| S2 | `046b9ad` | The stale sweep and the run cleanup match the exact `^e2e-[a-z]+-[0-9a-f]{8}@example[.]com$`. |
| S3, C5 | `046b9ad` | `cleanRun` checks `/^[0-9a-f]{8}$/` itself. |
| S4 | `046b9ad` | Two request tests: `///evil.example` and `/\evil.example` answer 308 with `location` `/evil.example`. The backslash may be rewritten by the client's URL parser before it is sent, so only the `location` is pinned (said in the comment). |
| S5 | `3579d3f` | `playwright.md`, "Supply chain": the Chromium download is pinned only by the Playwright version. |
| C1 | `3579d3f` | Same line as QA-6. |
| C2 | `3579d3f` | `github-actions.md` now says in capitals that the CI timings are to be filled from the pull request's run. Left for the orchestrator. |
| C3 | `046b9ad` | The stub sends `database_unavailable`, a valid `ErrorCode`. |
| C6 | `046b9ad` | `messages.ts` throws on a missing value for a `{x}` or an empty rich tag. |
| C7 | `046b9ad` | The `.prettierignore` comment says the whole directory is named. |
| UX 1 | `046b9ad` | The 404 test presses Tab (at most 5) until the switch has focus, then asserts the next stop is Home; the `x` comparison stays. |
| UX 2 | `046b9ad` | On the dashboard, the time zone element has `dir="ltr"` and computed `direction: ltr`. |
| UX 3 | `046b9ad` | The `//evil.example` browser test asserts `<title>` equals `NotFound.pageTitle` (Hebrew). |
| QA-2, QA-4, UX 5, QA-8, C2's numbers | not fixed here | Follow-ups and CI-dependent items, for the Outcome draft. |

**Proof.**

- QA-1 mutation: `apps/web/src/business/actions.ts` locally changed to send `time_zone: "Asia/Jerusalem",
  category: "hair_salon"` (the file was copied aside and copied back; `git status --short apps/web` is empty).
  `make e2e E2E_ARGS='-g journey'` exited 2:
  `Error: expect(locator).toBeVisible() failed  Locator: locator('main').getByText('Europe/London', { exact: true })  Expected: visible ... element(s) not found`,
  and the teardown still printed `e2e cleanup: run 4ef350b0: removed 1 users and 1 businesses, 0 left`.
- S1: with `DATABASE_URL` (the real local value, not printed), `SUPABASE_SECRET_KEY=leak-secret`,
  `AIBOS_PROBE`, `LEAKTOKEN` and `ANTHROPIC_API_KEY` exported, a temporary spec (deleted, not
  committed) read `ps eww -ax` during the run. The processes carrying `API_BASE_URL=<api or stub>`
  (the web servers' `pnpm`/`node` chain) held none of the names, while the uvicorn process did hold
  `DATABASE_URL=` (the control: the probe can see a leak). The probe passed (`1 passed`).
- Final `make e2e`, run alone (the one before the mutation; nothing else was running in this worktree):

```
Running 13 tests using 1 worker
[WebServer] [web] POST /v1/businesses failed: status=503 code=database_unavailable request_id=stub
  ✓ ... 13 tests ...
e2e cleanup: run a2fe3dc9: removed 2 users and 1 businesses, 0 left
  13 passed (5.9s)
```

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA, UI/UX, Evals, …), each with its own table and
verdict. The orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

### Code — `reviewer`

Reviewed `git diff origin/main...321f8a4`, all 28 files.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| C1 | minor | `Makefile:138-141`, `docs/process/testing.md` "End-to-end (T013)" | Two `make e2e` runs in one worktree break each other, and so do `make e2e` and `make build`/`make verify`. `make build` rewrites `apps/web/.next` while the other run's `next start` is reading it, and Playwright deletes `tests/e2e/test-results/` (and the other run's traces with it) at the start of every run. The brief only covered runs in different worktrees (separate `.next`). The review panel does run in one shared worktree. Fix: one sentence in testing.md ("one `make e2e` or `make build` per worktree at a time"), or a `mkdir` lock in the recipe. | Observed in this review: I ran `make e2e` while another panel agent's `make e2e` was running in this worktree. Mine failed after the build with `[WebServer] Error: Could not find a production build in '…/apps/web/.next'` → `Process from config.webServer was not able to start`. Running Playwright on its own, without the rebuild, then passed `11 passed` with cleanup `0 users and 0 businesses left`. | fixed in 3579d3f (testing.md: one `make e2e` per worktree) |
| C2 | minor | `docs/references/github-actions.md:153-158` | In scope 7 asks for the measured CI times in this file's "Cost" section. The new paragraph says instead that "the T013 step timings are in `tasks/T013-e2e-harness.md` (Build log …)", and the Build log has no timings (Not done, AC 8). The link points at numbers that do not exist, and nothing ensures they reach the reference doc. | `grep -n "step timings" docs/references/github-actions.md` gives a pointer. The task file has no setup, OS-libraries, verify or e2e durations. Fill in the numbers from the PR's run in github-actions.md itself (and in `playwright.md` "Not verified") before merge. | open until the PR CI run; orchestrator-session fills the timings |
| C3 | minor | `tests/e2e/support/api-503-stub.mjs:21` (comment l. 1-2) | The stub claims to answer with "the contract's ErrorEnvelope", but `code: "service_unavailable"` is not in the contract's `ErrorCode` enum (`validation_error, not_found, method_not_allowed, http_error, internal_error, database_unavailable, unauthenticated, auth_unavailable, forbidden`). The round trip passes only because `createBusiness` branches on the status alone (`apps/web/src/api/businesses.ts:247`). The brief (Decision 2) asked for the contract's shape. Use `database_unavailable`, which is what the real API sends on 503. | `python3 -c "import json;print(json.load(open('packages/api-contracts/openapi.json'))['components']['schemas']['ErrorCode']['enum'])"` does not list `service_unavailable`. Any later code that validates or logs the envelope's `code` against the contract would treat the stub's 503 as off-contract. | fixed in 046b9ad |
| C4 | nit | `tests/e2e/playwright.config.ts:359-366`; `docs/references/playwright.md` (`env` fact) | `envWith` copies `process.env` into `env`, but Playwright 1.65.1 already merges it in: `lib/runner/index.js:943-947` launches with `{ ...DEFAULT_ENVIRONMENT_VARIABLES, ...process.env, ...this._options.env }`. So `env: { API_BASE_URL: api }` behaves the same. The copy is 8 lines with a type guard and a cast, and it does no work. The reference doc's "`env` (default `process.env` …)" implies that `env` replaces the inherited environment. It is merged over it. | Read the lines cited. Replacing `envWith(api)` with `{ API_BASE_URL: api }` changes no server's environment. | fixed in 046b9ad |
| C5 | nit | `tests/e2e/support/global-teardown.ts:5-6` | The teardown passes `process.env.E2E_RUN` to `cleanRun` without `runTag()`'s hex check. Yet `admin-sql.ts:454` says SQL is built only from a tag "which `runTag()` makes from hex digits". This cannot happen today, because globalSetup always overwrites `E2E_RUN` before the teardown can run. It is a cheap guard on the one path that interpolates into `psql -U postgres`. | Not reachable today. Calling `cleanRun("x' or true --")` directly shows the unchecked interpolation. | fixed in 046b9ad |
| C6 | nit | `tests/e2e/support/messages.ts:686,688` | A missing value becomes `""` without any error. If a test forgets `{ name }` on `Dashboard.title`, or a placeholder is renamed in the catalogue, the expected string quietly loses its value. With a substring locator (`getByText` without `exact`), that weakens the assertion instead of failing. Throw on a missing value. | `he("Dashboard.title")` returns `"סקירה · "` with no error. | fixed in 046b9ad |
| C7 | nit | `.prettierignore:7-9` | The comment says the change made prettier see "these two files", but the entry ignores the whole directory, which holds four cassettes (two failed prettier and two pass). Say "this directory". | `git ls-files apps/api/tests/llm/cassettes` lists 4 files. | fixed in 046b9ad |

**Builder's deviations, judged.**
- **Playwright 1.65.1 instead of 1.65.2:** accepted. The lockfile adds only `@playwright/test`, `playwright` and `playwright-core` 1.65.1, plus `next`'s optional peer entry. `pnpm-workspace.yaml` is unchanged, and the reason is in `playwright.md`.
- **Narrowed `.prettierignore`:** correct and needed. Under any `tests/` folder, the only files prettier can format are the four cassettes and `tests/e2e/*`. `pnpm exec prettier --check .` gives `All matched files use Prettier code style!`.
- **`ports.ts` and `check-browser.mjs`:** each has more than one user or keeps quoting out of the Makefile. Accepted.
- **Six URL tests:** each asserts status plus `location`/`lang`/`dir`/`h1`. Accepted.
- **About 740 lines against the brief's ~480:** mostly comments and docs. The only code the task did not need is C4.

**Checked with no finding:**
- **Scope fence:** `git diff --stat origin/main...321f8a4 -- apps packages supabase scripts/verify.sh` is empty. No new env var outside `E2E_*`/`E2E_RUN`, and no new action, cache, secret, artifact or `github.event` in `run:`. Both CI steps carry the `docs_only` `if:`, and `permissions: contents: read` is unchanged.
- **Invariant 3:** no secret or service-role key anywhere. The web servers get only `API_BASE_URL` on top of the inherited environment. `apps/web/src/config/root-env.ts` loads allowlisted keys only, and the web source references no secret key. The `docker exec … psql -U postgres` path is used for cleanup and counting only, never for the behaviour under test.
- **SQL inputs:** `businessCountOf` checks the email against a regex before using it.
- **Cleanup:** businesses are deleted before users. After my run the database held 0 `e2e-%` users and 0 businesses whose `created_by` user no longer exists. All four ports were free afterwards (`lsof` printed nothing).
- **Time zone in CI:** `DEFAULT_TIME_ZONE` is a constant in `create-business-form.tsx`, not the browser's zone, so the UTC runner sees `Asia/Jerusalem` as well.
- **Locale:** Chromium runs with `--lang=en-US` and `/` still renders Hebrew, so CI matches the laptop.
- **Auth rate limit:** the integration suite makes 2 sign-ups and e2e makes 2, well under the 30 per 5 min.
- **Static checks:** `pnpm exec eslint --max-warnings 0 tests/e2e` and `pnpm exec tsc -p tests/e2e` both exit 0. `tsconfig.base.json` has `noEmit`, so the new tsc line writes no files.
- **Suite run:** 11 tests on free ports gave `11 passed (5.6s)`, `e2e cleanup: run 565c1994: 0 users and 0 businesses left`.
- **ACs against the specs:** AC 9-15 assertions match the brief line by line. AC 2's mutation guard is the select `key`.
- **Not run by me:** AC 2, 4 and 5 (mutation, port clash, missing browser), to avoid colliding with the other panel agents' runs in this worktree (C1).
- **Still open for the verifier, not code defects:** AC 8 (CI run and timings) and AC 16 (clean clone) are not done (Build log, Not done).

Verdict: **ready for verification.** 0 blocker, 0 major, 3 minor, 4 nit.

### UI/UX — `ux-reviewer`

This task builds no screen, so the review is of what the specs pin. I ran `make e2e` on commit
321f8a4 (11 passed, 5.9 s, "0 users and 0 businesses left") and looked at the real Hebrew and English
404 pages from the existing build on a throwaway `next start` (port closed afterwards) at 375 and
1280 px, pressing Tab. Screenshots: `tasks/evidence/T013/review/404-he-375-tab1.png`,
`404-he-1280-tab1.png`, `404-he-1280-tab2.png`, `404-en-375-tab1.png` (and the `-tab2` of each).

**1. Decision 8 (T018 Tab order on the Hebrew 404): confirmed, acceptable.**
- Measured on the live page at 1280 px: language switch x=280 (left), Home x=872 (right); at 375 px
  switch x=16, Home x=231. Tab 1 focuses the switch, Tab 2 focuses Home. The English page mirrors it
  (switch x=284, Home x=16; Tab 1 is the switch).
- Why it is right: in RTL the reading order is rows top to bottom, each row right to left. Row 1 is
  the header (product name, not focusable, then the switch at the far left); row 2 is the content
  (Home at the right). Focus visits exactly that order, so it follows reading order (WCAG 2.4.3) and
  is the same on every page, in both locales. The only "jump" is the diagonal from the top-left
  switch to the right-aligned Home button, which is what reading the page does too. Reordering
  Home first would need a different header on one page, and would make the switch not first on
  every other page. The focus ring is clearly visible on both (emerald on `#17191a`, about 7:1).
- No change recommended. If an owner later wants a skip-to-content link (WCAG 2.4.1), that is a
  separate `apps/web` row; it would sit before the switch on every page.

| # | Severity | Where | What is wrong | How to see it | Status |
|---|---|---|---|---|---|
| 1 | minor | `tests/e2e/keyboard.spec.ts:60-66` | The 404 test pins "first Tab is the switch, second Tab is Home" with exact positions. A legitimate later improvement (a skip-to-content link, or any new focusable element in the header) would fail it, and the comment tells the next builder not to loosen it. The decision being recorded is "the switch comes before Home", not "the switch is the first focusable thing on the page". | Add any focusable element before the switch; the test fails although Decision 8 still holds. Suggest: Tab until the switch is focused (as `tabToSwitch` does in the same file), then assert the next focus stop is Home, and keep the `x` comparison. | fixed in 046b9ad |
| 2 | minor | `tests/e2e/journey.spec.ts:49-56`, `tests/e2e/urls.spec.ts:19-23, 44-52` | The RTL checks are attribute and computed-`direction` checks. They would not catch the failures that matter most for Hebrew: a Latin run inside RTL text rendering in the wrong order. `toHaveText` compares logical text, so it passes with a broken bidi layout. The product has the isolation (`<bdi dir="ltr">` on the time zone in `business-dashboard.tsx:28`, `<bdi>` on the name, `dir="ltr"` on the email and password inputs in `sign-in-form.tsx:86,111`) but nothing pins it, and the journey's name is Hebrew, so it never exercises a Latin run in the `h1`. `main` computed `direction: rtl` is inherited from `html dir`, so it adds little beyond the `html` check. | Remove `dir="ltr"` from the time-zone `bdi`: the journey still passes. Suggest in the journey: the time-zone element's computed `direction` is `ltr` while its page is RTL, the email input has `dir="ltr"`, and one geometry check that the layout is mirrored (for example in the dashboard card, the `dt` is right of the `dd`, or the `h1`'s right edge is at the `main` content's right edge), the same kind of check the 404 test already makes with bounding boxes. | fixed in 046b9ad (time-zone isolate dir/direction ltr) |
| 3 | minor | `tests/e2e/urls.spec.ts:48-56` | The Hebrew 404 reached through `//evil.example` is checked for `lang`, `dir` and `h1`, but not the `<title>`. The English 404 checks `NotFound.pageTitle`. This page comes from a different path (`global-not-found.tsx`, where `html lang` and `dir` are set by hand), so it is the one most likely to have a wrong title or language of its own. | Add `toHaveTitle(he("NotFound.pageTitle"))` as the English spec does. | fixed in 046b9ad |
| 4 | nit | `tests/e2e/keyboard.spec.ts:21-45` | The focus-ring check proves the ring is the page's `--ring` token, solid, 2 px, offset 2 px, and `:focus-visible` (it would fail if the global rule were removed or a component set `outline-none`). Good. Two small limits: (a) it compares to `--ring` only, so if the rule were pointed at another token that has the same colour the test would still pass; (b) the second case `/en?x=1` is named for the query string but never asserts the switch's `href` keeps it (`/?x=1`), which is the T015 behaviour that case exists to cover. | Optional: assert `href` ends with `?x=1` on the `/en?x=1` case after the Tab. Colour contrast of the ring is fine on the dark theme (the app is dark only), no action. | fixed in 046b9ad (href keeps `?x=1`) |
| 5 | note | `tests/e2e/journey.spec.ts:54-55` | For the owner: the dashboard shows the raw IANA name `Asia/Jerusalem` (inside the `bdi`) to a Hebrew-speaking salon owner, and the journey pins that. It is correct data and not a bug in this task; whether a Hebrew label such as the city name is wanted is a product call for a later `apps/web` row. | Sign up, create a business, open its dashboard in Hebrew at any width. | not for this task: follow-up proposed in the Outcome draft |

**2. The three checks asked for.**
- *Focus ring (T015):* tests the right thing (real `Tab` key events through `page.keyboard`, then
  `:focus-visible`, then computed outline against the resolved token). Findings 4 only.
- *RTL assertions:* the journey's `lang`/`dir` on `/` and on the dashboard after a reload, plus
  `main` direction, are correct but shallow (finding 2). The 404 Tab-order test is the one place a
  real layout fact (switch left of Home) is asserted and it is accurate to the live page.
- *URL specs' lang/dir:* correct and on the right element (`html`); they cover both locales and
  the `ltr`/`rtl` pair. Finding 3 is the only gap.

**3. No invented copy: confirmed.**
- Every asserted user-facing string comes from `apps/web/messages/{he,en}.json` by key through
  `support/messages.ts`; a missing key throws. `grep -rnP '\p{Hebrew}' tests/e2e` matches exactly one
  line, `journey.spec.ts:10`, and its comment says "The name is test data … not copy".
- The other literals are data, not copy: `Round trip <tag>` (marked `// test data`),
  `Asia/Jerusalem`, `Europe/London`, `e2e-missing-<tag>`, the stub's `"stub"` message (never shown:
  the web maps the 503 to `CreateBusiness.errorUnavailable`, which the test reads from the
  catalogue). The Hebrew name could carry a slightly clearer `// test data` marker on the same line
  as the string, but the comment directly above it is enough.
- Hebrew wording pinned by these tests, for the owner only (not a requirement): the 503 message
  "השירות לא זמין כרגע. הפרטים שמילאתם נשמרו, נסו שוב בעוד רגע." and the name-required message
  read fine and say what to do next.

Counts: blocker 0, major 0, minor 3, nit 1, note 1.

Verdict: ready. Decision 8 is confirmed. The three minors are test-strength improvements; none
blocks the merge.

### Security — `security-reviewer`

Reviewed `git diff origin/main...HEAD` at 321f8a4 against overview §6, ADR-003 and `docs/security/`.
I ran `make e2e` alone on this worktree: 11 passed, "e2e cleanup: run ece38078: 0 users and 0
businesses left". The probes are described below.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| S1 | minor | `tests/e2e/playwright.config.ts:18-25` | `envWith` copies the whole `process.env` into both `next start` servers. Any `SUPABASE_SECRET_KEY`, `DATABASE_URL`, `ANTHROPIC_API_KEY` or `GOOGLE_OAUTH_CLIENT_SECRET` the caller's shell exports reaches the web process. That breaks the brief's rule ("Never pass `SUPABASE_SECRET_KEY` or `DATABASE_URL` to a web server", Risks) and goes around `apps/web/src/config/root-env.ts`, whose allowlist filters only the `.env` file. Neither CI nor `make e2e` exports these keys, and the web code reads neither, so this is minor, not major. (`scripts/start.sh` has the same existing behaviour, which is outside this task.) | Compile the config (`pnpm exec tsc --outDir <tmp> --module commonjs … tests/e2e/playwright.config.ts`), then load it with `DATABASE_URL=leak-db SUPABASE_SECRET_KEY=leak-secret NODE_PATH=$PWD/node_modules node -e '…print webServer[i].env…'`. Both `pnpm … run start` entries print `DATABASE_URL= leak-db SUPABASE_SECRET_KEY= leak-secret`. Fix: in `envWith`, delete a deny-list (`SUPABASE_SECRET_KEY`, `DATABASE_URL`, `ANTHROPIC_API_KEY`, `GOOGLE_OAUTH_CLIENT_SECRET`, `AIBOS_*`) before adding `API_BASE_URL`, and say so in the comment. | fixed in 046b9ad (`env -u` on the web commands; probe in Build log) |
| S2 | nit | `tests/e2e/support/admin-sql.ts:55` | The stale sweep `email like 'e2e-%' and created_at < now() - 1 hour` deletes any local auth user whose address starts with `e2e-`, plus every business that user created (members, `audit_events` and `llm_calls` cascade). An owner's hand-made `e2e-demo@gmail.com` dev account counts. Local stack only, and it mirrors the `t007-` sweep in `tests/integration/conftest.py`, hence nit. | `select 'e2e-demo@gmail.com' like 'e2e-%'` gives `t` on the local db. Fix: match the exact shape that `businessCountOf` already checks, `email ~ '^e2e-[a-z]+-[0-9a-f]{8}@example\.com$'` (`f` for that address). | fixed in 046b9ad |
| S3 | nit | `tests/e2e/support/admin-sql.ts:58-63`, `support/global-teardown.ts:6-8` | `cleanRun(tag)` puts `tag` into SQL unchecked, and the teardown passes it the raw `process.env.E2E_RUN`. Today `globalSetup` always overwrites that value with 8 hex digits, so there is no path to exploit. But the guarantee "SQL is built only from the hex tag" (Decision 6) depends on the caller, not on the function. | `cleanRun("%")` becomes `email like 'e2e-%-%@example.com'` and deletes the users of every run in flight on the shared stack, and a `'` breaks out of the string. Fix: validate inside `cleanRun` with the same `/^[0-9a-f]{8}$/`. | fixed in 046b9ad |
| S4 | nit | `tests/e2e/urls.spec.ts:39-57` | The open-redirect guard pins only `//evil.example`. The usual variants `/\evil.example` (browsers read `/\host` as `//host`) and `///evil.example` are not pinned, and a Next or proxy upgrade could break them on their own. They are safe today: against `make start` on :3000, `curl --path-as-is` gives `308 location: /evil.example` for both, and `/en//evil.example` gives `/en/evil.example`. | Optional: add both to the `request` test and assert on the raw `location` header (`new URL` turns `\` into `/`, so the response-URL check needs care for the backslash case). | fixed in 046b9ad |
| S5 | nit | `Makefile:22` | `make setup` now downloads Chromium from Playwright's CDN over HTTPS. The browser revision is pinned by the npm package, whose integrity the lockfile checks, but the repo pins no checksum for the binary, unlike gitleaks in `ci.yml`. No action needed unless the owner wants parity. Record it in `docs/references/playwright.md`. | None: this is a supply-chain note. | fixed in 3579d3f (doc note) |

Checked and sound:

- **(a) CI.** The trigger is `pull_request`, not `_target`. Workflow `permissions: contents: read`,
  no job-level override. Checkout keeps `persist-credentials: false`. The new steps add no `uses:`,
  `secrets.`, cache or artifact, and the new `run:` lines contain no `${{ }}`. `install-deps` uses
  `sudo` on the throwaway runner. Pull request code already runs there through `make setup`, with
  the same passwordless `sudo`, so no new privilege. Docs-only pull requests skip both steps.
  Traces stay in `tests/e2e/test-results/`, which `.gitignore:53` ignores and nothing uploads.
- **(b) Cleanup.** `execFileSync` takes an argument array (no shell), the SQL goes in on stdin, and
  the container comes from `project_id`. The first match is line 7, `ai_recepcionist`. The
  commented `my-firebase-project` at line 432 comes later, so it is not picked. `emailOf` and
  `businessCountOf` validate their input. Deletion is limited to this run's tag, plus the 1-hour
  sweep. A run takes about 1 to 2 minutes with the build, far under an hour, so the sweep cannot
  hit a parallel live run. Cleanup also ran on a failing run: "0 users and 0 businesses left"
  after 6 failures.
- **(c) Invariant 3.** No service-role or secret key is used anywhere in `tests/e2e`. The API
  server inherits its environment, and its `DATABASE_URL` is the `aibos_api` role, not the
  superuser. The web servers get the root `.env` only through the allowlist. My shell exported
  none of these keys, and CI exports none. The gap is S1.
- **(d) Loopback only.** While the suite ran, `lsof -iTCP -sTCP:LISTEN` showed uvicorn, the stub
  and both `next-server` processes on `127.0.0.1:<port>` only. `next start -H 127.0.0.1 -p N`
  comes from `apps/web` `start`.
- **(e) Open-redirect guard.** It asserts the request was sent raw (`response.url() === url`), the
  status 308, and the exact `location: /evil.example`. The browser test asserts
  `landed.origin === webUrl` and the path. A `Location: //evil.example` would fail both.
- **(f) Dependency.** `@playwright/test` is pinned at exactly `1.65.1`. The lockfile integrity of
  `@playwright/test`, `playwright` and `playwright-core` 1.65.1 equals `npm view … dist.integrity`.
  None of the three has an install script, and `playwright` depends only on `playwright-core`. The
  change to `next`'s peer key in the lockfile is cosmetic.

Not a security finding, for QA and the orchestrator: my first `make e2e` overlapped another panel
agent's `make e2e` in the same worktree. 6 of 11 tests failed (`dir="ltr"`, focus ring missing,
category unchecked). The two runs shared `apps/web/.next` and `test-results/`. Run alone, all 11
passed. If another reviewer saw failures around the same time, the cause may be this overlap.

Counts: blocker 0, major 0, minor 1, nit 4.

Verdict: ready. Nothing is exploitable. S1 is a one-line fix that makes the code match the brief's
own invariant, and the builder should take it.

### QA — `qa-reviewer`

What I checked: read all 4 specs and the support code; ran `make e2e` 6 more times (all `11 passed`, 5 to 6 s each, no flake; teardown line printed each time, 0 `e2e-` users and 0 test businesses afterwards); ran mutations on a scratch edit of `apps/web` / `packages/ui` and restored with `git checkout` (`git status --short -- apps packages` empty). No `sleep`, `waitForTimeout`, `.only`, `skip` in `tests/e2e`; `retries: 0`, `workers: 1`, `forbidOnly`; assertions are web-first; `prettier --check tests/e2e`, `tsc -p tests/e2e` and `eslint tests/e2e` are clean; `PLAYWRIGHT_BROWSERS_PATH=<empty> make e2e` fails naming `make setup`; the only Hebrew in `tests/e2e` is the commented test-data name.

Mutations that went red (so these guards bite):
- `defaultChecked={state.category === code}` -> `{false}` (create form): `create-error` fails at `toBeChecked` (Expected checked, Received unchecked).
- Dashboard shows `categories("other")`: `journey` fails (`Categories.hair_salon` not found).
- `outline-offset: 2px` -> `0px` in `packages/ui` globals.css: both keyboard focus-ring tests fail at `toMatchObject` on `offset`.
- `global-not-found.tsx` `dir="ltr"`: the Hebrew 404 Tab-order test and the `//evil.example` browser test both fail (Expected `rtl`, Received `ltr`).
- `TRAILING_SPACE` and `LINE_TERMINATOR` in `proxy-paths.ts` made never-match: both `/en/sign-in%20` and `%E2%80%A8` tests fail (Expected 404, Received 200). The `/en//sign-in` and `//evil.example` redirect tests are Next's own behaviour, so I could not mutate them from `apps/web`.
- The builder's own `key={state.timeZone}` mutation is accepted from the build log (I did not repeat it).

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| QA-1 | major | `tests/e2e/journey.spec.ts:27-28,37-38,49-50` | The journey creates the business with the two values that are already the defaults, so nothing proves that the chosen time zone and category reach the API and the dashboard. The zone is left at the preselected `Asia/Jerusalem` and the category is `hair_salon`. The only non-default values (`Europe/London`, `nail_studio`) are used in `create-error`, where the API is the 503 stub and nothing is ever stored. AC 9 says "the page shows `Asia/Jerusalem`, `Categories.hair_salon`", but a journey that cannot tell "the form value was saved" from "the default was saved" is not a guard on the create path. | In `apps/web/src/business/actions.ts` change the `createBusiness(accessToken, {...})` body to `time_zone: "Asia/Jerusalem", category: "hair_salon"` (ignore the form). I ran this: `make e2e` -> `11 passed`, exit 0. Fix: in the journey pick a non-default zone (for example `Europe/London`, as `create-error` does) and a non-first category, then assert both on the dashboard. | fixed in 046b9ad: journey chooses `Europe/London` and `barbershop`, asserts both and the absence of the defaults; the hard-coded-values mutation now fails the journey (Build log, Fix pass). Checked by the task orchestrator. |
| QA-2 | minor | `tests/e2e/journey.spec.ts` (whole), `docs/process/definition_of_done.md` | The "wrong user / wrong business" and signed-out cases that other task files addressed to T013 are not in the suite: signed-out `/businesses` and `/businesses/new` redirect to sign-in (T072 QA-7), `/businesses/<random uuid>` is a 404 (T046 QA-5), a second user cannot open the first user's `/businesses/<id>` (a second `signUp` is cheap: one more of the 30 per 5 min). The brief defers them to a proposed follow-up row that is only in the Outcome draft, not on `tasks/BOARD.md`. Also absent: an oversized name (> `NAME_MAX`) and a duplicate or short-password sign-up in a real browser (unit-covered only). | Open `/businesses/<uuid of another user's business>` while signed in as the other user: no e2e test notices a change from 404 to 200. The row must actually be created, or these go missing for good. | not fixed here: follow-up row proposed in the Outcome draft |
| QA-3 | minor | `tests/e2e/support/admin-sql.ts:58-65`, `global-teardown.ts` | The teardown's "0 left" assertion is weaker than its message: it runs after the users are deleted, so it can only count `auth.users` of this tag and `businesses` whose `name` contains the tag. A business created by a run user with a name that lacks the tag, or an orphaned `audit_events` / `llm_calls` / `business_members` row, would print `0 users and 0 businesses left`. Today the delete order (businesses by `created_by`, then users) makes this correct, and the FKs cascade, so it is not a leak now. | Add a spec that creates a business named without `runTag()` and see the teardown still print `0`. Fix: count by `created_by` before the user delete, or assert on the rows the delete returned. | fixed in 046b9ad |
| QA-4 | minor | `tests/e2e/support/admin-sql.ts:54-56`, `global-setup.ts` | A killed or Ctrl-C'd run (the teardown also does not run when a `webServer` fails to start, which is fine) leaves its `e2e-<name>-<tag>` users and businesses on the shared stack for up to one hour, and they are only swept when the next `make e2e` starts. AC 3's "count is 0" will be false for that hour and the sweep can delete a live run of another worktree that has run over one hour (not realistic at 6 s). I could not exercise SIGINT: the whole suite finishes in about 6 s, faster than I could send the signal after the tests start. | Start `make e2e`, `kill -INT` the playwright process mid-test, then `select count(*) from auth.users where email like 'e2e-%'` is non-zero until the next run. Acceptable as a decision; record it in `testing.md` ("a killed run leaves users until the next run, or run the sweep SQL"). | accepted; documented in testing.md (3579d3f) |
| QA-5 | minor | `tests/e2e/create-error.spec.ts:40-41` | The closing "no business was created" check cannot fail for the bug it names. The web server's API is the stub that answers 503 to everything, so the real API is never called whether or not the web code is correct; `businessCountOf` is 0 by construction. The AC's intent (a 503 must not leave a half-made business) is a property of the real API, not of this test. | Point `webDown` at the real API instead of the stub: the alert assertion fails first, so the count line is never the one that catches it. Keep it as a belt, but do not count it as coverage of "wrong business or user". | fixed in 046b9ad (reworded, kept as a belt) |
| QA-6 | nit | `tests/e2e/support/free-ports.mjs`, `docs/process/testing.md` | Two ports are picked, released, then used by Playwright, so another process can take one in between (rare; it then fails loudly through `reuseExistingServer: false`, not silently). Also two `make e2e` in the same worktree at once share `apps/web/.next` (the second `make build` overwrites the first's build under a running `next start`); the ports are per-run, the build is not. Document that parallel runs need separate worktrees. | Run `make e2e` twice at once in one worktree. | fixed in 3579d3f (doc line) |
| QA-7 | nit | `tests/e2e/keyboard.spec.ts:21-44` | The `/en?x=1` case is chosen to show that the switch keeps the query (T015), but the test asserts only the focus ring, not the switch's `href`. A regression that drops the query from the switch passes. The brief's AC 11 asks for the ring only, so this is outside the criterion; mention only so nobody reads the `?x=1` case as proof of the query behaviour. | Make the switch's `href` drop `?x=1`: the test stays green. | fixed in 046b9ad |
| QA-8 | note | `.github/workflows/ci.yml`, AC 8 and AC 16 | Not verified by anyone yet: `playwright install-deps chromium` on a real runner (read from source only), the CI step durations, and the clean-clone run. `make verify` does not run any of `tests/e2e` (only `tsc`, ESLint and Prettier cover them), so the CI `make e2e` step is the only place a broken journey is caught; keep it required, and have the verifier see it green on the pull request, not assume it. The "run `make e2e` for a task that touches `apps/web`" rule is still only in the Outcome draft. | Open the PR's `verify` job log and look for the two new steps. | verifier: CI run and clean clone |

Verdict: changes needed. One major (QA-1): the Phase 0 journey passes when the create action ignores the chosen zone and category. The rest of the suite bites on what it names. Cleanup, ports, teardown on failure, and flakiness are sound.

---

## Verification — written by `verifier`

Verified on branch `task/T013-e2e-harness`, head `1b87f9c`, Node v24.22.3, 2026-12-02, with the shared
local stack up (`make status` ends `STACK: up`). The verifier changed no code: the temporary edits to
`apps/web` and `tests/e2e` (AC 2, AC 6, QA-1, S1) were restored at once, and each time
`git status --short apps` was empty (shown below). Only the two docs files in the CI item and this
section are modified.

Summary: 18 of 18 acceptance criteria pass, plus the QA-1 mutation and the S1 probe. Nothing unverified.
One environment event, not a defect: the first `make verify` failed at `integration` (see AC 7).

**AC 1 — the suite runs: PASS.** `make e2e`, exit 0, no "not implemented" (`grep -c` printed `0`):

```
Running 13 tests using 1 worker
[WebServer] [web] POST /v1/businesses failed: status=503 code=database_unavailable request_id=stub
  ✓   1 [chromium] › tests/e2e/create-error.spec.ts:10:1 › create error round trip: the API answers 503 and the form keeps everything (1.0s)
  ✓   2 [chromium] › tests/e2e/journey.spec.ts:11:1 › journey: sign up, create a business, see the dashboard in Hebrew RTL (1.2s)
  ✓   3 [chromium] › tests/e2e/keyboard.spec.ts:21:3 › keyboard: the language switch shows a focus ring on Tab (/) (136ms)
  ✓   4 [chromium] › tests/e2e/keyboard.spec.ts:21:3 › keyboard: the language switch shows a focus ring on Tab (/en?x=1) (136ms)
  ✓   5 [chromium] › tests/e2e/keyboard.spec.ts:56:1 › keyboard: Tab order on the Hebrew 404 is the language switch, then Home (143ms)
  ✓   6 [chromium] › tests/e2e/urls.spec.ts:9:1 › urls: /en//sign-in answers 308 to /en/sign-in (24ms)
  ✓   7 [chromium] › tests/e2e/urls.spec.ts:17:1 › urls: /en//sign-in ends at the English sign-in page (120ms)
  ✓   8 [chromium] › tests/e2e/urls.spec.ts:29:3 › urls: /en/sign-in with a trailing space is the English 404 (135ms)
  ✓   9 [chromium] › tests/e2e/urls.spec.ts:29:3 › urls: /en/sign-in with a line separator is the English 404 (112ms)
  ✓  10 [chromium] › tests/e2e/urls.spec.ts:39:1 › urls: //evil.example answers 308 to a path on this site (3ms)
  ✓  11 [chromium] › tests/e2e/urls.spec.ts:52:3 › urls: ///evil.example never redirects off this site (2ms)
  ✓  12 [chromium] › tests/e2e/urls.spec.ts:52:3 › urls: /\evil.example never redirects off this site (2ms)
  ✓  13 [chromium] › tests/e2e/urls.spec.ts:59:1 › urls: //evil.example stays on this site and ends at the Hebrew 404 (122ms)
e2e cleanup: run 8281ee3f: removed 2 users and 1 businesses, 0 left
  13 passed (6.0s)
make e2e  ... 12.322 total
```

The same run printed the `next build` route table first (build ran) and two `next start` lines for the two web servers.

**AC 2 — a failing test fails the target: PASS.** Deleted ` key={state.timeZone}` (line 104 of
`apps/web/src/components/create-business-form.tsx`; the diff showed `-          key={state.timeZone}`).
`make e2e E2E_ARGS='-g "round trip"'` exited `2`:

```
  ✘  1 [chromium] › tests/e2e/create-error.spec.ts:10:1 › create error round trip ... (6.0s)
e2e cleanup: run ac378939: removed 1 users and 0 businesses, 0 left
    Error: expect(locator).toHaveValue(expected) failed
    Locator:  getByLabel('אזור זמן')
    Expected: "Europe/London"
    Received: "Asia/Jerusalem"
  1 failed
```

File restored, then `git status --short apps` printed nothing. The same command then: `1 passed (3.7s)`, exit 0.

**AC 3 — no leftovers: PASS.** With the four ports pinned (`E2E_API_PORT=48101 E2E_WEB_PORT=48102
E2E_STUB_PORT=48103 E2E_WEB_DOWN_PORT=48104`), after the failing AC 2 run, `lsof -nP -iTCP:<port> -sTCP:LISTEN`
printed nothing for all four. The two SQL counts (`auth.users` like `e2e-%`, and `public.businesses`
joined to those users) printed `0` and `0`. The teardown's assertion is visible in every run
(`removed 2 users and 1 businesses, 0 left`). Two full runs in a row: exit 0 / `13 passed (5.7s)` and
exit 0 / `13 passed (5.4s)`. Extra: a Ctrl-C (SIGINT to the process group) mid-run ended with
`1 interrupted ... 12 did not run`, exit 130; the four ports were free and the `e2e-` user count was `0`.

**AC 4 — port clash fails loudly: PASS.** `python3 -m http.server 3199 --bind 127.0.0.1 &`, then
`E2E_WEB_PORT=3199 make e2e`: exit `2`, `Error: http://127.0.0.1:3199/ is already used, make sure that nothing is running on the port/url or set reuseExistingServer:true in config.webServer.`
No `✓` or `✘` line was printed (no test ran). Holder killed; `lsof` on 3199 printed nothing.

**AC 5 — missing browser names the fix: PASS.** `PLAYWRIGHT_BROWSERS_PATH=$(mktemp -d) make e2e`: exit `2`,
`e2e: Playwright's Chromium is not installed; run: make setup`. `make setup` (second run here, browser
already installed) ends `pnpm ... exec playwright install chromium` with no download and no progress
lines, exit 0, 4.8 s. The first-time install (download) happens in the clean clone only through the shared
browser cache, so a fresh download was NOT observed on this machine; "does not download again" is what was seen.

**AC 6 — lint, format and types cover `tests/e2e`: PASS.**
- `.prettierignore` has no live `tests/` line (line 8 to 10 is a comment; line 11 is `apps/api/tests/llm/cassettes/`).
- Mis-indented line 10 of `tests/e2e/urls.spec.ts`: `make lint` exit `2`, `[warn] tests/e2e/urls.spec.ts` / `Code style issues found in the above file.` Restored.
- Appended `const n: number = "x";`: `make typecheck` exit `2`, `tests/e2e/urls.spec.ts(70,7): error TS2322: Type 'string' is not assignable to type 'number'.` Restored; `git status --short` empty.
- `grep -rnP '\p{Hebrew}' tests/e2e --include='*.ts'` matches one line, `journey.spec.ts:13` (`const name = `מספרת בדיקה ${runTag()}``), with the comment on line 12: "The name is test data ... not copy."

**AC 7 — `make verify` passes, unchanged: PASS (after one environment retry).** `git diff origin/main -- scripts/verify.sh | wc -l` is `0`.
- Run 1 ended `RESULT: fail at integration`: `AssertionError: clock skew: the token was issued -1035 s from this machine's clock ... The Docker VM clock is off`. The Mac had slept (`make verify` took 34 min wall time); the Docker VM clock was 17 min behind. The instruction was not to restart the shared stack, so I did not; `date -u` on the host and in a container later differed by 4 s and the clock was fine. This is the machine, not the branch.
- Run 2, same worktree, no changes: all stages ran; none printed `SKIP`:

```
1032 passed, 1 skipped in 86.87s          (pytest)
apps/web test:  Tests  1260 passed (1260)
753 passed, 1 skipped, 1 warning in 258.95s   (integration)
234 passed in 58.47s                          (tenant-isolation)
34 passed, 1 skipped in 0.25s                 (llm-replay)
== build ==
RESULT: pass
make verify  ... 7:13.96 total
```

(The skips are pytest skips: an opt-in `LLM_RECORD` test and one in `test_identity.py`; no `SKIP ... delivered by T###` stage line.)

**AC 8 — CI: PASS.** Run <https://github.com/giladmeidan/ai_recepcionist/actions/runs/46768221928> (job `verify`, conclusion `success`; `gh pr checks 80` showed `verify pending` while it ran, and `gh run view` shows `success` at the end). `gh run watch` lost its connection once at the very end (`operation timed out`), so the conclusion came from `gh run view --json`.
Step durations from the job's step timestamps:

| Step | Result | Time |
|---|---|---|
| `make setup` | success | 16 s |
| Install Playwright's Linux libraries | success | 3 min 09 s (189 s) |
| `make up` | success | 30 s |
| `make verify` | success | 6 min 31 s (391 s) |
| `make e2e` | success | 13 s |
| Job total | success | about 11 min (23:16:56 to 23:27:55 UTC) |

The "Install Playwright's Linux libraries" step ran `pnpm exec playwright install-deps chromium`; its log says `Switching to root user to install dependencies...` (so `sudo` works on the runner) and apt got and installed the libraries. The `make e2e` step log shows `Running 13 tests using 1 worker`, the 13 `✓` lines, `e2e cleanup: run 79b7a9fa: removed 2 users and 1 businesses, 0 left` and `13 passed (8.5s)`. The workflow diff against `origin/main` adds the two steps and comments only: grepping the added lines for `uses:`, `cache`, `secrets.` and `upload-artifact` finds only the comment "no browser cache". Both new steps carry `if: steps.changes.outputs.docs_only != 'true'`, so a docs-only pull request skips them (read from the `if:` lines, as the criterion allows). The cost numbers are now in `docs/references/github-actions.md` and the "Not verified" note in `docs/references/playwright.md` is updated (finding C2).

**AC 9 — journey: PASS.** Test 2 passes in `make e2e`. Read in `journey.spec.ts`: `expectHebrewRtl` on `/`, sign-up link by catalogue name, `/sign-up`, `/businesses`, empty state and create link, `Asia/Jerusalem` preselected, empty-name submit shows `errorNameRequired` and keeps `/businesses/new`, then the valid submit (fix-pass: `Europe/London`, `barbershop`) reaches `/businesses/<uuid>`; `reload()` is 200, `main` has computed `direction: rtl`, `h1` equals `Dashboard.title` with the name, `Asia/Jerusalem` absent, the zone has `dir="ltr"`. It bites: see QA-1 below.

**AC 10 — API 503 keeps everything: PASS.** Test 1 passes; the log shows the stub taking the call (`POST /v1/businesses failed: status=503 code=database_unavailable request_id=stub`). It bites: AC 2's mutation made it fail on the select's value.

**AC 11 — focus ring: PASS.** Tests 3 and 4 (`/` and `/en?x=1`) pass; the spec reads `outline-style`, width, offset and the `--ring` colour resolved in the page.

**AC 12 — Hebrew 404 Tab order: PASS.** Test 5 passes (404, `he`/`rtl`, Tab to the switch then to Home, `x` comparison, Decision 8 comment on line 49 of `keyboard.spec.ts`).

**AC 13 — `/en//sign-in`: PASS.** Tests 6 and 7 (308 with `location: /en/sign-in`; final page 200, `lang="en"`, `h1` = English `SignIn.title`).

**AC 14 — `%20` and `%E2%80%A8`: PASS.** Tests 8 and 9 (404, `lang="en"`, `dir="ltr"`, title `NotFound.pageTitle`).

**AC 15 — `//evil.example`: PASS.** Tests 10 to 13 (308 with `location` exactly `/evil.example`; `///evil.example` and `/\evil.example` also 308 to it; browser ends on the web origin at `/evil.example` with the Hebrew 404, `lang="he"`, `dir="rtl"`, title `NotFound.pageTitle`).

**AC 16 — clean clone: PASS.** `git worktree add .../scratchpad/t013-clean 1b87f9c --detach`, then in it (no `.env` at first; `make up` created it from `.env.example`):

```
$ make setup   -> exit 0
pnpm --config.verify-deps-before-run=error exec playwright install chromium
uv run --locked pre-commit install
make setup  ... 4.804 total
$ make up      -> exit 0
  ok    env       .env                                           created from .env.example; updated: SUPABASE_PUBLISHABLE_KEY, SUPABASE_SECRET_KEY, DATABASE_URL
STACK: up
make up  ... 6.229 total
$ make verify  -> exit 0
1032 passed, 1 skipped in 94.35s
753 passed, 1 skipped, 1 warning in 279.79s
234 passed in 69.13s
34 passed, 1 skipped in 0.28s
== build ==
RESULT: pass
make verify  ... 8:17.59 total
$ make e2e     -> exit 0
  ✓  13 [chromium] › tests/e2e/urls.spec.ts:59:1 › urls: //evil.example stays on this site and ends at the Hebrew 404 (122ms)
e2e cleanup: run 162a1bd7: removed 2 users and 1 businesses, 0 left
  13 passed (7.1s)
make e2e  12.27s user 3.35s system 112% cpu 13.937 total
```

Total time of `make e2e` in the clean clone: 13.9 s. `make up` was idempotent on the shared stack (6 s, no restart). The clean worktree was then removed (`git worktree remove --force`; `git worktree list | grep -c t013-clean` printed `0`). Note: `make setup` there reinstalled the shared pre-commit hook, which it does by design.

**AC 17 — scope fence: PASS.** `git diff --stat origin/main -- apps packages supabase scripts/verify.sh` printed nothing (and `origin/main` is an ancestor of the head).

**AC 18 — docs: PASS.** `grep -n "not implemented" docs/process/testing.md` matches only line 42 (the `phase-demo` skill text), not `make e2e`; line 41 says "`make e2e` is built since T013". `docs/references/playwright.md` exists and is listed in `docs/references/README.md` line 20. `README.md` line 65 and `CLAUDE.md` line 93 say `make e2e` works.

**Fix-pass claim: QA-1 mutation: PASS.** Changed line 123 of `apps/web/src/business/actions.ts` to `time_zone: "Asia/Jerusalem"` (diff: `-    time_zone: timeZone,` / `+    time_zone: "Asia/Jerusalem",`). `make e2e E2E_ARGS='-g journey'` exit `2`:

```
  ✘  1 [chromium] › tests/e2e/journey.spec.ts:11:1 › journey: sign up, create a business, see the dashboard in Hebrew RTL (6.6s)
e2e cleanup: run 0233bbb1: removed 1 users and 1 businesses, 0 left
    Error: expect(locator).toBeVisible() failed
    Locator: locator('main').getByText('Europe/London', { exact: true })
    Expected: visible
```

File restored; `git status --short apps` printed nothing; the same command then `1 passed (4.3s)`.

**Fix-pass claim: S1 env probe: PASS.** A temporary spec (`tests/e2e/zz-probe.spec.ts`, deleted afterwards; `git status --short` empty) ran `ps eww -ax` during a run started with the real `.env` loaded (so a real `DATABASE_URL`, not printed) plus `SUPABASE_SECRET_KEY=leak-secret AIBOS_PROBE=1 LEAKTOKEN=1 ANTHROPIC_API_KEY=leak-key` exported:

```
PROBE web processes=2 holds: DATABASE_URL=false SUPABASE_SECRET_KEY=false AIBOS_PROBE=false LEAKTOKEN=false ANTHROPIC_API_KEY=false
PROBE api processes=2 holds: DATABASE_URL=true SUPABASE_SECRET_KEY=true AIBOS_PROBE=true LEAKTOKEN=true ANTHROPIC_API_KEY=true
  ✓  1 [chromium] › tests/e2e/zz-probe.spec.ts:5:1 › probe: web servers hold no secret names (94ms)
  1 passed (2.6s)
```

The API row is the control (the probe can see a leak).

**Two things the brief did not list.**
1. `make e2e E2E_ARGS='-g "no such test xyz"'` (a typo in the filter): builds, starts servers, prints `Error: No tests found`, the teardown still runs (`removed 0 users and 0 businesses, 0 left`), exit `2` (make's `Error 1`). It fails rather than passing with zero tests. Good.
2. Ctrl-C (SIGINT) in the middle of a run: Playwright reports `1 interrupted, 12 did not run`, make exits `130`, the four pinned ports are free afterwards, and `e2e-` users count is `0`. Good. A `kill -9` was not tried (the docs already say a killed run's users wait for the next sweep).

**Definition of done (applies: every task, and `ui`).**
- Every acceptance criterion shown working with evidence: met (above).
- `make verify` passes on the branch, output pasted: met (twice, plus the clean clone; one environment retry explained in AC 7).
- New behaviour has tests: met (13 tests; mutations show they bite).
- Review panel ran its one round: the Review section exists and the fix pass answers it. The "no open blocker or major finding" line is for the orchestrator to confirm: the fix pass lists QA-2, QA-4, UX 5 and QA-8 as "not fixed here" (follow-ups); the verifier did not judge their severity. NOT CONFIRMED by me.
- Nothing outside scope changed: met (AC 17).
- No secrets or commented-out code added: `make verify` ran `secrets` (`no leaks found`); met.
- Docs the change made untrue are updated: met (AC 18; the CI numbers and the `install-deps` note were filled in here).
- Pull request merged with green CI, board row `done`, Outcome section: NOT MET yet. CI is green on run 46768221928 at head `1b87f9c`, but the pull request is a draft and not merged, and the Outcome is the orchestrator's. The CI run covers the head before this verification commit; a new run starts on the push (docs-only change under `docs/` and `tasks/`, which the workflow treats as docs-only).
- `ui`: `ux-reviewer` ran (see the Review section); findings closed in the fix pass except UX 5. Hebrew RTL and English, phone and desktop widths, and screenshots for the screens are not this task's job (the task adds no screen); no screenshots were taken. Empty, loading and error states, labels and keyboard reach are exercised by the journey, the create-error test and the keyboard tests.

Definition-of-done lines not met: (1) merged PR / board row `done` / Outcome (orchestrator, after merge); (2) the "no open major finding" line is for the orchestrator to confirm because of the follow-up items listed above.

---

## Outcome — written by the orchestrator

- Merged as: #80 (c86bf33), squash, 2026-12-02. CI `verify` green on head f618920
  (https://github.com/giladmeidan/ai_recepcionist/actions/runs/46778351288).
- Orchestrator check, 2026-12-02: `make verify` on head `a393737` in this worktree, `RESULT: pass`,
  no SKIP stage (web 1260, integration 753 passed / 1 skipped, tenant-isolation 234); `make e2e` on
  the same head, `13 passed (6.4s)`, cleanup `removed 2 users and 1 businesses, 0 left`.
- Follow-up tasks created: T093 (real-browser status checks addressed to T013 but not on its row,
  with QA-2's two cases), T094 (Hebrew label for the time zone on the dashboard, UX note 5).
  T092 is reserved for T029 part B.
- Docs, rules or skills changed because of what we learned: `docs/process/definition_of_done.md`
  `ui` block: "`make e2e` passes" for a task that touches `apps/web` or an API route the journey uses.
  `HANDOFF.md` and `tasks/BOARD.md` updated. Not adopted: a follow-up for CI time (the job grew to
  about 11 min, 3 min of it Playwright's apt step); runners are free on this public repo.

- Decisions: T018 Tab order on the Hebrew 404 is accepted as is (switch, then Home);
  orchestrator-chosen under owner delegation, 2026-12-02. No skip-link row now.

**Proposed by the task session after review and verification (for the orchestrator; not on the board):**
- The planner's follow-up row below should also take QA-2's extra cases: a second user cannot open
  the first user's `/businesses/<id>` (404), and signed-out `/businesses` redirects to sign-in.
- Optional product row for the owner (UX note 5): the dashboard shows the raw IANA time zone
  (`Europe/London`) to a Hebrew-speaking owner; decide whether a Hebrew label is wanted (`apps/web`).
- Known limits, recorded in `docs/process/testing.md`: one `make e2e` per worktree at a time (it
  shares `apps/web/.next` with `make build`/`make verify`); a killed run's users stay until the next
  run's one-hour sweep (QA-4).
- CI cost: the `verify` job grew to about 11 min (run 46768221928): Playwright's Linux libraries
  3 min 09 s, `make e2e` 13 s. If CI time matters, a follow-up could look at the apt step.
- `.prettierignore` now names `apps/api/tests/llm/cassettes/` (two recorded cassettes fail prettier
  and are not reformatted); the old `tests/` line had hidden them.

**Proposed by the planner (for the orchestrator to number and apply; not on the board):**
- Follow-up row:
  `| T0xx | Real-browser status checks addressed to T013 but not on its row: \`/businesses/<random uuid>\` is a real 404 (T046 QA-5); \`/businesses/new\` signed out is a real 307 to sign-in (T072 QA-7); a double click on create makes one business, and a create posted with a foreign \`Origin\` is refused (T072 QA-4) | \`ui\` | T013 | \`tests/e2e\` | todo |`
- Proposed `HANDOFF.md` line once merged: "`make e2e` works (T013). It builds the web app, starts its
  own API, web and a 503 stub on free ports, and runs Playwright Chromium. CI runs it in the `verify`
  job after `make verify`. Run `make setup` once for the browser. Web tasks run `make e2e` before
  review."
- If the orchestrator agrees: add "`make e2e` passes, for a task that touches `apps/web` or an API
  route the journey uses" to the `ui` block of `docs/process/definition_of_done.md`.
