// The Brain's entries by kind, which is how the API tells them apart in a suggestion, an origin and a change.
// The screens' sections and forms are in `sections.ts` and `details-forms.ts`.
import type { components } from "@aibos/api-contracts";
import type { Brain } from "../api/brain";
import type { Origin } from "../api/proposals";
import type { FormName } from "./details-forms";
import type { Section } from "./sections";

type Schemas = components["schemas"];
// The kinds that can be suggested and shown as a fact. The receptionist's configuration (T301) is a kind of the
// API too, but never a suggestion and never a fact of the Business Brain's pages: it has its own card on the
// receptionist's screen (`receptionist-configuration.ts`).
export type EntryKind = Schemas["ReviewKind"];
// Every kind a change of the Brain can be of: the above and the configuration.
export type ChangeKind = Schemas["EntryKind"];
export type Source = Schemas["Source"];

// An entry without its id and dates: one of the Brain, or what a suggestion would make of one.
export type EntryOf = {
  location: Schemas["LocationData"];
  hours: Schemas["HoursData"];
  service: Schemas["ServiceData"];
  employee: Schemas["EmployeeData"];
  policy: Schemas["PolicyData"];
  faq: Schemas["FaqData"];
  preferences: Schemas["PreferencesData"];
};
// A kind with an entry of it.
export type AnyEntry = { [K in EntryKind]: { kind: K; entry: EntryOf[K] } }[EntryKind];

// What names an entry: the one field its kind is named by. The contact and the preferences have none.
export type EntryKey = Pick<
  Schemas["ChangedEntry"],
  "name" | "question" | "topic" | "weekday" | "on_date"
>;

export const SECTION_OF: Record<EntryKind, Section> = {
  location: "contact",
  hours: "hours",
  service: "services",
  employee: "staff",
  policy: "policies",
  faq: "faqs",
  preferences: "preferences",
};

export const KIND_OF: Record<FormName, ChangeKind> = {
  contact: "location",
  week: "hours",
  dates: "hours",
  services: "service",
  staff: "employee",
  faqs: "faq",
  policies: "policy",
  preferences: "preferences",
  configuration: "configuration",
};

// One entry of the Brain, as a fact of the first page. `id` is null for the two kinds with one entry.
export type BrainFact = AnyEntry & { id: string | null; source: Source };

// The entries of a section, in the Brain's order.
export function factsOf(section: Section, brain: Brain): BrainFact[] {
  const one = <K extends EntryKind>(
    kind: K,
    entry: (EntryOf[K] & { id?: string; source: Source }) | null,
  ) => (entry ? [{ kind, entry, id: entry.id ?? null, source: entry.source } as BrainFact] : []);
  switch (section) {
    case "contact":
      return one("location", brain.location);
    case "hours":
      return brain.hours.flatMap((day) => one("hours", day));
    case "services":
      return brain.services.flatMap((service) => one("service", service));
    case "staff":
      return brain.employees.flatMap((employee) => one("employee", employee));
    case "policies":
      return brain.policies.flatMap((policy) => one("policy", policy));
    case "faqs":
      return brain.faqs.flatMap((faq) => one("faq", faq));
    case "preferences":
      return one("preferences", brain.preferences);
  }
}

// The approved suggestion behind an entry, if there is one.
export const originOf = (
  origins: readonly Origin[],
  kind: EntryKind,
  id: string | null,
): Origin | null =>
  origins.find((origin) => origin.kind === kind && origin.entry_id === id) ?? null;
