import { describe, expect, it, vi } from "vitest";
import { config } from "./proxy";

// Only the matcher is under test; next-intl's middleware needs Next's runtime to load.
vi.mock("next-intl/middleware", () => ({ default: () => () => undefined }));

// Next compiles the matcher with path-to-regexp; this one is also a plain regular expression.
const matcher = new RegExp(`^${config.matcher}$`);

describe("proxy matcher", () => {
  it.each(["/", "/en", "/en/orders", "/does-not-exist", "/users/jane.doe", "/api-keys", "/apiary"])(
    "runs the locale proxy for %s",
    (path) => {
      expect(matcher.test(path)).toBe(true);
    },
  );

  it.each([
    "/api/health",
    "/trpc/a",
    "/_next/static/x.js",
    "/_vercel/insights",
    "/favicon.ico",
    "/robots.txt",
  ])("skips %s", (path) => {
    expect(matcher.test(path)).toBe(false);
  });
});
