import { randomBytes } from "node:crypto";
import path from "node:path";
import { defineConfig } from "@playwright/test";
import { cloudBrowser } from "./support/cloud-browser.mjs";
import { ports } from "./support/ports";

// `make e2e` builds the web app, picks six free ports and runs this. Seven processes, six of them on
// 127.0.0.1 (the last two are T233's, for the project `chromium-v2`: a second API with `SETUP_AGENT_V2=1`, and a web
// server of the same build that talks to it): the API (with a scripted model, `support/chat_api.py`), the job worker (a scripted reading of documents, T206), the web app (a production build), a stub that answers every /v1 write with
// 503 and passes reads to the API, and a second web server of the same build that talks to the stub. Playwright starts them,
// waits until each answers, and stops them whatever the result. See docs/process/testing.md.
const root = path.resolve(__dirname, "../..");
const api = `http://127.0.0.1:${ports.api}`;
const stub = `http://127.0.0.1:${ports.stub}`;
const apiV2 = `http://127.0.0.1:${ports.apiV2}`;
const PNPM = ["pnpm", "--config.verify-deps-before-run=error", "--filter", "@aibos/web"];

// The web servers must never see a secret from the caller's shell (the web app reads none; its
// root .env loader is an allowlist, but a variable in the environment would bypass it). Playwright
// merges `process.env` into every server's environment itself (`{ ...process.env, ...env }`), so
// removing a key from `env` would do nothing. The command runs under `env -u KEY ...` instead,
// which really unsets them: the fixed names of this project, anything under AIBOS_, and any name
// that looks like a secret. The public SUPABASE_PUBLISHABLE_KEY is kept.
const SECRET_NAMES = [
  "SUPABASE_SECRET_KEY",
  "DATABASE_URL",
  "WORKER_DATABASE_URL",
  "ANTHROPIC_API_KEY",
  "GOOGLE_OAUTH_CLIENT_SECRET",
];
const looksSecret = (name: string) => /^AIBOS_|SECRET|PASSWORD|TOKEN|API_KEY/i.test(name);
const unsetSecrets = [
  ...new Set([...SECRET_NAMES, ...Object.keys(process.env).filter(looksSecret)]),
]
  .filter((name) => /^[A-Za-z_][A-Za-z0-9_]*$/.test(name))
  .map((name) => `-u ${name}`)
  .join(" ");
// T303: the API's fake Google (`GOOGLE_CALENDAR_FAKE=1`, which needs an explicit `APP_ENV=local`): every call to
// Google goes to an in-process fake, so no run reaches Google. Its credentials key is made here for this run only (never
// the machine's key from the root .env), the client id and secret are emptied (the fake needs none), and Google returns
// the browser to this run's own web server, whose callback is the one under test. `integrations.spec.ts` plays
// Google's page itself by intercepting `https://accounts.google.com/`.
const credentialsKey = `CONNECTION_CREDENTIALS_KEY=e2e:${randomBytes(32).toString("base64url")}`;
const googleFake = [
  "APP_ENV=local",
  "GOOGLE_CALENDAR_FAKE=1",
  credentialsKey,
  "GOOGLE_OAUTH_CLIENT_ID=",
  "GOOGLE_OAUTH_CLIENT_SECRET=",
  `GOOGLE_CALENDAR_REDIRECT_URI=http://127.0.0.1:${ports.web}/auth/google-calendar`,
].join(" ");

// T309: the API's WhatsApp webhook, on for the first API only, with the two committed TEST values (the same as `make start`
// gives it, never a real secret): `support/whatsapp_customer.py` signs a customer's message with the app secret and posts
// it, as the simulator's window does, so a spec seeds a chat by the real path (webhook, job, scripted receptionist).
const whatsappTest = [
  "WHATSAPP_WEBHOOK_ENABLED=1",
  "WHATSAPP_APP_SECRET=local-test-app-secret",
  "WHATSAPP_VERIFY_TOKEN=local-test-verify-token",
].join(" ");

// T318: the API's permissive fake Graph (`WHATSAPP_GRAPH_FAKE=1`, local only like the fake Google, so it rides on the same
// `APP_ENV=local` and credentials key): the token the spec types decides what Meta "answers" (`fake-token` proves any
// number, `fake-token-refused`, `fake-token-down`, a number id starting `999` is unknown), so no run reaches Meta and the
// spec needs no state shared with the API's process. First API only.
const whatsappGraphFake = "WHATSAPP_GRAPH_FAKE=1";

// T460: the demo payment gateway (local only), for the first API and the worker, as `make start` gives them: "חיוב" can
// add a card on the marked test page, and the worker saves it and charges it (its billing tick every 2 s).
const demoPayments = "PAYMENTS_DEMO=1";

// API_BASE_URL is set explicitly: the root .env points at `make start`'s API.
const startWeb = (port: number) =>
  `env ${unsetSecrets} ${[...PNPM, "--fail-if-no-match", "run", "start", "-p", String(port)].join(" ")}`;

