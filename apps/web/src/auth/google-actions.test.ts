// What the start action does with the answer of `signInWithOAuth` (T215). The library is stubbed
// here, so the answer can be anything; the real library's answer is in google-real-library.test.ts.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fakeCookieStore, redirectTarget, resetSsr, ssr, TEST_SUPABASE_ENV } from "./test-support";

vi.mock("@supabase/ssr", async () => (await import("./test-support")).ssrModule);
const store = vi.hoisted(() => ({ current: undefined as unknown, headers: new Headers() }));
vi.mock("next/headers", () => ({
  cookies: async () => store.current,
  headers: async () => store.headers,
}));
vi.mock("./auth-settings", () => ({ isGoogleEnabled: async () => true }));

import { startGoogleAction } from "./google-actions";

const ORIGIN = "http://127.0.0.1:3092";
const AUTHORIZE = "http://127.0.0.1:54321/auth/v1/authorize?provider=google";

async function press() {
  let state: unknown;
  const target = await redirectTarget(async () => {
    state = await startGoogleAction({ error: null }, new FormData());
  });
  return { target, state };
}

beforeEach(() => {
  resetSsr();
  store.current = fakeCookieStore();
  store.headers = new Headers({ origin: ORIGIN, host: "127.0.0.1:3092" });
  for (const [k, v] of Object.entries(TEST_SUPABASE_ENV)) vi.stubEnv(k, v);
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

describe("startGoogleAction: what the library answers", () => {
  it("sends the browser to the address when it is Auth's /authorize", async () => {
    ssr.signInWithOAuth.mockResolvedValue({ data: { url: AUTHORIZE }, error: null });
    expect(await press()).toEqual({ target: AUTHORIZE, state: undefined });
  });

  it.each([
    ["another host", "https://evil.example/"],
    ["Auth's host, another path", "http://127.0.0.1:54321/auth/v1/settings"],
    ["no address", null],
  ])("%s: the notice, no redirect", async (_name, url) => {
    ssr.signInWithOAuth.mockResolvedValue({ data: { url }, error: null });
    expect(await press()).toEqual({ target: null, state: { error: "googleUnavailable" } });
  });

  it("an error from the library: the notice, and only its name is logged", async () => {
    const error = Object.assign(new Error("secret detail for a@example.com"), {
      name: "AuthApiError",
      status: 500,
    });
    ssr.signInWithOAuth.mockResolvedValue({ data: { provider: "google", url: null }, error });
    expect(await press()).toEqual({ target: null, state: { error: "googleUnavailable" } });
    const lines = vi.mocked(console.error).mock.calls.map((call) => call.map(String).join(" "));
    expect(lines.join("\n")).toContain("[web] google start: AuthApiError");
    expect(lines.join("\n")).not.toContain("a@example.com");
  });

  it("a throw from the library: the notice", async () => {
    ssr.signInWithOAuth.mockRejectedValue(new TypeError("fetch failed"));
    expect(await press()).toEqual({ target: null, state: { error: "googleUnavailable" } });
    expect(vi.mocked(console.error)).toHaveBeenCalledTimes(1);
  });
});

describe("startGoogleAction: the request's Origin must name this host", () => {
  it.each([
    ["a foreign Origin", { origin: "https://evil.example", host: "127.0.0.1:3092" }],
    ["no Host at all", { origin: ORIGIN }],
    ["another port", { origin: ORIGIN, host: "127.0.0.1:3000" }],
  ])("%s: the notice and no call to the library", async (_name, headers) => {
    store.headers = new Headers(headers);
    expect(await press()).toEqual({ target: null, state: { error: "googleUnavailable" } });
    expect(ssr.signInWithOAuth).not.toHaveBeenCalled();
  });

  it("the host a proxy forwarded counts, else Host", async () => {
    ssr.signInWithOAuth.mockResolvedValue({ data: { url: AUTHORIZE }, error: null });
    store.headers = new Headers({
      origin: "https://app.example",
      host: "127.0.0.1:3092",
      "x-forwarded-host": "app.example, other.example",
    });
    expect((await press()).target).toBe(AUTHORIZE);
    expect(ssr.signInWithOAuth.mock.calls[0]?.[0]).toMatchObject({
      options: { redirectTo: expect.stringContaining("https://app.example/") },
    });
  });
});
