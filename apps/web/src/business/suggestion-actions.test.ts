import { beforeEach, describe, expect, it, vi } from "vitest";
import { redirectTarget } from "../auth/test-support";
import { ID } from "../test-support/businesses";
import { ME, proposalId, SEEN } from "../test-support/proposals";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../auth/session", async (original) => ({
  ...(await original<typeof import("../auth/session")>()),
  requireUser: session.requireUser,
}));
const api = vi.hoisted(() => ({
  approveProposal: vi.fn(),
  rejectProposal: vi.fn(),
  approveMany: vi.fn(),
  linkProposal: vi.fn(),
}));
vi.mock("../api/proposals", () => api);
const next = vi.hoisted(() => ({ refresh: vi.fn() }));
vi.mock("next/cache", () => next);
const jar = vi.hoisted(() => ({ set: vi.fn() }));
vi.mock("next/headers", () => ({ cookies: async () => jar }));

import { AuthUnavailableError } from "../auth/session";
import { approveEditedAction, decideAction } from "./suggestion-actions";

const ONE = proposalId(1);
const TWO = proposalId(2);
const formData = (fields: Record<string, string>) => {
  const data = new FormData();
  for (const [name, value] of Object.entries({ locale: "en", business: ID, ...fields })) {
    data.set(name, value);
  }
  return data;
};
const where = { group: "prices", previous: TWO };
const decide = (decision: string, fields: Record<string, string> = {}) =>
  decideAction(
    { status: "idle" },
    formData({ decision, proposal: ONE, seen: SEEN, ...where, ...fields }),
  );
// Each argument is a line: the ids of the suggestions that state the same thing, which go together.
const many = (...lines: string[][]) => {
  const data = formData({ decision: "many" });
  for (const line of lines) data.append("line", line.join(","));
  return decideAction({ status: "idle" }, data);
};
const THREE = proposalId(3);
const ENTRY = "66666666-6666-4666-8666-666666666666";
const withAlso = (decision: string, also: string[], fields: Record<string, string> = {}) => {
  const data = formData({ decision, proposal: ONE, seen: SEEN, ...where, ...fields });
  for (const id of also) data.append("also", id);
  return decideAction({ status: "idle" }, data);
};
const details = `/en/businesses/${ID}/details`;

beforeEach(() => {
  vi.resetAllMocks();
  session.requireUser.mockResolvedValue({ claims: { sub: ME }, accessToken: "tok" });
  for (const call of [api.approveProposal, api.rejectProposal]) {
    call.mockResolvedValue({ status: "ok" });
  }
});

describe("decideAction on one", () => {
  it.each([
    ["approve", "approved", api.approveProposal, ["tok", ID, ONE, SEEN, null, []]],
    ["reject", "rejected", api.rejectProposal, ["tok", ID, ONE, { alsoClose: [] }]],
  ])("%s: once, and the page is drawn again", async (decision, status, call, args) => {
    expect(await decide(decision)).toEqual({ status, id: ONE, ...where });
    expect(call.mock.calls).toEqual([args]);
    expect(api.approveProposal.mock.calls.length + api.rejectProposal.mock.calls.length).toBe(1);
    expect(next.refresh).toHaveBeenCalledTimes(1);
  });

  // Criterion 16. The page is drawn again when there is something new to show.
  it.each([
    [{ status: "refused", reason: "changed" }, "changed", 1],
    [{ status: "refused", reason: "incomplete" }, "incomplete", 1],
    [{ status: "duplicate", field: "name" }, "duplicate", 1],
    [{ status: "limit" }, "limit", 1],
    [{ status: "forbidden" }, "forbidden", 1],
    [{ status: "not_found" }, "gone", 1],
    [{ status: "unavailable" }, "unavailable", 0],
    [{ status: "invalid", fields: [] }, "generic", 0],
    [{ status: "error" }, "generic", 0],
  ])("%j is kept, as %s", async (result, problem, refreshes) => {
    api.approveProposal.mockResolvedValue(result);
    expect(await decide("approve")).toEqual({ status: "kept", problem, id: ONE, ...where });
    expect(next.refresh).toHaveBeenCalledTimes(refreshes);
  });

  it("one that somebody else decided is not an error: the page is drawn again without it", async () => {
    api.rejectProposal.mockResolvedValue({ status: "refused", reason: "decided" });
    expect(await decide("reject")).toEqual({ status: "decided", id: ONE, ...where });
    expect(next.refresh).toHaveBeenCalledTimes(1);
  });

  it("an unknown decision, Auth being down and a session that ended decide nothing", async () => {
    expect(await decide("x")).toMatchObject({ status: "kept", problem: "generic" });
    session.requireUser.mockRejectedValueOnce(new AuthUnavailableError("down"));
    expect(await decide("approve")).toMatchObject({ status: "kept", problem: "unavailable" });
    expect(api.approveProposal).not.toHaveBeenCalled();
    api.approveProposal.mockResolvedValue({ status: "unauthenticated" });
    expect(await redirectTarget(() => decide("approve"))).toBe(
      `/en/sign-in?next=${encodeURIComponent(details.slice(3))}`,
    );
  });
});

