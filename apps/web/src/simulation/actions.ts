"use server";

import { refresh } from "next/cache";
import {
  isMode,
  isScenarioKey,
  readRun,
  readScenario,
  startRun,
  type RunDetail,
  type ScenarioDetail,
  type StartRefusalCode,
} from "../api/simulation";
import { redirectToSignIn } from "../auth/session";
import { openAction } from "../business/action-context";
import { parseBusinessId } from "../business/id";
import { chooseScenario } from "./choose";

const pathOf = (id: string) => `/businesses/${id}/simulation`;

// What the screen shows after pressing "הרצת כל התרחישים" or "הרצה חוזרת": never text, the screen looks it up.
export type StartState =
  | { status: "idle" }
  | { status: "started" }
  // The API refused and wrote nothing; `blockers` are the reasons of the `document` gate (not ready), or why a short
  // test will not do.
  | { status: "refused"; code: StartRefusalCode; blockers: string[] }
  | { status: "forbidden" | "unavailable" | "error" };

// Starts a run of the draft (the form's `scope`: the short test, T369, or else every scenario) in the mode of the form's radio (`text` or `whatsapp`). `refresh()` draws the page again, so the
// new run, or the one that was already running (a refusal 409), is in front of the owner.
export async function startRunAction(
  _previous: StartState,
  formData: FormData,
): Promise<StartState> {
  const mode = formData.get("mode");
  if (!isMode(mode)) return { status: "error" };
  const scope = formData.get("scope") === "short" ? "short" : "full";
  const context = await openAction(formData, pathOf);
  if (context.status !== "ok") return context;
  const result = await startRun(context.accessToken, context.businessId, mode, scope);
  switch (result.status) {
    case "ok":
      refresh();
      return { status: "started" };
    case "refused":
      if (result.code === "simulation_running") refresh();
      return { status: "refused", code: result.code, blockers: result.blockers };
    case "unauthenticated":
      return redirectToSignIn(context.locale, context.path);
    case "forbidden":
    case "unavailable":
      return { status: result.status };
    default:
      return { status: "error" };
  }
}

// The poll's one call while a run is going on: the run with every scenario, and the chosen one in full once it has a
// result. A server action in the style of the sources list: the form holds `locale`, `business`, `run` and `scenario`
// (what the address names, or empty), the session is checked on the server and what comes back is plain data.
export type RunRead =
  | { status: "ok"; detail: RunDetail; chosen: string | null; scenario: ScenarioDetail | null }
  | { status: "not_found" | "unavailable" | "error" };

export async function readRunAction(formData: FormData): Promise<RunRead> {
  const run = parseBusinessId(formData.get("run"));
  if (run === null) return { status: "not_found" };
  const context = await openAction(formData, pathOf);
  if (context.status !== "ok") return context;
  const detail = await readRun(context.accessToken, context.businessId, run);
  if (detail.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
  if (detail.status !== "ok")
    return { status: detail.status === "not_found" ? "not_found" : "error" };
  const wanted = formData.get("scenario");
  const chosen = chooseScenario(
    detail.detail.scenarios,
    typeof wanted === "string" && isScenarioKey(wanted) ? wanted : null,
  );
  const state = detail.detail.scenarios.find((scenario) => scenario.key === chosen)?.state;
  let scenario: ScenarioDetail | null = null;
  if (chosen !== null && state !== undefined && state !== "pending") {
    const read = await readScenario(context.accessToken, context.businessId, run, chosen);
    if (read.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
    if (read.status === "ok") scenario = read.detail;
  }
  return { status: "ok", detail: detail.detail, chosen, scenario };
}
