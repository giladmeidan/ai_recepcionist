// The start of "Continue with Google" with the REAL `@supabase/ssr` and auth-js: only `next/headers`
// (the cookie store and the request headers) and the global `fetch` (Auth) are replaced (T215). It
// pins what the design rests on: the address the browser is sent to, the verifier cookie the library
// writes, and a start that never reads, refreshes or clears the session in the jar.
import { createServerClient } from "@supabase/ssr";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fakeCookieStore, redirectTarget, TEST_SUPABASE_ENV } from "./test-support";

const store = vi.hoisted(() => ({ current: undefined as unknown, headers: new Headers() }));
vi.mock("next/headers", () => ({
  cookies: async () => store.current,
  headers: async () => store.headers,
}));

import { resetAuthSettings } from "./auth-settings";
import { AUTH_DOWN_HEADER } from "./auth-timeout";
import { startGoogleAction } from "./google-actions";
import type { GoogleStartState } from "./google";

const SUPABASE_URL = "http://127.0.0.1:54321";
const ORIGIN = "http://127.0.0.1:3092";
const HOST = "127.0.0.1:3092";
const SESSION_NAME = /^sb-127-auth-token(\.\d+)?$/;
const VERIFIER_NAME = /^sb-127-auth-token(-flows?(-[\w-]+)?)?-code-verifier$/;
const EMPTY: GoogleStartState = { error: null };
const UNAVAILABLE: GoogleStartState = { error: "googleUnavailable" };

type Jar = ReturnType<typeof fakeCookieStore>;
const jar = () => store.current as Jar;
const names = () => [...jar().jar.keys()].sort();

const b64u = (value: string) => Buffer.from(value).toString("base64url");
const now = () => Math.floor(Date.now() / 1000);
const unsignedJwt = (sub: string, exp: number) =>
  `${b64u('{"alg":"ES256","typ":"JWT","kid":"k"}')}.${b64u(
    JSON.stringify({ sub, aud: "authenticated", role: "authenticated", exp }),
  )}.sig`;
function sessionBody(who: string, expiresAt: number) {
  return {
    access_token: unsignedJwt(who, expiresAt),
    token_type: "bearer",
    expires_in: 3600,
    expires_at: expiresAt,
    refresh_token: `refresh-of-${who}`,
    user: { id: who, aud: "authenticated", role: "authenticated", app_metadata: {} },
  };
}

type Answers = {
  settings?: () => Response;
  refresh?: () => Response;
  password?: () => Response;
};

// Replaces `fetch` for Auth: the public settings, and the calls a session could trigger. Any call
// without an answer is recorded and fails like a refused connection.
function stubAuth(answers: Answers) {
  const calls: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn<typeof fetch>(async (input) => {
      const url = new URL(String(input));
      const key = url.pathname.endsWith("/settings")
        ? "settings"
        : url.pathname.endsWith("/token")
          ? url.searchParams.get("grant_type") === "password"
            ? "password"
            : "refresh"
          : url.pathname;
      calls.push(key);
      const answer = answers[key as keyof Answers];
      if (!answer) throw new TypeError(`no stub for ${key}`);
      return answer();
    }),
  );
  return calls;
}

const googleOn = () => Response.json({ external: { google: true, email: true } });
const googleOff = () => Response.json({ external: { google: false, email: true } });
const refreshRefused = () =>
  Response.json({ code: 400, error_code: "refresh_token_not_found", msg: "m" }, { status: 400 });

function form(fields: Record<string, string> = {}) {
  const data = new FormData();
  for (const [k, v] of Object.entries(fields)) data.set(k, v);
  return data;
}

// Runs the action as the browser's form post would; returns the address it redirects to, or the state.
async function press(fields: Record<string, string> = {}) {
  let state: GoogleStartState | undefined;
  const target = await redirectTarget(async () => {
    state = await startGoogleAction(EMPTY, form(fields));
  });
  return { target, state };
}