// T240: spec FILES run side by side, one worker each; the tests inside a file keep their order (`fullyParallel: false`).
// Every test makes its own users (`emailOf`, unique names) and businesses, so files share nothing but the servers.
// `E2E_WORKERS=<n>` overrides the number (`E2E_WORKERS=1 make e2e` runs them one by one, as before T240).
// 3: of 2 and 3, the faster one locally (2.5 min against 3.2; 5.8 with 1), green twice (T240 build log).
const DEFAULT_WORKERS = 3;
function e2eWorkers(): number {
  const raw = process.env.E2E_WORKERS;
  if (raw === undefined || raw === "") return DEFAULT_WORKERS;
  const n = Number(raw);
  if (!Number.isInteger(n) || n < 1)
    throw new Error(`E2E_WORKERS must be a whole number of at least 1, not "${raw}"`);
  return n;
}

// Never reuse a server, so a port that is taken fails loudly instead of testing somebody else's app.
const common = {
  cwd: root,
  reuseExistingServer: false,
  timeout: 120_000,
  gracefulShutdown: { signal: "SIGTERM" as const, timeout: 5_000 },
  stderr: "pipe" as const,
};

export default defineConfig({
  testDir: __dirname,
  testMatch: "*.spec.ts",
  outputDir: path.join(__dirname, "test-results"),
  globalSetup: "./support/global-setup.ts",
  globalTeardown: "./support/global-teardown.ts",
  fullyParallel: false,
  workers: e2eWorkers(),
  retries: 0,
  forbidOnly: true,
  reporter: "list",
  use: {
    baseURL: `http://127.0.0.1:${ports.web}`,
    headless: true,
    launchOptions: { executablePath: cloudBrowser },
    viewport: { width: 1280, height: 720 },
    trace: "retain-on-failure",
  },
  // `setup-v2.spec.ts` runs against the API with the flag on and nothing else does; the flag is one per process
  // (T233, ADR-035), so it is a project of its own, with its own base URL.
  projects: [
    { name: "chromium", testIgnore: /setup-v2\.spec\.ts/, use: { browserName: "chromium" } },
    {
      name: "chromium-v2",
      testMatch: /setup-v2\.spec\.ts/,
      use: { browserName: "chromium", baseURL: `http://127.0.0.1:${ports.webV2}` },
    },
  ],
  webServer: [
    {
      ...common,
      // Not `aibos_api.app:create_app`: that factory builds the real Claude port from the root .env.
      // `chat_api` is the same app with a scripted model, so a run can never read the key or spend. The key is
      // also taken out of this process's environment, like the web servers' (nothing here reads it). The setup agent's
      // flag is pinned off: a `SETUP_AGENT_V2=1` in the root `.env` or the shell must not turn every v1 spec into a
      // v2 run (the `chromium` project proves the flag-off path). The second receptionist's (`RECEPTIONIST_V2`, T344)
      // is pinned off the same way, here and below: the journeys are v1's.
      command: `env -u ANTHROPIC_API_KEY ${googleFake} ${whatsappTest} ${whatsappGraphFake} ${demoPayments} SETUP_AGENT_V2=0 RECEPTIONIST_V2=0 uv run --locked --all-packages uvicorn --app-dir tests/e2e/support --factory chat_api:build_app --host 127.0.0.1 --port ${ports.api} --timeout-graceful-shutdown 2`,
      url: `${api}/health`,
    },
    {
      ...common,
      // The same API with the setup agent's v2 turn on (`SETUP_AGENT_V2`, read once per process).
      command: `env -u ANTHROPIC_API_KEY ${googleFake} SETUP_AGENT_V2=1 RECEPTIONIST_V2=0 uv run --locked --all-packages uvicorn --app-dir tests/e2e/support --factory chat_api:build_app --host 127.0.0.1 --port ${ports.apiV2} --timeout-graceful-shutdown 2`,
      url: `${apiV2}/health`,
    },
    {
      ...common,
      // The job worker with a scripted reading of documents (T206) and websites (T207, `support/e2e_worker.py`): it
      // logs "worker started" when it takes jobs. The same key rule as the API's. `APP_ENV=local` and
      // `WEBSITE_DEMO_SITES=1` give it the invented `.example` sites, read from files with no network (a worker
      // without them reads websites through the guarded fetcher, which a test must never do).
      command: `env -u ANTHROPIC_API_KEY APP_ENV=local ${credentialsKey} ${demoPayments} BILLING_TICK_SECONDS=2 WEBSITE_DEMO_SITES=1 WHATSAPP_QUIET_GAP_SECONDS=0 RECEPTIONIST_V2=0 uv run --locked --all-packages python tests/e2e/support/e2e_worker.py`,
      wait: { stdout: /worker started/ },
    },
    {
      ...common,
      command: `node tests/e2e/support/api-503-stub.mjs ${ports.stub} ${ports.api}`,
      url: stub,
    },
    {
      ...common,
      command: startWeb(ports.web),
      url: `http://127.0.0.1:${ports.web}/`,
      env: { API_BASE_URL: api },
    },
    {
      ...common,
      command: startWeb(ports.webDown),
      url: `http://127.0.0.1:${ports.webDown}/`,
      env: { API_BASE_URL: stub },
    },
    {
      ...common,
      command: startWeb(ports.webV2),
      url: `http://127.0.0.1:${ports.webV2}/`,
      env: { API_BASE_URL: apiV2 },
    },
  ],
});
