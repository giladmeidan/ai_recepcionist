// The recovery callback with the REAL `@supabase/ssr` and auth-js: only `next/headers` (the cookie
// store) and the global `fetch` (Auth) are replaced (T092 B1, B2, B8). The jar is read back the way a
// later request would read it, by a NEW client, not by the list of writes: that is what catches a
// session left behind that "the next read returns" (P6.3).
//
// No fake clock. The code verifier is real WebCrypto, which runs in real time; a timeout is made by
// letting `fetch` throw the `TimeoutError` the deadline would.
import { createServerClient } from "@supabase/ssr";
import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createSessionClient } from "./supabase-client";
import { fakeCookieStore, TEST_SUPABASE_ENV } from "./test-support";

const store = vi.hoisted(() => ({ current: undefined as unknown, headers: new Headers() }));
vi.mock("next/headers", () => ({
  cookies: async () => store.current,
  headers: async () => store.headers,
}));

import { GET } from "../app/[locale]/auth/recovery/route";
import proxy from "../proxy";

const SUPABASE_URL = "http://127.0.0.1:54321";
const PUBLISHABLE_KEY = "sb_publishable_testvalue";
const ORIGIN = "http://127.0.0.1:3092";
const SESSION_NAME = /^sb-127-auth-token(\.\d+)?$/;
const VERIFIER_NAME = /^sb-127-auth-token(-flows?(-[\w-]+)?)?-code-verifier$/;
const SPLIT = 3180;

type Jar = ReturnType<typeof fakeCookieStore>;
const jar = () => store.current as Jar;
const names = () => [...jar().jar.keys()].sort();

const b64u = (value: string) => Buffer.from(value).toString("base64url");
const unsignedJwt = (sub: string, exp: number) =>
  `${b64u('{"alg":"ES256","typ":"JWT","kid":"k"}')}.${b64u(
    JSON.stringify({ sub, aud: "authenticated", role: "authenticated", exp }),
  )}.sig`;
const now = () => Math.floor(Date.now() / 1000);

// What Auth answers for a session. `padding` makes the cookie long enough to be split in two.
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
      email: `${who}@example.com`,
      app_metadata: {},
      user_metadata: { padding: "x".repeat(padding) },
      created_at: "2026-01-01T00:00:00Z",
    },
  };
}

const fail = (status: number, code: string) => () =>
  Response.json({ code: status, error_code: code, msg: "m" }, { status });

type Answers = Partial<Record<"pkce" | "refresh" | "password" | "recover", () => Response>>;
type Call = { key: string; body: Record<string, unknown> };

// Replaces `fetch` for Auth. A call with no answer here is recorded and fails like a refused
// connection, so a call the test did not expect shows up in `calls`.
function stubAuth(answers: Answers) {
  const calls: Call[] = [];
  const stub = vi.fn<typeof fetch>(async (input, init) => {
    const url = new URL(String(input));
    const key = url.pathname.endsWith("/recover")
      ? "recover"
      : url.pathname.endsWith("/token")
        ? ((
            { pkce: "pkce", refresh_token: "refresh", password: "password" } as Record<
              string,
              string
            >
          )[url.searchParams.get("grant_type") ?? ""] ?? "token")
        : url.pathname;
    calls.push({ key, body: init?.body ? JSON.parse(String(init.body)) : {} });
    const answer = answers[key as keyof Answers];
    if (!answer) throw new TypeError(`no stub for ${key}`);
    return answer();
  });
  vi.stubGlobal("fetch", stub);
  return { calls, keys: () => calls.map((c) => c.key) };
}

// Signs a user in through the real library over `target`, so the jar holds the cookies the library
// itself writes (split or not, by the size of the session).
async function signIn(target: Jar, who: string, expiresAt: number, padding = 0) {
  stubAuth({ password: () => Response.json(sessionBody(who, expiresAt, padding)) });
  const client = createServerClient(SUPABASE_URL, PUBLISHABLE_KEY, {
    cookieOptions: { httpOnly: true, sameSite: "lax", path: "/" },
    cookies: {
      getAll: () => target.getAll(),
      setAll: (list) =>
        list.forEach(({ name, value, options }) => target.set(name, value, options)),
    },
  });
  const { error } = await client.auth.signInWithPassword({
    email: `${who}@example.com`,
    password: "x",
  });
  expect(error).toBeNull();
}

