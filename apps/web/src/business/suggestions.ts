// What waits for a decision, as the screen groups it. What may be approved with others is the API's answer
// (`blocks`); nothing here decides it.
import type { Waiting } from "../api/proposals";

// The critical categories first, each on its own (ADR-010), then everything else.
export const GROUPS = ["prices", "hours", "policies", "rest"] as const;
export type Group = (typeof GROUPS)[number];
export const isCritical = (group: Group) => group !== "rest";
// On the screen the sets of suggestions that differ come first, as a group of their own that does not fold (T213).
export const CONFLICTS = "conflicts" as const;

// "Prices" are the suggestions that state a price. A service's new description is not one.
function groupOf({ kind, suggested }: Waiting): Group {
  if (kind === "hours") return "hours";
  if (kind === "policy") return "policies";
  return suggested.price_kind != null ? "prices" : "rest";
}

// The same fact found twice is one line (T209): the suggestions that state the same fields about the same entry, from
// different places, name each other in `same_as`. A line is shown once with all its sources and decided together; the
// first suggestion of it is its lead. A name that is not listed (it was decided meanwhile) is not followed.
export type Line = Waiting[];

export function linesOf(waiting: readonly Waiting[]): Line[] {
  const byId = new Map(waiting.map((one) => [one.id, one]));
  const placed = new Set<string>();
  const lines: Line[] = [];
  for (const first of waiting) {
    if (placed.has(first.id)) continue;
    placed.add(first.id);
    const line = [first];
    for (const one of line) {
      for (const id of one.same_as) {
        const other = byId.get(id);
        if (other === undefined || placed.has(id)) continue;
        placed.add(id);
        line.push(other);
      }
    }
    lines.push(line);
  }
  return lines;
}

// How many wait, a line of duplicates once: the number the page and the badge say.
export const lineCount = (waiting: readonly Waiting[]): number => linesOf(waiting).length;

// The lines that differ from each other, together; one that differs from none is a set of its own. A set is where
// the first of its lines is, in the first group any of them belongs to.
export type SuggestionSet = Line[];

function setsOf(waiting: readonly Waiting[]): SuggestionSet[] {
  const lines = linesOf(waiting);
  const lineOf = new Map(lines.flatMap((line) => line.map((one) => [one.id, line] as const)));
  const placed = new Set<Line>();
  const sets: SuggestionSet[] = [];
  for (const first of lines) {
    if (placed.has(first)) continue;
    placed.add(first);
    const set = [first];
    for (const line of set) {
      for (const id of line.flatMap((one) => one.disagrees_with)) {
        const other = lineOf.get(id);
        if (other === undefined || placed.has(other)) continue;
        placed.add(other);
        set.push(other);
      }
    }
    sets.push(set);
  }
  return sets;
}

export function groupsOf(waiting: readonly Waiting[]): { group: Group; sets: SuggestionSet[] }[] {
  const sets = setsOf(waiting);
  const inGroup = (set: SuggestionSet) =>
    GROUPS.find((one) => set.some((line) => groupOf(line[0]!) === one));
  return GROUPS.map((group) => ({
    group,
    sets: sets.filter((set) => inGroup(set) === group),
  })).filter(({ sets: found }) => found.length > 0);
}

// The set that holds a suggestion, for its own page; null when it is not listed.
export const setOf = (waiting: readonly Waiting[], id: string): SuggestionSet | null =>
  setsOf(waiting).find((set) => set.some((line) => line.some((one) => one.id === id))) ?? null;

// A set that says different things, and a lone suggestion that replaces a value the Brain has, are one card each
// (T209), with the Brain's value among the options when there is one. A suggestion with a near name is asked about
// first (it is a line, with the question); a lone one that replaces nothing is a line.
export const isCard = (set: SuggestionSet): boolean =>
  set.length > 1 ||
  (set[0]![0]!.blocks.includes("replaces_value") && !set[0]![0]!.blocks.includes("similar_name"));

// What picking a value on a card sends (T209): the value that was picked is decided and every other id of the set
// goes along (its own duplicates and the other values), so the rest close in the same step. The Brain's value is
// "keep": all of the set is rejected, with the entry as it was shown. Null while there is no choice, and for a value
// that is not a whole entry, which can be chosen only on its own page.
export const BRAIN_CHOICE = "brain";
type Choice = { id: string; ids: readonly string[]; seen: string; whole: boolean };
export function settleOf(
  rows: readonly Choice[],
  brain: { seen: string } | null,
  picked: string,
): { decision: "approve" | "keep"; proposal: string; also: string[]; seen: string } | null {
  const every = rows.flatMap((row) => row.ids);
  if (picked === BRAIN_CHOICE && brain !== null) {
    const proposal = rows[0]!.id;
    return {
      decision: "keep",
      proposal,
      also: every.filter((id) => id !== proposal),
      seen: brain.seen,
    };
  }
  const row = rows.find((one) => one.id === picked && one.whole);
  if (row === undefined) return null;
  return {
    decision: "approve",
    proposal: row.id,
    also: every.filter((id) => id !== row.id),
    seen: row.seen,
  };
}

export const mayGoInBulk = (one: Waiting) => one.blocks.length === 0;

// The design's status of a suggestion. It conflicts when another one says otherwise, or the Brain does. "similar": its
// name is near another's and it waits for the answer "is it the same one?" (T209).
export function statusOf({ blocks }: Waiting): "incomplete" | "conflict" | "similar" | "suggested" {
  if (blocks.includes("incomplete")) return "incomplete";
  if (blocks.includes("suggestions_differ") || blocks.includes("replaces_value")) return "conflict";
  return blocks.includes("similar_name") ? "similar" : "suggested";
}

// What an approval sends back as "this is what I was shown": letter for letter as the API gave it.
export const seenOf = ({ before }: Waiting): string => before?.updated_at ?? "none";

// What it says now and would say after are the same: an approval changes nothing.
export function saysTheSame({ before, after }: Waiting): boolean {
  if (before === null || after === null) return false;
  const now = before as Record<string, unknown>;
  return Object.entries(after).every(
    ([field, value]) => JSON.stringify(now[field] ?? null) === JSON.stringify(value ?? null),
  );
}

// One call of the API takes no more than this.
export const BULK_MAX = 100;
