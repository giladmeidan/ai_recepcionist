import type { FormValues } from "./details-forms";

// The receptionist's settings are one form with one Save (T211): the Brain's PUT replaces the whole row. What the
// owner has typed and not saved is therefore never lost to a change of what is stored, which an approved suggestion
// is, and the form says that something is not saved. The functions here are the rules; `use-unsaved.ts` wires them.

// A browser writes a line break of a text area as two characters when it sends the form.
const plain = (value: string | undefined) => (value ?? "").replace(/\r\n/g, "\n");

// What the form shows after the stored values changed from `before` to `after`: a field the owner edited (it differs
// from `before`) keeps what they typed, and a field they did not touch takes the new stored value. A refused save
// has no say: the fields it held were typed too, and any other is what is stored.
export function carriedValues(
  typed: FormValues,
  before: FormValues,
  after: FormValues,
  fields: readonly string[],
): FormValues {
  return Object.fromEntries(
    fields.map((field) => [
      field,
      plain(typed[field]) !== plain(before[field]) ? (typed[field] ?? "") : (after[field] ?? ""),
    ]),
  );
}

// The form differs from what is stored: a change that is not saved.
export function hasUnsaved(
  typed: FormValues,
  stored: FormValues,
  fields: readonly string[],
): boolean {
  return fields.some((field) => plain(typed[field]) !== plain(stored[field]));
}

// Hebrew always and first; what was stored stays where it was; English is there when it is on, and added last when it
// was not stored (T102 decision 8).
export function sentLanguages(stored: readonly string[], english: boolean): string[] {
  return [
    "he",
    ...stored.filter((code) => code !== "he" && (code !== "en" || english)),
    ...(english && !stored.includes("en") ? ["en"] : []),
  ];
}
