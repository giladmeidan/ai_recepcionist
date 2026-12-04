// The form of one suggestion. Most are the forms of the details pages, which already hold one entry. Two are parts
// of a set there (a day of the week, one policy), so they have a form of one entry here, of the same fields.
import type { EditedEntry, Waiting } from "../api/proposals";
import type { EntryKey, EntryKind } from "./entries";
import {
  DAY_FIELDS,
  dayValues,
  entryValues,
  formOf,
  timesField,
  typedValues,
  type EntryForm,
  type FormValues,
} from "./details-forms";

export type SuggestionFormName = EntryForm | "day" | "policy";

type SuggestionForm = {
  fields: readonly string[];
  // The whole entry, as its kind's route takes it.
  write: (values: FormValues) => EditedEntry;
  fieldOf?: (path: string, values: FormValues) => string;
};

// The body of a details form, which is the kind's own for a form of one entry.
const bodyOf = (name: EntryForm, values: FormValues) =>
  (formOf(name).write(values, null) as { body: object }).body;
const reuse = (name: EntryForm, kind: EntryKind): SuggestionForm => ({
  fields: formOf(name).fields,
  // The body follows from the form, which TypeScript cannot see through the table.
  write: (values) => ({ kind, body: bodyOf(name, values) }) as EditedEntry,
  fieldOf: formOf(name).fieldOf,
});

export const SUGGESTION_FORMS: Record<SuggestionFormName, SuggestionForm> = {
  contact: reuse("contact", "location"),
  services: reuse("services", "service"),
  staff: reuse("staff", "employee"),
  faqs: reuse("faqs", "faq"),
  dates: reuse("dates", "hours"),
  preferences: reuse("preferences", "preferences"),
  // Which day or topic it is about is not for editing: it is in a hidden field.
  day: {
    fields: ["weekday", ...DAY_FIELDS],
    write: (values) =>
      ({
        kind: "hours",
        body: { ...bodyOf("dates", values), weekday: Number(values.weekday) },
      }) as EditedEntry,
    fieldOf: (path, values) => path || timesField(values),
  },
  policy: {
    fields: ["topic", "statement"],
    write: (values) =>
      ({
        kind: "policy",
        body: { topic: values.topic, statement: values.statement },
      }) as EditedEntry,
  },
};

export const isSuggestionForm = (value: unknown): value is SuggestionFormName =>
  typeof value === "string" && Object.hasOwn(SUGGESTION_FORMS, value);

// Fields that say one thing together, as in what is suggested: a price, and when a day is open.
const TOGETHER: readonly (readonly string[])[] = [
  ["price_kind", "price_amount"],
  DAY_FIELDS.filter((field) => field !== "note"),
];
// The form sends what it started with in this field, as JSON.
export const STARTED = "started";

// What the person changed in a form that was sent: the fields that are not as the form started. The rest is not
// theirs: after a refusal it comes from the entry as it is then, so an old value never goes back in a field that
// nobody touched. A browser sends every line break as CRLF.
export function changedValues(
  form: Pick<SuggestionForm, "fields">,
  formData: FormData,
): FormValues {
  const typed = typedValues(form, formData);
  const started = startedValues(formData.get(STARTED));
  const lines = (value: unknown) => String(value ?? "").replace(/\r\n?/g, "\n");
  const changed = new Set(form.fields.filter((f) => lines(typed[f]) !== lines(started[f])));
  for (const fields of TOGETHER) {
    if (fields.some((field) => changed.has(field))) fields.forEach((field) => changed.add(field));
  }
  return Object.fromEntries(Object.entries(typed).filter(([field]) => changed.has(field)));
}

function startedValues(sent: FormDataEntryValue | null): Record<string, unknown> {
  try {
    return (JSON.parse(String(sent)) ?? {}) as Record<string, unknown>;
  } catch {
    return {};
  }
}

const FORM_OF: Record<Exclude<EntryKind, "hours">, SuggestionFormName> = {
  location: "contact",
  service: "services",
  employee: "staff",
  faq: "faqs",
  policy: "policy",
  preferences: "preferences",
};

export const formOfSuggestion = (one: Waiting): SuggestionFormName =>
  one.kind === "hours" ? (one.suggested.on_date != null ? "dates" : "day") : FORM_OF[one.kind];

const KEYS: readonly string[] = [
  "name",
  "question",
  "topic",
  "weekday",
  "on_date",
] satisfies (keyof EntryKey)[];

// The entry the form starts with: what approving it would make, or, when that is not a whole entry, what it
// states over the entry as it is. As an approval, this never takes the name from the suggestion.
export function suggestedEntry({ before, after, suggested }: Waiting): Record<string, unknown> {
  if (after !== null) return after;
  if (before === null) return suggested;
  const stated = Object.entries(suggested).filter(([field]) => !KEYS.includes(field));
  return { ...before, ...Object.fromEntries(stated) };
}

export function suggestionValues(one: Waiting): FormValues {
  const name = formOfSuggestion(one);
  const entry = suggestedEntry(one);
  if (name === "policy") {
    return { topic: String(entry.topic ?? ""), statement: String(entry.statement ?? "") };
  }
  if (name === "day") {
    const day = entry as NonNullable<Parameters<typeof dayValues>[0]>;
    return { weekday: String(entry.weekday ?? ""), ...dayValues(day) };
  }
  return entryValues(name, entry);
}
