import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AUTH_DOWN_HEADER } from "./auth/auth-timeout";
import { resetSsr, ssr, TEST_SUPABASE_ENV } from "./auth/test-support";

vi.mock("@supabase/ssr", async () => (await import("./auth/test-support")).ssrModule);

// The real next-intl middleware: these tests are about how the refresh and next-intl's responses fit
// together (cookies, cache headers and the request the page sees).
import proxy from "./proxy";

const CACHE = {
  "Cache-Control": "private, no-cache, no-store, must-revalidate, max-age=0",
  Expires: "0",
  Pragma: "no-cache",
};
const OPTIONS = { httpOnly: true, sameSite: "lax", path: "/", maxAge: 34560000 } as const;
const CLAIMS = { sub: "11111111-1111-1111-1111-111111111111" };

const request = (path: string, cookie = "sb-127-auth-token.0=old") =>
  new NextRequest(`http://127.0.0.1:3000${path}`, { headers: { cookie } });

// A stand-in for the library: a session whose cookie is "old" refreshes into a new, chunked one and
// reports it through `setAll`; a session that is already new changes nothing.
function refreshingStub() {
  ssr.getClaims.mockImplementation(async () => {
    const all = await ssr.options?.cookies.getAll();
    const current = all?.find((c) => c.name === "sb-127-auth-token.0");
    if (current?.value === "old") {
      await ssr.options?.cookies.setAll?.(
        [
          { name: "sb-127-auth-token.0", value: "new-a", options: OPTIONS },
          { name: "sb-127-auth-token.1", value: "new-b", options: OPTIONS },
        ],
        CACHE,
      );
    }
    return { data: { claims: CLAIMS, header: {}, signature: [] }, error: null };
  });
}

