// The Google callback with the REAL `@supabase/ssr` and auth-js: only `next/headers` (the cookie
// store) and the global `fetch` (Auth) are replaced (T215). The flow is begun by the real start
// action, so the verifier cookie is the one the library writes and the callback's exchange must find
// by the flow id in the redirect URL. The jar is read back the way a later request would read it, by
// a NEW client. No fake clock: a timeout is made by letting `fetch` throw the `TimeoutError` the
// deadline would.
import { createServerClient } from "@supabase/ssr";
import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fakeCookieStore, redirectTarget, TEST_SUPABASE_ENV } from "./test-support";

const store = vi.hoisted(() => ({ current: undefined as unknown, headers: new Headers() }));
vi.mock("next/headers", () => ({
  cookies: async () => store.current,
  headers: async () => store.headers,
}));

import { GET } from "../app/[locale]/auth/google/route";
import proxy from "../proxy";
import { resetAuthSettings } from "./auth-settings";
import { startGoogleAction } from "./google-actions";

const SUPABASE_URL = "http://127.0.0.1:54321";
const PUBLISHABLE_KEY = "sb_publishable_testvalue";
const ORIGIN = "http://127.0.0.1:3092";
const SESSION_NAME = /^sb-127-auth-token(\.\d+)?$/;
const VERIFIER_NAME = /^sb-127-auth-token(-flows?(-[\w-]+)?)?-code-verifier$/;

type Jar = ReturnType<typeof fakeCookieStore>;
const jar = () => store.current as Jar;
const names = () => [...jar().jar.keys()].sort();

const b64u = (value: string) => Buffer.from(value).toString("base64url");
const now = () => Math.floor(Date.now() / 1000);
const unsignedJwt = (sub: string, exp: number) =>
  `${b64u('{"alg":"ES256","typ":"JWT","kid":"k"}')}.${b64u(
    JSON.stringify({ sub, aud: "authenticated", role: "authenticated", exp }),
  )}.sig`;
function sessionBody(who: string, expiresAt: number, padding = 0) {
  return {
    access_token: unsignedJwt(who, expiresAt),
    token_type: "bearer",
    expires_in: 3600,
    expires_at: expiresAt,
    refresh_token: `refresh-of-${who}`,
    user: {
      id: who,
      aud: "authenticated",
      role: "authenticated",
      app_metadata: { provider: "google" },
      user_metadata: { padding: "x".repeat(padding) },
    },
  };
}

const fail = (status: number, code: string) => () =>
  Response.json({ code: status, error_code: code, msg: "m" }, { status });

type Answers = Partial<Record<"settings" | "pkce" | "refresh" | "password", () => Response>>;

// Replaces `fetch` for Auth. A call with no answer is recorded and fails like a refused connection.
function stubAuth(answers: Answers) {
  const calls: string[] = [];
  const bodies: Record<string, unknown>[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn<typeof fetch>(async (input, init) => {
      const url = new URL(String(input));
      const key = url.pathname.endsWith("/settings")
        ? "settings"
        : url.pathname.endsWith("/token")
          ? ((
              { pkce: "pkce", refresh_token: "refresh", password: "password" } as Record<
                string,
                string
              >
            )[url.searchParams.get("grant_type") ?? ""] ?? "token")
          : url.pathname;
      calls.push(key);
      bodies.push(init?.body ? JSON.parse(String(init.body)) : {});
      const answer = answers[key as keyof Answers];
      if (!answer) throw new TypeError(`no stub for ${key}`);
      return answer();
    }),
  );
  return { calls, bodies };
}

// Signs a user in through the real library over the jar, so it holds the cookies the library itself
// writes (split or not, by the size of the session).
async function signIn(who: string, expiresAt: number, padding = 0) {
  stubAuth({ password: () => Response.json(sessionBody(who, expiresAt, padding)) });
  const client = createServerClient(SUPABASE_URL, PUBLISHABLE_KEY, {
    cookieOptions: { httpOnly: true, sameSite: "lax", path: "/" },
    cookies: {
      getAll: () => jar().getAll(),
      setAll: (list) => list.forEach(({ name, value, options }) => jar().set(name, value, options)),
    },
  });
  const { error } = await client.auth.signInWithPassword({
    email: `${who}@example.com`,
    password: "x",
  });
  expect(error).toBeNull();
}

