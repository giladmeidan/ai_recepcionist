import { describe, expect, it } from "vitest";
import { BRAIN } from "../test-support/brain";
import { proposalId, waiting } from "../test-support/proposals";
import { DESCRIPTION_SOURCE, openSuggestions, type Defaults } from "./receptionist-view";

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

  it("says where it came from: a description by its code, an interview by none", () => {
    const [asked] = openSuggestions([ask()], brain(null), DEFAULTS);
    expect(asked).toMatchObject({ described: false, sourceName: null });
    const [described] = openSuggestions(
      [ask({ source_name: DESCRIPTION_SOURCE })],
      brain(null),
      DEFAULTS,
    );
    expect(described).toMatchObject({ described: true, sourceName: DESCRIPTION_SOURCE });
  });

  it("marks a field that replaces a held value, and the suggestion that has one", () => {
    const [one] = openSuggestions(
      [ask({ suggested: { tone: "חם", greeting: "שלום" } })],
      brain({ ...BRAIN.preferences, tone: "רשמי", greeting: null }),
      DEFAULTS,
    );
    expect(one!.fields.map(({ replaces }) => replaces)).toEqual([true, false]);
    expect(one!.replaces).toBe(true);
    const [fresh] = openSuggestions([ask()], brain(null), DEFAULTS);
    expect(fresh!.replaces).toBe(false);
  });

  it("does not call Hebrew alone a held value: that is what an empty row holds", () => {
    const stored = { ...BRAIN.preferences, tone: null, languages: ["he"] };
    const [one] = openSuggestions([ask()], brain(stored), DEFAULTS);
    const languages = one!.fields.find(({ field }) => field === "languages")!;
    expect(languages).toMatchObject({ current: null, replaces: false });
    expect(one!.replaces).toBe(false);
    // More than Hebrew is held, and replacing it is a replacement.
    const [held] = openSuggestions(
      [ask({ suggested: { languages: ["he", "en"] } })],
      brain({ ...stored, languages: ["he", "fr"] }),
      DEFAULTS,
    );
    expect(held!.fields[0]).toMatchObject({ current: ["he", "fr"], replaces: true });
  });

  it("keeps what the Brain holds, whole, for a part that is approved to go on top of", () => {
    const [one] = openSuggestions([ask()], brain({ ...BRAIN.preferences, tone: "רשמי" }), DEFAULTS);
    expect(one!.stored).toMatchObject({ tone: "רשמי" });
    expect(openSuggestions([ask()], brain(null), DEFAULTS)[0]!.stored).toBeNull();
  });
});
