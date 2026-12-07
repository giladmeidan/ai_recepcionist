// Whether Auth offers Google (T215, decision 4): the answer follows Auth's public settings, off and
// unreadable are the same, and a call is not made on every page view.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TEST_SUPABASE_ENV } from "./test-support";

const request = vi.hoisted(() => ({ headers: new Headers() }));
vi.mock("next/headers", () => ({ headers: async () => request.headers }));

import { AUTH_DOWN_HEADER } from "./auth-timeout";
import {
  isGoogleEnabled,
  resetAuthSettings,
  SETTINGS_KEEP_FAILED_MS,
  SETTINGS_KEEP_MS,
} from "./auth-settings";

const settings = (google: unknown) => Response.json({ external: { google, email: true } });

beforeEach(() => {
  request.headers = new Headers();
  for (const [k, v] of Object.entries(TEST_SUPABASE_ENV)) vi.stubEnv(k, v);
  resetAuthSettings();
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

function stub(...answers: (() => Response | Promise<Response>)[]) {
  const fetchStub = vi.fn<typeof fetch>(async () => {
    const answer = answers.shift() ?? answers.at(-1);
    return answer!();
  });
  vi.stubGlobal("fetch", fetchStub);
  return fetchStub;
}

describe("the proxy found Auth down in this request", () => {
  it("is off at once, with no call", async () => {
    request.headers = new Headers({ [AUTH_DOWN_HEADER]: "1" });
    const fetchStub = stub(() => settings(true));
    expect(await isGoogleEnabled()).toBe(false);
    expect(fetchStub).not.toHaveBeenCalled();
  });
});

describe("what Auth says", () => {
  it("on: true, from the settings address, with the key and a deadline", async () => {
    const fetchStub = stub(() => settings(true));
    expect(await isGoogleEnabled()).toBe(true);
    const [url, init] = fetchStub.mock.calls[0]!;
    expect(String(url)).toBe("http://127.0.0.1:54321/auth/v1/settings");
    expect(new Headers(init?.headers).get("apikey")).toBe("sb_publishable_testvalue");
    expect(init?.signal).toBeInstanceOf(AbortSignal);
    expect(init?.cache).toBe("no-store");
  });

  it.each([
    ["off", () => settings(false)],
    ["a string, not true", () => settings("true")],
    ["no external block", () => Response.json({})],
    ["not JSON", () => new Response("<html>")],
    ["a 500", () => new Response("", { status: 500 })],
    [
      "no answer in time",
      () => {
        throw new DOMException("timeout", "TimeoutError");
      },
    ],
    [
      "a refused connection",
      () => {
        throw new TypeError("fetch failed");
      },
    ],
  ])("%s: false", async (_name, answer) => {
    stub(answer);
    expect(await isGoogleEnabled()).toBe(false);
  });

  it("no Supabase configuration: false, and Auth is not asked", async () => {
    vi.stubEnv("SUPABASE_URL", "");
    const fetchStub = stub(() => settings(true));
    expect(await isGoogleEnabled()).toBe(false);
    expect(fetchStub).not.toHaveBeenCalled();
  });
});

describe("kept briefly", () => {
  it("a good answer is reused until it is old, then asked again", async () => {
    const fetchStub = stub(
      () => settings(true),
      () => settings(false),
    );
    expect(await isGoogleEnabled()).toBe(true);
    vi.setSystemTime(Date.now() + SETTINGS_KEEP_MS - 1);
    expect(await isGoogleEnabled()).toBe(true);
    expect(fetchStub).toHaveBeenCalledTimes(1);
    vi.setSystemTime(Date.now() + 2);
    expect(await isGoogleEnabled()).toBe(false);
    expect(fetchStub).toHaveBeenCalledTimes(2);
  });

  it("an unreadable answer is kept for less, so the button returns soon after Auth does", async () => {
    expect(SETTINGS_KEEP_FAILED_MS).toBeLessThan(SETTINGS_KEEP_MS);
    const fetchStub = stub(
      () => new Response("", { status: 503 }),
      () => settings(true),
    );
    expect(await isGoogleEnabled()).toBe(false);
    expect(await isGoogleEnabled()).toBe(false);
    expect(fetchStub).toHaveBeenCalledTimes(1);
    vi.setSystemTime(Date.now() + SETTINGS_KEEP_FAILED_MS + 1);
    expect(await isGoogleEnabled()).toBe(true);
  });

  it("two reads at once make one call", async () => {
    const fetchStub = stub(() => settings(true));
    expect(await Promise.all([isGoogleEnabled(), isGoogleEnabled()])).toEqual([true, true]);
    expect(fetchStub).toHaveBeenCalledTimes(1);
  });

  it("a changed Supabase address is not answered from the old one's answer", async () => {
    stub(() => settings(true));
    expect(await isGoogleEnabled()).toBe(true);
    vi.stubEnv("SUPABASE_URL", "http://127.0.0.1:55555");
    const fetchStub = stub(() => settings(false));
    expect(await isGoogleEnabled()).toBe(false);
    expect(fetchStub).toHaveBeenCalledTimes(1);
  });
});

describe("the log", () => {
  it("a failure logs a status or an error's name, never its message", async () => {
    stub(() => {
      throw new TypeError("fetch failed for http://127.0.0.1:54321/SECRET");
    });
    await isGoogleEnabled();
    expect(vi.mocked(console.error).mock.calls.map(([l]) => String(l))).toEqual([
      "[web] auth settings: TypeError",
    ]);
  });
});