// T211 (review C6): on the receptionist's settings the sign-in comes back to that screen, not to the Business Brain.
describe("decideAction on the receptionist's settings", () => {
  const settings = `/businesses/${ID}/receptionist`;

  it.each(["approve", "reject"])(
    "a session that ended on %s comes back to the settings after sign-in",
    async (decision) => {
      api.approveProposal.mockResolvedValue({ status: "unauthenticated" });
      api.rejectProposal.mockResolvedValue({ status: "unauthenticated" });
      expect(await redirectTarget(() => decide(decision, { return: "receptionist" }))).toBe(
        `/en/sign-in?next=${encodeURIComponent(settings)}`,
      );
    },
  );

  it("asks for the session at the settings, and at the Business Brain when nothing says otherwise", async () => {
    await decide("reject", { return: "receptionist" });
    expect(session.requireUser).toHaveBeenLastCalledWith("en", settings);
    await decide("reject", { return: "elsewhere" });
    expect(session.requireUser).toHaveBeenLastCalledWith("en", details.slice(3));
  });
});

// T209: the others of a set go along, and the person is told it was settled.
describe("decideAction on a set", () => {
  it("approving with the others of its set closes them in the same call, and says it was settled", async () => {
    expect(await withAlso("approve", [TWO, THREE])).toEqual({
      status: "settled",
      id: ONE,
      ...where,
    });
    expect(api.approveProposal.mock.calls).toEqual([["tok", ID, ONE, SEEN, null, [TWO, THREE]]]);
    expect(next.refresh).toHaveBeenCalledTimes(1);
  });

  it("rejecting a line of duplicates sends the others with it and says rejected", async () => {
    expect(await withAlso("reject", [TWO])).toEqual({ status: "rejected", id: ONE, ...where });
    expect(api.rejectProposal.mock.calls).toEqual([["tok", ID, ONE, { alsoClose: [TWO] }]]);
  });

  it("keeping what the Brain says rejects all of the set, with the entry as it was seen", async () => {
    expect(await withAlso("keep", [TWO])).toEqual({ status: "brainKept", id: ONE, ...where });
    expect(api.rejectProposal.mock.calls).toEqual([
      ["tok", ID, ONE, { alsoClose: [TWO], seen: SEEN }],
    ]);
  });

  it("a set that was changed since it was shown stays as it was, and says so", async () => {
    api.rejectProposal.mockResolvedValue({ status: "refused", reason: "changed" });
    expect(await withAlso("keep", [TWO])).toEqual({
      status: "kept",
      problem: "changed",
      id: ONE,
      ...where,
    });
    expect(next.refresh).toHaveBeenCalledTimes(1);
  });

  it("an id that is no UUID is not sent", async () => {
    expect(await withAlso("approve", ["../x"])).toMatchObject({
      status: "kept",
      problem: "generic",
    });
    expect(api.approveProposal).not.toHaveBeenCalled();
  });
});

