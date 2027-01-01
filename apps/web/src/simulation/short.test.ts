import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import type { SimulationOverview } from "../api/simulation";
import { dayOfKey } from "./detail-link";
import { shortToShow } from "./short";

describe("what the screens decide about the short test", () => {
  it("is callable on the server, where the publish screen asks it", () => {
    const source = readFileSync(path.resolve(__dirname, "short.ts"), "utf8");
    expect(source).not.toContain("use client");
  });
  it("is not offered again beside its own results, whatever its name ends with (T385)", () => {
    const shown = (generator_version: string) =>
      shortToShow({
        short: { why_not: null, base_version: 4, scenarios: [], team_note: null },
        latest_on_draft: { state: "finished", scope: "short", generator_version },
      } as unknown as SimulationOverview) !== null;
    expect(shown("scenarios-v2-short-v4")).toBe(false);
    expect(shown("scenarios-v2-short-v4-60gq00")).toBe(false);
    // Another base, and not one whose number only begins the same.
    expect(shown("scenarios-v2-short-v3")).toBe(true);
    expect(shown("scenarios-v2-short-v41")).toBe(true);
    expect(shown("scenarios-v2-short-v14-60gq00")).toBe(true);
  });
  it("is not shown once a full run ended on the open screen (T385)", () => {
    const overview = {
      short: { why_not: "full_run_going", base_version: 4, scenarios: [], team_note: null },
      latest_on_draft: null,
    } as unknown as SimulationOverview;
    expect(shortToShow(overview)).not.toBeNull();
    expect(shortToShow(overview, true)).toBeNull();
  });
  it("reads the day of a scenario from its key, and nothing else", () => {
    expect(dayOfKey("booking_free.sunday")!.on.getUTCDay()).toBe(0);
    expect(dayOfKey("out_of_policy.saturday")!.on.getUTCDay()).toBe(6);
    expect(dayOfKey("out_of_policy.2027-02-14")).toEqual({
      on: new Date("2027-02-14T12:00:00Z"),
      dated: true,
    });
    for (const key of ["booking_free", "booking_free.2027-99-99", "service.x"]) {
      expect(dayOfKey(key)).toBeNull();
    }
  });
});
