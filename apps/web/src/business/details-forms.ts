// The forms of the details pages: which fields each has, what it sends, and which field an error of the API
// belongs to. Nothing here checks a value: the rules are the API's, and what it refuses comes back as paths
// in the body (`saveBrain`). Empty is always sent as `null`, "not known". A value that cannot be what the
// API wants ("two hours" as minutes) goes as it was typed, so the API refuses it and it is not lost.
//
// Every value of a form is text (`FormValues`), so what was typed can come back after a refused save.
import type { components } from "@aibos/api-contracts";
import type { Brain, BrainList, BrainWrite, ListBodies } from "../api/brain";
import {
  configurationBody,
  configurationValues,
  RULES_FIELD,
  SWITCHES,
} from "./receptionist-configuration";
import type { Section } from "./sections";

type Schemas = components["schemas"];
export type FormValues = Record<string, string>;

// The topics of the contract, in the order of the form. `tsc` fails here when the contract gains one,
// and in the form when one has no label.
const TOPICS = {
  cancellation: true,
  late_arrival: true,
  no_show: true,
  deposit: true,
  payment_methods: true,
  children: true,
  walk_ins: true,
  refunds: true,
  sensitivity_test: true,
  gift_vouchers: true,
  product_returns: true,
  pets: true,
} satisfies Record<Schemas["PolicyTopic"], true>;
export const POLICY_TOPICS = Object.keys(TOPICS) as Schemas["PolicyTopic"][];

// 0 is Sunday, as in the API.
export const WEEKDAYS = [0, 1, 2, 3, 4, 5, 6];
// One day's fields. In the week each has the weekday before it: `3.opens_at`.
export const DAY_FIELDS = [
  "state",
  "opens_at",
  "closes_at",
  "break_starts_at",
  "break_ends_at",
  "note",
];
export const dayPrefix = (weekday: number) => `${weekday}.`;

// The text, or null when nothing is left of it but spaces and the invisible marks that come with pasted
// Hebrew (the API strips those, and would then refuse an empty text).
export const known = (value: string | undefined): string | null =>
  value === undefined || value.replace(/\p{Cf}/gu, "").trim() === "" ? null : value;

type Form = {
  section: Section;
  // Set for the entries of a list: added and replaced one by one, and shown in the section's list.
  list?: BrainList;
  fields: readonly string[];
  write: (values: FormValues, entryId: string | null) => BrainWrite;
  // The field an API path belongs to, where it is not the path itself.
  fieldOf?: (path: string, values: FormValues) => string;
};

function entry<L extends BrainList>(
  list: L,
  entryId: string | null,
  body: ListBodies[L],
): BrainWrite {
  // The body's type follows from the list's, which TypeScript cannot see through the union.
  return (
    entryId === null ? { method: "POST", list, body } : { method: "PUT", list, entryId, body }
  ) as BrainWrite;
}

// Times go with an open day only: what was typed before the day was marked closed stays in the form.
function dayBody(values: FormValues, prefix = ""): Schemas["HoursData"] {
  const state = values[`${prefix}state`];
  const time = (name: string) => (state === "open" ? known(values[prefix + name]) : null);
  return {
    is_closed: state === "closed",
    opens_at: time("opens_at"),
    closes_at: time("closes_at"),
    break_starts_at: time("break_starts_at"),
    break_ends_at: time("break_ends_at"),
    note: known(values[`${prefix}note`]),
  };
}

// The rule between a day's times has no field of its own: it is shown at the hour that is missing, or at
// the first one.
export const timesField = (values: FormValues, prefix = "") =>
  known(values[`${prefix}opens_at`]) !== null && known(values[`${prefix}closes_at`]) === null
    ? `${prefix}closes_at`
    : `${prefix}opens_at`;

// The days and the topics that are sent, in order. An index in an error counts these, not the fields.
const sentDays = (values: FormValues) =>
  WEEKDAYS.filter((weekday) => known(values[`${dayPrefix(weekday)}state`]) !== null);
const sentTopics = (values: FormValues) =>
  POLICY_TOPICS.filter((topic) => known(values[topic]) !== null);

