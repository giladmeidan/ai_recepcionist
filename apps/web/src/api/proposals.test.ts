import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  approveMany,
  approveProposal,
  countWaiting,
  linkProposal,
  readProposals,
  rejectProposal,
  undoChange,
} from "./proposals";

const ID = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d";
const CHANGE = "11111111-1111-4111-8111-111111111111";
const OTHER = "22222222-2222-4222-8222-222222222222";
const THIRD = "33333333-3333-4333-8333-333333333333";
const BASE = `http://127.0.0.1:8046/v1/businesses/${ID}`;

const answering = (status: number, body?: unknown) =>
  vi.fn<(url: string, init: RequestInit) => Promise<Response>>(
    async () => new Response(body === undefined ? null : JSON.stringify(body), { status }),
  );
const options = (fetcher: unknown) => ({
  fetch: fetcher as typeof fetch,
  env: { API_BASE_URL: "http://127.0.0.1:8046" },
});
const error = (code: string, type?: string) => ({
  error: { code, message: "x", request_id: "r", details: type && [{ loc: [], msg: "x", type }] },
});
const view = { waiting: [], more: false, origins: [], changes: [] };

beforeEach(() => void vi.spyOn(console, "error").mockImplementation(() => {}));
afterEach(() => vi.restoreAllMocks());

describe("readProposals", () => {
  it("gives what the API answers", async () => {
    const fetcher = answering(200, view);
    expect(await readProposals("tok", ID, options(fetcher))).toEqual({
      status: "ok",
      proposals: view,
    });
    expect(fetcher.mock.calls[0]![0]).toBe(`${BASE}/proposals`);
  });

  // None of these may read as "nothing is waiting".
  it.each([
    [200, { ...view, waiting: undefined }],
    [200, { ...view, changes: {} }],
    [200, { waiting: [], origins: [], changes: [] }],
    [503, error("database_unavailable")],
  ])("a %i %j is an error", async (status, body) => {
    const result = await readProposals("tok", ID, options(answering(status, body)));
    expect(result).toEqual({ status: "error" });
  });
});

describe("countWaiting", () => {
  it.each([
    [200, { waiting: 3 }, { status: "ok", waiting: 3 }],
    [200, { waiting: "3" }, { status: "error" }],
    [404, error("not_found"), { status: "not_found" }],
  ])("a %i %j is %j", async (status, body, expected) => {
    const fetcher = answering(status, body);
    expect(await countWaiting("tok", ID, options(fetcher))).toEqual(expected);
    expect(fetcher.mock.calls[0]![0]).toBe(`${BASE}/proposals/count`);
  });

  it("does not wait longer than it is told", async () => {
    const never = vi.fn(
      (_url: string, init: RequestInit) =>
        new Promise<Response>((_resolve, reject) => {
          init.signal!.addEventListener("abort", () => reject(init.signal!.reason as Error));
        }),
    );
    const result = await countWaiting("tok", ID, { ...options(never), timeoutMs: 5 });
    expect(result).toEqual({ status: "error" });
  });
});

describe("undoChange", () => {
  it("posts once, with no body, to the change", async () => {
    const fetcher = answering(204);
    expect(await undoChange("tok", ID, CHANGE, options(fetcher))).toEqual({ status: "ok" });
    expect(fetcher).toHaveBeenCalledTimes(1);
    const [url, init] = fetcher.mock.calls[0]!;
    expect([url, init.method, init.body]).toEqual([
      `${BASE}/brain/changes/${CHANGE}/undo`,
      "POST",
      undefined,
    ]);
  });

  it.each([
    [409, error("undo_refused", "already_undone"), { status: "refused", reason: "already_undone" }],
    [409, error("undo_refused", "changed_again"), { status: "refused", reason: "changed_again" }],
    [409, error("undo_refused", "key_taken"), { status: "refused", reason: "key_taken" }],
    [409, error("undo_refused", "list_full"), { status: "refused", reason: "list_full" }],
    // A reason nobody can explain is the general error.
    [409, error("undo_refused", "constructor"), { status: "error" }],
    [403, error("forbidden"), { status: "forbidden" }],
    [404, error("not_found"), { status: "not_found" }],
    [503, error("database_unavailable"), { status: "unavailable" }],
  ])("a %i %j is %j", async (status, body, expected) => {
    expect(await undoChange("tok", ID, CHANGE, options(answering(status, body)))).toEqual(expected);
  });

  it("an id that is not a UUID is not found, without calling out", async () => {
    const fetcher = answering(204);
    expect(await undoChange("tok", ID, "../x", options(fetcher))).toEqual({ status: "not_found" });
    expect(fetcher).not.toHaveBeenCalled();
  });
});

