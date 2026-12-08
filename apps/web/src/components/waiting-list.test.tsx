import { describe, expect, it } from "vitest";
import { toneOf } from "./waiting-list";

// T220 C1: what came of a decision looks like what happened. The check mark (success) only when all that was asked
// went through.
describe("the tone of a decision's message", () => {
  const where = { id: "a", group: "prices", previous: "" };
  const left = [{ id: "b", reason: "decided" as const }];
  it.each([
    ["approved", { status: "approved", ...where }, "success"],
    ["rejected", { status: "rejected", ...where }, "info"],
    ["decided", { status: "decided", ...where }, "info"],
    ["settled", { status: "settled", ...where }, "success"],
    ["brainKept", { status: "brainKept", ...where }, "info"],
    ["linked to an entry", { status: "linkedEntry", ...where }, "info"],
    ["linked to a suggestion", { status: "linkedSuggestion", ...where }, "info"],
    ["kept", { status: "kept", problem: "generic", ...where }, "danger"],
    ["manyKept", { status: "manyKept", problem: "unavailable" }, "danger"],
    ["many, all approved", { status: "many", approved: 2, notApproved: [] }, "success"],
    ["many, some approved", { status: "many", approved: 1, notApproved: left }, "warning"],
    ["many, none approved", { status: "many", approved: 0, notApproved: left }, "warning"],
    ["many, nothing at all", { status: "many", approved: 0, notApproved: [] }, "warning"],
  ] as const)("%s → %s", (_name, state, tone) => {
    expect(toneOf(state as Parameters<typeof toneOf>[0])).toBe(tone);
  });
});
