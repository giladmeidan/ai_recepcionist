import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  blockContact,
  readChat,
  countWaitingChats,
  readInbox,
  resumeChat,
  revealPhone,
  searchInbox,
  sendReply,
  takeOverChat,
  unblockContact,
} from "./conversations";

const ID = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d";
const CHAT = "55555555-5555-4555-8555-555555555555";
const ENV = { API_BASE_URL: "http://127.0.0.1:8046" };
const answering = (status: number, body?: unknown) =>
  vi.fn<(url: string, init: RequestInit) => Promise<Response>>(
    async () => new Response(body === undefined ? null : JSON.stringify(body), { status }),
  );
const options = (fetcher: unknown) => ({ fetch: fetcher as typeof fetch, env: ENV });
const error = (code: string) => ({ error: { code, message: "SECRET-TEXT", request_id: "r" } });

beforeEach(() => {
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.restoreAllMocks());

describe("countWaitingChats", () => {
  it("gives the number, and an error for a body with none", async () => {
    const fetcher = answering(200, { waiting: 3 });
    expect(await countWaitingChats("tok", ID, options(fetcher))).toEqual({
      status: "ok",
      waiting: 3,
    });
    expect(fetcher.mock.calls[0]![0]).toBe(
      `http://127.0.0.1:8046/v1/businesses/${ID}/conversations/waiting/count`,
    );
    const bad = answering(200, { waiting: "3" });
    expect(await countWaitingChats("tok", ID, options(bad))).toEqual({ status: "error" });
  });
});

describe("readInbox", () => {
  const ROW = {
    contact_id: CHAT,
    conversation_id: CHAT,
    paused: true,
    outcome: "paused",
    counts: {},
  };

  it("asks for the filter and the cursor, with the token, and gives the page", async () => {
    const fetcher = answering(200, { rows: [ROW], totals: {}, next_cursor: "n" });
    const result = await readInbox("tok", ID, { filter: "paused", cursor: "c1" }, options(fetcher));
    expect(result).toMatchObject({ status: "ok", page: { next_cursor: "n" } });
    const [url, init] = fetcher.mock.calls[0]!;
    expect(url).toBe(
      `http://127.0.0.1:8046/v1/businesses/${ID}/conversations?filter=paused&cursor=c1`,
    );
    expect((init.headers as Record<string, string>).authorization).toBe("Bearer tok");
  });

  it("is an error for a body that is not a page, and not found for another business", async () => {
    const bad = answering(200, { rows: [{ paused: "yes" }], totals: {} });
    expect(await readInbox("t", ID, { filter: "all", cursor: null }, options(bad))).toEqual({
      status: "error",
    });
    const gone = answering(404, error("not_found"));
    expect(await readInbox("t", ID, { filter: "all", cursor: null }, options(gone))).toEqual({
      status: "not_found",
    });
  });
});

describe("readChat", () => {
  it("reads the chat's inbox view and refuses an id that is not one before any call", async () => {
    const body = {
      conversation_id: CHAT,
      paused: false,
      window_open: false,
      turns: [],
      staff_replies: [],
      handoffs: [],
      messages_taken: [],
      leads: [],
      bookings: [],
      other_chats: [],
      blocked: false,
      block_history: [],
      held_messages: [],
    };
    const fetcher = answering(200, body);
    expect(await readChat("t", ID, CHAT, options(fetcher))).toMatchObject({ status: "ok" });
    expect(fetcher.mock.calls[0]![0]).toBe(
      `http://127.0.0.1:8046/v1/businesses/${ID}/conversations/${CHAT}/inbox`,
    );
    const none = answering(200, body);
    expect(await readChat("t", ID, "x", options(none))).toEqual({ status: "error" });
    expect(none).not.toHaveBeenCalled();
  });

  it("is an error for a chat without the block fields (T321): the screen never guesses that she is not blocked", async () => {
    const old = {
      conversation_id: CHAT,
      paused: false,
      window_open: false,
      turns: [],
      staff_replies: [],
      handoffs: [],
      messages_taken: [],
      leads: [],
      bookings: [],
      other_chats: [],
    };
    expect(await readChat("t", ID, CHAT, options(answering(200, old)))).toEqual({
      status: "error",
    });
  });
});

describe("sendReply", () => {
  const REPLY = { id: "r1", delivery_status: "queued", text: "hi" };

  it("posts the text and the key; 201 is new, 200 is the same key again", async () => {
    const first = answering(201, REPLY);
    expect(
      await sendReply("tok", ID, CHAT, { text: "hi", clientKey: "k1" }, options(first)),
    ).toEqual({ status: "ok", reply: REPLY, repeat: false });
    const [url, init] = first.mock.calls[0]!;
    expect(url).toBe(`http://127.0.0.1:8046/v1/businesses/${ID}/conversations/${CHAT}/replies`);
    expect(init.method).toBe("POST");
    expect(init.body).toBe(JSON.stringify({ text: "hi", client_key: "k1" }));
    const again = answering(200, REPLY);
    expect(
      await sendReply("tok", ID, CHAT, { text: "hi", clientKey: "k1" }, options(again)),
    ).toMatchObject({ status: "ok", repeat: true });
  });

  it.each([
    [409, "not_paused", { status: "refused", code: "not_paused" }],
    [409, "window_closed", { status: "refused", code: "window_closed" }],
    [403, "forbidden", { status: "forbidden" }],
    [404, "not_found", { status: "not_found" }],
    [422, "validation_error", { status: "invalid" }],
    [503, "unavailable", { status: "unavailable" }],
    [401, "unauthenticated", { status: "unauthenticated" }],
    [500, "internal_error", { status: "error" }],
    [409, "from_the_future", { status: "error" }],
  ] as const)("%s %s is %j", async (status, code, expected) => {
    const result = await sendReply(
      "tok",
      ID,
      CHAT,
      { text: "hi", clientKey: "k" },
      options(answering(status, error(code))),
    );
    expect(result).toEqual(expected);
  });

  it("says unavailable when nothing answers, and logs no text", async () => {
    const down = vi.fn(async () => {
      throw new TypeError("fetch failed");
    });
    const result = await sendReply(
      "tok",
      ID,
      CHAT,
      { text: "PRIVATE-WORDS", clientKey: "k" },
      options(down),
    );
    expect(result).toEqual({ status: "unavailable" });
    const logged = JSON.stringify(vi.mocked(console.error).mock.calls);
    expect(logged).not.toContain("PRIVATE-WORDS");
    expect(logged).not.toContain(CHAT);
  });
});

describe("resumeChat and takeOverChat", () => {
  it("resume: 200 with repeat tells a second press apart", async () => {
    const fetcher = answering(200, { conversation_id: CHAT, repeat: true });
    expect(await resumeChat("t", ID, CHAT, options(fetcher))).toEqual({
      status: "ok",
      repeat: true,
    });
    expect(fetcher.mock.calls[0]![0]).toBe(
      `http://127.0.0.1:8046/v1/businesses/${ID}/conversations/${CHAT}/resume`,
    );
    expect(await resumeChat("t", ID, CHAT, options(answering(409, error("not_paused"))))).toEqual({
      status: "refused",
      code: "not_paused",
    });
  });

  it("take over: 201, and its three refusals", async () => {
    const fetcher = answering(201, { conversation_id: CHAT, handoff_id: CHAT });
    expect(await takeOverChat("t", ID, CHAT, options(fetcher))).toEqual({ status: "ok" });
    expect(fetcher.mock.calls[0]![0]).toBe(
      `http://127.0.0.1:8046/v1/businesses/${ID}/conversations/${CHAT}/take-over`,
    );
    for (const code of ["already_paused", "chat_over", "window_closed"] as const) {
      expect(await takeOverChat("t", ID, CHAT, options(answering(409, error(code))))).toEqual({
        status: "refused",
        code,
      });
    }
  });
});

describe("blockContact and unblockContact (T321)", () => {
  const url = (action: string) =>
    `http://127.0.0.1:8046/v1/businesses/${ID}/conversations/${CHAT}/${action}`;

  it("block: posts the reason, or an empty body for none, and says a repeat", async () => {
    const first = answering(200, { block_id: "b", repeat: false });
    expect(await blockContact("tok", ID, CHAT, "spam", options(first))).toEqual({
      status: "ok",
      repeat: false,
    });
    const [route, init] = first.mock.calls[0]!;
    expect(route).toBe(url("block"));
    expect(init.method).toBe("POST");
    expect(init.body).toBe(JSON.stringify({ reason: "spam" }));
    const none = answering(200, { block_id: "b", repeat: true });
    expect(await blockContact("tok", ID, CHAT, null, options(none))).toEqual({
      status: "ok",
      repeat: true,
    });
    expect(none.mock.calls[0]![1].body).toBe("{}");
  });

  it("unblock: posts nothing, no reason", async () => {
    const fetcher = answering(200, { block_id: "b", repeat: false });
    expect(await unblockContact("tok", ID, CHAT, options(fetcher))).toEqual({
      status: "ok",
      repeat: false,
    });
    const [route, init] = fetcher.mock.calls[0]!;
    expect(route).toBe(url("unblock"));
    expect(init.body).toBeUndefined();
  });

  it.each([
    [403, "forbidden", { status: "forbidden" }],
    [404, "not_found", { status: "not_found" }],
    [422, "validation_error", { status: "invalid" }],
    [503, "unavailable", { status: "unavailable" }],
    [401, "unauthenticated", { status: "unauthenticated" }],
    [500, "internal_error", { status: "error" }],
  ] as const)("%s %s is %j, for both", async (status, code, expected) => {
    expect(
      await blockContact("t", ID, CHAT, "other", options(answering(status, error(code)))),
    ).toEqual(expected);
    expect(await unblockContact("t", ID, CHAT, options(answering(status, error(code))))).toEqual(
      expected,
    );
  });

  it("sends nothing for an id that is not one, and a reply to a blocked contact is a refusal", async () => {
    const none = answering(200, {});
    expect(await blockContact("t", ID, "x", null, options(none))).toEqual({ status: "error" });
    expect(none).not.toHaveBeenCalled();
    expect(
      await sendReply(
        "t",
        ID,
        CHAT,
        { text: "hi", clientKey: "k" },
        options(answering(409, error("contact_blocked"))),
      ),
    ).toEqual({ status: "refused", code: "contact_blocked" });
  });
});

describe("the search and the full number (T367)", () => {
  const asked = { query: "0500000123", filter: "all", cursor: null } as const;
  const logged = () => JSON.stringify(vi.mocked(console.error).mock.calls);

  it("searches with a POST whose words are in the body only, and logs none of them", async () => {
    const fetcher = answering(200, { rows: [], totals: {}, next_cursor: null });
    expect(await searchInbox("t", ID, asked, options(fetcher))).toMatchObject({ status: "ok" });
    const [url, init] = fetcher.mock.calls[0]!;
    expect(url).toBe(`http://127.0.0.1:8046/v1/businesses/${ID}/conversations/search`);
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body as string)).toEqual(asked);
    const refused = options(answering(422, error("validation_error")));
    expect(await searchInbox("t", ID, asked, refused)).toEqual({ status: "invalid" });
    expect(logged()).not.toContain(asked.query);
  });

  it.each([
    [403, "forbidden", "forbidden"],
    [404, "not_found", "not_found"],
    [404, "no_phone", "no_phone"],
    [401, "unauthenticated", "unauthenticated"],
    [500, "internal_error", "error"],
  ] as const)("the number: %s %s is %s", async (status, code, expected) => {
    const fetcher = answering(status, error(code));
    expect(await revealPhone("t", ID, CHAT, options(fetcher))).toEqual({ status: expected });
  });

  it("gives a number that can be called, and nothing else as one, logging no digit", async () => {
    const fetcher = answering(200, { phone: "+972500000123" });
    expect(await revealPhone("t", ID, CHAT, options(fetcher))).toEqual({
      status: "ok",
      phone: "+972500000123",
    });
    const [url, init] = fetcher.mock.calls[0]!;
    expect(url).toBe(`http://127.0.0.1:8046/v1/businesses/${ID}/conversations/${CHAT}/phone`);
    expect(init.method).toBe("POST");
    const odd = options(answering(200, { phone: "972500000123?x" }));
    expect(await revealPhone("t", ID, CHAT, odd)).toEqual({ status: "error" });
    expect(logged()).not.toContain("972500000123");
  });
});