describe("decideAction on a near name", () => {
  const link = (fields: Record<string, string>) =>
    decideAction(
      { status: "idle" },
      formData({ decision: "link", proposal: ONE, ...where, ...fields }),
    );
  it("links to an entry or to another suggestion, approves nothing, and draws the page again", async () => {
    api.linkProposal.mockResolvedValue({ status: "ok" });
    expect(await link({ entry: ENTRY })).toEqual({ status: "linkedEntry", id: ONE, ...where });
    expect(await link({ suggestion: TWO })).toEqual({
      status: "linkedSuggestion",
      id: ONE,
      ...where,
    });
    expect(api.linkProposal.mock.calls).toEqual([
      ["tok", ID, ONE, { entry_id: ENTRY }, []],
      ["tok", ID, ONE, { proposal_id: TWO }, []],
    ]);
    expect(api.approveProposal).not.toHaveBeenCalled();
    expect(next.refresh).toHaveBeenCalledTimes(2);
  });

  it("the rest of the line it answered for is linked with it", async () => {
    api.linkProposal.mockResolvedValue({ status: "ok" });
    const form = formData({ decision: "link", proposal: ONE, ...where, entry: ENTRY });
    form.append("also", THREE);
    await decideAction({ status: "idle" }, form);
    expect(api.linkProposal.mock.calls).toEqual([["tok", ID, ONE, { entry_id: ENTRY }, [THREE]]]);
  });

  it("with neither, or both, nothing is sent", async () => {
    expect(await link({})).toMatchObject({ status: "kept", problem: "generic" });
    expect(await link({ entry: ENTRY, suggestion: TWO })).toMatchObject({ problem: "generic" });
    expect(api.linkProposal).not.toHaveBeenCalled();
  });

  it.each([
    [{ status: "refused", reason: "decided" }, "decided"],
    [{ status: "not_found" }, "kept"],
    [{ status: "forbidden" }, "kept"],
  ])("%j", async (result, status) => {
    api.linkProposal.mockResolvedValue(result);
    expect(await link({ entry: ENTRY })).toMatchObject({ status });
  });
});

describe("decideAction on many", () => {
  it("sends what was chosen in one call, and says what stayed", async () => {
    const notApproved = [{ id: TWO, reason: "replaces_value" }];
    api.approveMany.mockResolvedValue({ status: "ok", approved: [ONE], notApproved });
    expect(await many([ONE], [TWO])).toEqual({ status: "many", approved: 1, notApproved });
    expect(api.approveMany.mock.calls).toEqual([["tok", ID, [ONE, TWO]]]);
    expect(next.refresh).toHaveBeenCalledTimes(1);
  });

  // T209: bulk does not expand duplicates, so the screen sends every id of a line. A line counts once, by its lead.
  it("a line of duplicates goes with all its ids and counts once, approved or not", async () => {
    const notApproved = [
      { id: THREE, reason: "similar_name" },
      { id: proposalId(4), reason: "similar_name" },
    ];
    api.approveMany.mockResolvedValue({ status: "ok", approved: [ONE, TWO], notApproved });
    const four = proposalId(4);
    expect(await many([ONE, TWO], [THREE, four])).toEqual({
      status: "many",
      approved: 1,
      notApproved: [notApproved[0]],
    });
    expect(api.approveMany.mock.calls).toEqual([["tok", ID, [ONE, TWO, THREE, four]]]);
  });

  it("a line with one approved and one not is approved", async () => {
    const notApproved = [{ id: TWO, reason: "decided" }];
    api.approveMany.mockResolvedValue({ status: "ok", approved: [ONE], notApproved });
    expect(await many([ONE, TWO])).toEqual({ status: "many", approved: 1, notApproved: [] });
  });

  it.each([
    [{ status: "unavailable" }, "unavailable", 0],
    [{ status: "forbidden" }, "forbidden", 1],
    [{ status: "not_found" }, "gone", 1],
  ])("%j: nothing was approved, as %s", async (result, problem, refreshes) => {
    api.approveMany.mockResolvedValue(result);
    expect(await many([ONE])).toEqual({ status: "manyKept", problem });
    expect(next.refresh).toHaveBeenCalledTimes(refreshes);
  });
});

