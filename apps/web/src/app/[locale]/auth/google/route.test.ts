// The Google callback with `@supabase/ssr` replaced by the stub in `auth/test-support.ts`. What the
// handler does with the request's query, the library's answers and the cookie jar. The real library's
// behaviour is in `auth/google-callback-real-library.test.ts`.
import { NextRequest } from "next/server";
import { AuthApiError, AuthRetryableFetchError } from "@supabase/supabase-js";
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
const url = (query: string, prefix = "") => `${prefix}/auth/google?${query}`;
const good = `code=c-1&sb_flow_id=${FLOW}`;
const signedIn = { data: { session: {}, user: {} }, error: null };

function exchangeWritesSession(names: string[] = ["sb-127-auth-token"]) {
  ssr.exchangeCodeForSession.mockImplementation(async () => {
    await ssr.options?.cookies.setAll?.(
      names.map((name) => ({ name, value: `new-${name}`, options: SESSION_OPTIONS })),
      {},
    );
    return signedIn;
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

describe("a return that works (criterion 4)", () => {
  it.each([
    ["he", "", "/businesses#"],
    ["en", "/en", "/en/businesses#"],
  ])(
    "%s: one exchange with the flow id, then 307 to the default path, relative, not cached",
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

  it("goes to a checked next, in the locale", async () => {
    exchangeWritesSession();
    expect((await call(url(`${good}&next=%2Faccount`))).headers.get("location")).toBe("/account#");
    expect((await call(url(`${good}&next=%2Faccount`, "/en"), "en")).headers.get("location")).toBe(
      "/en/account#",
    );
  });

  it("hides the session cookie from the exchange's client, and shows it the verifiers", async () => {
    store.current = fakeCookieStore([
      { name: "sb-127-auth-token", value: "A" },
      { name: `sb-127-auth-token-flow-${FLOW}-code-verifier`, value: "mine" },
    ]);
    let seen: string[] = [];
    ssr.exchangeCodeForSession.mockImplementation(async () => {
      seen = ((await ssr.options?.cookies.getAll?.()) ?? []).map((c) => c.name);
      return signedIn;
    });
    await call(url(good));
    expect(seen).toEqual([`sb-127-auth-token-flow-${FLOW}-code-verifier`]);
  });

  it("leaves one session, the new one, and no verifier cookie of any flow", async () => {
    store.current = fakeCookieStore([
      { name: "sb-127-auth-token", value: "A" },
      { name: "sb-127-auth-token-code-verifier", value: "legacy" },
      { name: `sb-127-auth-token-flow-${FLOW}-code-verifier`, value: "mine" },
      { name: `sb-127-auth-token-flow-${OTHER_FLOW}-code-verifier`, value: "another flow" },
      { name: "sb-127-auth-token-flows-code-verifier", value: "index" },
      { name: "unrelated", value: "keep" },
    ]);
    exchangeWritesSession(["sb-127-auth-token.0", "sb-127-auth-token.1"]);
    await call(url(good));
    expect([...jar().jar.keys()].sort()).toEqual([
      "sb-127-auth-token.0",
      "sb-127-auth-token.1",
      "unrelated",
    ]);
  });

  it("a yes from Auth with no session is the unavailable notice, and nothing is cleaned up", async () => {
    store.current = fakeCookieStore([{ name: "sb-127-auth-token", value: "A" }]);
    ssr.exchangeCodeForSession.mockResolvedValue({ data: {}, error: null });
    const response = await call(url(good));
    expect(response.headers.get("location")).toBe("/sign-in?error=unavailable#");
    expect(jar().delete).not.toHaveBeenCalled();
  });
});

describe("a return that cannot be used (criterion 5)", () => {
  const google = "/sign-in?error=google#";
  const unavailable = "/sign-in?error=unavailable#";

  it.each([
    ["no query", ""],
    [
      "Auth's own error redirect for a cancel at Google, as Auth builds it",
      `error=access_denied&error_description=The+user+denied&next=%2Fbusinesses&sb_flow_id=${FLOW}`,
    ],
    [
      "Auth's own error for a code Google refused",
      `error=server_error&error_code=unexpected_failure&error_description=x&next=%2Fbusinesses&sb_flow_id=${FLOW}`,
    ],
    ["a flow id and no code", `sb_flow_id=${FLOW}`],
    ["a code and no flow id", "code=c-1"],
    ["an empty code", `code=&sb_flow_id=${FLOW}`],
    ["an empty flow id", "code=c-1&sb_flow_id="],
    ["a repeated code", `code=a&code=b&sb_flow_id=${FLOW}`],
    ["a repeated flow id", `code=a&sb_flow_id=${FLOW}&sb_flow_id=${OTHER_FLOW}`],
    ["a flow id that is not an id", "code=a&sb_flow_id=../../x"],
  ])("%s: the Google notice, Auth is not called, no cookie is touched", async (_name, query) => {
    store.current = fakeCookieStore([
      { name: "sb-127-auth-token-code-verifier", value: "legacy" },
      { name: "sb-127-auth-token", value: "A" },
    ]);
    const response = await call(url(query));
    expect(response.status).toBe(307);
    expect(response.headers.get("location")).toBe(google);
    expect(response.headers.get("cache-control")).toContain("no-store");
    expect(ssr.exchangeCodeForSession).not.toHaveBeenCalled();
    expect(jar().set).not.toHaveBeenCalled();
    expect(jar().delete).not.toHaveBeenCalled();
  });

  it("answers in English for /en", async () => {
    const response = await call(url("", "/en"), "en");
    expect(response.headers.get("location")).toBe("/en/sign-in?error=google#");
  });

  it.each([
    ["flow_state_not_found", new AuthApiError("m", 404, "flow_state_not_found")],
    ["bad_code_verifier", new AuthApiError("m", 400, "bad_code_verifier")],
    ["flow_state_expired", new AuthApiError("m", 400, "flow_state_expired")],
    ["an unknown code", new AuthApiError("m", 400, "something_new")],
  ])("%s from the exchange: the Google notice", async (_name, error) => {
    ssr.exchangeCodeForSession.mockResolvedValue({ data: {}, error });
    const response = await call(url(good));
    expect(response.headers.get("location")).toBe(google);
  });

  it.each([
    ["a refused connection", () => ({ data: {}, error: new AuthRetryableFetchError("x", 0) })],
    ["a 500", () => ({ data: {}, error: new AuthApiError("m", 500, "unexpected_failure") })],
    ["a 429", () => ({ data: {}, error: new AuthApiError("m", 429, "over_request_rate_limit") })],
  ])("%s from the exchange: unavailable", async (_name, answer) => {
    ssr.exchangeCodeForSession.mockResolvedValue(answer());
    expect((await call(url(good))).headers.get("location")).toBe(unavailable);
  });

  it.each([
    ["our deadline", new AuthTimeoutError("no answer")],
    ["a TypeError", new TypeError("fetch failed")],
  ])("%s thrown by the exchange: unavailable", async (_name, thrown) => {
    ssr.exchangeCodeForSession.mockRejectedValue(thrown);
    expect((await call(url(good))).headers.get("location")).toBe(unavailable);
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
    for (const [name] of [...jar().set.mock.calls, ...jar().delete.mock.calls]) {
      expect(name).not.toMatch(/auth-token(\.\d+)?$/);
    }
  });

  it("a locale that is not one is a 404", async () => {
    const response = await call(url(good), "xx");
    expect(response.status).toBe(404);
    expect(ssr.exchangeCodeForSession).not.toHaveBeenCalled();
  });
});

describe("criterion 6: a hostile next, on success and on failure", () => {
  it.each([
    "//evil.example",
    "/\\evil.example",
    "/.//evil.example",
    "https://evil.example",
    "javascript:alert(1)",
  ])("next=%s lands on /businesses, redirect_to changes nothing", async (next) => {
    const extra = `&next=${encodeURIComponent(next)}&redirect_to=${encodeURIComponent("https://evil.example")}`;
    exchangeWritesSession();
    expect((await call(url(good + extra))).headers.get("location")).toBe("/businesses#");
    ssr.exchangeCodeForSession.mockResolvedValue({
      data: {},
      error: new AuthApiError("m", 400, "bad_code_verifier"),
    });
    expect((await call(url(good + extra))).headers.get("location")).toBe("/sign-in?error=google#");
  });

  it("two next values: the default", async () => {
    exchangeWritesSession();
    const response = await call(url(`${good}&next=%2Faccount&next=%2Fother`));
    expect(response.headers.get("location")).toBe("/businesses#");
  });

  it("never builds an absolute URL: the Location is a path, whatever Host says", async () => {
    exchangeWritesSession();
    const response = await GET(
      new NextRequest("http://localhost:3092/auth/google?" + good, {
        headers: { host: "evil.example" },
      }),
      { params: Promise.resolve({ locale: "he" }) },
    );
    expect(response.headers.get("location")).toMatch(/^\/[^/]/);
  });
});

describe("criterion 8: logs", () => {
  it("each failing exchange logs one line with name, code and status, and nothing from the request", async () => {
    store.current = fakeCookieStore([
      { name: `sb-127-auth-token-flow-${FLOW}-code-verifier`, value: "VERIFIER-VALUE" },
      { name: "sb-127-auth-token", value: "SESSION-VALUE" },
    ]);
    const query = `code=SECRET-CODE&sb_flow_id=${FLOW}&error_description=SECRET-DESCRIPTION&next=%2FSECRET-NEXT`;
    for (const error of [
      new AuthApiError("SECRET-CODE in the message", 400, "bad_code_verifier"),
      new AuthRetryableFetchError("SECRET-CODE", 0),
    ]) {
      vi.mocked(console.error).mockClear();
      ssr.exchangeCodeForSession.mockResolvedValue({ data: {}, error });
      await call(url(query));
      expect(console.error).toHaveBeenCalledTimes(1);
      const line = String(vi.mocked(console.error).mock.calls[0]![0]);
      expect(line).toMatch(/^\[web\] google callback: \w+ code=\S+ status=\S+$/);
      for (const leaked of ["SECRET", FLOW, "VERIFIER-VALUE", "SESSION-VALUE", "sb-127"]) {
        expect(line).not.toContain(leaked);
      }
    }
  });

  it("a thrown non-Auth error logs its name only", async () => {
    ssr.exchangeCodeForSession.mockRejectedValue(new TypeError("fetch failed for SECRET-CODE"));
    await call(url(`code=SECRET-CODE&sb_flow_id=${FLOW}`));
    expect(String(vi.mocked(console.error).mock.calls[0]![0])).toBe(
      "[web] google callback: TypeError",
    );
  });

  it("a request that never reaches Auth logs nothing, Auth's error_description included", async () => {
    await call(url("error=access_denied&error_description=SECRET-DESCRIPTION"));
    expect(console.error).not.toHaveBeenCalled();
  });
});

// The route answers GET and nothing else. `HEAD` is exported only to refuse: without it Next runs
// `GET` for a HEAD, which would spend the one-time code (criterion 7).
describe("methods (criterion 7)", () => {
  it("exports GET and HEAD and nothing else", () => {
    expect(Object.keys(route).sort()).toEqual(["GET", "HEAD"]);
  });

  it("HEAD answers 405 and never exchanges the code", async () => {
    const response = await route.HEAD();
    expect(response.status).toBe(405);
    expect(response.headers.get("allow")).toBe("GET");
    expect(ssr.exchangeCodeForSession).not.toHaveBeenCalled();
    expect(ssr.createServerClient).not.toHaveBeenCalled();
  });

  it("every Location ends in one empty fragment, so the browser drops one Auth's redirect carried", async () => {
    for (const [query, prefix, locale] of [
      [good, "", "he"],
      [good, "/en", "en"],
      ["error=access_denied", "", "he"],
    ] as const) {
      exchangeWritesSession();
      const response = await call(url(query, prefix), locale);
      const location = response.headers.get("location");
      expect(location?.endsWith("#"), `${prefix}/${query}`).toBe(true);
      expect(location?.split("#")).toHaveLength(2);
    }
  });
});
