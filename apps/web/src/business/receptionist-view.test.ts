import { describe, expect, it } from "vitest";
import { BRAIN } from "../test-support/brain";
import { proposalId, waiting } from "../test-support/proposals";
import { openSuggestions, type Defaults } from "./receptionist-view";

const DEFAULTS: Defaults = { handoff_rules: "תלונה או בקשה", topics_to_avoid: "רפואה" };
const ask = (over: object = {}) =>
  waiting({
    kind: "preferences",
    source: "interview",
    source_name: null,
    source_place: null,
    source_date: null,
    source_date_kind: null,
    confidence: null,
    before: null,
    after: { greeting: "שלום" },
    quote: "תלונות אליי",
    suggested: {
      tone: "חם",
      handoff_rules: "תלונה או בקשה",
      languages: ["he", "en"],
      reply_length: null,
    },
    ...over,
  });
const brain = (preferences: object | null) => ({ ...BRAIN, preferences }) as never;

describe("openSuggestions", () => {
  it("lists the fields a suggestion states, in the form's order, beside what the Brain holds", () => {
    const [one] = openSuggestions([ask()], brain({ ...BRAIN.preferences, tone: "רשמי" }), DEFAULTS);
    expect(one!.fields.map(({ field }) => field)).toEqual(["tone", "languages", "handoff_rules"]);
    expect(one!.fields[0]).toMatchObject({ current: "רשמי", suggested: "חם", isDefault: false });
    expect(one!.fields[1]).toMatchObject({ suggested: ["he", "en"] });
    expect(one!.quote).toBe("תלונות אליי");
  });

  it("marks a text that is the fixed default, and only for the two fields that have one", () => {
    const [one] = openSuggestions(
      [ask({ suggested: { handoff_rules: DEFAULTS.handoff_rules, tone: DEFAULTS.handoff_rules } })],
      brain(null),
      DEFAULTS,
    );
    expect(one!.fields.map(({ isDefault }) => isDefault)).toEqual([false, true]);
  });

  it("marks nothing when the defaults could not be read", () => {
    const [one] = openSuggestions([ask()], brain(null), null);
    expect(one!.fields.every(({ isDefault }) => !isDefault)).toBe(true);
  });

  it("leaves out what is not a preferences suggestion and a field with no text", () => {
    const service = waiting();
    const empty = ask({ id: proposalId(3), suggested: { tone: "  ", greeting: null } });
    expect(openSuggestions([service, empty], brain(null), DEFAULTS)).toEqual([]);
  });

  it("sends two that disagree to be settled, and does not approve a partial one", () => {
    const a = ask({
      id: proposalId(4),
      disagrees_with: [proposalId(5)],
      blocks: ["suggestions_differ"],
    });
    const b = ask({
      id: proposalId(5),
      disagrees_with: [proposalId(4)],
      blocks: ["suggestions_differ"],
    });
    expect(openSuggestions([a, b], brain(null), DEFAULTS).map(({ settle }) => settle)).toEqual([
      true,
      true,
    ]);
    const partial = ask({ id: proposalId(6), after: null, blocks: ["incomplete"] });
    expect(openSuggestions([partial], brain(null), DEFAULTS)[0]).toMatchObject({
      settle: false,
      whole: false,
    });
  });

  it("shows duplicates once and names the others to close with it", () => {
    const a = ask({ id: proposalId(7), same_as: [proposalId(8)] });
    const b = ask({ id: proposalId(8), same_as: [proposalId(7)] });
    const rows = openSuggestions([a, b], brain(null), DEFAULTS);
    expect(rows).toHaveLength(1);
    expect(rows[0]).toMatchObject({ id: proposalId(7), also: [proposalId(8)] });
  });
});