describe("approveEditedAction", () => {
  const typed = { question: "חניה?", answer: "ברחוב" };
  const save = (fields: Record<string, string> = {}) =>
    approveEditedAction(
      { status: "idle" },
      formData({ form: "faqs", proposal: ONE, seen: SEEN, ...typed, ...fields }),
    );

  it("approves what was typed, its own fields only, and ends on the first page, which says so", async () => {
    expect(await redirectTarget(() => save({ source: "owner", id: "x" }))).toBe(details);
    expect(api.approveProposal.mock.calls).toEqual([
      ["tok", ID, ONE, SEEN, { kind: "faq", body: typed }, []],
    ]);
    expect(next.refresh).toHaveBeenCalledTimes(1);
    expect(jar.set.mock.calls).toEqual([
      ["approved-suggestion", "1", expect.objectContaining({ path: details })],
    ]);
  });

  // T211: the preferences have a screen of their own, which the approval of one returns to.
  it("ends on the receptionist's settings after the preferences, which say so", async () => {
    const stored = { greeting: "שלום", tone: "חם", reply_length: "short", languages: "he_en" };
    const to = `/en/businesses/${ID}/receptionist`;
    const preferences = formData({ form: "preferences", proposal: ONE, seen: SEEN, ...stored });
    expect(await redirectTarget(() => approveEditedAction({ status: "idle" }, preferences))).toBe(
      to,
    );
    expect(jar.set.mock.calls).toEqual([
      ["approved-suggestion", "1", expect.objectContaining({ path: to })],
    ]);
  });

  it.each([
    [{ status: "refused", reason: "changed" }, "changed", 1],
    [{ status: "limit" }, "limit", 0],
    [{ status: "forbidden" }, "forbidden", 0],
    [{ status: "not_found" }, "gone", 0],
    [{ status: "unavailable" }, "unavailable", 0],
    [{ status: "invalid", fields: ["weekday"] }, "generic", 0],
  ])("%j is %s, with everything that was typed", async (result, problem, refreshes) => {
    api.approveProposal.mockResolvedValue(result);
    expect(await save()).toEqual({ status: "refused", changed: typed, fields: {}, problem });
    expect(next.refresh).toHaveBeenCalledTimes(refreshes);
  });

  it.each([
    ["services", { name: " " }, { status: "invalid", fields: ["name"] }, { name: "required" }],
    ["services", {}, { status: "duplicate", field: "name" }, { name: "nameTaken" }],
    [
      "policy",
      { topic: "pets" },
      { status: "invalid", fields: ["statement"] },
      { statement: "required" },
    ],
    ["day", { state: "open" }, { status: "invalid", fields: [""] }, { opens_at: "timesMissing" }],
    [
      "day",
      { state: "open", opens_at: "09:00", closes_at: "08:00" },
      { status: "invalid", fields: ["closes_at"] },
      { closes_at: "times" },
    ],
  ])("%s %j, %j: said at the field", async (form, values, result, fields) => {
    api.approveProposal.mockResolvedValue(result);
    expect(await save({ form, ...values })).toMatchObject({
      problem: null,
      changed: values,
      fields,
    });
  });

  it("one that was decided meanwhile: the page is drawn again and says so", async () => {
    api.approveProposal.mockResolvedValue({ status: "refused", reason: "decided" });
    expect(await save()).toEqual({ status: "decided" });
    expect(next.refresh).toHaveBeenCalledTimes(1);
  });

  it("a forged form or id sends nothing, and a session that ended comes back to the page", async () => {
    expect(await save({ form: "week" })).toMatchObject({ problem: "generic" });
    expect(await save({ proposal: "../x" })).toMatchObject({ problem: "generic", changed: typed });
    expect(api.approveProposal).not.toHaveBeenCalled();
    api.approveProposal.mockResolvedValue({ status: "unauthenticated" });
    expect(await redirectTarget(() => save())).toBe(
      `/en/sign-in?next=${encodeURIComponent(`${details.slice(3)}/suggestions/${ONE}`)}`,
    );
  });
});
