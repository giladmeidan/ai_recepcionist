# Playwright (end-to-end tests, `make e2e`)

Last verified: 2026-12-02 (task T013: the planner read the Playwright documentation and npm; the
builder ran the suite on macOS with Node 24 and read the installed `playwright-core` 1.65.1 source)

## Use this when
Changing `tests/e2e`, the `make e2e` target, the Playwright step in `.github/workflows/ci.yml`, or
the Playwright version.

## Version used here
- **`@playwright/test` 1.65.1**, pinned exactly, a devDependency of the **root** `package.json`
  (`tests/e2e` is not a pnpm workspace package, so `make test` never runs it as a unit test).
- 1.65.2 is the latest on npm (published 2026-12-01 17:55 UTC; `npm view @playwright/test time`),
  but pnpm 12's release-age gate refused it as too new, and pnpm would have added
  `minimumReleaseAgeExclude` entries to `pnpm-workspace.yaml`. 1.65.1 (2026-11-13) installs with no
  exception. Bumping to a newer patch is a one-line change once it is old enough.
- Needs Node 20 or newer; this repo runs Node 24.
- No install script needs approval: `allowBuilds` in `pnpm-workspace.yaml` is unchanged.

## Facts the suite relies on
Sources: [webServer](https://playwright.dev/docs/test-webserver), [CI](https://playwright.dev/docs/ci),
[browsers](https://playwright.dev/docs/browsers),
[global setup and teardown](https://playwright.dev/docs/test-global-setup-teardown), read 2026-12-02.

- **`webServer` is an array.** Each entry has `command`, `url` (ready on a 2xx, 3xx, 400, 401, 402
  or 403; `port` is deprecated), `timeout` (default 60000), `cwd` (default: the config's directory),
  `env`, `stdout` (default `ignore`) and `stderr` (default `pipe`).
- **`env` is merged over the caller's environment, never a replacement.** Playwright 1.65.1
  (`lib/runner/index.js`) starts a server with `{ ...DEFAULT_ENVIRONMENT_VARIABLES, ...process.env,
  ...env }` (and `PLAYWRIGHT_TEST=1`). So `env` can add or override a variable but cannot remove one:
  a key left out of `env` still reaches the server. To keep a secret from the web servers, the
  command runs under `env -u NAME ...`, which unsets it (see "Observed" below).
- **`reuseExistingServer: false`** makes Playwright throw if something already listens on the url.
  Observed: `Error: http://127.0.0.1:3199/ is already used, make sure that nothing is running on the
  port/url or set reuseExistingServer:true in config.webServer.` and no test ran.
- **`gracefulShutdown`** is SIGKILL of the process group unless set; this repo sets
  `{ signal: "SIGTERM", timeout: 5000 }`. Observed: after every run, passed or failed, nothing
  listens on the four ports.
- **CI:** use `playwright install --with-deps`; "Caching browser binaries is not recommended"
  (restoring is as slow as downloading, and OS dependencies cannot be cached); `workers: 1`
  (Playwright's advice for stability; this repo runs files side by side since T240, measured: `docs/process/testing.md`);
  headless is the default.
- **Browsers:** `install chromium` installs Chromium and the headless shell (the headless shell is
  what `headless: true` runs; `--only-shell` skips the full Chromium, which would break `--headed`
  and `--ui`). `install-deps chromium` installs only the OS libraries. The cache is
  `~/Library/Caches/ms-playwright` (macOS) or `~/.cache/ms-playwright` (Linux);
  `PLAYWRIGHT_BROWSERS_PATH` moves it. A second `playwright install chromium` downloads nothing.
- **Global setup** may set `process.env` values that the tests read. Observed: a tag made in
  `globalSetup` is visible in the worker processes.

## Observed in this repo (T013)
- **`globalTeardown` runs after failing tests.** The mutation run of the create-error test failed
  and still printed `e2e cleanup: run <tag>: removed <n> users and <n> businesses, 0 left`. It does not run when a
  `webServer` fails to start (the port-clash run printed no cleanup line, and made no users).
- **Two `next start` processes of one build run side by side cleanly** on different ports
  (`-p <port>` after `run start`; the script is `next start -H 127.0.0.1`).
- **`request.get` sends raw paths unchanged.** `//evil.example` and `/en/sign-in%E2%80%A8` reach the
  server as written: each spec asserts `response.url()` equals the URL it asked for, and
  `curl --path-as-is` against the same build gives the same statuses and `location` headers
  (308 to `/en/sign-in`, 308 to `/evil.example`, 404, 404).
- **`install-deps` uses `sudo` itself.** In `playwright-core` 1.65.1 (`lib/coreBundle.js`), when
  the user is not root and `sudo` exists, it runs the apt commands as `sudo -- sh -c ...`. The CI
  step (only in the leg that runs e2e) is therefore a plain `pnpm exec playwright install-deps chromium`. Its first run on a real
  runner is shown by the pull request's CI run.
- **The web servers' environment is stripped of secrets.** `make e2e` starts them as `env -u
  SUPABASE_SECRET_KEY -u DATABASE_URL -u ANTHROPIC_API_KEY -u GOOGLE_OAUTH_CLIENT_SECRET -u ... pnpm
  ... start`, adding every variable under `AIBOS_` or named like a secret, password, token or API
  key. Checked live: with `DATABASE_URL`, `SUPABASE_SECRET_KEY` and an `AIBOS_` variable exported, the
  `next-server` processes' environments (`ps eww`) hold none of them, while the API server (which
  needs its own settings) is left alone.
- **A visually hidden radio cannot be `check()`ed.** The category toggles' radios are `sr-only`, so
  `locator.check()` waits for a hit target until the test times out. Click the label text instead
  and assert `toBeChecked()` on the radio (`chooseCategory` in `tests/e2e/support/auth.ts`).
- **A server action is not visible to `page.route()`.** It runs on the Next server. To get a real
  503 the suite starts a second web server whose `API_BASE_URL` is a stub (see
  `docs/process/testing.md`, "End-to-end (T013)"). The web app reads `API_BASE_URL` from the process
  environment first, so a variable set by `webServer.env` wins over the root `.env`.
- **Playwright's config files load as CommonJS here** (the root `package.json` has no
  `"type": "module"`), so they use `__dirname`.
- The `list` reporter only: the HTML reporter writes `playwright-report/` full of JavaScript, and
  ESLint's flat config does not read `.gitignore`.

- **Mail goes through Mailpit, one address at a time** (T092, `tests/e2e/support/mailpit.ts`). The helper
  searches and deletes only `to:"<this run's address>"` and refuses any other shape, because the mailbox
  is shared and an empty `to:` matches everything. A spec that makes Auth send mail adds its address
  to `MAIL_RECIPIENTS` in `global-teardown.ts`. Never print the link: it holds a token.

## Gotchas
- `.prettierignore` once listed `tests/`, which as a gitignore-style pattern matched every `tests`
  folder at any depth. Dropping it for `tests/e2e` made prettier see the recorded model responses in
  `apps/api/tests/llm/cassettes/`, which are now named there instead.
- ESLint knows no Node globals in `.mjs` files: import `process` and `console` from `node:process`
  and `node:console`.
- Never put a bare `//host` in a test URL: a browser or `new URL` reads it as another host. Use a
  full `http://127.0.0.1:<port>//evil.example`.

## Supply chain
The browser revision is chosen by the Playwright version, and the npm package's integrity is checked
by the lockfile. The Chromium download itself (from Playwright's CDN, over HTTPS) has no checksum
pinned in this repo: it is trusted only through the Playwright version pin, unlike gitleaks in
`ci.yml`, which has a SHA-256. Pinning the binary would need an owner decision.

## Cost
Free: no account, no service. The first `make setup` downloads Chromium and its headless shell
(about 280 MB on macOS). CI minutes are free on this public repo.

## Not verified
- Nothing about the runner is left open from the first CI run (46768221928). The timings are in
  `github-actions.md` "Cost" (OS libraries 189 s, `make e2e` 13 s). On `ubuntu-24.04`, `install-deps`
  did use `sudo`: its log says "Switching to root user to install dependencies..." and the step
  passed (the switch implies the step itself ran as a non-root user).
