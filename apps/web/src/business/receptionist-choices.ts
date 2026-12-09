// What the owner chose for each field of an open suggestion, before "שמירת ההחלטות" (T227). Pure: the screen holds the
// state, this says what it means.
import type { SuggestedField } from "./receptionist-view";

export type Choice = "approve" | "edit" | "reject" | "";

// Every field starts approved, except one that would replace a value the Brain holds: that starts with no choice, so it
// is never approved by default.
export function startingChoices(fields: readonly SuggestedField[]): Record<string, Choice> {
  return Object.fromEntries(fields.map((row) => [row.field, row.replaces ? "" : "approve"]));
}

// A choice differs from where it started. "אישור הכול" then must not be offered: it would approve the whole
// suggestion whatever the screen shows, and override the choice the owner made.
export function choicesChanged(
  fields: readonly SuggestedField[],
  choices: Readonly<Record<string, Choice>>,
): boolean {
  const start = startingChoices(fields);
  return fields.some(({ field }) => (choices[field] ?? "") !== start[field]);
}
