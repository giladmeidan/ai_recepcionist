import "server-only";
import type { components } from "@aibos/api-contracts";
import { UUID_PATTERN } from "../business/id";
import { isRecord, logShape, read, type ReadFailure, type WriteFailure } from "./call";
import { apiRequest, logFailure, type Options } from "./request";

// The receptionist's settings that are not the Brain's own rows (T211): the two fixed default texts, and the setup
// agent's suggestion of how she speaks. The save is `saveBrain` (`brain.ts`) and the decisions on the suggestion are
// `proposals.ts`. Types come from the contract; the guards are shallow, the API checked every field.
type Schemas = components["schemas"];
export type PreferenceDefaults = Schemas["PreferencesDefaults"];
export type PreferencesSuggestion = Schemas["PreferencesSuggestion"];

const REASONS: readonly PreferencesSuggestion["reason"][] = [
  "suggested",
  "no_interview",
  "all_set",
  "nothing_to_suggest",
];

// One call of the model and the code checks around it: the usual 8 s are not enough, the API's own limit is 60 s.
const SUGGEST_TIMEOUT_MS = 75_000;

const route = (businessId: string) =>
  `/v1/businesses/${businessId}/onboarding/preferences-suggestion`;

function toDefaults(value: unknown): PreferenceDefaults | null {
  return isRecord(value) &&
    typeof value.handoff_rules === "string" &&
    typeof value.topics_to_avoid === "string"
    ? (value as PreferenceDefaults)
    : null;
}

function toSuggestion(value: unknown): PreferencesSuggestion | null {
  if (!isRecord(value)) return null;
  const sound =
    REASONS.includes(value.reason as PreferencesSuggestion["reason"]) &&
    Array.isArray(value.fields) &&
    Array.isArray(value.defaults);
  return sound ? (value as PreferencesSuggestion) : null;
}

// The two texts a suggestion holds for what the owner said nothing about. Every member may read.
export async function readPreferenceDefaults(
  accessToken: string,
  businessId: string,
  options: Options = {},
): Promise<{ status: "ok"; defaults: PreferenceDefaults } | ReadFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const result = await read(route(businessId), accessToken, options, toDefaults);
  return result.status === "ok" ? { status: "ok", defaults: result.value } : result;
}

// The two codes the screen words for a model that did not answer: 502 `model_failed` (it tried and failed) and 503
// `model_unavailable` (none is wired into the process).
export type ModelCode = "model_failed" | "model_unavailable";

// Asks the setup agent how the receptionist should speak: from the interview, or (T227) from `description`, the owner's
// own words (2 to 2,000 characters after trimming; the API says 422 otherwise and never echoes the text). Owner and
// administrator. Nothing is written when it fails.
export async function suggestPreferences(
  accessToken: string,
  businessId: string,
  description: string | null = null,
  options: Options = {},
): Promise<
  | { status: "ok"; suggestion: PreferencesSuggestion }
  | { status: "model"; code: ModelCode }
  // 429 `preferences_suggest_busy`: a suggestion is already being made for this business; nothing was asked.
  | { status: "busy" }
  | WriteFailure
> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const path = route(businessId);
  const body = description === null ? undefined : { description };
  const answer = await apiRequest(
    "POST",
    path,
    accessToken,
    { timeoutMs: SUGGEST_TIMEOUT_MS, ...options },
    body,
  );
  if (answer.kind === "none") return { status: "unavailable" };
  if (answer.kind === "redirect") return { status: "error" };
  if (answer.status === 200) {
    const suggestion = toSuggestion(answer.body);
    if (suggestion !== null) return { status: "ok", suggestion };
    logShape("POST", path, 200);
    return { status: "error" };
  }
  if (answer.status === 401) return { status: "unauthenticated" };
  logFailure("POST", path, answer);
  const code = (answer.body as { error?: { code?: unknown } } | null)?.error?.code;
  switch (answer.status) {
    case 403:
      return { status: "forbidden" };
    case 404:
      return { status: "not_found" };
    // The description is empty or too long: the one field this body has.
    case 422:
      return { status: "invalid", fields: [] };
    case 429:
      return code === "preferences_suggest_busy" ? { status: "busy" } : { status: "error" };
    case 502:
      return code === "model_failed" ? { status: "model", code } : { status: "error" };
    case 503:
      return code === "model_unavailable" ? { status: "model", code } : { status: "unavailable" };
    default:
      return { status: "error" };
  }
}
