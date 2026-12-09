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

// What the API writes in `source_name` of a suggestion the setup agent made from the owner's description (T227), where an
// interview's has none. The screen says "from your description" for it, wherever a source is named.
export const DESCRIPTION_SOURCE = "owner_description";

// What the API writes in `source_place` of such a suggestion for the fields the agent GUESSED, with no words of the
// owner's to back them: "inferred:" and their names, comma apart. Those rows say so (T227 review U3), and never "from
// your description".
export const INFERRED_PLACE = "inferred:";
const guessedOf = (place: string | null): readonly string[] =>
  place !== null && place.startsWith(INFERRED_PLACE)
    ? place.slice(INFERRED_PLACE.length).split(",")
    : [];

// A text, or the language codes.
export type FieldValue = string | string[];
export type SuggestedField = {
  field: PreferenceField;
  // What the Brain holds now; null is "not filled in". Hebrew alone is what an empty row holds, so it is not "held".
  current: FieldValue | null;
  suggested: FieldValue;
  // The suggested text is the fixed one ("הצעה רגילה"), not from the owner's words.
  isDefault: boolean;
  // The agent guessed it: none of the owner's words stand behind it (`INFERRED_PLACE`).
  guessed: boolean;
  // Approving it replaces a value the Brain holds (a description asked for it): never part of "approve all".
  replaces: boolean;
};

export type OpenSuggestion = {
  id: string;
  // What an approval says it was shown.
  seen: string;
  // The other suggestions of the same fact: they close with this one.
  also: string[];
  // The owner's words, once for the whole suggestion.
  quote: string | null;
  // It came from the description the owner wrote (`DESCRIPTION_SOURCE`), not from the interview.
  described: boolean;
  // The row's `source_name`, as the API gave it: what `SourceName` words.
  sourceName: string | null;
  fields: SuggestedField[];
  // What the Brain holds now, whole: a part of the suggestion that is approved goes on top of it.
  stored: Record<string, unknown> | null;
  // At least one field replaces a held value: "approve all" is not offered.
  replaces: boolean;
  // It says something different from another suggestion: that is settled on the Business Brain's card, not here.
  settle: boolean;
  // Approving it as it is makes a whole entry; otherwise only "edit and approve" does.
  whole: boolean;
};

const HEBREW_ONLY = ["he"];

const valueOf = (value: unknown): FieldValue | null => {
  if (typeof value === "string") return value.trim() === "" ? null : value;
  if (Array.isArray(value)) {
    const codes = value.filter((code): code is string => typeof code === "string");
    return codes.length > 0 ? codes : null;
  }
  return null;
};

const sameCodes = (a: FieldValue | null, b: readonly string[]) =>
  Array.isArray(a) && a.length === b.length && a.every((code, i) => code === b[i]);

export function openSuggestions(
  waiting: readonly Waiting[],
  brain: Brain,
  defaults: Defaults | null,
): OpenSuggestion[] {
  const row = brain.preferences as Record<string, unknown> | null;
  const stored = row ?? {};
  const mine = waiting.filter(({ kind }) => kind === "preferences");
  return linesOf(mine)
    .map((line) => {
      const [one, ...also] = line as [Waiting, ...Waiting[]];
      const guessed = guessedOf(one.source_place);
      const fields = PREFERENCE_FIELDS.flatMap((field): SuggestedField[] => {
        const suggested = valueOf(one.suggested[field]);
        if (suggested === null) return [];
        let current = valueOf(stored[field]);
        if (field === "languages" && sameCodes(current, HEBREW_ONLY)) current = null;
        return [
          {
            field,
            current,
            suggested,
            isDefault:
              WITH_DEFAULT.includes(field) &&
              defaults !== null &&
              suggested === defaults[field as keyof Defaults],
            guessed: guessed.includes(field),
            replaces: current !== null,
          },
        ];
      });
      return {
        id: one.id,
        seen: seenOf(one),
        also: also.map(({ id }) => id),
        quote: one.quote,
        described: one.source_name === DESCRIPTION_SOURCE,
        sourceName: one.source_name,
        fields,
        stored: row,
        replaces: fields.some(({ replaces }) => replaces),
        settle: one.disagrees_with.length > 0 || one.blocks.includes("suggestions_differ"),
        whole: one.after !== null && !one.blocks.includes("incomplete"),
      };
    })
    .filter(({ fields }) => fields.length > 0);
}
