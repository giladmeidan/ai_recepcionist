import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createBusiness, getBusiness, listBusinesses } from "./businesses";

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

// T072: `createBusiness` (POST /v1/businesses).
describe("createBusiness", () => {
  const BODY = {
    name: "סלון SECRET-NAME",
    time_zone: "Asia/Jerusalem",
    category: "hair_salon",
  } as const;
  const run = (fetcher: unknown, body: typeof BODY | Record<string, string> = BODY) =>
    createBusiness(TOKEN, body as typeof BODY, { fetch: fetcher as typeof fetch, env: ENV });
  const validation = (details: unknown) => ({
    error: { code: "validation_error", message: "x", request_id: "req-123", details },
  });
  const detail = (loc: unknown[], msg = "SECRET-MSG for SECRET-NAME") => ({
    loc,
    msg,
    type: "value_error",
  });

  it("POSTs the JSON body with the bearer token, no caching, no redirects and a timeout", async () => {
    const fetcher = vi.fn(async () => json(201, view()));
    const result = await run(fetcher);
    expect(result).toEqual({ status: "ok", business: view() });
    expect(fetcher).toHaveBeenCalledTimes(1);
    const [url, init] = fetcher.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("http://127.0.0.1:8046/v1/businesses");
    expect(init.method).toBe("POST");
    const headers = new Headers(init.headers);
    expect(headers.get("authorization")).toBe(`Bearer ${TOKEN}`);
    expect(headers.get("accept")).toBe("application/json");
    expect(headers.get("content-type")).toBe("application/json");
    expect(JSON.parse(String(init.body))).toEqual(BODY);
    expect(init.cache).toBe("no-store");
    expect(init.redirect).toBe("manual");
    expect(init.signal).toBeInstanceOf(AbortSignal);
    expect(log).not.toHaveBeenCalled();
  });

  it("returns a copy of the created business with the six contract fields only", async () => {
    const result = await run(async () =>
      json(201, { ...view(), created_by: "someone", secret: "x" }),
    );
    expect(result.status === "ok" && Object.keys(result.business).sort()).toEqual([
      "category",
      "created_at",
      "id",
      "name",
      "role",
      "time_zone",
    ]);
  });

  it.each([
    ["a missing field", view({ time_zone: undefined })],
    ["an id that is not a UUID", view({ id: "123" })],
    ["an unknown category", view({ category: "clinic" })],
    ["an unknown role", view({ role: "admin" })],
    ["a JSON null", null],
    ["a list", { businesses: [view()] }],
  ])("is the error result for a 201 with %s, and logs one line", async (_n, body) => {
    expect(await run(async () => json(201, body))).toEqual({ status: "error" });
    expect(log).toHaveBeenCalledTimes(1);
    expect(String(log.mock.calls[0]![0])).toContain("POST /v1/businesses");
  });

  it("is the error result for a 201 that is not JSON", async () => {
    expect(await run(async () => new Response("<html>", { status: 201 }))).toEqual({
      status: "error",
    });
  });

  it("is the error result for a 200 (only a 201 is a created business)", async () => {
    expect(await run(async () => json(200, view()))).toEqual({ status: "error" });
  });

  it.each([
    ["name", [["body", "name"]], ["name"]],
    ["time_zone", [["body", "time_zone"]], ["time_zone"]],
    ["category", [["body", "category"]], ["category"]],
    [
      "two",
      [
        ["body", "category"],
        ["body", "name"],
      ],
      ["name", "category"],
    ],
    [
      "a repeat",
      [
        ["body", "name"],
        ["body", "name"],
      ],
      ["name"],
    ],
    [
      "a known one beside an unknown one",
      [
        ["body", "extra"],
        ["body", "name"],
      ],
      ["name"],
    ],
  ])("reads the fields of a 422 from `loc` (%s)", async (_n, locs, fields) => {
    const result = await run(async () => json(422, validation(locs.map((loc) => detail(loc)))));
    expect(result).toEqual({ status: "invalid", fields });
    expect(log).toHaveBeenCalledTimes(1);
  });

  it.each([
    ["only the body", validation([detail(["body"])])],
    ["an unknown field", validation([detail(["body", "extra"])])],
    ["a query loc", validation([detail(["query", "name"])])],
    ["a loc that is not a list", validation([detail("name" as unknown as unknown[])])],
    [
      "a prototype key",
      validation([detail(["body", "constructor"]), detail(["body", "__proto__"])]),
    ],
    ["details null", validation(null)],
    ["details missing", { error: { code: "validation_error", request_id: "req-123" } }],
    ["details that is not a list", validation("name")],
    ["an item that is not an object", validation([null, 5, "name"])],
    ["an envelope that is not an object", { error: "x" }],
    ["an empty object", {}],
  ])("a 422 with %s gives no fields", async (_n, body) => {
    expect(await run(async () => json(422, body))).toEqual({ status: "invalid", fields: [] });
  });

  it("a 422 that is not JSON gives no fields", async () => {
    expect(await run(async () => new Response("nope", { status: 422 }))).toEqual({
      status: "invalid",
      fields: [],
    });
  });

  it("reports a 401 as unauthenticated", async () => {
    expect(await run(async () => json(401, envelope("unauthenticated")))).toEqual({
      status: "unauthenticated",
    });
    expect(log).toHaveBeenCalledTimes(1);
  });

  it.each([
    ["503 database_unavailable", () => json(503, envelope("database_unavailable"))],
    ["503 auth_unavailable", () => json(503, envelope("auth_unavailable"))],
    ["a refused connection", () => Promise.reject(new TypeError("fetch failed"))],
    ["a timeout", timeout],
  ])("is unavailable for %s", async (_n, answer) => {
    expect(await run(async () => answer())).toEqual({ status: "unavailable" });
    expect(log).toHaveBeenCalledTimes(1);
  });

  it("is unavailable, without calling out, when API_BASE_URL is not an origin", async () => {
    const fetcher = vi.fn();
    const result = await createBusiness(TOKEN, BODY, {
      fetch: fetcher,
      env: { API_BASE_URL: "http://x/path" },
    });
    expect(result).toEqual({ status: "unavailable" });
    expect(fetcher).not.toHaveBeenCalled();
  });

  // T051: only the business cap's own code is the limit; any other 409 stays the generic error.
  it("is the limit result for a 409 business_limit_reached, with one log line", async () => {
    expect(await run(async () => json(409, envelope("business_limit_reached")))).toEqual({
      status: "limit",
    });
    expect(log).toHaveBeenCalledTimes(1);
    expect(String(log.mock.calls[0]![0])).toContain("status=409");
  });

  it.each([
    ["a 500 with that code", () => json(500, envelope("business_limit_reached"))],
    ["a 429 with that code", () => json(429, envelope("business_limit_reached"))],
    ["a 409 with no envelope", () => new Response("no", { status: 409 })],
  ])("is the error result for %s", async (_n, answer) => {
    expect(await run(async () => answer())).toEqual({ status: "error" });
  });

  it.each([
    ["500", () => json(500, envelope("internal_error"))],
    ["404", () => json(404, envelope("not_found"))],
    ["409", () => json(409, envelope("conflict"))],
    [
      "301",
      () => new Response(null, { status: 301, headers: { location: "http://evil.example/x" } }),
    ],
    [
      "302",
      () => new Response(null, { status: 302, headers: { location: "http://evil.example/x" } }),
    ],
    [
      "307",
      () => new Response(null, { status: 307, headers: { location: "http://evil.example/x" } }),
    ],
    [
      "308",
      () => new Response(null, { status: 308, headers: { location: "http://evil.example/x" } }),
    ],
  ])("is the error result for a %s, with one log line", async (status, answer) => {
    expect(await run(async () => answer())).toEqual({ status: "error" });
    expect(log).toHaveBeenCalledTimes(1);
    expect(String(log.mock.calls[0]![0])).toContain(`status=${status}`);
    expect(logged()).not.toContain("evil.example");
  });

  it("one line per failure, naming the call, the status and the envelope's code and request id", async () => {
    await run(async () => json(422, validation([detail(["body", "name"])])));
    expect(String(log.mock.calls[0]![0])).toBe(
      "[web] POST /v1/businesses failed: status=422 code=validation_error request_id=req-123",
    );
  });

  it("logs a code with a newline in it as a dash, on one line", async () => {
    const forged = { error: { code: "x\n[web] forged line", request_id: "r\nq" } };
    await run(async () => json(500, forged));
    const line = String(log.mock.calls[0]![0]);
    expect(line).not.toContain("\n");
    expect(line).toBe("[web] POST /v1/businesses failed: status=500 code=- request_id=-");
  });

  // B8: no input, secret or `details` text is in a log line, on any failure.
  it("never logs the token, Bearer, the name, the time zone or the details' text, on any failure", async () => {
    const poisoned = {
      error: {
        code: "validation_error",
        request_id: "req-123",
        details: [detail(["body", "name"], "SECRET-MSG SECRET-NAME Asia/Jerusalem")],
      },
      ...view(),
    };
    await run(async () => json(422, poisoned));
    await run(async () => json(401, poisoned));
    await run(async () => json(500, poisoned));
    await run(async () => json(503, poisoned));
    await run(async () => json(201, { ...view(), id: "SECRET-NAME" }));
    await run(
      async () =>
        new Response("SECRET-NAME", {
          status: 302,
          headers: { location: "http://e.x/SECRET-NAME" },
        }),
    );
    await run(() =>
      Promise.reject(new TypeError(`fetch failed for Bearer ${TOKEN} SECRET-NAME Asia/Jerusalem`)),
    );
    await run(timeout);
    expect(log).toHaveBeenCalledTimes(8);
    for (const forbidden of [
      "SECRET-SIGNATURE",
      "Bearer",
      "SECRET-NAME",
      "SECRET-MSG",
      "Asia/Jerusalem",
      "hair_salon",
    ]) {
      expect(logged(), forbidden).not.toContain(forbidden);
    }
  });
});

