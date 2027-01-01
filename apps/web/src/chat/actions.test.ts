import { beforeEach, describe, expect, it, vi } from "vitest";
import { redirectTarget } from "../auth/test-support";
import { ID } from "../test-support/businesses";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../auth/session", async (original) => ({
  ...(await original<typeof import("../auth/session")>()),
  requireUser: session.requireUser,
}));
const api = vi.hoisted(() => ({ startChat: vi.fn(), readChat: vi.fn() }));
vi.mock("../api/chat", () => api);

import { AuthUnavailableError } from "../auth/session";
import { readChatAction, startChatAction } from "./actions";

const CHAT = "33333333-3333-4333-8333-333333333333";
const form = (fields: Record<string, string>) => {
  const data = new FormData();
  for (const [name, value] of Object.entries(fields)) data.set(name, value);
  return data;
};
const start = (fields: Record<string, string> = {}) =>
  startChatAction(form({ locale: "en", business: ID, version: "", ...fields }));
const read = (fields: Record<string, string> = {}) =>
  readChatAction(form({ locale: "en", business: ID, chat: CHAT, ...fields }));

beforeEach(() => {
  vi.resetAllMocks();
  session.requireUser.mockResolvedValue({ claims: {}, accessToken: "tok" });
});

describe("startChatAction", () => {
  const started = { conversation_id: CHAT, version: 2, greeting: "שלום", channel: "playground" };

  it("starts a chat on the live version when no version is named, and gives what the page needs", async () => {
    api.startChat.mockResolvedValue({ status: "ok", chat: started });
    expect(await start()).toEqual({
      status: "ok",
      chat: { id: CHAT, version: 2, greeting: "שלום" },
    });
    expect(api.startChat).toHaveBeenCalledExactlyOnceWith("tok", ID, null);
  });

  it("starts it on the version named", async () => {
    api.startChat.mockResolvedValue({ status: "ok", chat: started });
    await start({ version: "1" });
    expect(api.startChat).toHaveBeenCalledWith("tok", ID, 1);
  });

  it("starts it on the draft, and says nothing of a version the draft chat does not have (T368)", async () => {
    api.startChat.mockResolvedValue({ status: "ok", chat: { ...started, version: null } });
    expect(await start({ version: "draft" })).toEqual({
      status: "ok",
      chat: { id: CHAT, version: null, greeting: "שלום" },
    });
    expect(api.startChat).toHaveBeenCalledExactlyOnceWith("tok", ID, "draft");
  });

  it("a draft asked for and a number got: the draft is the same as that version, and the chat says so", async () => {
    api.startChat.mockResolvedValue({ status: "ok", chat: started });
    expect(await start({ version: "draft" })).toEqual({
      status: "ok",
      chat: { id: CHAT, version: 2, greeting: "שלום", sameAsDraft: true },
    });
  });

  it.each(["0", "-1", "1.5", "x", "99999999999", " 2"])(
    "refuses the version %j before it calls anything",
    async (version) => {
      expect(await start({ version })).toEqual({ status: "error" });
      expect(api.startChat).not.toHaveBeenCalled();
    },
  );

  it.each([
    [{ status: "not_published" }, { status: "not_published" }],
    [{ status: "not_found" }, { status: "not_found" }],
    [{ status: "unavailable" }, { status: "unavailable" }],
    [{ status: "error" }, { status: "error" }],
    [{ status: "forbidden" }, { status: "forbidden" }],
    [{ status: "too_many" }, { status: "too_many" }],
    [
      { status: "draft_not_ready", blockers: ["no_services"] },
      { status: "draft_not_ready", blockers: ["no_services"] },
    ],
  ])("%j is %j", async (result, expected) => {
    api.startChat.mockResolvedValue(result);
    expect(await start()).toEqual(expected);
  });

  it("a session that has ended goes to sign-in and back to the playground", async () => {
    api.startChat.mockResolvedValue({ status: "unauthenticated" });
    expect(await redirectTarget(() => start())).toBe(
      `/en/sign-in?next=%2Fbusinesses%2F${ID}%2Fplayground`,
    );
  });

  it("Auth being down is an answer, and nothing is started", async () => {
    session.requireUser.mockRejectedValue(new AuthUnavailableError("down"));
    expect(await start()).toEqual({ status: "unavailable" });
    expect(api.startChat).not.toHaveBeenCalled();
  });

  it("a business that is not an id is refused before the session check", async () => {
    expect(await start({ business: "../x" })).toEqual({ status: "error" });
    expect(session.requireUser).not.toHaveBeenCalled();
  });
});

describe("readChatAction", () => {
  it("gives the turns and whether one is running, and nothing else of the chat", async () => {
    const turns = [{ turn: 1, customer_text: "היי", state: "running" }];
    api.readChat.mockResolvedValue({
      status: "ok",
      chat: { conversation_id: CHAT, version: 2, greeting: "x", running: true, turns },
    });
    expect(await read()).toEqual({ status: "ok", turns, running: true });
    expect(api.readChat).toHaveBeenCalledExactlyOnceWith("tok", ID, CHAT);
  });

  it.each([
    [{ status: "not_found" }, { status: "not_found" }],
    [{ status: "error" }, { status: "error" }],
  ])("%j is %j", async (result, expected) => {
    api.readChat.mockResolvedValue(result);
    expect(await read()).toEqual(expected);
  });

  it("refuses a chat id that is not an id, and a signed-out reader goes to sign-in", async () => {
    expect(await read({ chat: "../x" })).toEqual({ status: "not_found" });
    expect(api.readChat).not.toHaveBeenCalled();
    api.readChat.mockResolvedValue({ status: "unauthenticated" });
    expect(await redirectTarget(() => read())).toContain("/en/sign-in?next=");
  });

  it("Auth being down is unavailable", async () => {
    session.requireUser.mockRejectedValue(new AuthUnavailableError("down"));
    expect(await read()).toEqual({ status: "unavailable" });
  });
});
