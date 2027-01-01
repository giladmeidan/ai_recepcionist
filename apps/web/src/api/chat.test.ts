import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { readChat, readVersions, startChat } from "./chat";

const ID = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d";
const CHAT = "33333333-3333-4333-8333-333333333333";
const TOKEN = "header.payload.SECRET-SIGNATURE";
const ENV = { API_BASE_URL: "http://127.0.0.1:8046" };
const BASE = `http://127.0.0.1:8046/v1/businesses/${ID}`;

const answering = (status: number, body?: unknown) =>
  vi.fn<(url: string, init: RequestInit) => Promise<Response>>(
    async () => new Response(body === undefined ? null : JSON.stringify(body), { status }),
  );
const options = (fetcher: unknown) => ({ fetch: fetcher as typeof fetch, env: ENV });
const error = (code: string) => ({ error: { code, message: "SECRET-TEXT", request_id: "req-1" } });

let log: ReturnType<typeof vi.spyOn>;
beforeEach(() => {
  log = vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.restoreAllMocks());

const view = {
  conversation_id: CHAT,
  channel: "playground",
  version: 2,
  greeting: "שלום",
  running: false,
  started_at: "2026-12-03T10:00:00Z",
  turns: [{ turn: 1, customer_text: "היי", state: "running" }],
};

describe("readVersions", () => {
  const body = {
    truncated: false,
    versions: [{ version: 2, is_live: true, published_at: "2026-12-03T10:00:00Z" }],
  };

  it("gives the versions, newest first as the API sent them", async () => {
    const fetcher = answering(200, body);
    expect(await readVersions(TOKEN, ID, options(fetcher))).toEqual({ status: "ok", ...body });
    expect(fetcher.mock.calls[0]![0]).toBe(`${BASE}/snapshots`);
    expect(fetcher.mock.calls[0]![1].headers).toMatchObject({ authorization: `Bearer ${TOKEN}` });
  });

  it.each([
    ["not a list", { truncated: false, versions: 3 }],
    [
      "a version with no number",
      { truncated: false, versions: [{ is_live: true, published_at: "x" }] },
    ],
    ["no truncated flag", { versions: [] }],
  ])("is an error for a body with %s", async (_name, wrong) => {
    expect(await readVersions(TOKEN, ID, options(answering(200, wrong)))).toEqual({
      status: "error",
    });
    expect(log).toHaveBeenCalledTimes(1);
  });

  it.each([
    [401, "unauthenticated"],
    [404, "not_found"],
    [503, "error"],
  ])("a %i is %s", async (status, expected) => {
    expect(await readVersions(TOKEN, ID, options(answering(status, error("x"))))).toEqual({
      status: expected,
    });
  });

  it("is an error for an id that is not a UUID, without calling the API", async () => {
    const fetcher = answering(200, body);
    expect(await readVersions(TOKEN, "../x", options(fetcher))).toEqual({ status: "error" });
    expect(fetcher).not.toHaveBeenCalled();
  });
});

describe("startChat", () => {
  const started = { conversation_id: CHAT, version: 2, greeting: "שלום", channel: "playground" };

  it("posts the version (null is the live one) and gives the chat", async () => {
    const fetcher = answering(201, started);
    expect(await startChat(TOKEN, ID, null, options(fetcher))).toEqual({
      status: "ok",
      chat: started,
    });
    expect(fetcher.mock.calls[0]![0]).toBe(`${BASE}/conversations`);
    expect(JSON.parse(String(fetcher.mock.calls[0]![1].body))).toEqual({ version: null });
    await startChat(TOKEN, ID, 1, options(fetcher));
    expect(JSON.parse(String(fetcher.mock.calls[1]![1].body))).toEqual({ version: 1 });
  });

  it("asks for the draft by name, with no version, and takes the null a draft chat has (T368)", async () => {
    const fetcher = answering(201, { ...started, version: null });
    expect(await startChat(TOKEN, ID, "draft", options(fetcher))).toEqual({
      status: "ok",
      chat: { ...started, version: null },
    });
    expect(JSON.parse(String(fetcher.mock.calls[0]![1].body))).toEqual({ draft: true });
  });

  it("refuses a chat with no version at all: only null is a draft", async () => {
    const unversioned = { ...started, version: undefined };
    const result = await startChat(TOKEN, ID, "draft", options(answering(201, unversioned)));
    expect(result).toEqual({ status: "error" });
  });

  it("a draft that is not ready gives the code of each thing that stops it", async () => {
    const body = {
      error: {
        code: "draft_not_ready",
        message: "x",
        details: [
          { loc: ["draft"], type: "no_services" },
          { loc: ["draft"], type: "no_weekly_hours" },
        ],
      },
    };
    expect(await startChat(TOKEN, ID, "draft", options(answering(409, body)))).toEqual({
      status: "draft_not_ready",
      blockers: ["no_services", "no_weekly_hours"],
    });
  });

  it.each([
    [403, "forbidden", { status: "forbidden" }],
    [429, "rate_limited", { status: "too_many" }],
    [409, "not_published", { status: "not_published" }],
    [404, "not_found", { status: "not_found" }],
    [401, "unauthenticated", { status: "unauthenticated" }],
    [503, "model_unavailable", { status: "unavailable" }],
    [409, "turn_in_progress", { status: "error" }],
    [500, "internal_error", { status: "error" }],
  ])("a %i %s is %j", async (status, code, expected) => {
    expect(await startChat(TOKEN, ID, null, options(answering(status, error(code))))).toEqual(
      expected,
    );
  });

  it("is unavailable when nothing answers, and an error for a body that is not a chat", async () => {
    const down = vi.fn(async () => {
      throw new TypeError("connect ECONNREFUSED");
    });
    expect(await startChat(TOKEN, ID, null, options(down))).toEqual({ status: "unavailable" });
    expect(await startChat(TOKEN, ID, null, options(answering(201, { version: 1 })))).toEqual({
      status: "error",
    });
  });
});

describe("readChat", () => {
  it("gives the chat", async () => {
    const fetcher = answering(200, view);
    expect(await readChat(TOKEN, ID, CHAT, options(fetcher))).toEqual({ status: "ok", chat: view });
    expect(fetcher.mock.calls[0]![0]).toBe(`${BASE}/conversations/${CHAT}`);
  });

  it("gives a draft chat, whose version is null (T368)", async () => {
    const draft = { ...view, version: null };
    expect(await readChat(TOKEN, ID, CHAT, options(answering(200, draft)))).toEqual({
      status: "ok",
      chat: draft,
    });
  });

  it.each([
    ["another chat's id", { ...view, conversation_id: ID }],
    ["no version", { ...view, version: undefined }],
    ["no turns list", { ...view, turns: null }],
    ["a turn with no number", { ...view, turns: [{ customer_text: "x", state: "replied" }] }],
    ["no running flag", { ...view, running: undefined }],
  ])("is an error for a body with %s", async (_name, wrong) => {
    expect(await readChat(TOKEN, ID, CHAT, options(answering(200, wrong)))).toEqual({
      status: "error",
    });
  });

  it("a 404 is not_found, a 401 unauthenticated, and an id that is not a UUID is not_found with no call", async () => {
    expect(await readChat(TOKEN, ID, CHAT, options(answering(404, error("not_found"))))).toEqual({
      status: "not_found",
    });
    expect(
      await readChat(TOKEN, ID, CHAT, options(answering(401, error("unauthenticated")))),
    ).toEqual({
      status: "unauthenticated",
    });
    const fetcher = answering(200, view);
    expect(await readChat(TOKEN, ID, "x/../y", options(fetcher))).toEqual({ status: "not_found" });
    expect(fetcher).not.toHaveBeenCalled();
  });

  it("logs no token, no text and no id on a failure", async () => {
    await readChat(TOKEN, ID, CHAT, options(answering(500, error("internal_error"))));
    const line = String(log.mock.calls[0]![0]);
    expect(line).not.toContain(TOKEN);
    expect(line).not.toContain("SECRET-TEXT");
    expect(line).not.toContain(ID);
    expect(line).not.toContain(CHAT);
  });
});
