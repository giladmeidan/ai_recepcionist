// The gift page's server action (T373): what is sent for a save, that a stale page writes nothing, and when the page
// is read again. The AI's suggestion is not an action: its route has tests of its own.
import { beforeEach, describe, expect, it, vi } from "vitest";
import { redirectTarget } from "../auth/test-support";
import { ID } from "../test-support/businesses";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../auth/session", async (original) => ({
  ...(await original<typeof import("../auth/session")>()),
  requireUser: session.requireUser,
}));
const api = vi.hoisted(() => ({ saveGiftRule: vi.fn(), readGiftRule: vi.fn() }));
vi.mock("../api/diary-gift", () => api);
const next = vi.hoisted(() => ({ refresh: vi.fn() }));
vi.mock("next/cache", () => next);

import { AuthUnavailableError } from "../auth/session";
import { ruleKey } from "./diary-gift";
import { saveGiftAction } from "./diary-gift-actions";

const START = { status: "idle" } as const;
const form = (fields: Record<string, string> = {}) => {
  const data = new FormData();
  for (const [name, value] of Object.entries({ locale: "en", business: ID, ...fields })) {
    data.set(name, value);
  }
  return data;
};
// What is stored, and what the page started from.
const STORED = { visits: 5, gift: "old", on: true, since: "2027-01-01", in_the_middle: 2 };
const RULE = { visits: "5", gift: " x ", on: "true", was: ruleKey(STORED) };

beforeEach(() => {
  vi.resetAllMocks();
  session.requireUser.mockResolvedValue({ claims: { sub: "u" }, accessToken: "tok" });
  api.saveGiftRule.mockResolvedValue({ status: "ok" });
  api.readGiftRule.mockResolvedValue({ status: "ok", rule: STORED });
});

describe("a save", () => {
  it.each([
    ["true", true],
    ["false", false],
  ])("sends the number, the words and on=%s, and reads the page again", async (on, sent) => {
    expect(await saveGiftAction(START, form({ ...RULE, on }))).toEqual({ status: "saved" });
    expect(api.saveGiftRule).toHaveBeenCalledWith("tok", ID, { visits: 5, gift: "x", on: sent });
    expect(next.refresh).toHaveBeenCalledTimes(1);
  });

  it.each([
    ["no words", { ...RULE, gift: "  " }, ["gift"]],
    ["too many words", { ...RULE, gift: "א".repeat(61) }, ["gift"]],
    ["no number", { ...RULE, visits: "" }, ["visits"]],
    ["a number too small", { ...RULE, visits: "2" }, ["visits"]],
  ])("says %s at its field, and sends nothing", async (_name, fields, expected) => {
    expect(await saveGiftAction(START, form(fields))).toEqual({
      status: "invalid",
      fields: expected,
    });
    expect(api.saveGiftRule).not.toHaveBeenCalled();
  });

  it("passes on the API's refusal, and reads again where the page is stale", async () => {
    api.saveGiftRule.mockResolvedValue({ status: "invalid", fields: ["gift"] });
    expect(await saveGiftAction(START, form(RULE))).toEqual({
      status: "invalid",
      fields: ["gift"],
    });
    expect(next.refresh).not.toHaveBeenCalled();
    for (const [status, said] of [
      ["diary_off", "diary_off"],
      ["not_found", "gone"],
    ] as const) {
      api.saveGiftRule.mockResolvedValue({ status });
      expect(await saveGiftAction(START, form(RULE))).toEqual({ status: said });
    }
    expect(next.refresh).toHaveBeenCalledTimes(2);
  });

  // Turned off, or changed, on another screen since this page was drawn.
  it.each([
    ["turned off", { ...STORED, on: false, since: null }],
    ["another number", { ...STORED, visits: 6 }],
    ["other words", { ...STORED, gift: "new" }],
  ])("writes nothing when the gift was %s meanwhile, and reads again", async (_name, rule) => {
    api.readGiftRule.mockResolvedValue({ status: "ok", rule });
    for (const on of ["true", "false"]) {
      expect(await saveGiftAction(START, form({ ...RULE, on }))).toEqual({ status: "changed" });
    }
    expect(api.saveGiftRule).not.toHaveBeenCalled();
    expect(next.refresh).toHaveBeenCalledTimes(2);
  });

  it("writes although customers in the middle changed, which is no setting", async () => {
    api.readGiftRule.mockResolvedValue({ status: "ok", rule: { ...STORED, in_the_middle: 9 } });
    expect(await saveGiftAction(START, form(RULE))).toEqual({ status: "saved" });
  });

  it.each([
    ["error", "error"],
    ["not_found", "gone"],
  ])("writes nothing when the rule cannot be read again (%s)", async (status, said) => {
    api.readGiftRule.mockResolvedValue({ status });
    expect(await saveGiftAction(START, form(RULE))).toEqual({ status: said });
    expect(api.saveGiftRule).not.toHaveBeenCalled();
  });

  it("sends a dead session to sign-in, back to the page", async () => {
    api.saveGiftRule.mockResolvedValue({ status: "unauthenticated" });
    const to = await redirectTarget(() => saveGiftAction(START, form(RULE)));
    expect(to).toContain(`%2Fbusinesses%2F${ID}%2Fdiary%2Fgift`);
  });

  it("keeps what was typed when sign-in cannot be checked", async () => {
    session.requireUser.mockRejectedValue(new AuthUnavailableError());
    expect(await saveGiftAction(START, form(RULE))).toEqual({ status: "unavailable" });
  });
});
