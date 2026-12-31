// What "פרסום" and "מוח עסקי" make of the publish view (T363). No React and no server code here: the pages and the
// client parts both ask.
import type { Gate, PublishView } from "../api/snapshots";

// "Nothing waits", the one definition: there is a live version, and the draft is it, or differs from it in nothing the
// changes show (only ids or sources differ, `snapshots/changes.py`).
export function nothingWaits(view: PublishView): boolean {
  return view.live != null && (view.unchanged || view.changes?.rows.length === 0);
}

// The simulation gate waits for a run that has not ended.
export function simulationRunning(gate: Gate): boolean {
  return gate.id === "simulation" && gate.items.includes("simulation_running");
}