// Begins a flow with the real start action; returns its flow id and the redirect URL Auth would get.
async function startFlow(fields: Record<string, string> = {}): Promise<string> {
  stubAuth({ settings: () => Response.json({ external: { google: true } }) });
  store.headers = new Headers({ origin: ORIGIN, host: new URL(ORIGIN).host });
  const data = new FormData();
  for (const [k, v] of Object.entries(fields)) data.set(k, v);
  const target = await redirectTarget(async () => {
    await startGoogleAction({ error: null }, data);
  });
  const back = new URL(new URL(target!).searchParams.get("redirect_to")!);
  return back.searchParams.get("sb_flow_id")!;
}

// What a later request would read from the jar: a NEW client, the session it returns, and whether it
// had to ask Auth (it never should: B's session is valid, and an expired leftover would refresh).
async function readBack(): Promise<{ who: string | null; asked: string[] }> {
  const { calls } = stubAuth({});
  const client = createServerClient(SUPABASE_URL, PUBLISHABLE_KEY, {
    cookies: { getAll: () => jar().getAll(), setAll: () => {} },
  });
  const { data } = await client.auth.getSession();
  return { who: data.session?.user.id ?? null, asked: calls };
}

const call = (query: string, locale = "he") =>
  GET(new NextRequest(`${ORIGIN}${locale === "en" ? "/en" : ""}/auth/google?${query}`), {
    params: Promise.resolve({ locale }),
  });

const goodAnswer = { pkce: () => Response.json(sessionBody("user-b", now() + 3600)) };

