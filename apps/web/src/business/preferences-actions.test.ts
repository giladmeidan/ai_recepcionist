import { beforeEach, describe, expect, it, vi } from "vitest";
import { redirectTarget } from "../auth/test-support";
import { ID } from "../test-support/businesses";
import { ME } from "../test-support/proposals";

const session = vi.hoisted(() => ({ requireUser: vi.fn() }));
vi.mock("../auth/session", async (original) => ({
  ...(await original<typeof import("../auth/session")>()),
  requireUser: session.requireUser,
}));
const api = vi.hoisted(() => ({ suggestPreferences: vi.fn() }));
vi.mock("../api/preferences", () => api);
const proposals = vi.hoisted(() => ({ approveProposal: vi.fn(), rejectProposal: vi.fn() }));
vi.mock("../api/proposals", () => proposals);
const next = vi.hoisted(() => ({ refresh: vi.fn() }));
vi.mock("next/cache", () => next);

import { AuthUnavailableError } from "../auth/session";
import { decideFieldsAction, suggestPreferencesAction } from "./preferences-actions";

const data = (fields: Record<string, string> = {}) => {
  const form = new FormData();
  for (const [name, value] of Object.entries({ locale: "en", business: ID, ...fields })) {
    form.set(name, value);
  }
  return form;
};
const press = (fields?: Record<string, string>) =>
  suggestPreferencesAction({ status: "idle" }, data(fields));

beforeEach(() => {
  vi.resetAllMocks();
  session.requireUser.mockResolvedValue({ claims: { sub: ME }, accessToken: "tok" });
});

describe("suggestPreferencesAction", () => {
  it("asks for the signed-in owner's business and draws the page again with what was made", async () => {
    const suggestion = { reason: "suggested", suggestion_id: ID, fields: ["tone"], defaults: [] };
    api.suggestPreferences.mockResolvedValue({ status: "ok", suggestion });
    expect(await press()).toEqual({ status: "done", reason: "suggested" });
    expect(api.suggestPreferences.mock.calls[0]!.slice(0, 2)).toEqual(["tok", ID]);
    expect(next.refresh).toHaveBeenCalledTimes(1);
  });

  it.each(["no_interview", "all_set", "nothing_to_suggest"])(
    "says %s, the reason the agent had nothing to suggest",
    async (reason) => {
      api.suggestPreferences.mockResolvedValue({
        status: "ok",
        suggestion: { reason, suggestion_id: null, fields: [], defaults: [] },
      });
      expect(await press()).toEqual({ status: "done", reason });
    },
  );

  it.each([
    [{ status: "model", code: "model_failed" }, "model_failed"],
    [{ status: "model", code: "model_unavailable" }, "model_unavailable"],
    [{ status: "busy" }, "busy"],
    [{ status: "forbidden" }, "forbidden"],
    [{ status: "invalid", fields: [] }, "invalid"],
    [{ status: "not_found" }, "gone"],
    [{ status: "unavailable" }, "unavailable"],
    [{ status: "error" }, "generic"],
  ])("%j is the problem %s, and draws nothing again", async (answer, problem) => {
    api.suggestPreferences.mockResolvedValue(answer);
    expect(await press()).toEqual({ status: "failed", problem });
    expect(next.refresh).not.toHaveBeenCalled();
  });

  it("asks with the description, trimmed, and says what came of it", async () => {
    api.suggestPreferences.mockResolvedValue({
      status: "ok",
      suggestion: { reason: "suggested", suggestion_id: ID, fields: ["tone"], defaults: [] },
    });
    expect(await press({ description: "  מזכירה נעימה  " })).toEqual({
      status: "done",
      reason: "suggested",
    });
    expect(api.suggestPreferences.mock.calls[0]!.slice(0, 3)).toEqual(["tok", ID, "מזכירה נעימה"]);
  });

  it("asks the interview when the form has no description at all", async () => {
    api.suggestPreferences.mockResolvedValue({
      status: "ok",
      suggestion: { reason: "all_set", suggestion_id: null, fields: [], defaults: [] },
    });
    await press();
    expect(api.suggestPreferences.mock.calls[0]![2]).toBeNull();
  });

  it.each([
    ["", "descriptionEmpty"],
    ["   ", "descriptionEmpty"],
    ["א", "descriptionEmpty"],
    ["א".repeat(2001), "descriptionLong"],
  ])(
    "says %j is a description that is not asked with (%s): the model is not called",
    async (text, problem) => {
      expect(await press({ description: text })).toEqual({ status: "failed", problem });
      expect(api.suggestPreferences).not.toHaveBeenCalled();
      expect(next.refresh).not.toHaveBeenCalled();
    },
  );

  it("takes 2,000 characters, counted as the API counts them", async () => {
    api.suggestPreferences.mockResolvedValue({ status: "error" });
    expect(await press({ description: "😀".repeat(2000) })).toEqual({
      status: "failed",
      problem: "generic",
    });
    expect(api.suggestPreferences).toHaveBeenCalledTimes(1);
  });

  it("sends a signed-out person to sign in and back to this screen", async () => {
    api.suggestPreferences.mockResolvedValue({ status: "unauthenticated" });
    expect(await redirectTarget(() => press())).toContain(
      encodeURIComponent(`/businesses/${ID}/receptionist`),
    );
  });

  it("asks nothing when auth is down or the business is not an id", async () => {
    session.requireUser.mockRejectedValue(new AuthUnavailableError());
    expect(await press()).toEqual({ status: "failed", problem: "unavailable" });
    expect(await press({ business: "x" })).toEqual({ status: "failed", problem: "generic" });
    expect(api.suggestPreferences).not.toHaveBeenCalled();
  });
});