export const FORMS = {
  contact: {
    section: "contact",
    fields: ["city", "street", "phone", "email", "website", "arrival_notes"],
    write: (v) => ({
      method: "PUT",
      section: "location",
      body: {
        city: v.city!,
        street: known(v.street),
        phone: known(v.phone),
        email: known(v.email),
        website: known(v.website),
        arrival_notes: known(v.arrival_notes),
      },
    }),
  },
  services: {
    section: "services",
    list: "services",
    fields: ["name", "description", "price_kind", "price_amount", "duration_minutes"],
    write: (v, entryId) => {
      const kind = known(v.price_kind) as Schemas["PriceKind"] | null;
      const minutes = known(v.duration_minutes)?.trim() ?? null;
      return entry("services", entryId, {
        name: v.name!,
        description: known(v.description),
        price_kind: kind,
        price_amount: hasAmount(kind) ? (known(v.price_amount)?.trim() ?? null) : null,
        duration_minutes:
          minutes !== null && /^\d+$/.test(minutes) ? Number(minutes) : (minutes as number | null),
      });
    },
    // The pair of kind and amount: the form sends a kind with no amount only.
    fieldOf: (path) => path || "price_amount",
  },
  staff: {
    section: "staff",
    list: "employees",
    fields: ["name", "role", "specialties", "notes"],
    write: (v, entryId) =>
      entry("employees", entryId, {
        name: v.name!,
        role: known(v.role),
        specialties: known(v.specialties),
        notes: known(v.notes),
      }),
  },
  faqs: {
    section: "faqs",
    list: "faqs",
    fields: ["question", "answer"],
    write: (v, entryId) => entry("faqs", entryId, { question: v.question!, answer: v.answer! }),
  },
  week: {
    section: "hours",
    fields: WEEKDAYS.flatMap((weekday) => DAY_FIELDS.map((name) => dayPrefix(weekday) + name)),
    write: (v) => ({
      method: "PUT",
      section: "weekly-hours",
      body: {
        days: sentDays(v).map((weekday) => ({ weekday, ...dayBody(v, dayPrefix(weekday)) })),
      },
    }),
    fieldOf: (path, v) => {
      const [, index, name] = path.split(".");
      const weekday = sentDays(v)[Number(index)];
      if (weekday === undefined) return "";
      return name ? dayPrefix(weekday) + name : timesField(v, dayPrefix(weekday));
    },
  },
  dates: {
    section: "hours",
    list: "hours",
    fields: ["on_date", ...DAY_FIELDS],
    write: (v, entryId) => entry("hours", entryId, { on_date: known(v.on_date), ...dayBody(v) }),
    fieldOf: (path, v) => path || (known(v.on_date) === null ? "on_date" : timesField(v)),
  },
  policies: {
    section: "policies",
    fields: POLICY_TOPICS,
    write: (v) => ({
      method: "PUT",
      section: "policies",
      body: { policies: sentTopics(v).map((topic) => ({ topic, statement: v[topic]! })) },
    }),
    fieldOf: (path, v) => sentTopics(v)[Number(path.split(".")[1])] ?? "",
  },
  preferences: {
    section: "preferences",
    fields: ["greeting", "tone", "reply_length", "languages", "topics_to_avoid", "handoff_rules"],
    write: (v) => ({
      method: "PUT",
      section: "preferences",
      body: {
        greeting: known(v.greeting),
        tone: known(v.tone),
        reply_length: known(v.reply_length) as Schemas["ReplyLength"] | null,
        // Hebrew always, English when chosen (T102 decision 8). Others only when they are there already.
        languages: (known(v.languages) ?? "he").split("_"),
        topics_to_avoid: known(v.topics_to_avoid),
        handoff_rules: known(v.handoff_rules),
      },
    }),
  },
  // What the receptionist may do (T301): its own form on the receptionist's screen, one Save, one change.
  configuration: {
    section: "preferences",
    fields: [...SWITCHES, "outside_hours", RULES_FIELD],
    write: (v) => ({ method: "PUT", section: "configuration", body: configurationBody(v) }),
  },
} satisfies Record<string, Form>;

export type FormName = keyof typeof FORMS;
export type ListForm = "services" | "staff" | "faqs" | "dates";
// The same table with one type for every form, for code that has only a name.
export const formOf = (name: FormName): Form => FORMS[name];
export const isFormName = (value: unknown): value is FormName =>
  typeof value === "string" && Object.hasOwn(FORMS, value);

// Which sections have a list of entries, and the form of one.
export const LIST_OF: Partial<Record<Section, ListForm>> = {
  services: "services",
  staff: "staff",
  faqs: "faqs",
  hours: "dates",
};

export const hasAmount = (kind: string | null) => kind === "fixed" || kind === "from";

// What was typed in a form: its own fields only, each as text.
export const typedValues = (form: Pick<Form, "fields">, formData: FormData): FormValues =>
  Object.fromEntries(
    form.fields.map((field) => {
      const value = formData.get(field);
      return [field, typeof value === "string" ? value : ""];
    }),
  );

