import type { components } from "@aibos/api-contracts";

// The setup's chapters (T224), the web twin of `onboarding/chapters.py`: the same keys, groups and order, which
// `chapters.test.ts` checks against the catalog and against the API's literal. The chapter is stored on the session
// (the API's `chapter`), never guessed here; this file only says what each one is.
export type Chapter = components["schemas"]["Chapter"];

// Every chapter, in the order of a session that has them all.
export const CHAPTERS: readonly Chapter[] = [
  "sources",
  "business",
  "hours",
  "services",
  "policies",
  "later",
  "review",
  "ready",
];

// The asking chapters' catalog groups, in the order each chapter asks them. `preferences` is nowhere: the receptionist's
// settings screen fills it and the setup never asks.
export const CHAPTER_GROUPS: Record<
  "business" | "hours" | "services" | "policies",
  readonly string[]
> = {
  business: ["business"],
  hours: ["hours"],
  services: ["services", "staff"],
  policies: ["policies"],
};

// The asking chapters in the owner's order, and with a website or files (the ones a source usually answers move last).
export const ORDER = ["business", "hours", "services", "policies"] as const;
export const ORDER_WITH_SOURCES = ["business", "policies", "hours", "services"] as const;
export type Asking = (typeof ORDER)[number];

// The chapters of the state `discovery`: the ones that ask.
export const DISCOVERY: readonly Chapter[] = [...ORDER, "later"];
export const isAsking = (chapter: Chapter): boolean => DISCOVERY.includes(chapter);

export const order = (hasSources: boolean | null): readonly Asking[] =>
  hasSources ? ORDER_WITH_SOURCES : ORDER;

// Every chapter of the session in order; `later` only when it has something (or is where the owner is).
export function sequence(hasSources: boolean | null, withLater: boolean): Chapter[] {
  return [
    "sources",
    ...order(hasSources),
    ...(withLater ? (["later"] as const) : []),
    "review",
    "ready",
  ];
}

// The catalog group of a requirement id: the id's first word, but for `faqs`, which the catalog puts with policies and
// `location`, which is the group `business`.
const GROUP_OF_PREFIX: Record<string, string> = {
  location: "business",
  hours: "hours",
  services: "services",
  staff: "staff",
  policies: "policies",
  faqs: "policies",
  preferences: "preferences",
};
export const groupOf = (requirement: string): string | null =>
  GROUP_OF_PREFIX[requirement.split(".")[0] ?? ""] ?? null;

// The chapter that asks a requirement; null for one the setup never asks (the settings) and for an id this page does not
// know.
export function chapterOf(requirement: string): Chapter | null {
  const group = groupOf(requirement);
  if (group === null) return null;
  for (const chapter of ORDER) if (CHAPTER_GROUPS[chapter].includes(group)) return chapter;
  return null;
}

// The 1-based number of a chapter among the seven ("פרק 3 מתוך 7"). `later` is not one of the seven: the header names it
// with no number and the bar has no segment for it; this keeps its place after the last question chapter for callers
// that need an order.
export const TOTAL = 7;
export function numberOf(chapter: Chapter, hasSources: boolean | null): number {
  const chapters = sequence(hasSources, false);
  return chapters.indexOf(chapter === "later" ? order(hasSources).at(-1)! : chapter) + 1 || 1;
}
