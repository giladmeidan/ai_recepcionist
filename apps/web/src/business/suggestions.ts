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

// The suggestions that differ from each other, together; one that differs from none is a set of its own. A set is
// where the first of its suggestions is, in the first group any of them belongs to.
export type SuggestionSet = Waiting[];

export function groupsOf(waiting: readonly Waiting[]): { group: Group; sets: SuggestionSet[] }[] {
  const byId = new Map(waiting.map((one) => [one.id, one]));
  const placed = new Set<string>();
  const sets: SuggestionSet[] = [];
  for (const first of waiting) {
    if (placed.has(first.id)) continue;
    placed.add(first.id);
    const set = [first];
    for (const one of set) {
      for (const id of one.disagrees_with) {
        const other = byId.get(id);
        if (other === undefined || placed.has(id)) continue;
        placed.add(id);
        set.push(other);
      }
    }
    sets.push(set);
  }
  return GROUPS.map((group) => ({
    group,
    sets: sets.filter((set) => GROUPS.find((one) => set.some((s) => groupOf(s) === one)) === group),
  })).filter(({ sets: found }) => found.length > 0);
}

export const mayGoInBulk = (one: Waiting) => one.blocks.length === 0;

// The design's status of a suggestion. It conflicts when another one says otherwise, or the Brain does.
export function statusOf({ blocks }: Waiting): "incomplete" | "conflict" | "suggested" {
  if (blocks.includes("incomplete")) return "incomplete";
  return blocks.includes("suggestions_differ") || blocks.includes("replaces_value")
    ? "conflict"
    : "suggested";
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
