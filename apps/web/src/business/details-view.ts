// The first page of the Business Brain shows one tab at a time (T206 added the uploaded documents), and in the facts one section at a time (T213). Both are
// in the address (`?view=facts&section=hours`), so each can be linked to and works with no script. What the address
// says is read defensively: anything that is not one of ours is the default.
import type { Brain } from "../api/brain";
import type { Waiting } from "../api/proposals";
import { factsOf, SECTION_OF, type BrainFact } from "./entries";
import { filledIn, SECTIONS, type Section } from "./sections";
import { groupsOf, isCard } from "./suggestions";

export const VIEWS = ["suggestions", "facts", "changes", "sources"] as const;
export type View = (typeof VIEWS)[number];

export type SearchParams = Record<string, string | string[] | undefined>;

const one = <T extends string>(list: readonly T[], value: unknown): T | null =>
  typeof value === "string" ? (list.find((known) => known === value) ?? null) : null;

export function viewOf(params: SearchParams): { view: View; section: Section } {
  return {
    view: one(VIEWS, params.view) ?? "suggestions",
    section: one(SECTIONS, params.section) ?? "contact",
  };
}

// The address of a tab, or of a section of the facts, below the page's own (with its locale).
export function viewHref(page: string, view: View, section?: Section): string {
  if (view === "suggestions") return page;
  return `${page}?view=${view}${section ? `&section=${section}` : ""}`;
}

// The facts of a section that are shown. A row that was saved empty says nothing, so the section is as good as empty.
export const shownFacts = (section: Section, brain: Brain): BrainFact[] =>
  filledIn(section, brain).length > 0 ? factsOf(section, brain) : [];

export const factCount = (brain: Brain): number =>
  SECTIONS.reduce((sum, section) => sum + shownFacts(section, brain).length, 0);

// The cards of the suggestions page (T209): sets of suggestions that say different things about one fact, and a
// suggestion that says something different from what the Brain does.
export const conflictCount = (waiting: readonly Waiting[]): number =>
  groupsOf(waiting).reduce((sum, { sets }) => sum + sets.filter(isCard).length, 0);

export const waitingSections = (waiting: readonly Waiting[]): Set<Section> =>
  new Set(waiting.map(({ kind }) => SECTION_OF[kind]));

// What the search of the facts looks in: the fact's name, its section and every value it has.
export function searchText(name: string, section: string, entry: object): string {
  const values = Object.values(entry).flatMap((value) => (Array.isArray(value) ? value : [value]));
  return [
    name,
    section,
    ...values.filter((value) => typeof value === "string" || typeof value === "number"),
  ]
    .join(" ")
    .toLowerCase();
}
