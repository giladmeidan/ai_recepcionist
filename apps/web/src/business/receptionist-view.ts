// What the receptionist's settings screen shows of the suggestions that wait (T211). Nothing here decides anything:
// what may be approved, and with what, is the API's answer (`blocks`, `same_as`, `disagrees_with`).
import type { Brain } from "../api/brain";
import type { PreferenceDefaults } from "../api/preferences";
import type { Waiting } from "../api/proposals";
import { linesOf, seenOf } from "./suggestions";

// The six fields, in the order of the screen.
export const PREFERENCE_FIELDS = [
  "tone",
  "reply_length",
  "greeting",
  "languages",
  "topics_to_avoid",
  "handoff_rules",
] as const;
export type PreferenceField = (typeof PREFERENCE_FIELDS)[number];

// The two fixed texts the setup agent gives a field the owner said nothing about (the API's, read once).
export type Defaults = PreferenceDefaults;
const WITH_DEFAULT: readonly PreferenceField[] = ["handoff_rules", "topics_to_avoid"];

// A text, or the language codes.
export type FieldValue = string | string[];
export type SuggestedField = {
  field: PreferenceField;
  // What the Brain holds now; null is "not filled in".
  current: FieldValue | null;
  suggested: FieldValue;
  // The suggested text is the fixed one ("הצעה רגילה"), not from the interview.
  isDefault: boolean;
};

export type OpenSuggestion = {
  id: string;
  // What an approval says it was shown.
  seen: string;
  // The other suggestions of the same fact: they close with this one.
  also: string[];
  // The owner's words, once for the whole suggestion.
  quote: string | null;
  fields: SuggestedField[];
  // It says something different from another suggestion: that is settled on the Business Brain's card, not here.
  settle: boolean;
  // Approving it as it is makes a whole entry; otherwise only "edit and approve" does.
  whole: boolean;
};

const valueOf = (value: unknown): FieldValue | null => {
  if (typeof value === "string") return value.trim() === "" ? null : value;
  if (Array.isArray(value)) {
    const codes = value.filter((code): code is string => typeof code === "string");
    return codes.length > 0 ? codes : null;
  }
  return null;
};

export function openSuggestions(
  waiting: readonly Waiting[],
  brain: Brain,
  defaults: Defaults | null,
): OpenSuggestion[] {
  const stored = (brain.preferences ?? {}) as Record<string, unknown>;
  const mine = waiting.filter(({ kind }) => kind === "preferences");
  return linesOf(mine)
    .map((line) => {
      const [one, ...also] = line as [Waiting, ...Waiting[]];
      const fields = PREFERENCE_FIELDS.flatMap((field): SuggestedField[] => {
        const suggested = valueOf(one.suggested[field]);
        if (suggested === null) return [];
        return [
          {
            field,
            current: valueOf(stored[field]),
            suggested,
            isDefault:
              WITH_DEFAULT.includes(field) &&
              defaults !== null &&
              suggested === defaults[field as keyof Defaults],
          },
        ];
      });
      return {
        id: one.id,
        seen: seenOf(one),
        also: also.map(({ id }) => id),
        quote: one.quote,
        fields,
        settle: one.disagrees_with.length > 0 || one.blocks.includes("suggestions_differ"),
        whole: one.after !== null && !one.blocks.includes("incomplete"),
      };
    })
    .filter(({ fields }) => fields.length > 0);
}