beforeEach(() => {
  for (const [k, v] of Object.entries(TEST_SUPABASE_ENV)) vi.stubEnv(k, v);
  store.current = fakeCookieStore();
  store.headers = new Headers({ origin: ORIGIN, host: HOST });
  resetAuthSettings();
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("criterion 2: the address the browser is sent to", () => {
  it.each([
    ["he", "", "/auth/google"],
    ["en", "en", "/en/auth/google"],
  ])(
    "%s: Auth's /authorize with provider google, an S256 challenge, the account chooser and a redirect_to on this origin",
    async (_name, locale, callback) => {
      stubAuth({ settings: googleOn });
      const { target } = await press({ locale, next: "/account" });

      const url = new URL(target!);
      expect(`${url.origin}${url.pathname}`).toBe(`${SUPABASE_URL}/auth/v1/authorize`);
      expect(url.searchParams.get("provider")).toBe("google");
      expect(url.searchParams.get("code_challenge_method")).toBe("s256");
      expect(url.searchParams.get("code_challenge")).toMatch(/^[A-Za-z0-9_-]{43}$/);
      expect(url.searchParams.get("prompt")).toBe("select_account");
      expect(url.searchParams.get("scopes")).toBeNull(); // the default scopes, nothing added

      const back = new URL(url.searchParams.get("redirect_to")!);
      expect(`${back.origin}${back.pathname}`).toBe(`${ORIGIN}${callback}`);
      expect(back.searchParams.get("next")).toBe("/account");
      const flowId = back.searchParams.get("sb_flow_id")!;
      expect(flowId).toMatch(/^[A-Za-z0-9_-]{8,64}$/);
      // The verifier of exactly this flow is in the jar.
      expect(names()).toContain(`sb-127-auth-token-flow-${flowId}-code-verifier`);
    },
  );

  it("keeps the verifier cookies HttpOnly, SameSite=Lax, Path=/", async () => {
    stubAuth({ settings: googleOn });
    await press();
    const writes = jar().set.mock.calls;
    expect(writes.length).toBeGreaterThan(0);
    for (const [name, , options] of writes) {
      expect(name).toMatch(VERIFIER_NAME);
      expect(options).toMatchObject({ httpOnly: true, sameSite: "lax", path: "/" });
    }
  });

  it("asks Auth's public settings once and nothing else", async () => {
    const calls = stubAuth({ settings: googleOn });
    await press();
    expect(calls).toEqual(["settings"]);
  });
});

describe("criterion 3: the session in the jar is never touched", () => {
  async function signedInAs(who: string, expiresAt: number) {
    // The cookie the library itself writes for a session.
    stubAuth({ password: () => Response.json(sessionBody(who, expiresAt)) });
    const client = createServerClient(SUPABASE_URL, "sb_publishable_testvalue", {
      cookieOptions: { httpOnly: true, sameSite: "lax", path: "/" },
      cookies: {
        getAll: () => jar().getAll(),
        setAll: (list) =>
          list.forEach(({ name, value, options }) => jar().set(name, value, options)),
      },
    });
    await client.auth.signInWithPassword({ email: `${who}@example.com`, password: "x" });
    jar().set.mockClear();
  }

  it.each([
    ["a valid session", 3600],
    ["an expired session whose refresh Auth refuses", -3600],
  ])("%s: no refresh call, no session cookie written or removed", async (_name, expires) => {
    await signedInAs("user-a", now() + expires);
    const sessionBefore = Object.fromEntries(
      [...jar().jar].filter(([name]) => SESSION_NAME.test(name)),
    );
    expect(Object.keys(sessionBefore).length).toBeGreaterThan(0);
    jar().set.mockClear();
    const calls = stubAuth({ settings: googleOn, refresh: refreshRefused });

    const { target } = await press();

    expect(target).toContain("/auth/v1/authorize?");
    expect(calls).toEqual(["settings"]); // never a /token refresh
    const session = Object.fromEntries([...jar().jar].filter(([n]) => SESSION_NAME.test(n)));
    expect(session).toEqual(sessionBefore);
    for (const [name] of [...jar().set.mock.calls, ...jar().delete.mock.calls]) {
      expect(name).not.toMatch(SESSION_NAME);
    }
  });

  it("a second press leaves the first flow's verifier in place, and the two flows differ", async () => {
    stubAuth({ settings: googleOn });
    const first = await press();
    const second = await press();
    const ids = [first, second].map(({ target }) =>
      new URL(new URL(target!).searchParams.get("redirect_to")!).searchParams.get("sb_flow_id"),
    );
    expect(ids[0]).not.toBe(ids[1]);
    for (const id of ids) expect(names()).toContain(`sb-127-auth-token-flow-${id}-code-verifier`);
  });
});

describe("criteria 1 and 3: a post that cannot start the flow gets the notice, no address", () => {
  it.each([
    ["no Origin", null],
    ["the string null", "null"],
    ["a path on the origin", `${ORIGIN}/x`],
    ["a trailing slash", `${ORIGIN}/`],
    ["credentials in the origin", "http://user:pass@127.0.0.1:3092"],
    ["another scheme", "javascript:alert(1)"],
    ["a foreign origin", "https://evil.example"],
  ])("%s: the notice, no call to Auth and no cookie", async (_name, origin) => {
    store.headers =
      origin === null ? new Headers({ host: HOST }) : new Headers({ origin, host: HOST });
    const calls = stubAuth({ settings: googleOn });
    const { target, state } = await press();
    expect(target).toBeNull();
    expect(state).toEqual(UNAVAILABLE);
    expect(calls).toEqual([]);
    expect(jar().set).not.toHaveBeenCalled();
  });

  it("Google off at Auth (a forged post): the notice and no verifier, never Auth's raw JSON", async () => {
    const calls = stubAuth({ settings: googleOff });
    const { target, state } = await press();
    expect(target).toBeNull();
    expect(state).toEqual(UNAVAILABLE);
    expect(calls).toEqual(["settings"]);
    expect(jar().set).not.toHaveBeenCalled();
  });

  it.each([
    ["Auth does not answer", () => Promise.reject(new TypeError("fetch failed"))],
    ["Auth answers 500", () => Promise.resolve(new Response("", { status: 500 }))],
    ["a body that is not JSON", () => Promise.resolve(new Response("<html>"))],
    ["a body with no external block", () => Promise.resolve(Response.json({}))],
  ])("%s: the notice", async (_name, answer) => {
    vi.stubGlobal("fetch", vi.fn(answer));
    const { target, state } = await press();
    expect(target).toBeNull();
    expect(state).toEqual(UNAVAILABLE);
    expect(jar().set).not.toHaveBeenCalled();
  });

  it("the proxy found Auth down in this request: the notice, no call", async () => {
    store.headers = new Headers({ origin: ORIGIN, host: HOST, [AUTH_DOWN_HEADER]: "1" });
    const calls = stubAuth({ settings: googleOn });
    const { target, state } = await press();
    expect(target).toBeNull();
    expect(state).toEqual(UNAVAILABLE);
    expect(calls).toEqual([]);
  });

  it("no Supabase configuration: the notice, no call", async () => {
    vi.stubEnv("SUPABASE_URL", "");
    const calls = stubAuth({ settings: googleOn });
    const { state } = await press();
    expect(state).toEqual(UNAVAILABLE);
    expect(calls).toEqual([]);
  });
});

describe("criterion 6: a hostile next", () => {
  it.each(["//evil.example", "/\\evil.example", "https://evil.example", "/.//evil.example", ""])(
    "next=%j is replaced by /businesses on the callback's address",
    async (next) => {
      stubAuth({ settings: googleOn });
      const { target } = await press({ next });
      const back = new URL(new URL(target!).searchParams.get("redirect_to")!);
      expect(back.origin).toBe(ORIGIN);
      expect(back.pathname).toBe("/auth/google");
      expect(back.searchParams.get("next")).toBe("/businesses");
    },
  );
});

describe("criterion 8: the log", () => {
  it("a start that works logs nothing", async () => {
    stubAuth({ settings: googleOn });
    await press();
    expect(console.error).not.toHaveBeenCalled();
  });

  it("an unreadable settings answer logs the failure's name or status only", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() => Promise.reject(new TypeError("fetch failed for http://127.0.0.1:54321/SECRET"))),
    );
    await press();
    expect(vi.mocked(console.error).mock.calls.map(([line]) => String(line))).toEqual([
      "[web] auth settings: TypeError",
    ]);
  });
});