// QA-6: the 8 s deadline is part of the contract of every call, and a timeout is an answer the
// page can use, not a hang.
describe("the 8 s timeout", () => {
  it("gives every call an AbortSignal.timeout of 8000 ms", async () => {
    const spy = vi.spyOn(AbortSignal, "timeout");
    const fetcher = vi.fn(async () => json(200, { businesses: [] }));
    await listBusinesses(TOKEN, { fetch: fetcher as unknown as typeof fetch, env: ENV });
    await getBusiness(TOKEN, ID, {
      fetch: (async () => json(200, view())) as typeof fetch,
      env: ENV,
    });
    await createBusiness(
      TOKEN,
      { name: "x", time_zone: "UTC", category: "other" },
      { fetch: (async () => json(201, view())) as typeof fetch, env: ENV },
    );
    expect(spy.mock.calls).toEqual([[8000], [8000], [8000]]);
  });

  it("a create whose signal has timed out is unavailable, and logs the error class only", async () => {
    // The signal the client made is replaced by one that has already timed out; the fake fetch
    // rejects with its reason the way a real `fetch` does when its signal fires.
    vi.spyOn(AbortSignal, "timeout").mockReturnValue(
      AbortSignal.abort(new DOMException("The operation timed out.", "TimeoutError")),
    );
    const fetcher = vi.fn(async (_url: unknown, init?: RequestInit) => {
      if (init?.signal?.aborted) throw init.signal.reason;
      return json(201, view());
    });
    const result = await createBusiness(
      TOKEN,
      { name: "SECRET-NAME", time_zone: "UTC", category: "other" },
      { fetch: fetcher as unknown as typeof fetch, env: ENV },
    );
    expect(result).toEqual({ status: "unavailable" });
    expect(log).toHaveBeenCalledTimes(1);
    expect(String(log.mock.calls[0]![0])).toBe(
      "[web] POST /v1/businesses did not answer: TimeoutError",
    );
    expect(logged()).not.toContain("SECRET-NAME");
  });
});
