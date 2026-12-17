import { NextRequest, NextResponse } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { resetSsr, ssr, TEST_SUPABASE_ENV } from "./auth/test-support";

const intl = vi.hoisted(() => vi.fn());
// next-intl's middleware is mocked: the tests check which requests reach it.
vi.mock("next-intl/middleware", () => ({ default: () => intl }));
// `@supabase/ssr` is the one port to Auth: a stub that counts clients and `getClaims` calls.
vi.mock("@supabase/ssr", async () => (await import("./auth/test-support")).ssrModule);

import proxy, { config } from "./proxy";

// Next compiles the matcher with path-to-regexp; this one is also a plain regular expression.
const matcher = new RegExp(`^${config.matcher}$`);

describe("proxy matcher", () => {
  it.each([
    "/",
    "/en",
    "/en/orders",
    "/does-not-exist",
    "/users/jane.doe",
    "/api-keys",
    "/apiary",
    "/robots.txt",
    "/favicon.ico",
    "/%ZZ",
  ])("runs the proxy for %s", (path) => {
    expect(matcher.test(path)).toBe(true);
  });

  it.each(["/api/health", "/trpc/a", "/_next/static/x.js", "/_vercel/insights"])(
    "skips %s",
    (path) => {
      expect(matcher.test(path)).toBe(false);
    },
  );
});

