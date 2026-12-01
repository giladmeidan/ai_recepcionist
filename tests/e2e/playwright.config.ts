import path from "node:path";
import { defineConfig } from "@playwright/test";
import { ports } from "./support/ports";

// `make e2e` builds the web app, picks four free ports and runs this. Four processes, all on
// 127.0.0.1: the API, the web app (a production build), a stub that answers every /v1 call with
// 503, and a second web server of the same build that talks to the stub. Playwright starts them,
// waits until each answers, and stops them whatever the result. See docs/process/testing.md.
const root = path.resolve(__dirname, "../..");
const api = `http://127.0.0.1:${ports.api}`;
const stub = `http://127.0.0.1:${ports.stub}`;
const PNPM = ["pnpm", "--config.verify-deps-before-run=error", "--filter", "@aibos/web"];
const startWeb = (port: number) =>
  [...PNPM, "--fail-if-no-match", "run", "start", "-p", String(port)].join(" ");

// Never reuse a server, so a port that is taken fails loudly instead of testing somebody else's
// app. The web servers get API_BASE_URL explicitly: the root .env points at `make start`'s API.
const envWith = (apiBaseUrl: string): Record<string, string> => ({
  ...(Object.fromEntries(
    Object.entries(process.env).filter(
      (entry): entry is [string, string] => entry[1] !== undefined,
    ),
  ) as Record<string, string>),
  API_BASE_URL: apiBaseUrl,
});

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
  workers: 1,
  retries: 0,
  forbidOnly: true,
  reporter: "list",
  use: {
    baseURL: `http://127.0.0.1:${ports.web}`,
    headless: true,
    viewport: { width: 1280, height: 720 },
    trace: "retain-on-failure",
  },
  projects: [{ name: "chromium", use: { browserName: "chromium" } }],
  webServer: [
    {
      ...common,
      command: `uv run --locked --all-packages uvicorn --factory aibos_api.app:create_app --host 127.0.0.1 --port ${ports.api}`,
      url: `${api}/health`,
    },
    {
      ...common,
      command: `node tests/e2e/support/api-503-stub.mjs ${ports.stub}`,
      url: stub,
    },
    {
      ...common,
      command: startWeb(ports.web),
      url: `http://127.0.0.1:${ports.web}/`,
      env: envWith(api),
    },
    {
      ...common,
      command: startWeb(ports.webDown),
      url: `http://127.0.0.1:${ports.webDown}/`,
      env: envWith(stub),
    },
  ],
});