// The per-field decisions on one suggestion (T227): each field is approved, edited or rejected on the screen and the
// choices are committed together through the routes of T201.
describe("decideFieldsAction", () => {
  const PROPOSAL = "55555555-5555-4555-8555-555555555551";
  const OTHER = "55555555-5555-4555-8555-555555555552";
  const SUGGESTED = {
    tone: "נעימה ומקצועית",
    reply_length: "short",
    handoff_rules: "כשלקוח מתלונן",
  };
  const decision = (
    choices: Record<string, string>,
    more: Record<string, string> = {},
    stored: object | null = null,
    whole = "1",
  ) => {
    const form = data({ proposal: PROPOSAL, seen: "none", whole, decision: "save", ...more });
    for (const field of Object.keys(SUGGESTED)) form.append("field", field);
    for (const [field, value] of Object.entries(SUGGESTED)) {
      form.set(`value.${field}`, JSON.stringify(value));
    }
    for (const [field, choice] of Object.entries(choices)) form.set(`choice.${field}`, choice);
    form.set("stored", JSON.stringify(stored));
    return form;
  };
  const commit = (form: FormData) => decideFieldsAction({ status: "idle" }, form);
  const ALL = { tone: "approve", reply_length: "approve", handoff_rules: "approve" };

  beforeEach(() => {
    proposals.approveProposal.mockResolvedValue({ status: "ok" });
    proposals.rejectProposal.mockResolvedValue({ status: "ok" });
  });

  it("approves as it is when every field is approved as suggested: nothing is sent but the approval", async () => {
    expect(await commit(decision(ALL))).toEqual({ status: "approved" });
    expect(proposals.approveProposal).toHaveBeenCalledWith("tok", ID, PROPOSAL, "none", null, []);
    expect(proposals.rejectProposal).not.toHaveBeenCalled();
    expect(next.refresh).toHaveBeenCalledTimes(1);
  });

  it("rejects the suggestion when every field is rejected, and writes nothing else", async () => {
    const all = { tone: "reject", reply_length: "reject", handoff_rules: "reject" };
    expect(await commit(decision(all))).toEqual({ status: "rejected" });
    expect(proposals.rejectProposal).toHaveBeenCalledWith("tok", ID, PROPOSAL, { alsoClose: [] });
    expect(proposals.approveProposal).not.toHaveBeenCalled();
  });

  it("approves with the stored values and the chosen ones: approved as suggested, edited as typed, rejected left alone", async () => {
    const stored = {
      tone: "רשמי",
      reply_length: null,
      greeting: "שלום מהסלון",
      languages: ["he", "fr"],
      topics_to_avoid: "ייעוץ רפואי",
      handoff_rules: null,
    };
    const form = decision(
      { tone: "reject", reply_length: "edit", handoff_rules: "approve" },
      {},
      stored,
    );
    form.set("reply_length", "balanced");
    expect(await commit(form)).toEqual({ status: "partly" });
    const [, , id, seen, edited, also] = proposals.approveProposal.mock.calls[0]!;
    expect([id, seen, also]).toEqual([PROPOSAL, "none", []]);
    expect(edited).toEqual({
      kind: "preferences",
      body: {
        tone: "רשמי", // rejected: what is stored stays
        reply_length: "balanced", // edited
        greeting: "שלום מהסלון", // not in the suggestion: stays
        languages: ["he", "fr"],
        topics_to_avoid: "ייעוץ רפואי",
        handoff_rules: "כשלקוח מתלונן", // approved as suggested
      },
    });
    expect(proposals.rejectProposal).not.toHaveBeenCalled();
  });

  it("edits only from the typed text, trimmed, languages from the switch, and an empty Brain from Hebrew alone", async () => {
    const form = decision({ tone: "edit", reply_length: "approve", handoff_rules: "approve" });
    form.set("tone", "  חם וידידותי  ");
    expect(await commit(form)).toEqual({ status: "approved" });
    const [, , , , edited] = proposals.approveProposal.mock.calls[0]!;
    expect(edited.body).toEqual({
      tone: "חם וידידותי",
      reply_length: "short",
      greeting: null,
      languages: ["he"],
      topics_to_avoid: null,
      handoff_rules: "כשלקוח מתלונן",
    });
  });

  it("reads languages as the codes of the switch, joined with an underscore, for a field it holds", async () => {
    const form = data({ proposal: PROPOSAL, seen: "none", whole: "1", decision: "save" });
    form.append("field", "languages");
    form.append("field", "tone");
    form.set("value.languages", JSON.stringify(["he", "en"]));
    form.set("value.tone", JSON.stringify("חם"));
    form.set("choice.languages", "edit");
    form.set("choice.tone", "reject");
    form.set("languages", "he");
    form.set("stored", JSON.stringify({ languages: ["he", "fr"], tone: "רשמי" }));
    await commit(form);
    const [, , , , edited] = proposals.approveProposal.mock.calls[0]!;
    expect(edited.body).toMatchObject({ languages: ["he"], tone: "רשמי" });
  });

  it("a suggestion that is not whole is approved as a whole entry of its own, not by the plain approval", async () => {
    expect(await commit(decision(ALL, {}, null, ""))).toEqual({ status: "approved" });
    const [, , , , edited] = proposals.approveProposal.mock.calls[0]!;
    expect(edited).toMatchObject({ kind: "preferences" });
  });

  it("the whole approval does not read the choices", async () => {
    const form = decision({ tone: "reject" }, { decision: "all" });
    expect(await commit(form)).toEqual({ status: "approved" });
    expect(proposals.approveProposal).toHaveBeenCalledWith("tok", ID, PROPOSAL, "none", null, []);
  });

  it("closes the others of its set with it", async () => {
    await commit(decision(ALL, { also: OTHER }));
    expect(proposals.approveProposal.mock.calls[0]![5]).toEqual([OTHER]);
  });

  it.each([
    [{ tone: "approve", handoff_rules: "approve" }, "unchosen"],
    [{ tone: "approve", reply_length: "maybe", handoff_rules: "approve" }, "unchosen"],
  ])("asks nothing of the API when a field has no choice: %j (%s)", async (choices, problem) => {
    // It names the fields that have none, and the suggestion, so the screen can mark the rows.
    expect(await commit(decision(choices))).toEqual({
      status: "kept",
      problem,
      fields: ["reply_length"],
      proposal: PROPOSAL,
    });
    expect(proposals.approveProposal).not.toHaveBeenCalled();
    expect(proposals.rejectProposal).not.toHaveBeenCalled();
  });

  it("asks nothing of the API when a field chosen to edit was left empty", async () => {
    const form = decision({ tone: "edit", reply_length: "approve", handoff_rules: "approve" });
    form.set("tone", "   ");
    expect(await commit(form)).toEqual({ status: "kept", problem: "editEmpty" });
    expect(proposals.approveProposal).not.toHaveBeenCalled();
  });

  it("refuses a length that is not one of the three, and a field that is not one of the six", async () => {
    const form = decision({ tone: "approve", reply_length: "edit", handoff_rules: "approve" });
    form.set("reply_length", "huge");
    expect(await commit(form)).toEqual({ status: "kept", problem: "generic" });
    const forged = decision(ALL);
    forged.append("field", "business_id");
    forged.set("choice.business_id", "approve");
    forged.set("value.business_id", JSON.stringify("x"));
    expect(await commit(forged)).toEqual({ status: "kept", problem: "generic" });
    expect(proposals.approveProposal).not.toHaveBeenCalled();
  });

  it.each([
    [{ status: "refused", reason: "decided" }, { status: "decided" }, 1],
    [{ status: "refused", reason: "changed" }, { status: "kept", problem: "changed" }, 1],
    [{ status: "refused", reason: "incomplete" }, { status: "kept", problem: "incomplete" }, 1],
    [{ status: "invalid", fields: [] }, { status: "kept", problem: "invalid" }, 0],
    [{ status: "forbidden" }, { status: "kept", problem: "forbidden" }, 1],
    [{ status: "not_found" }, { status: "kept", problem: "gone" }, 1],
    [{ status: "unavailable" }, { status: "kept", problem: "unavailable" }, 0],
    [{ status: "error" }, { status: "kept", problem: "generic" }, 0],
  ])("says %j as %j, and draws the page again %i time(s)", async (answer, state, redraws) => {
    proposals.approveProposal.mockResolvedValue(answer);
    expect(await commit(decision(ALL))).toEqual(state);
    expect(next.refresh).toHaveBeenCalledTimes(redraws);
  });

  it("sends a signed-out person to sign in and back to this screen", async () => {
    proposals.approveProposal.mockResolvedValue({ status: "unauthenticated" });
    expect(await redirectTarget(() => commit(decision(ALL)))).toContain(
      encodeURIComponent(`/businesses/${ID}/receptionist`),
    );
  });

  it("keeps the choices when auth is down or the business is not an id", async () => {
    session.requireUser.mockRejectedValue(new AuthUnavailableError());
    expect(await commit(decision(ALL))).toEqual({ status: "kept", problem: "unavailable" });
    expect(await commit(decision(ALL, { business: "x" }))).toEqual({
      status: "kept",
      problem: "generic",
    });
    expect(proposals.approveProposal).not.toHaveBeenCalled();
  });
});
