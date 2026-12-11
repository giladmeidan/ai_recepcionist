import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { publishBrain, readBrain, readLiveVersion, saveBrain, type BrainWrite } from "./brain";

const ID = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d";
const ENTRY = "11111111-1111-4111-8111-111111111111";
const TOKEN = "header.payload.SECRET-SIGNATURE";
const ENV = { API_BASE_URL: "http://127.0.0.1:8046" };
const BASE = `http://127.0.0.1:8046/v1/businesses/${ID}`;

const answering = (status: number, body?: unknown) =>
  vi.fn<(url: string, init: RequestInit) => Promise<Response>>(
    async () => new Response(body === undefined ? null : JSON.stringify(body), { status }),
  );
const options = (fetcher: unknown) => ({ fetch: fetcher as typeof fetch, env: ENV });
const error = (code: string, details?: unknown) => ({
  error: { code, message: "SECRET-TEXT", request_id: "req-1", details },
});
const detail = (loc: unknown, type = "x") => ({ loc, type, msg: "SECRET-TEXT" });

let log: ReturnType<typeof vi.spyOn>;
beforeEach(() => {
  log = vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.restoreAllMocks());

const empty = { services: [], employees: [], faqs: [], hours: [], policies: [] };
const brain = {
  business_id: ID,
  ...empty,
  location: null,
  preferences: null,
  configuration: null,
  calendar: "none",
};
const summary = {
  version: 3,
  created_at: "2026-12-03T10:00:00Z",
  published_by: ENTRY,
  content_hash: "h",
};

describe("readBrain", () => {
  it("tells whether a calendar is behind booking, and takes anything else as none", async () => {
    for (const [sent, kept] of [
      ["demo", "demo"],
      ["none", "none"],
      ["google", "none"],
      [undefined, "none"],
    ]) {
      const fetcher = answering(200, { business_id: ID, ...empty, calendar: sent });
      const out = await readBrain(TOKEN, ID, options(fetcher));
      expect(out.status === "ok" && out.brain.calendar).toBe(kept);
    }
  });

  it("gives this business's Brain, with what is missing as null", async () => {
    const fetcher = answering(200, { business_id: ID, ...empty });
    expect(await readBrain(TOKEN, ID, options(fetcher))).toEqual({ status: "ok", brain });
    expect(fetcher.mock.calls[0]![0]).toBe(`${BASE}/brain`);
  });

  it.each([
    ["another business's", { ...brain, business_id: ENTRY }],
    ["one with a list that is not a list", { ...brain, hours: null }],
    ["one whose location has no city", { ...brain, location: { street: "x" } }],
    ["not an object", []],
  ])("is an error for a Brain that is %s", async (_name, body) => {
    const result = await readBrain(TOKEN, ID, options(answering(200, body)));
    expect(result).toEqual({ status: "error" });
    expect(log).toHaveBeenCalledTimes(1);
  });

  it.each([
    [401, "unauthenticated"],
    [404, "not_found"],
    [503, "error"],
  ])("a %i is %s", async (status, expected) => {
    const result = await readBrain(TOKEN, ID, options(answering(status, error("x"))));
    expect(result).toEqual({ status: expected });
  });
});

describe("readLiveVersion", () => {
  it.each([
    ["never published", null, null],
    ["a version", summary, { version: 3, created_at: summary.created_at }],
  ])("%s: the number and the time only", async (_name, live, expected) => {
    const fetcher = answering(200, { live });
    const result = await readLiveVersion(TOKEN, ID, options(fetcher));
    expect(result).toEqual({ status: "ok", live: expected });
    expect(fetcher.mock.calls[0]![0]).toBe(`${BASE}/snapshots/live`);
  });

  // A body with no `live` must not read as "never published".
  it.each([{}, { live: { version: "3" } }, null])("is an error for %j", async (body) => {
    const result = await readLiveVersion(TOKEN, ID, options(answering(200, body)));
    expect(result).toEqual({ status: "error" });
  });
});

const faq = { question: "ש", answer: "ת" };
const WRITES: [BrainWrite, string, number][] = [
  [{ method: "POST", list: "faqs", body: faq }, "/brain/faqs", 201],
  [{ method: "PUT", list: "faqs", entryId: ENTRY, body: faq }, `/brain/faqs/${ENTRY}`, 200],
  [{ method: "DELETE", list: "faqs", entryId: ENTRY }, `/brain/faqs/${ENTRY}`, 204],
  [{ method: "PUT", section: "policies", body: { policies: [] } }, "/brain/policies", 200],
];

describe("saveBrain", () => {
  it.each(WRITES)("sends %j once, to its route, with the token", async (write, path, status) => {
    const fetcher = answering(status, status === 204 ? undefined : {});
    expect(await saveBrain(TOKEN, ID, write, options(fetcher))).toEqual({ status: "ok" });
    expect(fetcher).toHaveBeenCalledTimes(1);
    const [url, init] = fetcher.mock.calls[0]!;
    expect(url).toBe(`${BASE}${path}`);
    expect(init.method).toBe(write.method);
    expect(new Headers(init.headers).get("authorization")).toBe(`Bearer ${TOKEN}`);
    expect(init.body).toBe("body" in write ? JSON.stringify(write.body) : undefined);
    expect(log).not.toHaveBeenCalled();
  });

  const save = (status: number, body: unknown) =>
    saveBrain(TOKEN, ID, WRITES[1]![0], options(answering(status, body)));

  it.each([
    [403, error("forbidden"), "forbidden"],
    [404, error("not_found"), "not_found"],
    [401, error("unauthenticated"), "unauthenticated"],
    [409, error("entry_limit_reached"), "limit"],
    [409, error("something_new"), "error"],
    [503, error("auth_unavailable"), "unavailable"],
    [500, error("internal_error"), "error"],
    [302, null, "error"],
    [201, {}, "error"],
  ])("a %i %j is %s", async (status, body, expected) => {
    expect(await save(status, body)).toEqual({ status: expected });
  });

  it("no answer is unavailable: whether it was saved is not known", async () => {
    const fetcher = vi.fn(() => Promise.reject(new DOMException("x", "TimeoutError")));
    const result = await saveBrain(TOKEN, ID, WRITES[0]![0], options(fetcher));
    expect(result).toEqual({ status: "unavailable" });
  });

  it("a 422 names each place once, as a path in the body", async () => {
    const details = [
      detail(["body", "name"]),
      detail(["body", "name"]),
      detail(["body", "days", 2, "opens_at"]),
      detail(["body", "days", 3]),
      detail(["body"]),
      // Not in the body, a key only a client could have made up, and no place at all.
      detail(["path", "entry_id"]),
      detail(["body", "<b>x"]),
      detail("body"),
      null,
    ];
    expect(await save(422, error("validation_error", details))).toEqual({
      status: "invalid",
      fields: ["name", "days.2.opens_at", "days.3", ""],
    });
    expect(await save(422, "not an envelope")).toEqual({ status: "invalid", fields: [] });
  });

  it("a taken name says which field", async () => {
    const body = error("duplicate_entry", [detail(["body", "on_date"])]);
    expect(await save(409, body)).toEqual({ status: "duplicate", field: "on_date" });
  });

  it("an entry id that is not a UUID is not found, without calling out", async () => {
    const fetcher = answering(204);
    const write = { method: "DELETE", list: "faqs", entryId: "../location" } as const;
    expect(await saveBrain(TOKEN, ID, write, options(fetcher))).toEqual({ status: "not_found" });
    expect(await saveBrain(TOKEN, "x", WRITES[0]![0], options(fetcher))).toEqual({
      status: "error",
    });
    expect(fetcher).not.toHaveBeenCalled();
  });

  it("logs a failure with no id of the business or the entry, no token, no text", async () => {
    await save(422, error("validation_error", [detail(["body", "name"])]));
    expect(log.mock.calls).toEqual([
      [
        "[web] PUT /v1/businesses/{id}/brain/faqs/{id} failed: status=422 code=validation_error request_id=req-1",
      ],
    ]);
  });
});

describe("publishBrain", () => {
  const publish = (status: number, body: unknown) =>
    publishBrain(TOKEN, ID, options(answering(status, body)));

  it.each([true, false])("says the version, and whether it is new (%s)", async (created) => {
    const fetcher = answering(200, { created, snapshot: summary });
    expect(await publishBrain(TOKEN, ID, options(fetcher))).toEqual({
      status: "ok",
      created,
      version: 3,
    });
    expect(fetcher.mock.calls[0]![0]).toBe(`${BASE}/snapshots`);
    expect(fetcher.mock.calls[0]![1].method).toBe("POST");
  });

  it("a refusal gives the reasons it knows", async () => {
    const details = [
      detail([], "no_weekly_hours"),
      detail([], "no_services"),
      detail([], "constructor"),
    ];
    expect(await publish(409, error("publish_refused", details))).toEqual({
      status: "refused",
      reasons: ["no_services", "no_weekly_hours"],
    });
    // A refusal nobody can explain is the general error, never an empty list.
    expect(await publish(409, error("publish_refused", []))).toEqual({ status: "error" });
  });

  it.each([
    [403, error("forbidden"), "forbidden"],
    [503, error("database_unavailable"), "unavailable"],
    // Said to be done, but not what: never shown as published.
    [200, { created: true, snapshot: {} }, "error"],
  ])("a %i %j is %s", async (status, body, expected) => {
    expect(await publish(status, body)).toEqual({ status: expected });
  });
});
