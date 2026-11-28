import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fetchMe } from "./me";

const ID = "11111111-1111-1111-1111-111111111111";
const TOKEN = "header.payload.SECRET-SIGNATURE";
const ENV = { API_BASE_URL: "http://127.0.0.1:8028" };

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
const envelope = (code: string) => ({
  error: { code, message: "x", request_id: "req-123" },
});

let log: ReturnType<typeof vi.spyOn>;
beforeEach(() => {
  log = vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.restoreAllMocks());

describe("fetchMe", () => {
  it("calls GET /v1/me with the bearer token, no caching and a timeout", async () => {
    const fetcher = vi.fn(async () => json(200, { id: ID, email: "a@example.com" }));
    const result = await fetchMe(TOKEN, { fetch: fetcher, env: ENV });
    expect(result).toEqual({ status: "ok", me: { id: ID, email: "a@example.com" } });
    expect(fetcher).toHaveBeenCalledTimes(1);
    const [url, init] = fetcher.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("http://127.0.0.1:8028/v1/me");
    expect(init.method ?? "GET").toBe("GET");
    expect(new Headers(init.headers).get("authorization")).toBe(`Bearer ${TOKEN}`);
    expect(init.cache).toBe("no-store");
    expect(init.signal).toBeInstanceOf(AbortSignal);
  });

  it("uses the default API address when API_BASE_URL is unset", async () => {
    const fetcher = vi.fn(async () => json(200, { id: ID, email: null }));
    await fetchMe(TOKEN, { fetch: fetcher, env: {} });
    expect((fetcher.mock.calls[0] as unknown as [string])[0]).toBe("http://127.0.0.1:8010/v1/me");
  });

  it("returns a null email as it is (the page shows the empty state)", async () => {
    const result = await fetchMe(TOKEN, {
      fetch: async () => json(200, { id: ID, email: null }),
      env: ENV,
    });
    expect(result).toEqual({ status: "ok", me: { id: ID, email: null } });
  });

  it("reports a 401 as unauthenticated", async () => {
    const result = await fetchMe(TOKEN, {
      fetch: async () => json(401, envelope("unauthenticated")),
      env: ENV,
    });
    expect(result).toEqual({ status: "unauthenticated" });
  });

  it.each([
    ["503 auth_unavailable", () => json(503, envelope("auth_unavailable"))],
    ["500 internal_error", () => json(500, envelope("internal_error"))],
    ["404", () => json(404, envelope("not_found"))],
    ["a 200 with no id", () => json(200, { email: "a@example.com" })],
    ["a 200 with a numeric id", () => json(200, { id: 5, email: null })],
    ["a 200 with an email of the wrong type", () => json(200, { id: ID, email: 5 })],
    ["a 200 that is not JSON", () => new Response("<html>", { status: 200 })],
    ["a 200 with a JSON null", () => json(200, null)],
    ["a refused connection", () => Promise.reject(new TypeError("fetch failed"))],
    [
      "a timeout",
      () => Promise.reject(new DOMException("The operation timed out.", "TimeoutError")),
    ],
  ])("gives the error state for %s", async (_name, answer) => {
    const result = await fetchMe(TOKEN, { fetch: async () => answer(), env: ENV });
    expect(result).toEqual({ status: "error" });
  });

  it("gives the error state when API_BASE_URL is not an origin, without calling out", async () => {
    const fetcher = vi.fn();
    const result = await fetchMe(TOKEN, { fetch: fetcher, env: { API_BASE_URL: "http://x/path" } });
    expect(result).toEqual({ status: "error" });
    expect(fetcher).not.toHaveBeenCalled();
  });

  it("logs the status, error code and request id, never the token", async () => {
    await fetchMe(TOKEN, { fetch: async () => json(503, envelope("auth_unavailable")), env: ENV });
    const logged = JSON.stringify(log.mock.calls);
    expect(logged).toContain("503");
    expect(logged).toContain("auth_unavailable");
    expect(logged).toContain("req-123");
    expect(logged).not.toContain("SECRET-SIGNATURE");
    expect(logged).not.toContain("Bearer");
  });

  it("logs a network failure without the token", async () => {
    await fetchMe(TOKEN, {
      fetch: () => Promise.reject(new TypeError(`fetch failed for Bearer ${TOKEN}`)),
      env: ENV,
    });
    expect(JSON.stringify(log.mock.calls)).not.toContain("SECRET-SIGNATURE");
  });
});
