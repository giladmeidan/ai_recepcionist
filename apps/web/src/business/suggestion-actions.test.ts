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
const many = (...ids: string[]) => {
  const data = formData({ decision: "many" });
  for (const id of ids) data.append("proposal", id);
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
    ["approve", "approved", api.approveProposal, ["tok", ID, ONE, SEEN]],
    ["reject", "rejected", api.rejectProposal, ["tok", ID, ONE]],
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

describe("decideAction on many", () => {
  it("sends what was chosen in one call, and says what stayed", async () => {
    const notApproved = [{ id: TWO, reason: "replaces_value" }];
    api.approveMany.mockResolvedValue({ status: "ok", approved: [ONE], notApproved });
    expect(await many(ONE, TWO)).toEqual({ status: "many", approved: 1, notApproved });
    expect(api.approveMany.mock.calls).toEqual([["tok", ID, [ONE, TWO]]]);
    expect(next.refresh).toHaveBeenCalledTimes(1);
  });

  it.each([
    [{ status: "unavailable" }, "unavailable", 0],
    [{ status: "forbidden" }, "forbidden", 1],
    [{ status: "not_found" }, "gone", 1],
  ])("%j: nothing was approved, as %s", async (result, problem, refreshes) => {
    api.approveMany.mockResolvedValue(result);
    expect(await many(ONE)).toEqual({ status: "manyKept", problem });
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
      ["tok", ID, ONE, SEEN, { kind: "faq", body: typed }],
    ]);
    expect(next.refresh).toHaveBeenCalledTimes(1);
    expect(jar.set.mock.calls).toEqual([
      ["approved-suggestion", "1", expect.objectContaining({ path: details })],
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
