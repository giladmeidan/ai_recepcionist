import { describe, expect, it } from "vitest";
import { choicesChanged, startingChoices } from "./receptionist-choices";
import type { SuggestedField } from "./receptionist-view";

const field = (name: SuggestedField["field"], replaces = false): SuggestedField => ({
  field: name,
  current: replaces ? "רשמי" : null,
  suggested: "חם",
  isDefault: false,
  guessed: false,
  replaces,
});
const FIELDS = [field("tone", true), field("reply_length"), field("handoff_rules")];

describe("the choices of a suggestion", () => {
  it("starts every field approved, and a field that replaces a held value with no choice", () => {
    expect(startingChoices(FIELDS)).toEqual({
      tone: "",
      reply_length: "approve",
      handoff_rules: "approve",
    });
  });

  it("is unchanged until a choice differs from where it started", () => {
    expect(choicesChanged(FIELDS, startingChoices(FIELDS))).toBe(false);
    expect(choicesChanged(FIELDS, { ...startingChoices(FIELDS), handoff_rules: "reject" })).toBe(
      true,
    );
    expect(choicesChanged(FIELDS, { ...startingChoices(FIELDS), reply_length: "edit" })).toBe(true);
    // Choosing again what was already chosen changes nothing.
    expect(choicesChanged(FIELDS, { ...startingChoices(FIELDS), reply_length: "approve" })).toBe(
      false,
    );
  });
});