// Starts a password-reset flow the way the request action does, so the jar holds the real verifier
// cookies. Returns the flow id from the redirect URL Auth would put in the email.
async function startFlow(target: Jar): Promise<string> {
  stubAuth({ recover: () => Response.json({}) });
  const client = createSessionClient({
    getAll: () => target.getAll(),
    setAll: (list) => list.forEach(({ name, value, options }) => target.set(name, value, options)),
  });
  await client!.auth.resetPasswordForEmail("b@example.com", {
    redirectTo: `${ORIGIN}/auth/recovery`,
  });
  const call = vi.mocked(fetch).mock.calls.at(-1)!;
  const redirect = new URL(String(call[0])).searchParams.get("redirect_to")!;
  return new URL(redirect).searchParams.get("sb_flow_id")!;
}

// What a later request would read from the jar: a NEW client, the session it returns, and whether it
// had to ask Auth (it never should: B's session is valid, and an expired leftover would refresh).
async function readBack(): Promise<{ who: string | null; asked: string[] }> {
  const { keys } = stubAuth({});
  const client = createServerClient(SUPABASE_URL, PUBLISHABLE_KEY, {
    cookies: { getAll: () => jar().getAll(), setAll: () => {} },
  });
  const { data } = await client.auth.getSession();
  return { who: data.session?.user.id ?? null, asked: keys() };
}

const verifierOf = (id: string) => {
  const raw = jar().jar.get(`sb-127-auth-token-flow-${id}-code-verifier`)!;
  return (
    JSON.parse(Buffer.from(raw.replace(/^base64-/, ""), "base64url").toString()) as string
  ).split("/")[0];
};

const call = (query: string, locale = "he") =>
  GET(
    new NextRequest(`http://127.0.0.1:3092${locale === "en" ? "/en" : ""}/auth/recovery?${query}`),
    { params: Promise.resolve({ locale }) },
  );

const goodAnswer = { pkce: () => Response.json(sessionBody("user-b", now() + 3600)) };

