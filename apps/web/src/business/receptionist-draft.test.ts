import { describe, expect, it } from "vitest";
import { carriedValues, hasUnsaved, sentLanguages } from "./receptionist-draft";

const FIELDS = ["tone", "greeting", "handoff_rules", "languages"];
const stored = (over: Record<string, string> = {}) => ({
  tone: "",
  greeting: "",
  handoff_rules: "",
  languages: "he",
  ...over,
});

describe("what the form shows when the stored values change", () => {
  it("keeps what the owner typed and takes the new stored value for what they did not touch", () => {
    // An approval wrote the tone and the handoff; the owner had typed a handoff and switched English on.
    const before = stored();
    const typed = stored({ handoff_rules: "תלונות אליי", languages: "he_en" });
    const after = stored({ tone: "חם", handoff_rules: "תלונה או בקשה", languages: "he" });
    expect(carriedValues(typed, before, after, FIELDS)).toEqual({
      tone: "חם",
      greeting: "",
      handoff_rules: "תלונות אליי",
      languages: "he_en",
    });
  });

  it("with nothing typed, shows the stored values as they are now", () => {
    const before = stored({ tone: "חם" });
    const after = stored({ tone: "רשמי", greeting: "שלום" });
    expect(carriedValues(before, before, after, FIELDS)).toEqual(after);
  });

  it("a text typed and then taken back is not an edit", () => {
    const before = stored({ greeting: "שלום" });
    const typed = stored({ greeting: "שלום" });
    expect(carriedValues(typed, before, stored({ greeting: "היי" }), FIELDS).greeting).toBe("היי");
  });

  // Review C1: a refused save must not reach the next one. The 301-character greeting is what the owner typed; the
  // tone and the handoff were never typed, so they come from the Brain that the approval wrote.
  it("after a refused save and an approval, a fixed greeting is saved with the approved tone and handoff", () => {
    const before = stored();
    const long = "ש".repeat(301);
    const typed = stored({ greeting: long });
    const after = stored({ tone: "חם", handoff_rules: "תלונה או בקשה" });
    const shown = carriedValues(typed, before, after, FIELDS);
    expect(shown).toMatchObject({ tone: "חם", handoff_rules: "תלונה או בקשה", greeting: long });
  });
});

describe("what is not saved yet", () => {
  it("is nothing while the form holds the stored values", () => {
    expect(hasUnsaved(stored({ tone: "חם" }), stored({ tone: "חם" }), FIELDS)).toBe(false);
  });

  it("is anything that differs from the stored values, in any field", () => {
    expect(hasUnsaved(stored({ languages: "he_en" }), stored(), FIELDS)).toBe(true);
    expect(hasUnsaved(stored({ handoff_rules: "x" }), stored(), FIELDS)).toBe(true);
  });

  it("does not count a line break the browser wrote as two characters", () => {
    expect(hasUnsaved(stored({ greeting: "א\r\nב" }), stored({ greeting: "א\nב" }), FIELDS)).toBe(
      false,
    );
  });

  it("is nothing again after a save wrote the typed values", () => {
    const typed = stored({ tone: "חם" });
    expect(hasUnsaved(typed, stored(), FIELDS)).toBe(true);
    expect(hasUnsaved(typed, stored({ tone: "חם" }), FIELDS)).toBe(false);
  });
});

describe("the languages a save sends", () => {
  it("is Hebrew alone, or with English added last", () => {
    expect(sentLanguages(["he"], false)).toEqual(["he"]);
    expect(sentLanguages(["he"], true)).toEqual(["he", "en"]);
  });

  // Review Q4: another stored language survives the switch off and on, and Hebrew stays first.
  it("keeps another stored language when English is switched off and on", () => {
    const stored = ["he", "fr", "en"];
    expect(sentLanguages(stored, false)).toEqual(["he", "fr"]);
    expect(sentLanguages(stored, true)).toEqual(["he", "fr", "en"]);
    expect(sentLanguages(["he", "fr"], true)).toEqual(["he", "fr", "en"]);
  });

  it("puts Hebrew first whatever the order that was stored", () => {
    expect(sentLanguages(["fr", "he", "en"], true)).toEqual(["he", "fr", "en"]);
    expect(sentLanguages(["en", "fr"], false)).toEqual(["he", "fr"]);
  });
});
