import { beforeEach, describe, expect, it, vi } from "vitest";
import { redirectTarget } from "../auth/test-support";
import { ID } from "../test-support/businesses";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../auth/session", async (original) => ({
  ...(await original<typeof import("../auth/session")>()),
  requireUser: session.requireUser,
}));
const api = vi.hoisted(() => ({
  sendReply: vi.fn(),
  resumeChat: vi.fn(),
  takeOverChat: vi.fn(),
  blockContact: vi.fn(),
  unblockContact: vi.fn(),
  revealPhone: vi.fn(),
}));
vi.mock("../api/conversations", async (original) => ({
  ...(await original<typeof import("../api/conversations")>()),
  ...api,
}));
const cache = vi.hoisted(() => ({ refresh: vi.fn() }));
vi.mock("next/cache", () => cache);

import {
  blockAction,
  replyAction,
  resumeAction,
  revealPhoneAction,
  takeOverAction,
  unblockAction,
} from "./actions";

const CHAT = "55555555-5555-4555-8555-555555555555";
const idle = { status: "idle" } as const;
const form = (fields: Record<string, string>) => {
  const data = new FormData();
  for (const [name, value] of Object.entries({
    locale: "he",
    business: ID,
    conversation: CHAT,
    ...fields,
  })) {
    data.set(name, value);
  }
  return data;
};
const reply = (fields: Record<string, string> = {}) =>
  replyAction(idle, form({ client_key: "key_1-A", text: "שלום", ...fields }));

beforeEach(() => {
  vi.resetAllMocks();
  session.requireUser.mockResolvedValue({ claims: { sub: "u" }, accessToken: "tok" });
});

describe("replyAction", () => {
  it("sends the text with the form's key to the chat, as the signed-in person, and draws the page again", async () => {
    api.sendReply.mockResolvedValue({ status: "ok", reply: { id: "r" }, repeat: false });
    expect(await reply()).toEqual({ status: "sent" });
    expect(api.sendReply).toHaveBeenCalledWith("tok", ID, CHAT, {
      text: "שלום",
      clientKey: "key_1-A",
    });
    expect(cache.refresh).toHaveBeenCalledTimes(1);
  });

  it("sends nothing for an empty text, one over the limit, a key that is not one, or a chat that is not an id", async () => {
    expect(await reply({ text: "  \n " })).toEqual({ status: "invalid" });
    expect(await reply({ text: "א".repeat(4097) })).toEqual({ status: "invalid" });
    expect(await reply({ client_key: "no spaces" })).toEqual({ status: "error" });
    expect(await reply({ conversation: "not-an-id" })).toEqual({ status: "error" });
    expect(api.sendReply).not.toHaveBeenCalled();
  });

  it("a 4,096-character text goes", async () => {
    api.sendReply.mockResolvedValue({ status: "ok", reply: { id: "r" }, repeat: false });
    expect(await reply({ text: "א".repeat(4096) })).toEqual({ status: "sent" });
  });

  it("passes a refusal's code on and draws the page again, because the chat is not what it showed", async () => {
    api.sendReply.mockResolvedValue({ status: "refused", code: "window_closed" });
    expect(await reply()).toEqual({ status: "refused", code: "window_closed" });
    expect(cache.refresh).toHaveBeenCalledTimes(1);
  });

  it.each([
    ["not_found", "gone"],
    ["forbidden", "forbidden"],
    ["unavailable", "unavailable"],
    ["invalid", "invalid"],
    ["error", "error"],
  ] as const)("says %s as %s", async (from, to) => {
    api.sendReply.mockResolvedValue({ status: from });
    expect(await reply()).toEqual({ status: to });
    expect(cache.refresh).not.toHaveBeenCalled();
  });

  it("goes to sign-in when the API refuses the token", async () => {
    api.sendReply.mockResolvedValue({ status: "unauthenticated" });
    expect(await redirectTarget(() => reply())).toContain("/sign-in");
  });
});

describe.each([
  ["resume", resumeAction, () => api.resumeChat, "resumed"],
  ["take over", takeOverAction, () => api.takeOverChat, "took_over"],
] as const)("%s", (_name, action, call, done) => {
  it("acts on the chat for its business with the session's token and draws the page again", async () => {
    call().mockResolvedValue({ status: "ok", repeat: false });
    expect(await action(idle, form({}))).toEqual({ status: done });
    expect(call()).toHaveBeenCalledWith("tok", ID, CHAT);
    expect(cache.refresh).toHaveBeenCalledTimes(1);
  });

  it("passes a refusal on, says a chat that is gone, and sends nothing for an id that is not one", async () => {
    call().mockResolvedValue({ status: "refused", code: "chat_over" });
    expect(await action(idle, form({}))).toEqual({ status: "refused", code: "chat_over" });
    call().mockResolvedValue({ status: "not_found" });
    expect(await action(idle, form({}))).toEqual({ status: "gone" });
    call().mockClear();
    expect(await action(idle, form({ conversation: "x" }))).toEqual({ status: "error" });
    expect(call()).not.toHaveBeenCalled();
  });
});

