import { describe, expect, it } from "vitest";
import { change } from "../test-support/proposals";
import {
  groupId,
  groupOf,
  hasTypedHandoff,
  hintsOf,
  profileOf,
  savedAfterPublish,
} from "./receptionist-profile";
import { DEFAULTS } from "./receptionist-configuration";

const FULL = {
  tone: "חם וידידותי",
  reply_length: "short",
  greeting: "שלום, כאן המזכירה הדיגיטלית",
  languages: ["he"],
  topics_to_avoid: "ייעוץ רפואי",
  handoff_rules: "תלונות",
};

describe("the profile of the saved settings", () => {
  it("a full row: the tone is the headline, the values are read, nothing is missing", () => {
    expect(profileOf({ ...FULL, languages: ["he", "fr", "en"] })).toEqual({
      tone: "חם וידידותי",
      replyLength: "short",
      english: true,
      others: ["fr"],
      handoffSet: true,
      missing: [],
      empty: false,
    });
  });

  it("no row, or a row of blanks: all but the languages are named, in the screen's order", () => {
    for (const saved of [null, { tone: "  ", greeting: "", languages: [] }]) {
      const profile = profileOf(saved);
      expect(profile.missing).toEqual([
        "tone",
        "reply_length",
        "greeting",
        "topics_to_avoid",
        "handoff_rules",
      ]);
      expect(profile).toMatchObject({ empty: true, tone: null, replyLength: null, english: false });
    }
  });

  it("a partial row names only what is empty, and is not empty", () => {
    const profile = profileOf({ ...FULL, greeting: null, handoff_rules: " " });
    expect(profile.missing).toEqual(["greeting", "handoff_rules"]);
    expect(profile).toMatchObject({ empty: false, handoffSet: false });
    expect(profileOf({ languages: ["he", "en"] }).empty, "English on is something").toBe(false);
  });

  it("a reply length that is not one of the three is not filled in", () => {
    expect(profileOf({ ...FULL, reply_length: "long" }).missing).toEqual(["reply_length"]);
  });

  it("every field belongs to a group, and the group's anchor is the card's id", () => {
    expect(groupOf("tone")).toBe("speech");
    expect(groupOf("greeting")).toBe("greeting");
    expect(groupOf("handoff_rules")).toBe("boundaries");
    expect(groupId("boundaries")).toBe("receptionist-boundaries");
  });
});

describe("the hints that follow from the values", () => {
  const hints = (over: object) => hintsOf({ ...FULL, ...over }).map(({ hint }) => hint);

  it("a full Hebrew-only row has none", () => {
    expect(hints({})).toEqual([]);
  });

  it("English on and a greeting with no Latin letter: an English line is suggested; a Latin letter, English off, or no greeting: not", () => {
    expect(hints({ languages: ["he", "en"] })).toEqual(["englishGreeting"]);
    expect(hints({ languages: ["he", "en"], greeting: "שלום! Hi, I'm the assistant" })).toEqual([]);
    expect(hints({ languages: ["he"] })).toEqual([]);
    expect(hints({ languages: ["he", "en"], greeting: "" })).not.toContain("englishGreeting");
    // A letter of another script is not Latin.
    expect(hints({ languages: ["he", "en"], greeting: "Привет 123" })).toEqual(["englishGreeting"]);
  });

  it("an empty handoff: says when she cannot hand over; a filled one: not", () => {
    expect(hints({ handoff_rules: "" })).toEqual(["handoff"]);
    expect(hints({ handoff_rules: null })).toEqual(["handoff"]);
    expect(hints({ handoff_rules: "תלונות" })).toEqual([]);
  });

  it("an empty greeting: the standard line; a written one: not", () => {
    expect(hints({ greeting: "  " })).toEqual(["greeting"]);
    expect(hints({ greeting: "שלום" })).toEqual([]);
  });

  it("no row: the two that are empty, each with its group", () => {
    expect(hintsOf(null)).toEqual([
      { hint: "handoff", group: "boundaries" },
      { hint: "greeting", group: "greeting" },
    ]);
  });
});

describe("a save after the live version", () => {
  const live = { version: 3, created_at: "2026-12-04T08:00:00Z" };
  const later = (over: object = {}) =>
    change({ kind: "preferences", changed_at: "2026-12-05T08:00:00Z", ...over });

  it("is true for a preferences save later than the version", () => {
    expect(savedAfterPublish([later()], live)).toBe(true);
  });

  it("is false for an earlier one, another kind, none, no live version or no list", () => {
    expect(savedAfterPublish([later({ changed_at: "2026-12-03T08:00:00Z" })], live)).toBe(false);
    expect(savedAfterPublish([later({ kind: "service" })], live)).toBe(false);
    expect(savedAfterPublish([], live)).toBe(false);
    expect(savedAfterPublish([later()], null)).toBe(false);
    expect(savedAfterPublish(null, live)).toBe(false);
  });
});

describe("typed handoff rules count as saying when she hands over (T301, review U5)", () => {
  const noWords = { ...FULL, handoff_rules: "" };
  const typed = { ...DEFAULTS, handoff: true };

  it("counts only a saved configuration with handing over on and a rule that hands over", () => {
    expect(hasTypedHandoff(null)).toBe(false);
    expect(hasTypedHandoff(typed)).toBe(true);
    expect(hasTypedHandoff({ ...typed, handoff: false })).toBe(false);
    expect(
      hasTypedHandoff({
        ...typed,
        handoff_rules: [{ condition: "complaint", action: "take_message" }],
      }),
    ).toBe(false);
    expect(hasTypedHandoff({ ...typed, handoff_rules: [] })).toBe(false);
  });

  it("the profile and the hint follow it, and the words alone still do", () => {
    expect(profileOf(noWords).handoffSet).toBe(false);
    expect(profileOf(noWords, true).handoffSet).toBe(true);
    expect(profileOf(FULL).handoffSet).toBe(true);
    expect(hintsOf(noWords).map(({ hint }) => hint)).toContain("handoff");
    expect(hintsOf(noWords, true).map(({ hint }) => hint)).not.toContain("handoff");
  });
});
