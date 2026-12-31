// The draft's client (T351): every call ends as one status the screen has words for, a refused confirm or switch
// gives the open items' ids, and a press waits longer than a page does.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setDiaryMode } from "./diary";
import {
  answerDraftItem,
  confirmDraft,
  declineDraft,
  makeDraft,
  readDraftStatus,
} from "./diary-draft";

const ID = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d";
const OTHER = "11111111-1111-4111-8111-111111111111";
const TOKEN = "header.payload.SECRET-SIGNATURE";
const ENV = { API_BASE_URL: "http://127.0.0.1:8046" };
const BASE = `http://127.0.0.1:8046/v1/businesses/${ID}/diary`;

type Fetch = (url: string, init: RequestInit) => Promise<Response>;
const answering = (status: number, body?: unknown) =>
  vi.fn<Fetch>(
    async () => new Response(body === undefined ? null : JSON.stringify(body), { status }),
  );
const options = (fetcher: unknown) => ({ fetch: fetcher as typeof fetch, env: ENV });
const unchecked = {
  error: {
    code: "diary_draft_unchecked",
    message: "x",
    details: [
      { loc: ["body", "items", `hours:${OTHER}`], type: "hours", msg: "x" },
      { loc: ["body", "items", "cancel"], type: "cancel", msg: "x" },
    ],
  },
};
const VIEW = { state: "open", people: [], open_items: [] };

beforeEach(() => {
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => vi.restoreAllMocks());

describe("the draft's client", () => {
  it("reads the status", async () => {
    const fetcher = answering(200, { offer: true, allowed: true, state: null, draft: null });
    await expect(readDraftStatus(TOKEN, ID, options(fetcher))).resolves.toMatchObject({
      status: "ok",
      draft: { offer: true },
    });
    expect(fetcher.mock.calls[0]![0]).toBe(`${BASE}/draft`);
  });

  it.each([200, 201])("takes a %i from a press as the draft", async (status) => {
    const made = await makeDraft(TOKEN, ID, { lengths: [] }, options(answering(status, VIEW)));
    expect(made).toEqual({ status: "ok", value: VIEW });
  });

  it("says a press that got no answer is unavailable", async () => {
    const fetcher = vi.fn<Fetch>(async () => {
      throw new Error("timeout");
    });
    await expect(makeDraft(TOKEN, ID, { lengths: [] }, options(fetcher))).resolves.toEqual({
      status: "unavailable",
    });
  });

  it.each([
    [403, "forbidden"],
    [404, "not_found"],
    [422, "invalid"],
    [429, "too_many"],
  ])("maps a %i to %s", async (status, expected) => {
    const result = await declineDraft(TOKEN, ID, options(answering(status, {})));
    expect(result.status).toBe(expected);
  });

  it("gives the open items of a refused confirm and of a refused switch", async () => {
    const expected = { status: "unchecked", items: [`hours:${OTHER}`, "cancel"] };
    await expect(confirmDraft(TOKEN, ID, options(answering(409, unchecked)))).resolves.toEqual(
      expected,
    );
    await expect(
      setDiaryMode(TOKEN, ID, "own", options(answering(409, unchecked))),
    ).resolves.toEqual(expected);
  });

  it("sends an answer to the item's own path, and nothing for an id that is not one", async () => {
    const fetcher = answering(200, VIEW);
    await answerDraftItem(
      TOKEN,
      ID,
      `services:${OTHER}`,
      { service_ids: [OTHER] },
      options(fetcher),
    );
    expect(fetcher.mock.calls[0]![0]).toBe(`${BASE}/draft/items/services%3A${OTHER}`);
    await answerDraftItem(TOKEN, ID, "../confirm", {}, options(fetcher));
    expect(fetcher).toHaveBeenCalledTimes(1);
  });
});
