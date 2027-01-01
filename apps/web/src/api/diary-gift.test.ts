// The web's calls for the gift of a regular customer (T373): the paths, what each refusal becomes, and that the AI's
// call waits longer than the API's 30 seconds.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  pressGift,
  readGiftRule,
  readGiftTerms,
  saveGiftRule,
  suggestGiftTerms,
  SUGGEST_TIMEOUT_MS,
} from "./diary-gift";

const ID = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d";
const OTHER = "11111111-1111-4111-8111-111111111111";
const TOKEN = "tok";
type Fetch = (url: string, init?: RequestInit) => Promise<Response>;
const options = (fetcher: Fetch) => ({
  fetch: fetcher as typeof fetch,
  env: { API_BASE_URL: "http://api.test" },
});
const answering = (status: number, body: unknown) =>
  vi.fn<Fetch>(async () => Response.json(body, { status }));
const refusal = (code: string, type?: string) => ({
  error: { code, details: type ? [{ loc: [], type, msg: "" }] : [] },
});

const RULE = { visits: 5, gift: "x", on: true, since: "2027-01-01", in_the_middle: 3 };
const TERMS = { suggested: 5, little_data: false, replay: [{ visits: 5, gifts: 36 }] };
const MARK = { visit: 5, due: false, given: true, refusal: null };

beforeEach(() => {
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.restoreAllMocks());

const gift = `http://api.test/v1/businesses/${ID}/diary/gift`;

describe("reads", () => {
  it("reads the rule and the terms", async () => {
    const rule = answering(200, RULE);
    expect(await readGiftRule(TOKEN, ID, options(rule))).toEqual({ status: "ok", rule: RULE });
    expect(rule.mock.calls[0]![0]).toBe(gift);
    const terms = answering(200, TERMS);
    expect(await readGiftTerms(TOKEN, ID, options(terms))).toEqual({
      status: "ok",
      terms: TERMS,
    });
    expect(terms.mock.calls[0]![0]).toBe(`${gift}/terms`);
  });

  it.each([
    [404, "not_found"],
    [401, "unauthenticated"],
    [500, "error"],
  ])("gives %i as %s, and a body of another shape as an error", async (status, expected) => {
    const result = await readGiftRule(TOKEN, ID, options(answering(status, {})));
    expect(result).toEqual({ status: expected });
    expect(await readGiftTerms(TOKEN, ID, options(answering(200, {})))).toEqual({
      status: "error",
    });
    expect(await readGiftRule(TOKEN, "no", options(answering(200, RULE)))).toEqual({
      status: "error",
    });
  });
});

describe("writes", () => {
  it("saves the rule whole", async () => {
    const fetcher = answering(200, RULE);
    const request = { visits: 5, gift: "x", on: true };
    expect(await saveGiftRule(TOKEN, ID, request, options(fetcher))).toEqual({ status: "ok" });
    const [url, init] = fetcher.mock.calls[0]!;
    expect([url, init!.method, JSON.parse(String(init!.body))]).toEqual([gift, "PUT", request]);
  });

  it.each([
    [409, refusal("diary_off"), { status: "diary_off" }],
    [403, {}, { status: "forbidden" }],
    [429, {}, { status: "too_many" }],
    [503, {}, { status: "unavailable" }],
    [500, {}, { status: "error" }],
    [
      422,
      { error: { details: [{ loc: ["body", "gift"], type: "x" }] } },
      { status: "invalid", fields: ["gift"] },
    ],
  ])("names why a save was refused (%i)", async (status, body, expected) => {
    const request = { visits: 5, gift: "x", on: true };
    const result = await saveGiftRule(TOKEN, ID, request, options(answering(status, body)));
    expect(result).toEqual(expected);
  });

  it("asks the AI in the page's language, and gives null as it is", async () => {
    // The API's own call is cut at 30 seconds: the web waits longer than that.
    expect(SUGGEST_TIMEOUT_MS).toBeGreaterThan(30_000);
    const suggestion = { visits: 4, gift: "y", reason: "z" };
    for (const answer of [suggestion, null]) {
      const fetcher = answering(200, { suggestion: answer });
      expect(await suggestGiftTerms(TOKEN, ID, "he", options(fetcher))).toEqual({
        status: "ok",
        suggestion: answer,
      });
      const [url, init] = fetcher.mock.calls[0]!;
      expect([url, JSON.parse(String(init!.body))]).toEqual([
        `${gift}/terms/suggest`,
        { language: "he" },
      ]);
    }
    expect(await suggestGiftTerms(TOKEN, ID, "he", options(answering(200, {})))).toEqual({
      status: "error",
    });
  });

  it("presses given, and its undo, on one appointment", async () => {
    const fetcher = answering(200, { visits: 5, gift: "x", mark: MARK });
    expect(await pressGift(TOKEN, ID, OTHER, true, options(fetcher))).toEqual({
      status: "ok",
    });
    const [url, init] = fetcher.mock.calls[0]!;
    expect([url, init!.method, JSON.parse(String(init!.body))]).toEqual([
      `http://api.test/v1/businesses/${ID}/diary/appointments/${OTHER}/gift`,
      "POST",
      { given: true },
    ]);
    expect(await pressGift(TOKEN, ID, "no", true, options(fetcher))).toEqual({ status: "error" });
  });

  it.each([
    ["gift_off", "gift_off"],
    ["gift_not_due", "gift_not_due"],
    ["not_started", "gift_not_started"],
    ["something_else", "error"],
  ])("names why a press was refused (%s)", async (type, status) => {
    const fetcher = answering(409, refusal("appointment_state", type));
    expect(await pressGift(TOKEN, ID, OTHER, true, options(fetcher))).toEqual({ status });
  });
});