describe("proxy function", () => {
  beforeEach(() => {
    intl.mockReset();
    intl.mockImplementation(() => NextResponse.next());
  });

  // The path is appended to the origin, not resolved against it, so `//evil.example/x` stays a path.
  const request = (path: string) => new NextRequest(`http://127.0.0.1:3000${path}`);

  it("rewrites a malformed path and does not call next-intl", async () => {
    const response = await proxy(request("/%ZZ"));
    expect(response.headers.get("x-middleware-rewrite")).toMatch(/\/he\/%25ZZ$/);
    expect(response.headers.get("x-middleware-request-x-next-intl-locale")).toBe("he");
    expect(intl).not.toHaveBeenCalled();
  });

  it("keeps the rewrite on the request origin", async () => {
    const req = request("//evil.example/%ZZ");
    const response = await proxy(req);
    const target = new URL(response.headers.get("x-middleware-rewrite") ?? "");
    expect(target.host).toBe(new URL(req.url).host);
    expect(target.pathname.startsWith("/he/")).toBe(true);
  });

  it("answers a malformed English path in English", async () => {
    const response = await proxy(request("/en/%ZZ"));
    expect(response.headers.get("x-middleware-rewrite")).toMatch(/\/en\/%25ZZ$/);
    expect(response.headers.get("x-middleware-request-x-next-intl-locale")).toBe("en");
  });

  it("rewrites a control-character path and does not call next-intl", async () => {
    const response = await proxy(request("/%00"));
    expect(response.headers.get("x-middleware-rewrite")).toMatch(/\/he\/%2500$/);
    expect(response.headers.get("x-middleware-request-x-next-intl-locale")).toBe("he");
    expect(intl).not.toHaveBeenCalled();
  });

  it("answers a control-character English path in English", async () => {
    const response = await proxy(request("/en/%00"));
    expect(response.headers.get("x-middleware-rewrite")).toMatch(/\/en\/%2500$/);
    expect(response.headers.get("x-middleware-request-x-next-intl-locale")).toBe("en");
    expect(intl).not.toHaveBeenCalled();
  });

  it("overwrites a locale header the client sent on a control-character path", async () => {
    const req = new NextRequest("http://127.0.0.1:3000/%00", {
      headers: { "x-next-intl-locale": "en" },
    });
    const response = await proxy(req);
    expect(response.headers.get("x-middleware-request-x-next-intl-locale")).toBe("he");
    expect(response.headers.get("x-middleware-rewrite")).toMatch(/\/he\/%2500$/);
  });

  it("rewrites a trailing-space path and does not call next-intl", async () => {
    const response = await proxy(request("/%20"));
    expect(response.headers.get("x-middleware-rewrite")).toMatch(/\/he\/%2520$/);
    expect(response.headers.get("x-middleware-request-x-next-intl-locale")).toBe("he");
    expect(intl).not.toHaveBeenCalled();
  });

  it("answers a trailing-space English page path in English", async () => {
    const response = await proxy(request("/en/sign-in%20"));
    expect(response.headers.get("x-middleware-rewrite")).toMatch(/\/en\/sign-in%2520$/);
    expect(response.headers.get("x-middleware-request-x-next-intl-locale")).toBe("en");
    expect(intl).not.toHaveBeenCalled();
  });

  it("rewrites /he/%20 instead of redirecting it", async () => {
    const response = await proxy(request("/he/%20"));
    expect(response.headers.get("x-middleware-rewrite")).toMatch(/\/he\/%2520$/);
    expect(response.headers.get("location")).toBeNull();
    expect(intl).not.toHaveBeenCalled();
  });

  it.each([
    ["/en/sign-in%E2%80%A8", "en", /\/en\/sign-in%25E2%2580%25A8$/],
    ["/en/%E2%80%A8sign-in", "en", /\/en\/%25E2%2580%25A8sign-in$/],
    ["/en/sign-in%E2%80%A9", "en", /\/en\/sign-in%25E2%2580%25A9$/],
    ["/en/sign%E2%80%A8-in", "en", /\/en\/sign%25E2%2580%25A8-in$/],
    ["/he/sign-in%E2%80%A9", "he", /\/he\/sign-in%25E2%2580%25A9$/],
    ["/he/sign-in%E2%80%A8", "he", /\/he\/sign-in%25E2%2580%25A8$/],
    ["/sign-in%E2%80%A8", "he", /\/he\/sign-in%25E2%2580%25A8$/],
    ["/%E2%80%A8", "he", /\/he\/%25E2%2580%25A8$/],
  ])(
    "rewrites the line-terminator path %s and does not call next-intl",
    async (path, locale, rewrite) => {
      const response = await proxy(request(path));
      expect(response.headers.get("x-middleware-rewrite")).toMatch(rewrite);
      expect(response.headers.get("x-middleware-request-x-next-intl-locale")).toBe(locale);
      expect(response.headers.get("location")).toBeNull();
      expect(intl).not.toHaveBeenCalled();
    },
  );

  it("lets a static-file path through with the locale of its prefix", async () => {
    const response = await proxy(request("/en/x.json"));
    expect(response.headers.get("x-middleware-next")).toBe("1");
    expect(response.headers.get("x-middleware-rewrite")).toBeNull();
    expect(response.headers.get("x-middleware-request-x-next-intl-locale")).toBe("en");
    expect(intl).not.toHaveBeenCalled();
  });

  it("lets an unprefixed static-file path through with the Hebrew locale header", async () => {
    const response = await proxy(request("/robots.txt"));
    expect(response.headers.get("x-middleware-next")).toBe("1");
    expect(response.headers.get("x-middleware-request-x-next-intl-locale")).toBe("he");
    expect(intl).not.toHaveBeenCalled();
  });

  // T038: the language follows next-intl: the first segment decoded, compared without regard to case.
  it.each([
    ["/EN/x.json", "en"],
    ["/%65n/x.json", "en"],
    ["/%65N/x.json", "en"],
    ["/HE/x.json", "he"],
    ["/x.json", "he"],
    ["/%2565n/x.json", "he"],
  ])("answers the static-file path %s in %s", async (path, locale) => {
    const response = await proxy(request(path));
    expect(response.headers.get("x-middleware-next")).toBe("1");
    expect(response.headers.get("x-middleware-request-x-next-intl-locale")).toBe(locale);
    expect(intl).not.toHaveBeenCalled();
  });

  // T038 (T024's dot segments, pinned): `request.nextUrl` is built with the WHATWG URL parser, which
  // resolves `.`, `..`, `%2e` and `%2E` before the proxy runs. The request next-intl receives has the
  // resolved path, so no spelling reaches it with a dot segment, and `..` removes `en` (`/sign-in` is
  // Hebrew). This pins the URL parser and `NextRequest` as this test builds them, and that the proxy
  // passes the request on unchanged; it does not exercise Next's server path. That one is covered by the
  // curl evidence of T038 (`tasks/evidence/T038/curl-ac7-after.txt`): re-run it on a Next upgrade.
  it.each([
    ["/en/%2e%2e/sign-in", "/sign-in"],
    ["/he/%2e%2e/sign-in", "/sign-in"],
    ["/%2e%2e/sign-in", "/sign-in"],
    ["/en/.%2E/sign-in", "/sign-in"],
    ["/en/x/../sign-in", "/en/sign-in"],
    ["/en/x/%2e%2e/sign-in", "/en/sign-in"],
    ["/en/%2e/sign-in", "/en/sign-in"],
  ])("hands next-intl the resolved path for %s", async (path, resolved) => {
    const req = request(path);
    await proxy(req);
    expect(intl).toHaveBeenCalledTimes(1);
    const received = intl.mock.calls[0]![0] as NextRequest;
    expect(received.nextUrl.pathname).toBe(resolved);
    expect(decodeURI(received.nextUrl.pathname).split("/")).not.toContain("..");
    expect(decodeURI(received.nextUrl.pathname).split("/")).not.toContain(".");
  });

  it("overwrites a locale header the client sent, so the URL picks the language", async () => {
    const req = new NextRequest("http://127.0.0.1:3000/robots.txt", {
      headers: { "x-next-intl-locale": "en" },
    });
    const response = await proxy(req);
    expect(response.headers.get("x-middleware-request-x-next-intl-locale")).toBe("he");
  });

  it("hands every other path to next-intl", async () => {
    const req = request("/en/orders");
    await proxy(req);
    expect(intl).toHaveBeenCalledWith(req);
  });
});

