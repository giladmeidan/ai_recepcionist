import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { publishVersion, readPublishView, rollbackVersion } from "./snapshots";

const ID = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d";
const TOKEN = "header.payload.SECRET-SIGNATURE";
const HASH = "a".repeat(64);
const ENV = { API_BASE_URL: "http://127.0.0.1:8046" };
const BASE = `http://127.0.0.1:8046/v1/businesses/${ID}/snapshots`;

const answering = (status: number, body?: unknown) =>
  vi.fn<(url: string, init: RequestInit) => Promise<Response>>(
    async () => new Response(body === undefined ? null : JSON.stringify(body), { status }),
  );
const options = (fetcher: unknown) => ({ fetch: fetcher as typeof fetch, env: ENV });
const error = (code: string, details?: unknown) => ({
  error: { code, message: "SECRET-TEXT", request_id: "req-1", details },
});
const detail = (loc: unknown[], type: string) => ({ loc, type, msg: "SECRET-TEXT" });

beforeEach(() => {
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.restoreAllMocks());

const VIEW = {
  draft_hash: HASH,
  next_version: 2,
  live: null,
  unchanged: false,
  gates: [{ id: "document", passed: true, items: [], apart: [] }],
  changes: null,
  history: [],
  history_truncated: false,
};

describe("readPublishView", () => {
  it("gives the view, with a missing live version and changes as null", async () => {
    const fetcher = answering(200, { ...VIEW, live: undefined, changes: undefined });
    expect(await readPublishView(TOKEN, ID, options(fetcher))).toEqual({
      status: "ok",
      view: VIEW,
    });
    expect(fetcher.mock.calls[0]![0]).toBe(`${BASE}/publish`);
  });

  it.each([
    ["no hash", { ...VIEW, draft_hash: 3 }],
    ["gates that are not a list", { ...VIEW, gates: null }],
    ["changes with no rows", { ...VIEW, changes: {} }],
    ["not an object", []],
  ])("is an error for a view with %s", async (_name, body) => {
    expect(await readPublishView(TOKEN, ID, options(answering(200, body)))).toEqual({
      status: "error",
    });
  });

  it.each([
    [401, "unauthenticated"],
    [404, "not_found"],
    [503, "error"],
  ])("a %i is %s", async (status, expected) => {
    const result = await readPublishView(TOKEN, ID, options(answering(status, error("x"))));
    expect(result).toEqual({ status: expected });
  });
});

describe("publishVersion", () => {
  const publish = (status: number, body: unknown) =>
    publishVersion(TOKEN, ID, HASH, options(answering(status, body)));

  it.each([true, false])("sends the approved hash and says the version (%s)", async (created) => {
    const fetcher = answering(200, { created, snapshot: { version: 3 } });
    expect(await publishVersion(TOKEN, ID, HASH, options(fetcher))).toEqual({
      status: "ok",
      created,
      version: 3,
    });
    expect(fetcher.mock.calls[0]![0]).toBe(BASE);
    expect(fetcher.mock.calls[0]![1].method).toBe("POST");
    expect(JSON.parse(String(fetcher.mock.calls[0]![1].body))).toEqual({ approved_hash: HASH });
  });

  it("a draft that is not the one approved is `changed`", async () => {
    const body = error("publish_refused", [detail([], "draft_changed")]);
    expect(await publish(409, body)).toEqual({ status: "refused", refusal: { reason: "changed" } });
  });

  it("a refusal gives every gate it names with its codes, and no other type", async () => {
    const body = error("publish_refused", [
      detail(["document", "no_services"], "document"),
      detail(["critical_facts", "hours.sunday", "policies.deposit"], "critical_facts"),
      detail(["constructor"], "constructor"),
    ]);
    expect(await publish(409, body)).toEqual({
      status: "refused",
      refusal: {
        reason: "gates",
        gates: [
          { id: "document", items: ["no_services"] },
          { id: "critical_facts", items: ["hours.sunday", "policies.deposit"] },
        ],
      },
    });
    // A refusal nobody can explain is the general error, never an empty list.
    expect(await publish(409, error("publish_refused", []))).toEqual({ status: "error" });
  });

  it.each([
    [403, error("forbidden"), "forbidden"],
    [503, error("database_unavailable"), "unavailable"],
    // Said to be done, but not what: never shown as published.
    [200, { created: true, snapshot: {} }, "error"],
  ])("a %i is %s", async (status, body, expected) => {
    expect(await publish(status, body)).toEqual({ status: expected });
  });
});

describe("rollbackVersion", () => {
  it("sends the version and says whether it moved the pointer", async () => {
    const fetcher = answering(200, { changed: true, snapshot: { version: 2 } });
    expect(await rollbackVersion(TOKEN, ID, 2, options(fetcher))).toEqual({
      status: "ok",
      changed: true,
      version: 2,
    });
    expect(fetcher.mock.calls[0]![0]).toBe(`${BASE}/rollback`);
    expect(JSON.parse(String(fetcher.mock.calls[0]![1].body))).toEqual({ version: 2 });
  });

  it("a version that is not a positive integer is not sent", async () => {
    const fetcher = answering(200);
    expect(await rollbackVersion(TOKEN, ID, 0, options(fetcher))).toEqual({ status: "error" });
    expect(fetcher).not.toHaveBeenCalled();
  });

  it.each([
    [404, error("not_found"), "not_found"],
    [403, error("forbidden"), "forbidden"],
  ])("a %i is %s", async (status, body, expected) => {
    const result = await rollbackVersion(TOKEN, ID, 2, options(answering(status, body)));
    expect(result).toEqual({ status: expected });
  });
});
