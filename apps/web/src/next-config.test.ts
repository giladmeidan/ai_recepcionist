import { describe, expect, it } from "vitest";
import config from "../next.config";

// T092 S4 and T215: `next dev` logs every request with its query; the recovery and Google callbacks' query hold the
// one-time code and the flow id. The pattern is matched against the request URL.
const ignore = (config.logging as { incomingRequests: { ignore: RegExp[] } }).incomingRequests
  .ignore;
const ignored = (url: string) => ignore.some((pattern) => pattern.test(url));

describe("the dev request log", () => {
  it.each([
    "/auth/recovery",
    "/auth/recovery?code=c&sb_flow_id=0123456789abcdef",
    "/en/auth/recovery?code=c&sb_flow_id=0123456789abcdef",
    "/he/auth/recovery?code=c",
    "/auth/google",
    "/auth/google?code=c&sb_flow_id=0123456789abcdef&next=%2Faccount",
    "/en/auth/google?error=access_denied&error_description=x",
    "/he/auth/google?code=c",
  ])("does not log %s", (url) => {
    expect(ignored(url)).toBe(true);
  });

  it.each([
    "/",
    "/reset-password",
    "/en/forgot-password?error=link",
    "/auth/recovery-x",
    "/auth/recovery/x",
    "/account/auth/recovery",
    "/auth/googlex",
    "/auth/google/x",
    "/account/auth/google",
  ])("still logs %s", (url) => {
    expect(ignored(url)).toBe(false);
  });

  it("has no line for a server action: it would hold what was typed", () => {
    expect(config.logging).toMatchObject({ serverFunctions: false });
  });
});

// T038: no page can be framed by another site. One rule on every path, set here and not in `proxy.ts`
// (the proxy does not run for `/_next/` and `/api/`, and Next's own redirects return before it).
describe("the framing headers", () => {
  it("is one rule on every path: frame-ancestors 'none' and X-Frame-Options DENY", async () => {
    expect(await config.headers?.()).toEqual([
      {
        source: "/:path*",
        headers: [
          { key: "Content-Security-Policy", value: "frame-ancestors 'none'" },
          { key: "X-Frame-Options", value: "DENY" },
        ],
      },
    ]);
  });
});