describe("session refresh in the proxy", () => {
  const withSession = (path: string) =>
    new NextRequest(`http://127.0.0.1:3000${path}`, {
      headers: { cookie: "sb-127-auth-token=base64-session" },
    });

  beforeEach(() => {
    resetSsr();
    intl.mockReset();
    intl.mockImplementation(() => NextResponse.next());
    for (const [k, v] of Object.entries(TEST_SUPABASE_ENV)) vi.stubEnv(k, v);
    ssr.getClaims.mockResolvedValue({ data: null, error: null });
  });
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.restoreAllMocks();
  });

  // Criterion 1: moving the refresh above the early returns makes this fail.
  it.each([
    "/x.png",
    "/robots.txt",
    "/en/x.json",
    "/en/account/x.json",
    "/%ZZ",
    "/%00",
    "/%20",
    "/en/sign-in%20",
    "/en/sign-in%E2%80%A8",
    "/en/sign-in%E2%80%A9",
    "/en/sign%E2%80%A8-in",
    "/he/sign-in%E2%80%A8",
    "/%E2%80%A8",
  ])("does not touch Auth for %s, even with a session cookie", async (path) => {
    const response = await proxy(withSession(path));
    expect(ssr.createServerClient).not.toHaveBeenCalled();
    expect(ssr.getClaims).not.toHaveBeenCalled();
    expect(response.headers.getSetCookie()).toEqual([]);
  });

  it("refreshes exactly once for a page", async () => {
    await proxy(withSession("/en/account"));
    expect(ssr.createServerClient).toHaveBeenCalledTimes(1);
    expect(ssr.getClaims).toHaveBeenCalledTimes(1);
  });

  it("refreshes before next-intl, so the page sees the new cookie", async () => {
    await proxy(withSession("/en/account"));
    expect(ssr.getClaims.mock.invocationCallOrder[0]).toBeLessThan(
      intl.mock.invocationCallOrder[0] ?? 0,
    );
  });

  // Criterion 4: the proxy has no path-based branch for auth.
  it("treats /%65n/account like /en/account", async () => {
    const plain = await proxy(withSession("/en/account"));
    const encoded = await proxy(withSession("/%65n/account"));
    expect(ssr.getClaims).toHaveBeenCalledTimes(2);
    expect(encoded.headers.get("x-middleware-next")).toBe(plain.headers.get("x-middleware-next"));
    expect(intl).toHaveBeenCalledTimes(2);
  });

  // Criterion 3a: the proxy is not the auth gate.
  it.each([
    ["no session", () => ssr.getClaims.mockResolvedValue({ data: null, error: null })],
    [
      "an error",
      () =>
        ssr.getClaims.mockResolvedValue({
          data: null,
          error: Object.assign(new Error("x"), { status: 401 }),
        }),
    ],
    ["a thrown error", () => ssr.getClaims.mockRejectedValue(new Error("alg none"))],
  ])("gives next-intl's response, not a redirect or a 500, on %s", async (_name, arrange) => {
    arrange();
    vi.spyOn(console, "error").mockImplementation(() => {});
    const own = NextResponse.next();
    intl.mockReturnValue(own);
    const response = await proxy(withSession("/en/account"));
    expect(response).toBe(own);
    expect(response.status).toBe(200);
    expect(response.headers.get("location")).toBeNull();
  });

  it("does nothing when Supabase is not configured", async () => {
    vi.stubEnv("SUPABASE_URL", "");
    vi.spyOn(console, "error").mockImplementation(() => {});
    const own = NextResponse.next();
    intl.mockReturnValue(own);
    expect(await proxy(withSession("/en/account"))).toBe(own);
    expect(ssr.createServerClient).not.toHaveBeenCalled();
  });
});
