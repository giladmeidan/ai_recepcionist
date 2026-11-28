import { NextRequest } from "next/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

const intl = vi.hoisted(() => vi.fn(() => undefined));
// next-intl's middleware is mocked: the tests check which requests reach it.
vi.mock("next-intl/middleware", () => ({ default: () => intl }));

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
  beforeEach(() => intl.mockClear());

  // The path is appended to the origin, not resolved against it, so `//evil.example/x` stays a path.
  const request = (path: string) => new NextRequest(`http://127.0.0.1:3000${path}`);

  it("rewrites a malformed path and does not call next-intl", () => {
    const response = proxy(request("/%ZZ"));
    expect(response.headers.get("x-middleware-rewrite")).toMatch(/\/he\/%25ZZ$/);
    expect(response.headers.get("x-middleware-request-x-next-intl-locale")).toBe("he");
    expect(intl).not.toHaveBeenCalled();
  });

  it("keeps the rewrite on the request origin", () => {
    const req = request("//evil.example/%ZZ");
    const response = proxy(req);
    const target = new URL(response.headers.get("x-middleware-rewrite") ?? "");
    expect(target.host).toBe(new URL(req.url).host);
    expect(target.pathname.startsWith("/he/")).toBe(true);
  });

  it("answers a malformed English path in English", () => {
    const response = proxy(request("/en/%ZZ"));
    expect(response.headers.get("x-middleware-rewrite")).toMatch(/\/en\/%25ZZ$/);
    expect(response.headers.get("x-middleware-request-x-next-intl-locale")).toBe("en");
  });

  it("rewrites a control-character path and does not call next-intl", () => {
    const response = proxy(request("/%00"));
    expect(response.headers.get("x-middleware-rewrite")).toMatch(/\/he\/%2500$/);
    expect(response.headers.get("x-middleware-request-x-next-intl-locale")).toBe("he");
    expect(intl).not.toHaveBeenCalled();
  });

  it("answers a control-character English path in English", () => {
    const response = proxy(request("/en/%00"));
    expect(response.headers.get("x-middleware-rewrite")).toMatch(/\/en\/%2500$/);
    expect(response.headers.get("x-middleware-request-x-next-intl-locale")).toBe("en");
    expect(intl).not.toHaveBeenCalled();
  });

  it("overwrites a locale header the client sent on a control-character path", () => {
    const req = new NextRequest("http://127.0.0.1:3000/%00", {
      headers: { "x-next-intl-locale": "en" },
    });
    const response = proxy(req);
    expect(response.headers.get("x-middleware-request-x-next-intl-locale")).toBe("he");
    expect(response.headers.get("x-middleware-rewrite")).toMatch(/\/he\/%2500$/);
  });

  it("lets a static-file path through with the locale of its prefix", () => {
    const response = proxy(request("/en/x.json"));
    expect(response.headers.get("x-middleware-next")).toBe("1");
    expect(response.headers.get("x-middleware-rewrite")).toBeNull();
    expect(response.headers.get("x-middleware-request-x-next-intl-locale")).toBe("en");
    expect(intl).not.toHaveBeenCalled();
  });

  it("lets an unprefixed static-file path through with the Hebrew locale header", () => {
    const response = proxy(request("/robots.txt"));
    expect(response.headers.get("x-middleware-next")).toBe("1");
    expect(response.headers.get("x-middleware-request-x-next-intl-locale")).toBe("he");
    expect(intl).not.toHaveBeenCalled();
  });

  it("overwrites a locale header the client sent, so the URL picks the language", () => {
    const req = new NextRequest("http://127.0.0.1:3000/robots.txt", {
      headers: { "x-next-intl-locale": "en" },
    });
    const response = proxy(req);
    expect(response.headers.get("x-middleware-request-x-next-intl-locale")).toBe("he");
  });

  it("hands every other path to next-intl", () => {
    const req = request("/en/orders");
    proxy(req);
    expect(intl).toHaveBeenCalledWith(req);
  });
});
