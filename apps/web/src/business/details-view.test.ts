import { describe, expect, it } from "vitest";
import { BRAIN } from "../test-support/brain";
import { proposalId, replaced, waiting } from "../test-support/proposals";
import { conflictCount, factCount, searchText, viewOf, waitingSections } from "./details-view";

// T213: which tab and which section of the facts the address asks for, and the numbers of the stats row.
describe("viewOf", () => {
  it("nothing asked: the suggestions, and the contact for when the facts are opened", () => {
    expect(viewOf({})).toEqual({ view: "suggestions", section: "contact" });
  });

  it.each([
    [
      { view: "facts", section: "hours" },
      { view: "facts", section: "hours" },
    ],
    [{ view: "changes" }, { view: "changes", section: "contact" }],
    [
      { view: "facts", section: "nope" },
      { view: "facts", section: "contact" },
    ],
    [{ view: "FACTS" }, { view: "suggestions", section: "contact" }],
    [
      { view: ["facts", "changes"], section: ["staff"] },
      { view: "suggestions", section: "contact" },
    ],
    [
      { view: "__proto__", section: "constructor" },
      { view: "suggestions", section: "contact" },
    ],
  ])("%j is %j", (params, expected) => {
    expect(viewOf(params)).toEqual(expected);
  });
});

describe("the numbers", () => {
  it("facts: every row of the Brain, the contact and the style one each; a style saved empty is none", () => {
    // 1 contact, 3 days, 1 service, 1 person, 2 policies, 1 question, 1 style.
    expect(factCount(BRAIN)).toBe(10);
    const empty = {
      ...BRAIN,
      preferences: {
        ...BRAIN.preferences!,
        tone: null,
        reply_length: null,
        languages: ["he"],
        greeting: null,
        topics_to_avoid: null,
        handoff_rules: null,
      },
    };
    expect(factCount(empty)).toBe(9);
  });

  it("conflicts: the cards: sets that differ, and one that replaces what the Brain says; not the suggestions in them", () => {
    const differ = (n: number, other: number) =>
      waiting({ id: proposalId(n), disagrees_with: [proposalId(other)] });
    expect(conflictCount([waiting()])).toBe(0);
    expect(
      conflictCount([
        differ(1, 2),
        differ(2, 1),
        differ(3, 4),
        differ(4, 3),
        waiting({ id: proposalId(5) }),
      ]),
    ).toBe(2);
    expect(conflictCount([replaced(), waiting({ id: proposalId(5) })])).toBe(1);
    // The same fact twice is one line, not a set that differs.
    const same = (n: number, other: number) =>
      waiting({ id: proposalId(n), same_as: [proposalId(other)] });
    expect(conflictCount([same(1, 2), same(2, 1)])).toBe(0);
  });

  it("the sections that have a suggestion waiting", () => {
    const policy = waiting({ kind: "policy", suggested: { topic: "pets", statement: "כן" } });
    expect([...waitingSections([waiting(), policy])].sort()).toEqual(["policies", "services"]);
  });
});

describe("searchText", () => {
  it("is the name, the section and every value, in lower case", () => {
    const text = searchText("Haircut", "שירותים", {
      name: "Haircut",
      price_amount: "180.50",
      note: null,
    });
    expect(text).toContain("haircut");
    expect(text).toContain("שירותים");
    expect(text).toContain("180.50");
    expect(text).not.toContain("null");
  });
});
