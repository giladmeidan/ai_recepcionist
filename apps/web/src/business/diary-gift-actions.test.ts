// The gift page's server actions (T373): what is sent for a save and for the AI's suggestion, and when the page is
// read again.
import { beforeEach, describe, expect, it, vi } from "vitest";
import { redirectTarget } from "../auth/test-support";
import { ID } from "../test-support/businesses";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../auth/session", async (original) => ({
  ...(await original<typeof import("../auth/session")>()),
  requireUser: session.requireUser,
}));
const api = vi.hoisted(() => ({ saveGiftRule: vi.fn(), suggestGiftTerms: vi.fn() }));
vi.mock("../api/diary-gift", () => api);
const next = vi.hoisted(() => ({ refresh: vi.fn() }));
vi.mock("next/cache", () => next);

import { AuthUnavailableError } from "../auth/session";
import { saveGiftAction, suggestGiftAction } from "./diary-gift-actions";

const START = { status: "idle" } as const;
const form = (fields: Record<string, string> = {}) => {
  const data = new FormData();
  for (const [name, value] of Object.entries({ locale: "en", business: ID, ...fields })) {
    data.set(name, value);
  }
  return data;
};
const RULE = { visits: "5", gift: " x ", on: "true" };

beforeEach(() => {
  vi.resetAllMocks();
  session.requireUser.mockResolvedValue({ claims: { sub: "u" }, accessToken: "tok" });
  api.saveGiftRule.mockResolvedValue({ status: "ok" });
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

describe("the AI's suggestion", () => {
  it("is asked in the page's language, and nothing is saved or read again", async () => {
    const suggestion = { visits: 4, gift: "y", reason: "z" };
    for (const answer of [suggestion, null]) {
      api.suggestGiftTerms.mockResolvedValue({ status: "ok", suggestion: answer });
      expect(await suggestGiftAction(START, form())).toEqual({
        status: "suggested",
        suggestion: answer,
      });
    }
    expect(api.suggestGiftTerms).toHaveBeenCalledWith("tok", ID, "en");
    expect(api.saveGiftRule).not.toHaveBeenCalled();
    expect(next.refresh).not.toHaveBeenCalled();
  });

  it.each(["too_many", "forbidden", "unavailable", "error", "diary_off"])(
    "says %s",
    async (status) => {
      api.suggestGiftTerms.mockResolvedValue({ status });
      expect(await suggestGiftAction(START, form())).toEqual({ status });
    },
  );
});
