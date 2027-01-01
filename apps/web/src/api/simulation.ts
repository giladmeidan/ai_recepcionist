import "server-only";
import type { components } from "@aibos/api-contracts";
import { UUID_PATTERN } from "../business/id";
import { isRecord, read, type ReadFailure } from "./call";
import { apiRequest, errorDetails, logFailure, type Options } from "./request";

// "סימולציה" (T306): the scenarios the owner runs on the draft. Types are the contract's; the guards are shallow, the API
// checked every field. A scenario's key is a code (`service.<id>`, `handoff.complaint`, ...) that goes into a route, so
// it is checked here against a plain pattern before it is sent.
type Schemas = components["schemas"];

export type SimulationOverview = Schemas["SimulationOverview"];
export type RunSummary = Schemas["RunSummary"];
export type RunDetail = Schemas["RunDetail"];
export type ScenarioStatus = Schemas["ScenarioStatus"];
export type ScenarioInfo = Schemas["ScenarioInfo"];
export type ScenarioDetail = Schemas["ScenarioDetail"];
export type RunMode = Schemas["StartRun"]["mode"];
export type RunScope = NonNullable<Schemas["StartRun"]["scope"]>;
export type ShortTest = Schemas["ShortTest"];

const KEY_PATTERN = /^[A-Za-z0-9._-]{1,120}$/;
export const isScenarioKey = (key: unknown): key is string =>
  typeof key === "string" && KEY_PATTERN.test(key);

const MODES: readonly string[] = ["text", "whatsapp"] satisfies RunMode[];
export const isMode = (mode: unknown): mode is RunMode =>
  typeof mode === "string" && MODES.includes(mode);

function isRun(value: unknown): value is RunSummary {
  return (
    isRecord(value) &&
    typeof value.id === "string" &&
    isMode(value.mode) &&
    typeof value.state === "string" &&
    Number.isInteger(value.scenario_count) &&
    typeof value.matches_draft === "boolean"
  );
}

function toOverview(body: unknown): SimulationOverview | null {
  if (!isRecord(body) || !isRecord(body.draft) || !Array.isArray(body.scenarios)) return null;
  if (typeof body.can_run !== "boolean" || typeof body.mark !== "number") return null;
  for (const run of [body.latest_on_draft, body.latest]) {
    if (run != null && !isRun(run)) return null;
  }
  const short = body.short ?? null;
  if (short !== null && !(isRecord(short) && Array.isArray(short.scenarios))) return null;
  return {
    ...body,
    short,
    latest_on_draft: body.latest_on_draft ?? null,
    latest: body.latest ?? null,
  } as SimulationOverview;
}

function toRunDetail(body: unknown): RunDetail | null {
  if (!isRecord(body) || !isRun(body.run) || !Array.isArray(body.scenarios)) return null;
  return body as RunDetail;
}

function toScenarioDetail(body: unknown): ScenarioDetail | null {
  if (!isRecord(body) || !isRun(body.run) || !isRecord(body.scenario)) return null;
  if (!Array.isArray(body.checks)) return null;
  const transcript = body.transcript ?? null;
  if (transcript !== null && !(isRecord(transcript) && Array.isArray(transcript.turns))) {
    return null;
  }
  const whatsapp = body.whatsapp ?? null;
  if (whatsapp !== null && !Array.isArray(whatsapp)) return null;
  return { ...body, transcript, whatsapp } as ScenarioDetail;
}

const base = (businessId: string) => `/v1/businesses/${businessId}/simulation`;

// What the screen opens with: the draft, its scenarios, the latest run on it and the latest at all. Any member.
export async function readOverview(
  accessToken: string,
  businessId: string,
  options: Options = {},
): Promise<{ status: "ok"; overview: SimulationOverview } | ReadFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const result = await read(base(businessId), accessToken, options, toOverview);
  return result.status === "ok" ? { status: "ok", overview: result.value } : result;
}

export async function readRun(
  accessToken: string,
  businessId: string,
  runId: string,
  options: Options = {},
): Promise<{ status: "ok"; detail: RunDetail } | ReadFailure> {
  if (!UUID_PATTERN.test(businessId) || !UUID_PATTERN.test(runId)) return { status: "error" };
  const result = await read(`${base(businessId)}/runs/${runId}`, accessToken, options, toRunDetail);
  return result.status === "ok" ? { status: "ok", detail: result.value } : result;
}

export async function readScenario(
  accessToken: string,
  businessId: string,
  runId: string,
  key: string,
  options: Options = {},
): Promise<{ status: "ok"; detail: ScenarioDetail } | ReadFailure> {
  if (!UUID_PATTERN.test(businessId) || !UUID_PATTERN.test(runId) || !isScenarioKey(key)) {
    return { status: "error" };
  }
  const result = await read(
    `${base(businessId)}/runs/${runId}/scenarios/${encodeURIComponent(key)}`,
    accessToken,
    options,
    toScenarioDetail,
  );
  return result.status === "ok" ? { status: "ok", detail: result.value } : result;
}

// What a refused start says: the API's code, which the screen words. `blockers` are the reasons of the `document` gate
// when the draft is not ready, or the one reason a short test (T369) will not do.
export type StartRefusalCode =
  "simulation_running" | "simulation_cap_reached" | "model_unavailable" | "simulation_not_ready";
const REFUSALS: readonly string[] = [
  "simulation_running",
  "simulation_cap_reached",
  "model_unavailable",
  "simulation_not_ready",
] satisfies StartRefusalCode[];

export type StartResult =
  | { status: "ok"; run: RunSummary }
  | { status: "refused"; code: StartRefusalCode; blockers: string[] }
  | { status: "forbidden" | "not_found" | "unauthenticated" | "unavailable" | "error" };

// Starts a run of the draft in `mode`: every scenario, or the short test of a small change. Sent once per click, never retried: a second run would cost again.
export async function startRun(
  accessToken: string,
  businessId: string,
  mode: RunMode,
  scope: RunScope = "full",
  options: Options = {},
): Promise<StartResult> {
  if (!UUID_PATTERN.test(businessId) || !isMode(mode)) return { status: "error" };
  const route = `${base(businessId)}/runs`;
  const answer = await apiRequest("POST", route, accessToken, options, { mode, scope });
  if (answer.kind === "none") return { status: "unavailable" };
  if (answer.kind === "redirect") return { status: "error" };
  if (answer.status === 202) {
    return isRun(answer.body) ? { status: "ok", run: answer.body } : { status: "error" };
  }
  if (answer.status === 401) return { status: "unauthenticated" };
  logFailure("POST", route, answer);
  const code = (answer.body as { error?: { code?: unknown } } | null)?.error?.code;
  if ([409, 429, 503].includes(answer.status) && typeof code === "string") {
    if (REFUSALS.includes(code)) {
      return {
        status: "refused",
        code: code as StartRefusalCode,
        blockers: errorDetails(answer.body).flatMap(({ type }) =>
          typeof type === "string" ? [type] : [],
        ),
      };
    }
  }
  switch (answer.status) {
    case 403:
      return { status: "forbidden" };
    case 404:
      return { status: "not_found" };
    case 503:
      return { status: "unavailable" };
    default:
      return { status: "error" };
  }
}
