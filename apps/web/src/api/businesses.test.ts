import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { getBusiness, listBusinesses } from "./businesses";

const ID = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d";
const TOKEN = "header.payload.SECRET-SIGNATURE";
const ENV = { API_BASE_URL: "http://127.0.0.1:8046" };
const NAME = "סלון SECRET-NAME";

const view = (over: Record<string, unknown> = {}) => ({
  id: ID,
  name: NAME,
  time_zone: "Asia/Jerusalem",
  category: "hair_salon",
  role: "owner",
  created_at: "2026-12-01T10:00:00Z",
  ...over,
});
const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
const envelope = (code: string) => ({ error: { code, message: "x", request_id: "req-123" } });
const timeout = () => Promise.reject(new DOMException("The operation timed out.", "TimeoutError"));

let log: ReturnType<typeof vi.spyOn>;
beforeEach(() => {
  log = vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.restoreAllMocks());

const logged = () => JSON.stringify(log.mock.calls);

// What both calls do the same way; each runs for the list and for one business.
const calls = [
  [
    "listBusinesses",
    (fetcher: typeof fetch) => listBusinesses(TOKEN, { fetch: fetcher, env: ENV }),
    "/v1/businesses",
    { businesses: [view()] },
  ],
  [
    "getBusiness",
    (fetcher: typeof fetch) => getBusiness(TOKEN, ID, { fetch: fetcher, env: ENV }),
    `/v1/businesses/${ID}`,
    view(),
  ],
] as const;

describe.each(calls)("%s", (_name, run, path, okBody) => {
  it("calls GET with the bearer token, no caching and a timeout", async () => {
    const fetcher = vi.fn(async () => json(200, okBody));
    const result = await run(fetcher as unknown as typeof fetch);
    expect(result.status).toBe("ok");
    expect(fetcher).toHaveBeenCalledTimes(1);
    const [url, init] = fetcher.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe(`http://127.0.0.1:8046${path}`);
    expect(init.method ?? "GET").toBe("GET");
    const headers = new Headers(init.headers);
    expect(headers.get("authorization")).toBe(`Bearer ${TOKEN}`);
    expect(headers.get("accept")).toBe("application/json");
    expect(init.cache).toBe("no-store");
    expect(init.signal).toBeInstanceOf(AbortSignal);
  });

  it("reports a 401 as unauthenticated, without logging", async () => {
    const result = await run((async () => json(401, envelope("unauthenticated"))) as typeof fetch);
    expect(result).toEqual({ status: "unauthenticated" });
    expect(log).not.toHaveBeenCalled();
  });

  it.each([
    [
      "503 auth_unavailable",
      () => json(503, envelope("auth_unavailable")),
      "503",
      "auth_unavailable",
    ],
    ["500 internal_error", () => json(500, envelope("internal_error")), "500", "internal_error"],
    ["422", () => json(422, envelope("validation_error")), "422", "validation_error"],
  ])(
    "gives the error result for %s and logs status, code and request id",
    async (_n, answer, status, code) => {
      const result = await run((async () => answer()) as typeof fetch);
      expect(result).toEqual({ status: "error" });
      expect(log).toHaveBeenCalledTimes(1);
      const line = String(log.mock.calls[0]![0]);
      expect(line).toContain(`status=${status}`);
      expect(line).toContain(`code=${code}`);
      expect(line).toContain("request_id=req-123");
    },
  );

  it.each([
    ["a refused connection", () => Promise.reject(new TypeError("fetch failed")), "TypeError"],
    ["a timeout", timeout, "TimeoutError"],
  ])("gives the error result for %s and logs the error class", async (_n, answer, kind) => {
    const result = await run(answer as unknown as typeof fetch);
    expect(result).toEqual({ status: "error" });
    expect(log).toHaveBeenCalledTimes(1);
    expect(String(log.mock.calls[0]![0])).toContain(kind);
  });

  it("gives the error result for a body that is not JSON", async () => {
    const result = await run((async () => new Response("<html>", { status: 200 })) as typeof fetch);
    expect(result).toEqual({ status: "error" });
    expect(log).toHaveBeenCalledTimes(1);
  });

  it("gives the error result when API_BASE_URL is not an origin, without calling out", async () => {
    const fetcher = vi.fn();
    const own = path.endsWith(ID)
      ? await getBusiness(TOKEN, ID, { fetch: fetcher, env: { API_BASE_URL: "http://x/path" } })
      : await listBusinesses(TOKEN, { fetch: fetcher, env: { API_BASE_URL: "http://x/path" } });
    expect(own).toEqual({ status: "error" });
    expect(fetcher).not.toHaveBeenCalled();
  });

  it("never logs the token or a business name, on any failure", async () => {
    const bodyWithName = { ...envelope("internal_error"), name: NAME, businesses: [view()] };
    await run((async () => json(500, bodyWithName)) as typeof fetch);
    await run((async () =>
      json(200, {
        businesses: [view({ category: "x" })],
        ...view({ category: "x" }),
      })) as typeof fetch);
    await run((() =>
      Promise.reject(new TypeError(`fetch failed for Bearer ${TOKEN} ${NAME}`))) as typeof fetch);
    expect(log).toHaveBeenCalledTimes(3);
    expect(logged()).not.toContain("SECRET-SIGNATURE");
    expect(logged()).not.toContain("Bearer");
    expect(logged()).not.toContain("SECRET-NAME");
  });
});

describe("listBusinesses", () => {
  it("returns the businesses in the API's order, each with every field", async () => {
    const other = view({
      id: "11111111-1111-4111-8111-111111111111",
      name: "Dana",
      role: "viewer",
      category: "other",
    });
    const result = await listBusinesses(TOKEN, {
      fetch: (async () => json(200, { businesses: [view(), other] })) as typeof fetch,
      env: ENV,
    });
    expect(result).toEqual({ status: "ok", businesses: [view(), other] });
  });

  it("returns an empty list", async () => {
    const result = await listBusinesses(TOKEN, {
      fetch: (async () => json(200, { businesses: [] })) as typeof fetch,
      env: ENV,
    });
    expect(result).toEqual({ status: "ok", businesses: [] });
  });

  it("treats a 404 as an error (the list has no not-found)", async () => {
    const result = await listBusinesses(TOKEN, {
      fetch: (async () => json(404, envelope("not_found"))) as typeof fetch,
      env: ENV,
    });
    expect(result).toEqual({ status: "error" });
  });

  it.each([
    ["a body with no businesses", {}],
    ["a JSON null", null],
    ["businesses that is not a list", { businesses: "x" }],
    ["an unknown category", { businesses: [view({ category: "clinic" })] }],
    ["an unknown role", { businesses: [view({ role: "admin" })] }],
    ["an id that is not a UUID", { businesses: [view({ id: "123" })] }],
    ["a missing name", { businesses: [view({ name: undefined })] }],
    ["a name of the wrong type", { businesses: [view({ name: 5 })] }],
    ["a missing time zone", { businesses: [view({ time_zone: undefined })] }],
    ["a missing created_at", { businesses: [view({ created_at: undefined })] }],
    ["one bad item among good ones", { businesses: [view(), view({ role: "x" })] }],
    ["an item that is not an object", { businesses: [null] }],
  ])("gives the error result for %s", async (_n, body) => {
    const result = await listBusinesses(TOKEN, {
      fetch: (async () => json(200, body)) as typeof fetch,
      env: ENV,
    });
    expect(result).toEqual({ status: "error" });
    expect(log).toHaveBeenCalledTimes(1);
  });
});

describe("getBusiness", () => {
  it("returns the business", async () => {
    const result = await getBusiness(TOKEN, ID, {
      fetch: (async () => json(200, view({ role: "operator" }))) as typeof fetch,
      env: ENV,
    });
    expect(result).toEqual({ status: "ok", business: view({ role: "operator" }) });
  });

  it("reports a 404 as not found, without logging", async () => {
    const result = await getBusiness(TOKEN, ID, {
      fetch: (async () => json(404, envelope("not_found"))) as typeof fetch,
      env: ENV,
    });
    expect(result).toEqual({ status: "not_found" });
    expect(log).not.toHaveBeenCalled();
  });

  it.each([
    ["a JSON null", null],
    ["a list", { businesses: [view()] }],
    ["an unknown category", view({ category: "clinic" })],
    ["an unknown role", view({ role: "admin" })],
    ["an id that is not a UUID", view({ id: "123" })],
  ])("gives the error result for %s", async (_n, body) => {
    const result = await getBusiness(TOKEN, ID, {
      fetch: (async () => json(200, body)) as typeof fetch,
      env: ENV,
    });
    expect(result).toEqual({ status: "error" });
  });

  it("refuses an id that is not a UUID, without calling out (it would be part of the URL)", async () => {
    const fetcher = vi.fn();
    const result = await getBusiness(TOKEN, "../me", { fetch: fetcher, env: ENV });
    expect(result).toEqual({ status: "error" });
    expect(fetcher).not.toHaveBeenCalled();
  });
});

// Fix pass: S-1, S-2, S-3, QA-3, QA-4.
describe("redirects (S-3)", () => {
  it("asks fetch not to follow redirects", async () => {
    const fetcher = vi.fn(async () => json(200, { businesses: [] }));
    await listBusinesses(TOKEN, { fetch: fetcher as unknown as typeof fetch, env: ENV });
    await getBusiness(TOKEN, ID, { fetch: fetcher as unknown as typeof fetch, env: ENV });
    for (const call of fetcher.mock.calls as unknown as [string, RequestInit][]) {
      expect(call[1].redirect).toBe("manual");
    }
  });

  it.each([301, 302, 303, 307, 308])(
    "gives the error result for a %s, and logs no location and no token",
    async (status) => {
      const answer = () =>
        new Response(null, { status, headers: { location: "http://evil.example/steal" } });
      for (const result of [
        await listBusinesses(TOKEN, { fetch: (async () => answer()) as typeof fetch, env: ENV }),
        await getBusiness(TOKEN, ID, { fetch: (async () => answer()) as typeof fetch, env: ENV }),
      ]) {
        expect(result).toEqual({ status: "error" });
      }
      expect(log).toHaveBeenCalledTimes(2);
      expect(String(log.mock.calls[0]![0])).toContain(`status=${status}`);
      expect(logged()).not.toContain("evil.example");
      expect(logged()).not.toContain("SECRET-SIGNATURE");
    },
  );

  it("gives the error result when fetch itself refuses a redirect", async () => {
    const refused = () => Promise.reject(new TypeError("fetch failed"));
    expect(
      await getBusiness(TOKEN, ID, { fetch: refused as unknown as typeof fetch, env: ENV }),
    ).toEqual({
      status: "error",
    });
  });
});

describe("the answer must be for the business that was asked for (S-2)", () => {
  it("is an error when a 200 carries another business's id", async () => {
    const other = view({ id: "11111111-1111-4111-8111-111111111111" });
    const result = await getBusiness(TOKEN, ID, {
      fetch: (async () => json(200, other)) as typeof fetch,
      env: ENV,
    });
    expect(result).toEqual({ status: "error" });
    expect(log).toHaveBeenCalledTimes(1);
    expect(logged()).not.toContain("SECRET-NAME");
  });
});

describe("prototype keys are not codes (QA-3)", () => {
  it.each(["constructor", "toString", "__proto__", "hasOwnProperty", "valueOf"])(
    "refuses %s as a category and as a role",
    async (word) => {
      for (const over of [{ category: word }, { role: word }]) {
        const list = await listBusinesses(TOKEN, {
          fetch: (async () => json(200, { businesses: [view(over)] })) as typeof fetch,
          env: ENV,
        });
        const one = await getBusiness(TOKEN, ID, {
          fetch: (async () => json(200, view(over))) as typeof fetch,
          env: ENV,
        });
        expect(list).toEqual({ status: "error" });
        expect(one).toEqual({ status: "error" });
      }
    },
  );
});

describe("the log line and the guard's output (QA-4, S-1)", () => {
  it("masks the business id in the route of every line", async () => {
    await getBusiness(TOKEN, ID, {
      fetch: (async () => json(500, envelope("internal_error"))) as typeof fetch,
      env: ENV,
    });
    await getBusiness(TOKEN, ID, {
      fetch: (() => Promise.reject(new TypeError("x"))) as typeof fetch,
      env: ENV,
    });
    await getBusiness(TOKEN, ID, {
      fetch: (async () => json(200, { nope: 1 })) as typeof fetch,
      env: ENV,
    });
    expect(log).toHaveBeenCalledTimes(3);
    for (const call of log.mock.calls) {
      expect(String(call[0])).toContain("/v1/businesses/{id}");
    }
    expect(logged()).not.toContain(ID);
  });

  it("logs dashes when the error body has no envelope", async () => {
    await listBusinesses(TOKEN, { fetch: (async () => json(500, {})) as typeof fetch, env: ENV });
    expect(String(log.mock.calls[0]![0])).toBe(
      "[web] GET /v1/businesses failed: status=500 code=- request_id=-",
    );
  });

  it("logs a code with a newline in it as a dash, on one line", async () => {
    const forged = { error: { code: "x\n[web] forged line", request_id: "r\nq" } };
    await getBusiness(TOKEN, ID, {
      fetch: (async () => json(500, forged)) as typeof fetch,
      env: ENV,
    });
    expect(log).toHaveBeenCalledTimes(1);
    const line = String(log.mock.calls[0]![0]);
    expect(line).not.toContain("\n");
    expect(line).toBe("[web] GET /v1/businesses/{id} failed: status=500 code=- request_id=-");
  });

  it("returns a copy with the six contract fields only, for the list and for one business", async () => {
    const extra = { created_by: "someone", secret: "x", __proto__: { polluted: true } };
    const six = ["category", "created_at", "id", "name", "role", "time_zone"];
    const one = await getBusiness(TOKEN, ID, {
      fetch: (async () => json(200, { ...view(), ...extra })) as typeof fetch,
      env: ENV,
    });
    const list = await listBusinesses(TOKEN, {
      fetch: (async () => json(200, { businesses: [{ ...view(), ...extra }] })) as typeof fetch,
      env: ENV,
    });
    expect(one.status === "ok" && Object.keys(one.business).sort()).toEqual(six);
    expect(list.status === "ok" && Object.keys(list.businesses[0]!).sort()).toEqual(six);
  });
});