// Criterion 13 and 16.
describe("deciding", () => {
  const SEEN = "2026-12-04T08:00:00.123456+00:00";
  const body = { question: "חניה?", answer: "כן" };
  const sent = (fetcher: ReturnType<typeof answering>) => {
    const [url, init] = fetcher.mock.calls[0]!;
    return [init.method, url.replace(`${BASE}/proposals`, ""), init.body];
  };

  // The API compares the instant to the microsecond, so what was seen goes back letter for letter.
  it("approves once, as it is, with what was seen", async () => {
    const fetcher = answering(204);
    expect(await approveProposal("tok", ID, CHANGE, SEEN, null, [], options(fetcher))).toEqual({
      status: "ok",
    });
    expect(fetcher).toHaveBeenCalledTimes(1);
    const [method, url, posted] = sent(fetcher);
    expect([method, posted]).toEqual(["POST", undefined]);
    expect(url).toBe(`/${CHANGE}/approve?seen_updated_at=2026-12-04T08%3A00%3A00.123456%2B00%3A00`);
  });

  it("approves what was typed, at its kind's own route", async () => {
    const fetcher = answering(204);
    const edited = { kind: "faq", body } as const;
    await approveProposal("tok", ID, CHANGE, "none", edited, [], options(fetcher));
    expect(sent(fetcher)).toEqual([
      "POST",
      `/${CHANGE}/approve/faq?seen_updated_at=none`,
      JSON.stringify(body),
    ]);
  });

  it("rejects", async () => {
    const fetcher = answering(204);
    expect(await rejectProposal("tok", ID, CHANGE, {}, options(fetcher))).toEqual({ status: "ok" });
    expect(sent(fetcher)).toEqual(["POST", `/${CHANGE}/reject`, undefined]);
  });

  // T209: the other suggestions of the set the person was shown go along, as a repeated query.
  it("approves and closes the others of the set it was shown", async () => {
    const fetcher = answering(204);
    const edited = { kind: "faq", body } as const;
    await approveProposal("tok", ID, CHANGE, "none", null, [OTHER, THIRD], options(fetcher));
    await approveProposal("tok", ID, CHANGE, "none", edited, [OTHER], options(fetcher));
    expect(fetcher.mock.calls.map(([url]) => url.replace(`${BASE}/proposals`, ""))).toEqual([
      `/${CHANGE}/approve?seen_updated_at=none&also_close=${OTHER}&also_close=${THIRD}`,
      `/${CHANGE}/approve/faq?seen_updated_at=none&also_close=${OTHER}`,
    ]);
  });

  it("rejects with the others of its set, and with what was seen when the Brain was kept", async () => {
    const fetcher = answering(204);
    await rejectProposal("tok", ID, CHANGE, { alsoClose: [OTHER], seen: SEEN }, options(fetcher));
    expect(sent(fetcher)[1]).toBe(
      `/${CHANGE}/reject?also_close=${OTHER}&seen_updated_at=2026-12-04T08%3A00%3A00.123456%2B00%3A00`,
    );
  });

  it("links to an entry or to another suggestion, with the id in the body", async () => {
    const fetcher = answering(204);
    expect(
      await linkProposal("tok", ID, CHANGE, { entry_id: OTHER }, [], options(fetcher)),
    ).toEqual({ status: "ok" });
    // The rest of a line moves with it.
    await linkProposal("tok", ID, CHANGE, { proposal_id: THIRD }, [OTHER], options(fetcher));
    const calls = fetcher.mock.calls.map(([url, init]) => [url, init.method, init.body]);
    expect(calls).toEqual([
      [`${BASE}/proposals/${CHANGE}/link`, "POST", JSON.stringify({ entry_id: OTHER })],
      [
        `${BASE}/proposals/${CHANGE}/link`,
        "POST",
        JSON.stringify({ proposal_id: THIRD, also_link: [OTHER] }),
      ],
    ]);
  });

  it.each([
    [409, error("proposal_decided", "approved"), { status: "refused", reason: "decided" }],
    [404, error("not_found"), { status: "not_found" }],
    [422, error("validation_error"), { status: "invalid", fields: [] }],
    [403, error("forbidden"), { status: "forbidden" }],
  ])("a link answered %i %j is %j", async (status, answer, expected) => {
    const fetcher = options(answering(status, answer));
    expect(await linkProposal("tok", ID, CHANGE, { entry_id: OTHER }, [], fetcher)).toEqual(
      expected,
    );
  });

  it("a link to an id that is no UUID is not found, without calling out", async () => {
    const fetcher = answering(204);
    const result = await linkProposal(
      "tok",
      ID,
      CHANGE,
      { entry_id: "../x" },
      [],
      options(fetcher),
    );
    expect(result).toEqual({ status: "not_found" });
    expect(fetcher).not.toHaveBeenCalled();
  });

  it.each([
    [409, error("proposal_decided", "rejected"), { status: "refused", reason: "decided" }],
    [409, error("proposal_changed"), { status: "refused", reason: "changed" }],
    [409, error("proposal_incomplete"), { status: "refused", reason: "incomplete" }],
    [409, error("entry_limit_reached"), { status: "limit" }],
    [409, error("undo_refused", "list_full"), { status: "error" }],
    [403, error("forbidden"), { status: "forbidden" }],
    [404, error("not_found"), { status: "not_found" }],
    [503, error("database_unavailable"), { status: "unavailable" }],
  ])("a %i %j is %j", async (status, answer, expected) => {
    const fetcher = options(answering(status, answer));
    expect(await approveProposal("tok", ID, CHANGE, "none", null, [], fetcher)).toEqual(expected);
  });

  it("many: what was approved, and what was not with its reason", async () => {
    const other = { id: ID, reason: "replaces_value" };
    const fetcher = answering(200, { approved: [CHANGE], not_approved: [other] });
    expect(await approveMany("tok", ID, [CHANGE, ID], options(fetcher))).toEqual({
      status: "ok",
      approved: [CHANGE],
      notApproved: [other],
    });
    expect(sent(fetcher)).toEqual([
      "POST",
      "/bulk-approve",
      JSON.stringify({ proposal_ids: [CHANGE, ID] }),
    ]);
  });

  it("many: an answer with no lists is an error, not nothing approved", async () => {
    const result = await approveMany("tok", ID, [CHANGE], options(answering(200, {})));
    expect(result).toEqual({ status: "error" });
  });
});