// What is stored, as the text a form starts with -------------------------------------------------

// The entries a list shows: of the hours, the dated days.
export function entriesOf(form: ListForm, brain: Brain): { id: string }[] {
  if (form === "dates") return brain.hours.filter((day) => day.on_date != null);
  return form === "staff" ? brain.employees : brain[form];
}

export const dayValues = (day: Schemas["HoursData"] | undefined, prefix = ""): FormValues =>
  Object.fromEntries(
    DAY_FIELDS.map((name) => [
      prefix + name,
      name === "state"
        ? day === undefined
          ? ""
          : day.is_closed
            ? "closed"
            : "open"
        : String(day?.[name as "note"] ?? ""),
    ]),
  );

// The forms of one entry: all but the two that hold a set.
export type EntryForm = Exclude<FormName, "week" | "policies" | "configuration">;

// One entry, as its form starts with it. `row` is undefined for a new one.
export function entryValues(name: EntryForm, row: object | null | undefined): FormValues {
  if (name === "dates") {
    const day = row as Schemas["HoursData"] | undefined;
    // A new date is closed until it is said to be open: most of them are holidays.
    return {
      ...dayValues(day),
      on_date: day?.on_date ?? "",
      ...(day ? {} : { state: "closed" }),
    };
  }
  let stored = (row ?? {}) as Record<string, unknown>;
  if (name === "preferences") {
    const { languages } = stored as Partial<Schemas["PreferencesData"]>;
    stored = { ...stored, languages: (languages ?? ["he"]).join("_") };
  }
  return Object.fromEntries(
    FORMS[name].fields.map((field) => [
      field,
      // "180.00" is how the API says 180.
      String(stored[field] ?? "").replace(field === "price_amount" ? /\.00$/ : "", ""),
    ]),
  );
}

// `entryId` is null for a new entry and for a form that is not of a list. Null when there is no such entry.
export function storedValues(
  name: FormName,
  brain: Brain,
  entryId: string | null = null,
): FormValues | null {
  switch (name) {
    case "contact":
      return entryValues(name, brain.location);
    case "preferences":
      return entryValues(name, brain.preferences);
    case "configuration":
      return configurationValues(brain.configuration);
    case "policies": {
      const stored = new Map(brain.policies.map(({ topic, statement }) => [topic, statement]));
      return Object.fromEntries(POLICY_TOPICS.map((topic) => [topic, stored.get(topic) ?? ""]));
    }
    case "week":
      return Object.assign(
        {},
        ...WEEKDAYS.map((weekday) =>
          dayValues(
            brain.hours.find((day) => day.weekday === weekday),
            dayPrefix(weekday),
          ),
        ),
      );
    default: {
      const row = entriesOf(name, brain).find(({ id }) => id === entryId);
      return row === undefined && entryId !== null ? null : entryValues(name, row);
    }
  }
}

// What a refused save says --------------------------------------------------------------------------

// Keys of `DetailsForm.problems`.
export type FieldProblem =
  | "required"
  | "text"
  | "amount"
  | "minutes"
  | "date"
  | "timesMissing"
  | "times"
  | "nameTaken"
  | "dateTaken";

// One message per field, by what kind of value it holds. The API's own text is never read.
export function problemOf(field: string, value: string | undefined): FieldProblem {
  const empty = known(value) === null;
  if (field === "price_amount") return "amount";
  if (field === "duration_minutes") return "minutes";
  if (field === "on_date") return "date";
  if (field.endsWith("_at")) return empty ? "timesMissing" : "times";
  return empty ? "required" : "text";
}

// Where a refusal of the API is shown: each place it named, at the form's own field. A place the form does not
// have gives nothing, and the error is then about no field.
export function fieldProblems(
  form: Pick<Form, "fields" | "fieldOf">,
  values: FormValues,
  refusal: { status: "invalid"; fields: string[] } | { status: "duplicate"; field: string },
): Record<string, FieldProblem> {
  const taken = refusal.status === "duplicate";
  const problems: Record<string, FieldProblem> = {};
  for (const path of taken ? [refusal.field] : refusal.fields) {
    const field = form.fieldOf ? form.fieldOf(path, values) : path;
    if (!form.fields.includes(field)) continue;
    problems[field] = !taken
      ? problemOf(field, values[field])
      : field === "on_date"
        ? "dateTaken"
        : "nameTaken";
  }
  return problems;
}
