import "server-only";
import {
  readOverview,
  readRun,
  readScenario,
  type RunDetail,
  type ScenarioDetail,
  type SimulationOverview,
} from "../api/simulation";
import { AuthUnavailableError, redirectToSignIn, requireUser } from "../auth/session";
import type { AppLocale } from "../i18n/locale";
import { notFound } from "next/navigation";
import { chooseScenario, shownRun } from "./choose";

// What the screen of "סימולציה" needs: the overview, the run it shows with its scenarios, and the chosen scenario in
// full. The layout above has decided 404 and sign-in; what is left is the page's own error state. A run or a scenario that
// cannot be read is no reason to lose the screen: the list stays, the part that failed says so (`detailError`).
export type SimulationData =
  | { status: "error" }
  | {
      status: "ok";
      overview: SimulationOverview;
      run: RunDetail | null;
      chosen: string | null;
      scenario: ScenarioDetail | null;
      // The run or the scenario could not be read.
      detailError: boolean;
    };

export async function loadSimulation(
  locale: AppLocale,
  businessId: string,
  wanted: string | null,
): Promise<SimulationData> {
  const path = `/businesses/${businessId}/simulation`;
  let accessToken: string;
  try {
    ({ accessToken } = await requireUser(locale, path));
  } catch (error) {
    if (error instanceof AuthUnavailableError) return { status: "error" };
    throw error;
  }
  const overview = await readOverview(accessToken, businessId);
  if (overview.status === "unauthenticated") return redirectToSignIn(locale, path);
  if (overview.status === "not_found") notFound();
  if (overview.status !== "ok") return { status: "error" };
  const shown = shownRun(overview.overview);
  if (shown === null) {
    return {
      status: "ok",
      overview: overview.overview,
      run: null,
      chosen: null,
      scenario: null,
      detailError: false,
    };
  }
  const run = await readRun(accessToken, businessId, shown.id);
  if (run.status === "unauthenticated") return redirectToSignIn(locale, path);
  if (run.status !== "ok") {
    return {
      status: "ok",
      overview: overview.overview,
      run: null,
      chosen: null,
      scenario: null,
      detailError: true,
    };
  }
  const chosen = chooseScenario(run.detail.scenarios, wanted);
  const status = run.detail.scenarios.find((scenario) => scenario.key === chosen);
  let scenario: ScenarioDetail | null = null;
  let detailError = false;
  if (chosen !== null && status !== undefined && status.state !== "pending") {
    const read = await readScenario(accessToken, businessId, shown.id, chosen);
    if (read.status === "unauthenticated") return redirectToSignIn(locale, path);
    if (read.status === "ok") scenario = read.detail;
    else detailError = true;
  }
  return {
    status: "ok",
    overview: overview.overview,
    run: run.detail,
    chosen,
    scenario,
    detailError,
  };
}
