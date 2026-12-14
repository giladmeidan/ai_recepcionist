import type { RunSummary, ScenarioStatus } from "../api/simulation";

export const SCENARIO_PARAM = "scenario";

// The run the screen shows: the latest on the draft as it is now, else the latest at all (then it is a stale one, and the
// screen says so). Null: nothing was ever run.
export function shownRun(overview: {
  latest_on_draft?: RunSummary | null;
  latest?: RunSummary | null;
}): RunSummary | null {
  return overview.latest_on_draft ?? overview.latest ?? null;
}

// The scenario shown beside the list: the one the address names, else the first that failed, else the first that
// finished, else none (a run that has just started).
export function chooseScenario(
  scenarios: readonly Pick<ScenarioStatus, "key" | "state">[],
  wanted: string | null,
): string | null {
  const named = scenarios.find((scenario) => scenario.key === wanted);
  if (named !== undefined) return named.key;
  return (
    scenarios.find((scenario) => scenario.state === "failed")?.key ??
    scenarios.find((scenario) => scenario.state !== "pending")?.key ??
    null
  );
}

// The page of one scenario, with no locale.
export const scenarioPath = (businessId: string, key: string) =>
  `/businesses/${businessId}/simulation?${SCENARIO_PARAM}=${encodeURIComponent(key)}`;