describe("blockAction (T321)", () => {
  const block = (fields: Record<string, string> = {}) => blockAction(idle, form(fields));

  it.each(["spam", "abuse", "not_a_customer", "other"])(
    "blocks with the reason %s as the signed-in person and draws the page again",
    async (reason) => {
      api.blockContact.mockResolvedValue({ status: "ok", repeat: false });
      expect(await block({ reason })).toEqual({ status: "blocked" });
      expect(api.blockContact).toHaveBeenCalledWith("tok", ID, CHAT, reason);
      expect(cache.refresh).toHaveBeenCalledTimes(1);
    },
  );

  it("blocks with no reason when the field is empty or absent, and a repeat is the same to the person", async () => {
    api.blockContact.mockResolvedValue({ status: "ok", repeat: true });
    expect(await block({ reason: "" })).toEqual({ status: "blocked" });
    expect(await block()).toEqual({ status: "blocked" });
    expect(api.blockContact).toHaveBeenNthCalledWith(1, "tok", ID, CHAT, null);
    expect(api.blockContact).toHaveBeenNthCalledWith(2, "tok", ID, CHAT, null);
  });

  it("sends nothing for a reason that is not one of the four, or a chat that is not an id", async () => {
    expect(await block({ reason: "because I said so" })).toEqual({ status: "invalid" });
    expect(await block({ conversation: "x" })).toEqual({ status: "error" });
    expect(api.blockContact).not.toHaveBeenCalled();
  });

  it.each([
    ["forbidden", "forbidden"],
    ["not_found", "gone"],
    ["unavailable", "unavailable"],
    ["invalid", "invalid"],
    ["error", "error"],
  ] as const)("says %s as %s and draws nothing again", async (from, to) => {
    api.blockContact.mockResolvedValue({ status: from });
    expect(await block({ reason: "spam" })).toEqual({ status: to });
    expect(cache.refresh).not.toHaveBeenCalled();
  });

  it("goes to sign-in when the API refuses the token", async () => {
    api.blockContact.mockResolvedValue({ status: "unauthenticated" });
    expect(await redirectTarget(() => block())).toContain("/sign-in");
  });
});

describe("unblockAction (T321)", () => {
  it("lifts the block with no reason and draws the page again", async () => {
    api.unblockContact.mockResolvedValue({ status: "ok", repeat: false });
    expect(await unblockAction(idle, form({}))).toEqual({ status: "unblocked" });
    expect(api.unblockContact).toHaveBeenCalledWith("tok", ID, CHAT);
    expect(cache.refresh).toHaveBeenCalledTimes(1);
  });

  it("says a refusal in words, and sends nothing for an id that is not one", async () => {
    api.unblockContact.mockResolvedValue({ status: "forbidden" });
    expect(await unblockAction(idle, form({}))).toEqual({ status: "forbidden" });
    api.unblockContact.mockClear();
    expect(await unblockAction(idle, form({ conversation: "x" }))).toEqual({ status: "error" });
    expect(api.unblockContact).not.toHaveBeenCalled();
  });
});

describe("revealPhoneAction (T367)", () => {
  it("answers the number of the chat, as the signed-in person, and draws nothing again", async () => {
    api.revealPhone.mockResolvedValue({ status: "ok", phone: "+972500000123" });
    expect(await revealPhoneAction(form({}))).toEqual({ status: "shown", phone: "+972500000123" });
    expect(api.revealPhone).toHaveBeenCalledWith("tok", ID, CHAT);
    expect(cache.refresh).not.toHaveBeenCalled();
  });

  it.each([
    ["no_phone", "no_phone"],
    ["forbidden", "forbidden"],
    ["not_found", "failed"],
    ["error", "failed"],
  ])("the API's %s is %s", async (from, to) => {
    api.revealPhone.mockResolvedValue({ status: from });
    expect(await revealPhoneAction(form({}))).toEqual({ status: to });
  });

  it("asks for nothing with a chat that is not an id, and goes to sign-in on a refused token", async () => {
    expect(await revealPhoneAction(form({ conversation: "x" }))).toEqual({ status: "failed" });
    expect(api.revealPhone).not.toHaveBeenCalled();
    api.revealPhone.mockResolvedValue({ status: "unauthenticated" });
    expect(await redirectTarget(() => revealPhoneAction(form({})))).toContain("/sign-in");
  });
});
