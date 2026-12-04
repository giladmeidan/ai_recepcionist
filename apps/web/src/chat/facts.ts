import type { components } from "@aibos/api-contracts";

// "Facts used", for the owner: a fact is an entry of the pinned version (`FactView`), whose section and
// fields are the API's own keys (`services`, `duration_minutes`). The page shows the section and the fields
// in words, so this turns the keys into what a label and a value are, and `playground-parts.tsx` writes them
// out in the person's language. A key that is not known is not shown (never as raw text), a value that is
// not known (null) is left out, and an entry's id is never shown.
export type FactView = components["schemas"]["FactView"];

export const FACT_SECTIONS = [
  "business",
  "location",
  "hours",
  "services",
  "employees",
  "policies",
  "faqs",
] as const;
export type FactSection = (typeof FACT_SECTIONS)[number] | "other";

// The fields an entry can have, which of them is shown, and what kind of value each is. The order is the
// entry's own (the API sends them in the order of the prompt).
const FIELD_KIND = {
  name: "text",
  category: "category",
  time_zone: "ltr",
  city: "text",
  street: "text",
  phone: "ltr",
  email: "ltr",
  website: "ltr",
  arrival_notes: "text",
  day: "day",
  date: "date",
  closed: "yesno",
  opens_at: "ltr",
  closes_at: "ltr",
  break_starts_at: "ltr",
  break_ends_at: "ltr",
  note: "text",
  description: "text",
  price: "price",
  duration_minutes: "minutes",
  role: "text",
  specialties: "text",
  notes: "text",
  topic: "topic",
  statement: "text",
  question: "text",
  answer: "text",
} as const;
export type FactField = keyof typeof FIELD_KIND;
export const FACT_FIELDS = Object.keys(FIELD_KIND) as FactField[];

export const WEEKDAYS = [
  "sunday",
  "monday",
  "tuesday",
  "wednesday",
  "thursday",
  "friday",
  "saturday",
] as const;
// `tsc` fails here when the contract gains a topic.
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
} satisfies Record<components["schemas"]["PolicyTopic"], true>;
export const POLICY_TOPICS = Object.keys(TOPICS) as components["schemas"]["PolicyTopic"][];
export const CATEGORIES = [
  "hair_salon",
  "barbershop",
  "nail_studio",
  "beauty_salon",
  "other",
] as const;

export type FactValue =
  | { kind: "text"; text: string }
  // A number, a time, a date, an address: kept in one piece inside right-to-left text.
  | { kind: "ltr"; text: string }
  // A calendar day as `YYYY-MM-DD`, shown in the reader's language (`playground-parts.tsx`).
  | { kind: "date"; date: string }
  | { kind: "yesno"; yes: boolean }
  | { kind: "minutes"; minutes: number }
  | { kind: "price"; price: "fixed" | "from" | "on_consultation"; amount: number | null }
  | { kind: "day"; day: (typeof WEEKDAYS)[number] }
  | { kind: "topic"; topic: (typeof POLICY_TOPICS)[number] }
  | { kind: "category"; category: (typeof CATEGORIES)[number] };

export type FactRow = { field: FactField; value: FactValue };
export type FactDescription = { section: FactSection; rows: FactRow[] };

// The prompt writes a price as `fixed 120.00 ILS`, `from 180.50 ILS` or `on_consultation`.
function price(raw: string): FactValue | null {
  if (raw === "on_consultation") return { kind: "price", price: "on_consultation", amount: null };
  const match = /^(fixed|from) (\d+(?:\.\d+)?)(?: [A-Z]{3})?$/.exec(raw);
  if (match === null) return null;
  return { kind: "price", price: match[1] as "fixed" | "from", amount: Number(match[2]) };
}

function isCalendarDay(text: string): boolean {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(text);
  if (match === null) return false;
  const [year, month, day] = [Number(match[1]), Number(match[2]), Number(match[3])];
  const date = new Date(Date.UTC(year, month - 1, day));
  return (
    date.getUTCFullYear() === year && date.getUTCMonth() === month - 1 && date.getUTCDate() === day
  );
}

function valueOf(kind: (typeof FIELD_KIND)[FactField], raw: unknown): FactValue | null {
  if (raw === null || raw === undefined) return null;
  if (kind === "yesno") return typeof raw === "boolean" ? { kind, yes: raw } : null;
  if (kind === "minutes") {
    return typeof raw === "number" && Number.isFinite(raw) ? { kind, minutes: raw } : null;
  }
  const text = Array.isArray(raw) ? raw.map(String).join(", ") : String(raw);
  if (text.trim() === "") return null;
  switch (kind) {
    case "date":
      // Not a real calendar day (the API's own rule makes this rare): shown as it came, in one piece.
      return isCalendarDay(text) ? { kind, date: text } : { kind: "ltr", text };
    case "price":
      return price(text);
    case "day":
      return (WEEKDAYS as readonly string[]).includes(text)
        ? { kind, day: text as (typeof WEEKDAYS)[number] }
        : null;
    case "topic":
      return (POLICY_TOPICS as readonly string[]).includes(text)
        ? { kind, topic: text as (typeof POLICY_TOPICS)[number] }
        : null;
    case "category":
      return (CATEGORIES as readonly string[]).includes(text)
        ? { kind, category: text as (typeof CATEGORIES)[number] }
        : null;
    default:
      return { kind, text };
  }
}

export function describeFact(fact: FactView): FactDescription {
  const section = (FACT_SECTIONS as readonly string[]).includes(fact.section)
    ? (fact.section as FactSection)
    : "other";
  const rows: FactRow[] = [];
  for (const [field, raw] of Object.entries(fact.fields)) {
    if (!Object.hasOwn(FIELD_KIND, field)) continue;
    const known = field as FactField;
    const value = valueOf(FIELD_KIND[known], raw);
    if (value !== null) rows.push({ field: known, value });
  }
  return { section, rows };
}
