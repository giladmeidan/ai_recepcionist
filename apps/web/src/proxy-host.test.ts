import { NextRequest } from "next/server";
import { beforeAll, describe, expect, it, vi } from "vitest";

vi.mock("next-intl/middleware", () => ({ default: () => () => undefined }));

// `skipProxyUrlNormalize` in next.config.ts defines this variable. With it set, `NextRequest` keeps
// the host as sent; without it, `127.0.0.1` becomes `localhost`, which Next treats as another host
// and fetches the rewrite from. See `proxy.ts`.
describe("proxy rewrite host with skipProxyUrlNormalize", () => {
  beforeAll(() => {
    vi.stubEnv("__NEXT_NO_MIDDLEWARE_URL_NORMALIZE", "1");
  });

  it("rewrites a malformed path on the host of the request, not localhost", async () => {
    const { default: proxy } = await import("./proxy");
    const response = await proxy(new NextRequest("http://127.0.0.1:3000/%ZZ"));
    const target = new URL(response.headers.get("x-middleware-rewrite") ?? "");
    expect(target.host).toBe("127.0.0.1:3000");
    expect(target.pathname).toBe("/he/%25ZZ");
  });
});
