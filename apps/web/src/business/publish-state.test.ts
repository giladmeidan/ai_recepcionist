import { describe, expect, it } from "vitest";
import type { Gate, PublishView } from "../api/snapshots";
import { nothingWaits, simulationRunning } from "./publish-state";

const view = (over: object) =>
  ({
    live: { version: 2 },
    unchanged: false,
    changes: { rows: [{}] },
    ...over,
  }) as unknown as PublishView;

describe("nothingWaits", () => {
  it("never published: the first version waits, whatever the rest says", () => {
    expect(nothingWaits(view({ live: null, changes: null }))).toBe(false);
    expect(nothingWaits(view({ live: null, changes: null, unchanged: true }))).toBe(false);
  });

  it("the draft is the live version's: nothing waits", () => {
    expect(nothingWaits(view({ unchanged: true }))).toBe(true);
  });

  it("another draft with no row of difference (only ids or sources differ): nothing waits", () => {
    expect(nothingWaits(view({ changes: { rows: [] } }))).toBe(true);
  });

  it("rows of difference wait", () => {
    expect(nothingWaits(view({}))).toBe(false);
  });
});

describe("simulationRunning", () => {
  const gate = (id: string, items: string[]) => ({ id, items }) as unknown as Gate;
  it("is the simulation gate's own word, of no other gate", () => {
    expect(simulationRunning(gate("simulation", ["simulation_running"]))).toBe(true);
    expect(simulationRunning(gate("simulation", ["simulation_stale"]))).toBe(false);
    expect(simulationRunning(gate("handoff", ["simulation_running"]))).toBe(false);
  });
});
