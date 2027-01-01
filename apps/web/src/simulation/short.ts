import type { ShortTest, SimulationOverview } from "../api/simulation";

// What the screens decide about the short test (T369), with no React in it: "פרסום" asks on the server, "סימולציה" in
// the browser.

// Why only the full test will do: the codes the screens have words for (`Simulation.short.why`).
export const WHY_NOT_SHORT = [
  "too_many_changes",
  "other_detail_changed",
  "hours_without_booking",
  "no_full_pass",
  "change_cannot_be_tried",
  "full_run_on_this_draft",
  "nothing_changed",
  "last_full_run_failed",
  "closed_now",
  "full_run_going",
  "nobody_works_then",
] as const;

// The card, when it tells something. Not with nothing changed; not when a full run, or the short test itself, already
// ran (or runs) on this very draft against the same base: then its results are what the screen is about.
// `fullEnded`: a full run ended since this was read, so what it says of a short test is no longer true (T385).
export function shortToShow(overview: SimulationOverview, fullEnded = false): ShortTest | null {
  if (fullEnded) return null;
  const short = overview.short ?? null;
  const last = overview.latest_on_draft ?? null;
  if (short === null || short.why_not === "nothing_changed") return null;
  if (short.why_not === "full_run_on_this_draft") return null;
  if (last !== null && last.state !== "stalled") {
    // The name ends with the base, or goes on with the bookings that were chosen (`simulation/short.py`).
    const name = `${last.generator_version}-`;
    const same = name.includes(`-short-v${short.base_version ?? 0}-`);
    if (short.why_not == null && last.scope === "short" && same) return null;
  }
  return short;
}

// A refusal of a short test, or null: another reason (the draft itself is not ready).
export const whyOfRefusal = (blockers: string[]) =>
  WHY_NOT_SHORT.find((item) => item === blockers[0]) ?? null;
