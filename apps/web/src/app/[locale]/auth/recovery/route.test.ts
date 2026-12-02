// The recovery callback with `@supabase/ssr` replaced by the stub in `auth/test-support.ts`. What the
// handler does with the library's answers and with the cookie jar. The real library's behaviour is in
// `auth/recovery-callback-real-library.test.ts`.
import { NextRequest } from "next/server";
import {
  AuthApiError,
  AuthPKCECodeVerifierMissingError,
  AuthRetryableFetchError,
} from "@supabase/supabase-js";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fakeCookieStore, resetSsr, ssr, TEST_SUPABASE_ENV } from "../../../../auth/test-support";

vi.mock("@supabase/ssr", async () => (await import("../../../../auth/test-support")).ssrModule);
const store = vi.hoisted(() => ({ current: undefined as unknown, headers: new Headers() }));
vi.mock("next/headers", () => ({
  cookies: async () => store.current,
  headers: async () => store.headers,
}));

import { AuthTimeoutError } from "../../../../auth/auth-timeout";
import * as route from "./route";

const { GET } = route;

const FLOW = "0123456789abcdef0123456789abcdef";
const OTHER_FLOW = "fedcba9876543210fedcba9876543210";
const SESSION_OPTIONS = { httpOnly: true, sameSite: "lax", path: "/", maxAge: 34560000 } as const;

const jar = () => store.current as ReturnType<typeof fakeCookieStore>;
const call = (path: string, locale = "he") =>
  GET(new NextRequest(`http://127.0.0.1:3092${path}`), { params: Promise.resolve({ locale }) });
const url = (query: string, prefix = "") => `${prefix}/auth/recovery?${query}`;
const good = `code=c-1&sb_flow_id=${FLOW}`;

// A library that exchanges: it writes the new session as the real one does (through `setAll`, chunked
// or not) and says nothing else.
function exchangeWritesSession(names: string[] = ["sb-127-auth-token"]) {
  ssr.exchangeCodeForSession.mockImplementation(async () => {
    await ssr.options?.cookies.setAll?.(
      names.map((name) => ({ name, value: `new-${name}`, options: SESSION_OPTIONS })),
      {},
    );
    return { data: { session: {}, user: {}, redirectType: "recovery" }, error: null };
  });
}