beforeEach(() => {
  for (const [k, v] of Object.entries(TEST_SUPABASE_ENV)) vi.stubEnv(k, v);
  store.current = fakeCookieStore();
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("B1: a good link, real library", () => {
  it.each([
    ["he", "/reset-password#"],
    ["en", "/en/reset-password#"],
  ])(
    "%s: one exchange with the flow's own verifier, one session left, every verifier gone",
    async (locale, location) => {
      // A pending flow of an earlier request, a second pending flow, and three sign-up leftovers.
      const older = await startFlow(jar());
      const id = await startFlow(jar());
      const later = await startFlow(jar());
      jar().set("sb-127-auth-token-code-verifier", "leftover", { path: "/" });
      jar().set("sb-127-auth-token-flow-abcdefgh-code-verifier", "leftover", { path: "/" });
      jar().set("sb-127-auth-token-flows-code-verifier", "leftover", { path: "/" });
      expect(names().filter((n) => VERIFIER_NAME.test(n)).length).toBe(6);
      const verifier = verifierOf(id);
      jar().set.mockClear();

      const auth = stubAuth(goodAnswer);
      const response = await call(`code=c-1&sb_flow_id=${id}`, locale);

      expect(auth.keys()).toEqual(["pkce"]);
      expect(auth.calls[0]!.body).toMatchObject({ auth_code: "c-1", code_verifier: verifier });
      expect(response.status).toBe(307);
      expect(response.headers.get("location")).toBe(location);
      expect(response.headers.get("cache-control")).toContain("no-store");
      const sessionWrites = jar().set.mock.calls.filter(([n]) => SESSION_NAME.test(n));
      expect(sessionWrites.length).toBeGreaterThan(0);
      for (const [, , options] of sessionWrites) {
        expect(options).toMatchObject({ httpOnly: true, sameSite: "lax", path: "/" });
        expect(options).not.toMatchObject({ maxAge: 0 });
      }
      expect(names()).toEqual(["sb-127-auth-token"]);
      expect((await readBack()).who).toBe("user-b");
      expect(new Set([older, id, later]).size).toBe(3); // three different flows were pending
    },
  );
});

describe("B2: a link that cannot be used, real library", () => {
  const link = "/forgot-password?error=link#";
  const unavailable = "/forgot-password?error=unavailable#";

  async function withFlow() {
    const id = await startFlow(jar());
    return id;
  }

  it.each([
    ["no query", () => ""],
    [
      "Auth's error redirect",
      () => "error=access_denied&error_code=otp_expired&error_description=x",
    ],
    ["no code", (id: string) => `sb_flow_id=${id}`],
    ["an empty code", (id: string) => `code=&sb_flow_id=${id}`],
    ["a repeated code", (id: string) => `code=a&code=b&sb_flow_id=${id}`],
    ["a repeated flow id", (id: string) => `code=a&sb_flow_id=${id}&sb_flow_id=${id}`],
    ["no flow id, with the legacy verifier in the jar", () => "code=c-1"],
    ["a flow id that is not an id", () => "code=c-1&sb_flow_id=a%2F..%2Fb"],
  ])("%s: link, and Auth is not called", async (_name, query) => {
    const id = await withFlow();
    const before = names();
    const auth = stubAuth(goodAnswer);
    const response = await call(query(id));
    expect(response.headers.get("location")).toBe(link);
    expect(auth.calls).toEqual([]);
    expect(names()).toEqual(before);
  });

  it("a flow id whose verifier is not in the jar (another browser): link, and Auth is not called", async () => {
    const mine = await withFlow();
    const before = names();
    const auth = stubAuth(goodAnswer);
    const response = await call("code=c-1&sb_flow_id=0123456789abcdef0123456789abcdef");
    expect(response.headers.get("location")).toBe(link);
    expect(auth.calls).toEqual([]);
    expect(names().filter((n) => SESSION_NAME.test(n))).toEqual([]);
    // The link of another flow does not burn this browser's own pending flow.
    expect(names()).toContain(`sb-127-auth-token-flow-${mine}-code-verifier`);
    expect(before).toContain(`sb-127-auth-token-flow-${mine}-code-verifier`);
  });

  it.each([
    ["flow_state_not_found", fail(404, "flow_state_not_found")],
    ["bad_code_verifier", fail(400, "bad_code_verifier")],
    ["flow_state_expired", fail(400, "flow_state_expired")],
    ["an unknown code", fail(400, "something_new")],
  ])("%s from Auth: link, one call", async (_name, pkce) => {
    const id = await withFlow();
    const auth = stubAuth({ pkce });
    const response = await call(`code=c-1&sb_flow_id=${id}`);
    expect(response.headers.get("location")).toBe(link);
    expect(auth.keys()).toEqual(["pkce"]);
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
    ["a 500", fail(500, "unexpected_failure")],
    ["a 502", () => new Response("", { status: 502 })],
    ["a 429", fail(429, "over_request_rate_limit")],
  ])("%s: unavailable, one call", async (_name, pkce) => {
    const id = await withFlow();
    const auth = stubAuth({ pkce });
    const response = await call(`code=c-1&sb_flow_id=${id}`);
    expect(response.headers.get("location")).toBe(unavailable);
    expect(auth.keys()).toEqual(["pkce"]);
  });

  it("no Supabase configuration: unavailable, no call", async () => {
    vi.stubEnv("SUPABASE_URL", "");
    const auth = stubAuth(goodAnswer);
    const response = await call("code=c-1&sb_flow_id=0123456789abcdef0123456789abcdef");
    expect(response.headers.get("location")).toBe(unavailable);
    expect(auth.calls).toEqual([]);
  });

  it("never sets or removes a session cookie, and the Location is the same whatever next says", async () => {
    await signIn(jar(), "user-a", now() + 3600);
    const id = await withFlow();
    const sessionBefore = names().filter((n) => SESSION_NAME.test(n));
    jar().set.mockClear();
    jar().delete.mockClear();
    stubAuth({ pkce: fail(400, "bad_code_verifier") });
    const extra = "&next=%2F%2Fevil.example&redirect_to=https%3A%2F%2Fevil.example";
    const response = await call(`code=c-1&sb_flow_id=${id}${extra}`);
    expect(response.headers.get("location")).toBe(link);
    expect(names().filter((n) => SESSION_NAME.test(n))).toEqual(sessionBefore);
    for (const [name] of [...jar().set.mock.calls, ...jar().delete.mock.calls]) {
      expect(name).not.toMatch(SESSION_NAME);
    }
  });
});

describe("B8: wrong user, real library: someone else is signed in in this browser", () => {
  // `padding` 3500 makes the session cookie split in two (`.0`, `.1`); 0 leaves it in one cookie.
  const states = [
    ["no session", null],
    ["a valid session", { expires: 3600, padding: 0 }],
    [
      "an expired session whose refresh would work",
      { expires: -3600, padding: 0, refresh: "works" },
    ],
    [
      "an expired session whose refresh is refused",
      { expires: -3600, padding: 0, refresh: "refused" },
    ],
  ] as const;

  async function arrange(a: { expires: number; padding: number } | null) {
    if (a) await signIn(jar(), "user-a", now() + a.expires, a.padding);
    return startFlow(jar());
  }

  async function open(id: string, refresh?: "works" | "refused") {
    const auth = stubAuth({
      ...goodAnswer,
      refresh:
        refresh === "works"
          ? () => Response.json(sessionBody("user-a", now() + 3600))
          : fail(400, "refresh_token_not_found"),
    });
    const response = await call(`code=c-1&sb_flow_id=${id}`);
    return { auth, response };
  }

  async function expectOnlyB(auth: { keys: () => string[] }, response: Response, wanted: string[]) {
    // 1. the only call to Auth is the exchange: no refresh
    expect(auth.keys()).toEqual(["pkce"]);
    expect(response.headers.get("location")).toBe("/reset-password#");
    // 2. a NEW client reading the jar returns B, without asking Auth
    const read = await readBack();
    expect(read).toEqual({ who: "user-b", asked: [] });
    // 3. no cookie of A's and no verifier is left
    expect(names()).toEqual(wanted);
  }

  it.each(states)("%s: B's session, and nothing of A's", async (_name, a) => {
    const id = await arrange(a);
    const { auth, response } = await open(id, a && "refresh" in a ? a.refresh : undefined);
    await expectOnlyB(auth, response, ["sb-127-auth-token"]);
  });

  it("A split into .0 and .1, B's session in one cookie: A's chunks are gone", async () => {
    await signIn(jar(), "user-a", now() + 3600, 3500);
    expect(names()).toEqual(["sb-127-auth-token.0", "sb-127-auth-token.1"]);
    const id = await startFlow(jar());
    const { auth, response } = await open(id);
    await expectOnlyB(auth, response, ["sb-127-auth-token"]);
  });

  it("A in one cookie, B's session split into .0 and .1: A's cookie is gone (the next read must not return A)", async () => {
    await signIn(jar(), "user-a", now() + 3600);
    expect(names()).toEqual(["sb-127-auth-token"]);
    const id = await startFlow(jar());
    const auth = stubAuth({
      pkce: () => Response.json(sessionBody("user-b", now() + 3600, 3500)),
      refresh: fail(400, "refresh_token_not_found"),
    });
    const response = await call(`code=c-1&sb_flow_id=${id}`);
    const session = names().filter((n) => SESSION_NAME.test(n));
    expect(session).toEqual(["sb-127-auth-token.0", "sb-127-auth-token.1"]);
    await expectOnlyB(auth, response, ["sb-127-auth-token.0", "sb-127-auth-token.1"]);
  });

  it("A signed in and an exchange that fails: A's session cookies are unchanged", async () => {
    await signIn(jar(), "user-a", now() + 3600, 3500);
    const id = await startFlow(jar());
    const sessionOf = () =>
      Object.fromEntries([...jar().jar].filter(([n]) => SESSION_NAME.test(n)));
    const before = sessionOf();
    expect(Object.keys(before)).toHaveLength(2);
    for (const pkce of [
      fail(400, "bad_code_verifier"),
      fail(500, "unexpected_failure"),
      () => {
        throw new TypeError("fetch failed");
      },
    ]) {
      const auth = stubAuth({ pkce });
      await call(`code=c-1&sb_flow_id=${id}`);
      expect(auth.keys().filter((k) => k !== "pkce")).toEqual([]);
      expect(sessionOf()).toEqual(before);
    }
    expect((await readBack()).who).toBe("user-a");
  });
});

describe("the library behaviour this design rests on (a version bump that changes it turns these red)", () => {
  it("a session cookie over the split size is written as .0 and .1 (P4)", async () => {
    await signIn(jar(), "user-a", now() + 3600, 3500);
    expect(names()).toEqual(["sb-127-auth-token.0", "sb-127-auth-token.1"]);
    expect(jar().jar.get("sb-127-auth-token.0")!.length).toBe(SPLIT);
  });

  it("a client that can see an expired, refused session removes the verifiers (P5): why the exchange's client cannot", async () => {
    await signIn(jar(), "user-a", now() - 3600);
    const id = await startFlow(jar());
    expect(jar().jar.has(`sb-127-auth-token-flow-${id}-code-verifier`)).toBe(true);
    stubAuth({ refresh: fail(400, "refresh_token_not_found") });
    const client = createServerClient(SUPABASE_URL, PUBLISHABLE_KEY, {
      cookies: {
        getAll: () => jar().getAll(),
        setAll: (list) =>
          list.forEach(({ name, value, options }) => jar().set(name, value, options)),
      },
    });
    await client.auth.getClaims();
    expect(names().filter((n) => VERIFIER_NAME.test(n))).toEqual([]);
  });
});

// Q2 (P6.1): the proxy runs first. With A's session expired and its refresh refused, a refresh in the
// proxy would remove every verifier cookie from the request before the handler runs, and a good link
// would show "no longer works". The proxy skips the refresh on the callback path (D4). Here the real
// proxy (with the real next-intl and the real library) runs, then the handler, over the cookies the
// way Next carries them: the proxy's own changes to the request cookies reach the handler as the
// `x-middleware-request-cookie` header.
describe("Q2: the proxy, then the callback, with A expired and refused", () => {
  const parse = (header: string) =>
    header
      .split("; ")
      .filter(Boolean)
      .map((pair) => ({
        name: pair.slice(0, pair.indexOf("=")),
        value: pair.slice(pair.indexOf("=") + 1),
      }));

  it.each([
    ["he", "", "/reset-password#"],
    ["en", "/en", "/en/reset-password#"],
  ])(
    "%s: the link still lands on B's session, with no refresh and no cookie set by the proxy",
    async (locale, prefix, location) => {
      await signIn(jar(), "user-a", now() - 3600); // expired
      const id = await startFlow(jar());
      const before = jar()
        .getAll()
        .map(({ name, value }) => `${name}=${value}`)
        .join("; ");

      const auth = stubAuth({ ...goodAnswer, refresh: fail(400, "refresh_token_not_found") });
      const proxied = await proxy(
        new NextRequest(`http://127.0.0.1:3092${prefix}/auth/recovery?code=c-1&sb_flow_id=${id}`, {
          headers: { cookie: before },
        }),
      );
      expect(proxied.headers.getSetCookie().filter((c) => c.startsWith("sb-"))).toEqual([]);

      // What the handler gets: the proxy's version of the request cookies, if it changed them.
      store.current = fakeCookieStore(
        parse(proxied.headers.get("x-middleware-request-cookie") ?? before),
      );
      const response = await call(`code=c-1&sb_flow_id=${id}`, locale);

      expect(
        auth.keys(),
        "the proxy did not refresh, and the handler made the one exchange",
      ).toEqual(["pkce"]);
      expect(response.headers.get("location")).toBe(location);
      expect(names()).toEqual(["sb-127-auth-token"]);
      expect((await readBack()).who).toBe("user-b");
    },
  );
});