beforeEach(() => {
  for (const [k, v] of Object.entries(TEST_SUPABASE_ENV)) vi.stubEnv(k, v);
  store.current = fakeCookieStore();
  resetAuthSettings();
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("criterion 4: a return that works, real library", () => {
  it.each([
    ["he", "/businesses#"],
    ["en", "/en/businesses#"],
  ])(
    "%s: one exchange with the flow's own verifier, one session left, every verifier gone",
    async (locale, location) => {
      // Another pending flow and three leftovers of other kinds.
      await startFlow();
      const id = await startFlow({ locale });
      jar().set("sb-127-auth-token-code-verifier", "leftover", { path: "/" });
      jar().set("sb-127-auth-token-flow-abcdefgh-code-verifier", "leftover", { path: "/" });
      jar().set("sb-127-auth-token-flows-code-verifier", "leftover", { path: "/" });
      expect(names().filter((n) => VERIFIER_NAME.test(n)).length).toBeGreaterThanOrEqual(5);
      const verifier = JSON.parse(
        Buffer.from(
          jar()
            .jar.get(`sb-127-auth-token-flow-${id}-code-verifier`)!
            .replace(/^base64-/, ""),
          "base64url",
        ).toString(),
      ) as string;
      const verifierValue = verifier.split("/")[0];
      jar().set.mockClear();

      const auth = stubAuth(goodAnswer);
      const response = await call(`code=c-1&sb_flow_id=${id}`, locale);

      expect(auth.calls).toEqual(["pkce"]);
      expect(response.status).toBe(307);
      expect(response.headers.get("location")).toBe(location);
      expect(response.headers.get("cache-control")).toContain("no-store");
      const writes = jar().set.mock.calls.filter(([n]) => SESSION_NAME.test(n));
      expect(writes.length).toBeGreaterThan(0);
      for (const [, , options] of writes) {
        expect(options).toMatchObject({ httpOnly: true, sameSite: "lax", path: "/" });
        expect(options).not.toMatchObject({ maxAge: 0 });
      }
      expect(names()).toEqual(["sb-127-auth-token"]);
      expect((await readBack()).who).toBe("user-b");
      expect(auth.bodies[0]).toMatchObject({ auth_code: "c-1", code_verifier: verifierValue });
    },
  );

  it("goes to the next the start action checked and carried", async () => {
    const id = await startFlow({ next: "/account" });
    stubAuth(goodAnswer);
    const response = await call(`code=c-1&sb_flow_id=${id}&next=%2Faccount`);
    expect(response.headers.get("location")).toBe("/account#");
  });
});

describe("criterion 4: someone else is signed in in this browser, real library", () => {
  // `padding` 3500 makes the session cookie split in two (`.0`, `.1`); 0 leaves it in one cookie.
  const states = [
    ["no session", null],
    ["a valid session", { expires: 3600, padding: 0 }],
    ["a valid session in two cookies", { expires: 3600, padding: 3500 }],
    ["an expired session whose refresh is refused", { expires: -3600, padding: 0 }],
  ] as const;

  it.each(states)("%s: B's session, nothing of A's, no refresh", async (_name, a) => {
    if (a) await signIn("user-a", now() + a.expires, a.padding);
    const id = await startFlow();
    const auth = stubAuth({ ...goodAnswer, refresh: fail(400, "refresh_token_not_found") });
    const response = await call(`code=c-1&sb_flow_id=${id}`);

    expect(auth.calls).toEqual(["pkce"]); // no refresh of A's session
    expect(response.headers.get("location")).toBe("/businesses#");
    expect(await readBack()).toEqual({ who: "user-b", asked: [] });
    expect(names()).toEqual(["sb-127-auth-token"]);
  });

  it("A in one cookie, B's session split in two: A's cookie is gone (the next read must not return A)", async () => {
    await signIn("user-a", now() + 3600);
    const id = await startFlow();
    stubAuth({ pkce: () => Response.json(sessionBody("user-b", now() + 3600, 3500)) });
    await call(`code=c-1&sb_flow_id=${id}`);
    expect(names()).toEqual(["sb-127-auth-token.0", "sb-127-auth-token.1"]);
    expect((await readBack()).who).toBe("user-b");
  });
});

describe("criterion 5: a return that cannot be used, real library", () => {
  const google = "/sign-in?error=google#";
  const unavailable = "/sign-in?error=unavailable#";

  // Whatever the failure, the session of whoever is signed in is exactly as it was.
  async function arrange() {
    await signIn("user-a", now() + 3600, 3500);
    const id = await startFlow();
    const sessionOf = () =>
      Object.fromEntries([...jar().jar].filter(([n]) => SESSION_NAME.test(n)));
    return { id, before: sessionOf(), sessionOf };
  }

  it.each([
    ["no query", () => ""],
    [
      "Auth's error redirect after a cancel at Google",
      (id: string) =>
        `error=access_denied&error_description=The+user+denied&next=%2Fbusinesses&sb_flow_id=${id}`,
    ],
    ["no code", (id: string) => `sb_flow_id=${id}`],
    ["an empty code", (id: string) => `code=&sb_flow_id=${id}`],
    ["a repeated code", (id: string) => `code=a&code=b&sb_flow_id=${id}`],
    ["a repeated flow id", (id: string) => `code=a&sb_flow_id=${id}&sb_flow_id=${id}`],
    ["no flow id", () => "code=c-1"],
    ["a flow id that is not an id", () => "code=c-1&sb_flow_id=a%2F..%2Fb"],
  ])("%s: the Google notice, Auth is not called", async (_name, query) => {
    const { id, before, sessionOf } = await arrange();
    const verifiers = names().filter((n) => VERIFIER_NAME.test(n));
    const auth = stubAuth(goodAnswer);
    jar().set.mockClear();
    jar().delete.mockClear();
    const response = await call(query(id));
    expect(response.headers.get("location")).toBe(google);
    expect(auth.calls).toEqual([]);
    expect(sessionOf()).toEqual(before);
    expect(names().filter((n) => VERIFIER_NAME.test(n))).toEqual(verifiers);
    expect(jar().set).not.toHaveBeenCalled();
    expect(jar().delete).not.toHaveBeenCalled();
  });

  it("a flow id whose verifier is not in the jar (another browser): the notice, no call, the own flow kept", async () => {
    const { id: mine, before, sessionOf } = await arrange();
    const auth = stubAuth(goodAnswer);
    const response = await call("code=c-1&sb_flow_id=0123456789abcdef0123456789abcdef");
    expect(response.headers.get("location")).toBe(google);
    expect(auth.calls).toEqual([]);
    expect(sessionOf()).toEqual(before);
    expect(names()).toContain(`sb-127-auth-token-flow-${mine}-code-verifier`);
  });

  it("a code used twice: the second return has no verifier left, so the notice", async () => {
    const id = await startFlow();
    stubAuth(goodAnswer);
    expect((await call(`code=c-1&sb_flow_id=${id}`)).headers.get("location")).toBe("/businesses#");
    const auth = stubAuth(goodAnswer);
    expect((await call(`code=c-1&sb_flow_id=${id}`)).headers.get("location")).toBe(google);
    expect(auth.calls).toEqual([]);
  });

  it.each([
    ["flow_state_not_found", fail(404, "flow_state_not_found")],
    ["bad_code_verifier", fail(400, "bad_code_verifier")],
    ["flow_state_expired (300 s after the press)", fail(400, "flow_state_expired")],
  ])("%s from Auth: one call, session untouched", async (_name, pkce) => {
    const { id, before, sessionOf } = await arrange();
    const auth = stubAuth({ pkce });
    const response = await call(`code=c-1&sb_flow_id=${id}`);
    expect(response.headers.get("location")).toBe(google);
    expect(auth.calls).toEqual(["pkce"]);
    expect(sessionOf()).toEqual(before);
  });

  it.each([
    [
      "a refused connection",
      () => {
        throw new TypeError("fetch failed");
      },
    ],
    [
      "our 3 s deadline",
      () => {
        throw new DOMException("The operation was aborted due to timeout", "TimeoutError");
      },
    ],
    ["a code Google refused, as Auth reports it (500)", fail(500, "unexpected_failure")],
    ["a 502", () => new Response("", { status: 502 })],
    ["a 429", fail(429, "over_request_rate_limit")],
  ])("%s: unavailable, one call, session untouched", async (_name, pkce) => {
    const { id, before, sessionOf } = await arrange();
    const auth = stubAuth({ pkce });
    const response = await call(`code=c-1&sb_flow_id=${id}`);
    expect(response.headers.get("location")).toBe(unavailable);
    expect(auth.calls).toEqual(["pkce"]);
    expect(sessionOf()).toEqual(before);
    expect((await readBack()).who).toBe("user-a");
  });
});

// Criterion 7: the proxy runs first. With A's session expired and its refresh refused, a refresh in
// the proxy would remove every verifier cookie from the request before the handler runs, and a good
// return would show the notice. The real proxy (real next-intl, real library) runs, then the
// handler, over the cookies the way Next carries them.
describe("criterion 7: the proxy, then the callback, with A expired and refused", () => {
  const parse = (header: string) =>
    header
      .split("; ")
      .filter(Boolean)
      .map((pair) => ({
        name: pair.slice(0, pair.indexOf("=")),
        value: pair.slice(pair.indexOf("=") + 1),
      }));

  it.each([
    ["he", "", "/businesses#"],
    ["en", "/en", "/en/businesses#"],
  ])(
    "%s: the return lands on B's session, with no refresh and no cookie set by the proxy",
    async (locale, prefix, location) => {
      await signIn("user-a", now() - 3600);
      const id = await startFlow({ locale });
      const before = jar()
        .getAll()
        .map(({ name, value }) => `${name}=${value}`)
        .join("; ");

      const auth = stubAuth({ ...goodAnswer, refresh: fail(400, "refresh_token_not_found") });
      const proxied = await proxy(
        new NextRequest(`${ORIGIN}${prefix}/auth/google?code=c-1&sb_flow_id=${id}`, {
          headers: { cookie: before },
        }),
      );
      expect(proxied.headers.getSetCookie().filter((c) => c.startsWith("sb-"))).toEqual([]);

      store.current = fakeCookieStore(
        parse(proxied.headers.get("x-middleware-request-cookie") ?? before),
      );
      const response = await call(`code=c-1&sb_flow_id=${id}`, locale);

      expect(
        auth.calls,
        "the proxy did not refresh, and the handler made the one exchange",
      ).toEqual(["pkce"]);
      expect(response.headers.get("location")).toBe(location);
      expect(names()).toEqual(["sb-127-auth-token"]);
      expect((await readBack()).who).toBe("user-b");
    },
  );
});