beforeEach(() => {
  resetSsr();
  for (const [k, v] of Object.entries(TEST_SUPABASE_ENV)) vi.stubEnv(k, v);
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

describe("cookies survive next-intl (criterion 5)", () => {
  it.each([
    ["/", "rewrite", true],
    ["/en/account", "next", true],
    ["/he/account", "redirect", false],
  ])("%s (%s) carries the refreshed cookies and cache headers", async (path, kind, seenByPage) => {
    refreshingStub();
    const response = await proxy(request(path));

    if (kind === "rewrite") expect(response.headers.get("x-middleware-rewrite")).toContain("/he");
    if (kind === "next") expect(response.headers.get("x-middleware-next")).toBe("1");
    if (kind === "redirect") expect(response.headers.get("location")).toMatch(/\/account$/);

    const setCookie = response.headers.getSetCookie();
    expect(setCookie.filter((c) => c.startsWith("sb-127-auth-token.0=new-a"))).toHaveLength(1);
    expect(setCookie.filter((c) => c.startsWith("sb-127-auth-token.1=new-b"))).toHaveLength(1);
    for (const cookie of setCookie) {
      expect(cookie).toMatch(/HttpOnly/i);
      expect(cookie).toMatch(/SameSite=lax/i);
      expect(cookie).toMatch(/Path=\//i);
    }
    expect(response.headers.get("cache-control")).toBe(CACHE["Cache-Control"]);
    expect(response.headers.get("expires")).toBe(CACHE.Expires);
    expect(response.headers.get("pragma")).toBe(CACHE.Pragma);

    // The page rendered in this same request sees the new session, not the expired one.
    if (seenByPage) {
      const seen = response.headers.get("x-middleware-request-cookie") ?? "";
      expect(seen).toContain("sb-127-auth-token.0=new-a");
      expect(seen).toContain("sb-127-auth-token.1=new-b");
      expect(seen).not.toContain("=old");
    }
    // The T004/T015 locale header is kept. A redirect renders no page, so next-intl sets no request
    // headers on it (the brief expected one here; the refresh does not change that).
    expect(response.headers.get("x-middleware-request-x-next-intl-locale")).toBe(
      kind === "redirect" ? null : path.startsWith("/en") ? "en" : "he",
    );
  });
});

describe("safe to run twice (criterion 2)", () => {
  it("gives each of two copies of the request the complete new cookie set, and deletes nothing", async () => {
    refreshingStub();
    const first = await proxy(request("/en/account"));
    const second = await proxy(request("/en/account"));
    for (const response of [first, second]) {
      const cookies = response.headers.getSetCookie();
      expect(cookies.map((c) => c.split(";")[0]).sort()).toEqual([
        "sb-127-auth-token.0=new-a",
        "sb-127-auth-token.1=new-b",
      ]);
      expect(cookies.join("\n")).not.toMatch(/Max-Age=0|Expires=Thu, 01 Jan 1970/i);
    }
  });

  it("a second run on the same request sees the refreshed cookie and adds none", async () => {
    refreshingStub();
    const req = request("/en/account");
    await proxy(req);
    const again = await proxy(req);
    expect(again.headers.getSetCookie()).toEqual([]);
    expect(again.headers.get("x-middleware-request-cookie")).toContain("sb-127-auth-token.0=new-a");
    expect(ssr.getClaims).toHaveBeenCalledTimes(2);
  });
});

describe("a refresh that fails is harmless (criterion 7)", () => {
  const FAILURES = {
    rejects: () => ssr.getClaims.mockRejectedValue(new Error("boom cookie=SECRET-COOKIE")),
    "returns a retryable error": () =>
      ssr.getClaims.mockResolvedValue({
        data: null,
        error: Object.assign(new Error("down TOKEN=SECRET-TOKEN"), {
          name: "AuthRetryableFetchError",
          __isAuthError: true,
          status: 0,
        }),
      }),
  } as const;

  it.each(Object.keys(FAILURES))("gives next-intl's response when getClaims %s", async (name) => {
    FAILURES[name as keyof typeof FAILURES]();
    const log = vi.spyOn(console, "error").mockImplementation(() => {});
    const response = await proxy(request("/en/account", "sb-127-auth-token.0=SECRET-COOKIE"));
    expect(response.headers.get("x-middleware-next")).toBe("1");
    expect(response.status).toBe(200);
    expect(response.headers.getSetCookie()).toEqual([]);
    const logged = JSON.stringify(log.mock.calls);
    expect(logged).not.toContain("SECRET-COOKIE");
    expect(logged).not.toContain("SECRET-TOKEN");
  });
});

describe("an Auth that does not answer", () => {
  const down = (path: string, headers: Record<string, string> = {}) =>
    new NextRequest(`http://127.0.0.1:3000${path}`, {
      headers: { cookie: "sb-127-auth-token.0=old", ...headers },
    });

  beforeEach(() => {
    vi.spyOn(console, "error").mockImplementation(() => {});
  });

  it("stops waiting after the deadline, with next-intl's own response", async () => {
    ssr.getClaims.mockReturnValue(new Promise(() => {}));
    vi.useFakeTimers();
    try {
      const pending = proxy(down("/en/account"));
      await vi.advanceTimersByTimeAsync(10_000);
      const response = await pending;
      expect(response.headers.get("x-middleware-next")).toBe("1");
      expect(response.headers.getSetCookie()).toEqual([]);
    } finally {
      vi.useRealTimers();
    }
  });

  it.each([
    [
      "a retryable error",
      () =>
        ssr.getClaims.mockRejectedValue(
          Object.assign(new Error("x"), {
            name: "AuthRetryableFetchError",
            __isAuthError: true,
            status: 0,
          }),
        ),
    ],
    [
      "a 5xx answer",
      () =>
        ssr.getClaims.mockResolvedValue({
          data: null,
          error: Object.assign(new Error("x"), {
            name: "AuthApiError",
            __isAuthError: true,
            status: 503,
          }),
        }),
    ],
  ])(
    "tells the page Auth is down after %s, so the page does not wait again",
    async (_name, arrange) => {
      arrange();
      const response = await proxy(down("/en/account"));
      expect(response.headers.get(`x-middleware-request-${AUTH_DOWN_HEADER}`)).toBe("1");
    },
  );

  it("does not tell the page anything when Auth answered", async () => {
    refreshingStub();
    const response = await proxy(down("/en/account"));
    expect(response.headers.get(`x-middleware-request-${AUTH_DOWN_HEADER}`)).toBeNull();
  });

  it("does not trust the flag from a client", async () => {
    refreshingStub();
    const response = await proxy(down("/en/account", { [AUTH_DOWN_HEADER]: "1" }));
    expect(response.headers.get(`x-middleware-request-${AUTH_DOWN_HEADER}`)).toBeNull();
    // ... also on a path that returns before the refresh.
    const file = await proxy(down("/en/x.json", { [AUTH_DOWN_HEADER]: "1" }));
    expect(file.headers.get(`x-middleware-request-${AUTH_DOWN_HEADER}`)).toBeNull();
  });
});

describe("cookies the library deletes (an unusable refresh token)", () => {
  it("passes the deletions to the response and to the page, and the layout can then redirect once", async () => {
    ssr.getClaims.mockImplementation(async () => {
      await ssr.options?.cookies.setAll?.(
        [
          { name: "sb-127-auth-token.0", value: "", options: { ...OPTIONS, maxAge: 0 } },
          { name: "sb-127-auth-token.1", value: "", options: { ...OPTIONS, maxAge: 0 } },
        ],
        CACHE,
      );
      return { data: null, error: null };
    });
    const response = await proxy(request("/en/account"));
    const cookies = response.headers.getSetCookie();
    expect(cookies).toHaveLength(2);
    for (const cookie of cookies) {
      expect(cookie).toMatch(/^sb-127-auth-token\.[01]=;/);
      expect(cookie).toMatch(/Max-Age=0/i);
    }
    expect(response.headers.get("cache-control")).toBe(CACHE["Cache-Control"]);
    const seen = response.headers.get("x-middleware-request-cookie") ?? "";
    expect(seen).not.toContain("=old");
    expect(response.headers.get("location")).toBeNull();
  });
});

// T092 B10: the proxy leaves the recovery callback alone. With a session in the request, the refresh
// would read it, and for an expired one that is refused it would remove the PKCE verifier from the
// request before the handler runs (a good link would then show "no longer works").
describe("the recovery callback (T092 B10)", () => {
  const callback = (path: string, headers: Record<string, string> = {}) =>
    new NextRequest(`http://127.0.0.1:3000${path}`, {
      headers: {
        cookie: "sb-127-auth-token.0=old; sb-127-auth-token-flow-abcdefgh-code-verifier=v",
        ...headers,
      },
    });

  it.each([
    "/en/auth/recovery?code=c&sb_flow_id=abcdefgh",
    "/auth/recovery?code=c&sb_flow_id=abcdefgh",
  ])("%s: does not touch the session, and next-intl still routes it", async (path) => {
    refreshingStub();
    const response = await proxy(callback(path));
    expect(ssr.getClaims).not.toHaveBeenCalled();
    expect(ssr.createServerClient).not.toHaveBeenCalled();
    expect(response.headers.getSetCookie()).toEqual([]);
    expect(response.headers.get("cache-control")).toBeNull();
    // Hebrew without a prefix is rewritten to /he, English passes through.
    if (path.startsWith("/en")) expect(response.headers.get("x-middleware-next")).toBe("1");
    else expect(response.headers.get("x-middleware-rewrite")).toContain("/he/auth/recovery");
    // The handler gets the request's cookies exactly as the browser sent them.
    const seen = response.headers.get("x-middleware-request-cookie") ?? "";
    expect(seen).toContain("sb-127-auth-token.0=old");
    expect(seen).toContain("sb-127-auth-token-flow-abcdefgh-code-verifier=v");
    expect(response.headers.get("x-middleware-request-x-next-intl-locale")).toBe(
      path.startsWith("/en") ? "en" : "he",
    );
  });

  it("/he/auth/recovery is next-intl's usual redirect to the unprefixed path, query kept", async () => {
    refreshingStub();
    const response = await proxy(callback("/he/auth/recovery?code=c&sb_flow_id=abcdefgh"));
    expect(ssr.getClaims).not.toHaveBeenCalled();
    expect(response.headers.getSetCookie()).toEqual([]);
    const location = new URL(response.headers.get("location") ?? "");
    expect(location.pathname).toBe("/auth/recovery");
    expect(location.search).toBe("?code=c&sb_flow_id=abcdefgh");
  });

  it("still removes a flag the client sent", async () => {
    refreshingStub();
    const response = await proxy(callback("/en/auth/recovery?code=c", { [AUTH_DOWN_HEADER]: "1" }));
    expect(response.headers.get(`x-middleware-request-${AUTH_DOWN_HEADER}`)).toBeNull();
  });

  it.each(["/reset-password", "/forgot-password", "/en/reset-password", "/auth/recovery-x"])(
    "%s still refreshes the session",
    async (path) => {
      refreshingStub();
      await proxy(callback(path));
      expect(ssr.getClaims).toHaveBeenCalledTimes(1);
    },
  );
});

// T215 (criterion 7): the same for the Google callback. A refresh there would remove the verifier of
// the flow when the session in the request is expired and refused.
describe("the Google callback (T215)", () => {
  const callback = (path: string) =>
    new NextRequest(`http://127.0.0.1:3000${path}`, {
      headers: {
        cookie: "sb-127-auth-token.0=old; sb-127-auth-token-flow-abcdefgh-code-verifier=v",
      },
    });

  it.each([
    "/auth/google?code=c&sb_flow_id=abcdefgh",
    "/en/auth/google?code=c&sb_flow_id=abcdefgh",
  ])("%s: does not touch the session", async (path) => {
    refreshingStub();
    const response = await proxy(callback(path));
    expect(ssr.getClaims).not.toHaveBeenCalled();
    expect(ssr.createServerClient).not.toHaveBeenCalled();
    expect(response.headers.getSetCookie()).toEqual([]);
    const seen = response.headers.get("x-middleware-request-cookie") ?? "";
    expect(seen).toContain("sb-127-auth-token-flow-abcdefgh-code-verifier=v");
  });

  it("/he/auth/google is next-intl's redirect to the unprefixed path, with no refresh", async () => {
    refreshingStub();
    const response = await proxy(callback("/he/auth/google?code=c&sb_flow_id=abcdefgh"));
    expect(ssr.getClaims).not.toHaveBeenCalled();
    expect(response.headers.getSetCookie()).toEqual([]);
    expect(new URL(response.headers.get("location") ?? "").pathname).toBe("/auth/google");
  });

  it("/auth/googlex still refreshes the session", async () => {
    refreshingStub();
    await proxy(callback("/auth/googlex"));
    expect(ssr.getClaims).toHaveBeenCalledTimes(1);
  });
});
