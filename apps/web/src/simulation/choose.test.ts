import { describe, expect, it } from "vitest";
import { chooseScenario, scenarioPath, shownRun } from "./choose";

const rows = [
  { key: "a", state: "passed" },
  { key: "b", state: "failed" },
  { key: "c", state: "pending" },
] as const;

describe("chooseScenario", () => {
  it("takes the one the address names", () => {
    expect(chooseScenario(rows, "c")).toBe("c");
  });
  it("else the first that failed, else the first with a result, else none", () => {
    expect(chooseScenario(rows, null)).toBe("b");
    expect(chooseScenario(rows, "nope")).toBe("b");
    expect(chooseScenario([rows[0], rows[2]], null)).toBe("a");
    expect(chooseScenario([rows[2]], null)).toBeNull();
    expect(chooseScenario([], null)).toBeNull();
  });
});

describe("shownRun and scenarioPath", () => {
  it("shows the latest on the draft, else the latest at all", () => {
    const a = { id: "a" } as never;
    const b = { id: "b" } as never;
    expect(shownRun({ latest_on_draft: a, latest: b })).toBe(a);
    expect(shownRun({ latest_on_draft: null, latest: b })).toBe(b);
    expect(shownRun({ latest_on_draft: null, latest: null })).toBeNull();
  });
  it("puts the key in the query, escaped", () => {
    expect(scenarioPath("x", "handoff.complaint")).toBe(
      "/businesses/x/simulation?scenario=handoff.complaint",
    );
  });
});