beforeEach(() => {
  resetSsr();
  for (const [k, v] of Object.entries(TEST_SUPABASE_ENV)) vi.stubEnv(k, v);
  store.current = fakeCookieStore();
  store.headers = new Headers();
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

describe("B1: a good link", () => {
  it.each([
    ["he", "", "/reset-password#"],
    ["en", "/en", "/en/reset-password#"],
  ])(
    "%s: exchanges once with the flow id and answers 307 to a relative path, not cached",
    async (locale, prefix, location) => {
      exchangeWritesSession();
      const response = await call(url(good, prefix), locale);
      expect(ssr.exchangeCodeForSession).toHaveBeenCalledTimes(1);
      expect(ssr.exchangeCodeForSession).toHaveBeenCalledWith("c-1", { flowId: FLOW });
      expect(response.status).toBe(307);
      expect(response.headers.get("location")).toBe(location);
      expect(response.headers.get("cache-control")).toContain("no-store");
      expect(response.headers.get("cache-control")).toContain("private");
    },
  );

  it("writes the session cookie HttpOnly, SameSite=Lax, Path=/", async () => {
    exchangeWritesSession();
    await call(url(good));
    expect(ssr.options?.cookieOptions).toEqual({ httpOnly: true, sameSite: "lax", path: "/" });
    expect(jar().set).toHaveBeenCalledWith(
      "sb-127-auth-token",
      "new-sb-127-auth-token",
      SESSION_OPTIONS,
    );
  });

  it("expires every verifier cookie of the request: the legacy one, the flow's, a second pending flow's and the index", async () => {
    store.current = fakeCookieStore([
      { name: "sb-127-auth-token-code-verifier", value: "legacy" },
      { name: `sb-127-auth-token-flow-${FLOW}-code-verifier`, value: "mine" },
      { name: `sb-127-auth-token-flow-${OTHER_FLOW}-code-verifier`, value: "another flow" },
      { name: "sb-127-auth-token-flows-code-verifier", value: "index" },
      { name: "sb-other-auth-token-code-verifier", value: "another project" },
      { name: "unrelated", value: "keep" },
    ]);
    exchangeWritesSession();
    await call(url(good));
    expect([...jar().jar.keys()].sort()).toEqual(["sb-127-auth-token", "unrelated"]);
  });

  it("hides the session cookie from the exchange's client, whoever is signed in", async () => {
    store.current = fakeCookieStore([{ name: "sb-127-auth-token", value: "A" }]);
    exchangeWritesSession();
    await call(url(good));
    const seen = await ssr.options?.cookies.getAll?.();
    expect(seen?.map((c) => c.name)).not.toContain("sb-127-auth-token");
  });

  it("shows the exchange's client the verifier cookies", async () => {
    store.current = fakeCookieStore([
      { name: `sb-127-auth-token-flow-${FLOW}-code-verifier`, value: "mine" },
      { name: "sb-127-auth-token.0", value: "A0" },
    ]);
    exchangeWritesSession();
    // Read inside the exchange, before the handler cleans up.
    let seen: string[] = [];
    ssr.exchangeCodeForSession.mockImplementation(async () => {
      seen = ((await ssr.options?.cookies.getAll?.()) ?? []).map((c) => c.name);
      return { data: {}, error: null };
    });
    await call(url(good));
    expect(seen).toEqual([`sb-127-auth-token-flow-${FLOW}-code-verifier`]);
  });

  it("leaves one session, the new one: another user's unsplit cookie goes when the new one is split, and the other way round", async () => {
    store.current = fakeCookieStore([{ name: "sb-127-auth-token", value: "A" }]);
    exchangeWritesSession(["sb-127-auth-token.0", "sb-127-auth-token.1"]);
    await call(url(good));
    expect([...jar().jar.keys()].sort()).toEqual(["sb-127-auth-token.0", "sb-127-auth-token.1"]);

    store.current = fakeCookieStore([
      { name: "sb-127-auth-token.0", value: "A0" },
      { name: "sb-127-auth-token.1", value: "A1" },
      { name: "sb-127-auth-token.2", value: "A2" },
    ]);
    exchangeWritesSession(["sb-127-auth-token"]);
    await call(url(good));
    expect([...jar().jar.keys()]).toEqual(["sb-127-auth-token"]);
    expect(jar().jar.get("sb-127-auth-token")).toBe("new-sb-127-auth-token");
  });
});

describe("B2: a link that cannot be used", () => {
  const link = "/forgot-password?error=link#";
  const unavailable = "/forgot-password?error=unavailable#";

  it.each([
    ["no query", ""],
    [
      "Auth's own error redirect",
      "error=access_denied&error_code=otp_expired&error_description=Email+link+is+invalid",
    ],
    ["a flow id and no code", `sb_flow_id=${FLOW}`],
    ["a code and no flow id", "code=c-1"],
    ["an empty code", `code=&sb_flow_id=${FLOW}`],
    ["an empty flow id", "code=c-1&sb_flow_id="],
    ["a repeated code", `code=a&code=b&sb_flow_id=${FLOW}`],
    ["a repeated flow id", `code=a&sb_flow_id=${FLOW}&sb_flow_id=${OTHER_FLOW}`],
    ["a flow id that is not an id", "code=a&sb_flow_id=../../x"],
  ])(
    "%s: link, and Auth is not called, with a legacy verifier in the jar",
    async (_name, query) => {
      store.current = fakeCookieStore([
        { name: "sb-127-auth-token-code-verifier", value: "legacy" },
        { name: "sb-127-auth-token", value: "A" },
      ]);
      const response = await call(url(query));
      expect(response.status).toBe(307);
      expect(response.headers.get("location")).toBe(link);
      expect(response.headers.get("cache-control")).toContain("no-store");
      expect(ssr.exchangeCodeForSession).not.toHaveBeenCalled();
      expect(jar().set).not.toHaveBeenCalled();
      expect(jar().delete).not.toHaveBeenCalled();
    },
  );

  it("answers in English for /en", async () => {
    const response = await call(url("", "/en"), "en");
    expect(response.headers.get("location")).toBe("/en/forgot-password?error=link#");
  });

  it.each([
    ["flow_state_not_found", new AuthApiError("m", 404, "flow_state_not_found")],
    ["bad_code_verifier", new AuthApiError("m", 400, "bad_code_verifier")],
    ["flow_state_expired", new AuthApiError("m", 400, "flow_state_expired")],
    ["an unknown code", new AuthApiError("m", 400, "something_new")],
    ["no verifier in this jar", new AuthPKCECodeVerifierMissingError()],
  ])("%s from the exchange: link", async (_name, error) => {
    ssr.exchangeCodeForSession.mockResolvedValue({ data: {}, error });
    const response = await call(url(good));
    expect(ssr.exchangeCodeForSession).toHaveBeenCalledTimes(1);
    expect(response.headers.get("location")).toBe(link);
  });

  it.each([
    ["a refused connection", () => ({ data: {}, error: new AuthRetryableFetchError("x", 0) })],
    ["a 500", () => ({ data: {}, error: new AuthApiError("m", 500, "unexpected_failure") })],
    ["a 502", () => ({ data: {}, error: new AuthRetryableFetchError("x", 502) })],
    ["a 429", () => ({ data: {}, error: new AuthApiError("m", 429, "over_request_rate_limit") })],
  ])("%s from the exchange: unavailable", async (_name, answer) => {
    ssr.exchangeCodeForSession.mockResolvedValue(answer());
    const response = await call(url(good));
    expect(response.headers.get("location")).toBe(unavailable);
  });

  it.each([
    ["our deadline", new AuthTimeoutError("no answer")],
    ["a TypeError", new TypeError("fetch failed")],
    ["a string", "boom"],
  ])("%s thrown by the exchange: unavailable", async (_name, thrown) => {
    ssr.exchangeCodeForSession.mockRejectedValue(thrown);
    const response = await call(url(good));
    expect(response.status).toBe(307);
    expect(response.headers.get("location")).toBe(unavailable);
  });

  it("no Supabase configuration: unavailable, and nothing is called", async () => {
    vi.stubEnv("SUPABASE_URL", "");
    const response = await call(url(good));
    expect(response.headers.get("location")).toBe(unavailable);
    expect(ssr.exchangeCodeForSession).not.toHaveBeenCalled();
  });

  it("a failed exchange touches no session cookie: whoever is signed in stays signed in", async () => {
    store.current = fakeCookieStore([
      { name: "sb-127-auth-token.0", value: "A0" },
      { name: "sb-127-auth-token.1", value: "A1" },
      { name: `sb-127-auth-token-flow-${FLOW}-code-verifier`, value: "mine" },
    ]);
    ssr.exchangeCodeForSession.mockResolvedValue({
      data: {},
      error: new AuthApiError("m", 400, "bad_code_verifier"),
    });
    await call(url(good));
    expect(jar().jar.get("sb-127-auth-token.0")).toBe("A0");
    expect(jar().jar.get("sb-127-auth-token.1")).toBe("A1");
    for (const [name] of jar().delete.mock.calls) expect(name).not.toMatch(/auth-token(\.\d+)?$/);
    for (const [name] of jar().set.mock.calls) expect(name).not.toMatch(/auth-token(\.\d+)?$/);
  });

  it.each(["//evil.example", "/.//evil.example", "https://evil.example", "/account"])(
    "next=%s and redirect_to=https://evil.example change no Location, on success or failure",
    async (next) => {
      const extra = `&next=${encodeURIComponent(next)}&redirect_to=${encodeURIComponent("https://evil.example")}`;
      exchangeWritesSession();
      const ok = await call(url(good + extra));
      expect(ok.headers.get("location")).toBe("/reset-password#");
      ssr.exchangeCodeForSession.mockResolvedValue({
        data: {},
        error: new AuthApiError("m", 400, "bad_code_verifier"),
      });
      const failed = await call(url(good + extra));
      expect(failed.headers.get("location")).toBe(link);
      const none = await call(url(`next=${encodeURIComponent(next)}`));
      expect(none.headers.get("location")).toBe(link);
    },
  );

  it("never builds an absolute URL: the Location is a path, whatever Host says", async () => {
    exchangeWritesSession();
    const response = await GET(
      new NextRequest("http://localhost:3092/auth/recovery?" + good, {
        headers: { host: "evil.example" },
      }),
      { params: Promise.resolve({ locale: "he" }) },
    );
    expect(response.headers.get("location")).toMatch(/^\/[^/]/);
  });

  it("a locale that is not one is a 404", async () => {
    const response = await call(url(good), "xx");
    expect(response.status).toBe(404);
    expect(ssr.exchangeCodeForSession).not.toHaveBeenCalled();
  });
});

describe("B11: logs", () => {
  it("each failing exchange logs one line with name, code and status, and nothing from the request", async () => {
    store.current = fakeCookieStore([
      { name: `sb-127-auth-token-flow-${FLOW}-code-verifier`, value: "VERIFIER-VALUE" },
      { name: "sb-127-auth-token", value: "SESSION-VALUE" },
    ]);
    const query = `code=SECRET-CODE&sb_flow_id=${FLOW}&error_description=SECRET-DESCRIPTION`;
    for (const error of [
      new AuthApiError("SECRET-CODE in the message", 400, "bad_code_verifier"),
      new AuthRetryableFetchError("SECRET-CODE", 0),
      new AuthPKCECodeVerifierMissingError(),
    ]) {
      vi.mocked(console.error).mockClear();
      ssr.exchangeCodeForSession.mockResolvedValue({ data: {}, error });
      await call(url(query));
      expect(console.error).toHaveBeenCalledTimes(1);
      const line = String(vi.mocked(console.error).mock.calls[0]![0]);
      expect(line).toMatch(/^\[web\] password recovery callback: \w+ code=\S+ status=\S+$/);
      for (const leaked of ["SECRET", FLOW, "VERIFIER-VALUE", "SESSION-VALUE", "sb-127"]) {
        expect(line).not.toContain(leaked);
      }
    }
  });

  it("a thrown non-Auth error logs its name only", async () => {
    ssr.exchangeCodeForSession.mockRejectedValue(new TypeError("fetch failed for SECRET-CODE"));
    await call(url(`code=SECRET-CODE&sb_flow_id=${FLOW}`));
    expect(console.error).toHaveBeenCalledTimes(1);
    expect(String(vi.mocked(console.error).mock.calls[0]![0])).toBe(
      "[web] password recovery callback: TypeError",
    );
  });

  it("a request that never reaches Auth logs nothing", async () => {
    await call(url("error=access_denied&error_description=SECRET-DESCRIPTION"));
    expect(console.error).not.toHaveBeenCalled();
  });
});

// R3, Q8: the route answers GET and nothing else. `HEAD` is exported only to refuse: without it Next
// runs `GET` for a HEAD, which would spend the one-time code.
describe("methods (R3, Q8)", () => {
  it("exports GET and HEAD and nothing else, so no other method can be added by accident", () => {
    expect(Object.keys(route).sort()).toEqual(["GET", "HEAD"]);
  });

  it("HEAD answers 405 and never exchanges the code", async () => {
    const response = await route.HEAD();
    expect(response.status).toBe(405);
    expect(response.headers.get("allow")).toBe("GET");
    expect(ssr.exchangeCodeForSession).not.toHaveBeenCalled();
    expect(ssr.createServerClient).not.toHaveBeenCalled();
  });

  it("every Location ends in an empty fragment, so the browser drops one that Auth's redirect carried (S3, U7)", async () => {
    exchangeWritesSession();
    for (const [query, prefix, locale] of [
      [good, "", "he"],
      [good, "/en", "en"],
      ["", "", "he"],
      [`code=x&sb_flow_id=${FLOW}`, "/en", "en"],
    ] as const) {
      if (query === `code=x&sb_flow_id=${FLOW}`) {
        ssr.exchangeCodeForSession.mockResolvedValue({
          data: {},
          error: new AuthApiError("m", 400, "flow_state_expired"),
        });
      }
      const response = await call(url(query, prefix), locale);
      expect(response.headers.get("location")?.endsWith("#"), `${prefix}/${query}`).toBe(true);
      expect(response.headers.get("location")?.split("#")).toHaveLength(2);
    }
  });
});
