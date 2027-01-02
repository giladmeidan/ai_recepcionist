import "server-only";
import type { components } from "@aibos/api-contracts";
import { UUID_PATTERN } from "../business/id";
import { isRecord, read, send, type ReadFailure } from "./call";
import type { DiaryFailure } from "./diary";
import type { Method, Options } from "./request";

// The gift of a regular customer (T373): its rule, the suggested terms and the press of "given". The marks beside a day
// come with the appointments (`diary.ts`). Types are the contract's; the guards are shallow, the API checked every
// field. Nothing here logs a body: it holds the owner's own words.
type Schemas = components["schemas"];

export type GiftRuleView = Schemas["GiftRuleView"];
export type GiftRuleRequest = Schemas["GiftRuleRequest"];
export type GiftTermsView = Schemas["GiftTermsView"];
export type SuggestedGift = Schemas["SuggestedGift"];
export type GiftLanguage = Schemas["GiftSuggestRequest"]["language"];

// The API asks the model for up to 30 seconds.
export const SUGGEST_TIMEOUT_MS = 40_000;

export type GiftFailure =
  Exclude<DiaryFailure, { status: "mode_refused" | "paused" }> | { status: "diary_off" };

export type PressFailure =
  GiftFailure | { status: "gift_off" | "gift_not_due" | "gift_not_started" };

const base = (businessId: string) => `/v1/businesses/${businessId}/diary`;

export async function readGiftRule(
  accessToken: string,
  businessId: string,
  options: Options = {},
): Promise<{ status: "ok"; rule: GiftRuleView } | ReadFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const result = await read(`${base(businessId)}/gift`, accessToken, options, (body) =>
    isRecord(body) && typeof body.on === "boolean" && typeof body.in_the_middle === "number"
      ? (body as GiftRuleView)
      : null,
  );
  return result.status === "ok" ? { status: "ok", rule: result.value } : result;
}

export async function readGiftTerms(
  accessToken: string,
  businessId: string,
  options: Options = {},
): Promise<{ status: "ok"; terms: GiftTermsView } | ReadFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const result = await read(`${base(businessId)}/gift/terms`, accessToken, options, (body) =>
    isRecord(body) && typeof body.suggested === "number" && Array.isArray(body.replay)
      ? (body as GiftTermsView)
      : null,
  );
  return result.status === "ok" ? { status: "ok", terms: result.value } : result;
}

// One write. `diary_off` and, for the press, `appointment_state` with its detail are the refusals of its own.
async function write(
  method: Exclude<Method, "GET" | "DELETE">,
  route: string,
  accessToken: string,
  options: Options,
  body: unknown,
): Promise<{ status: "ok"; body: unknown } | PressFailure> {
  const result = await send(method, route, accessToken, options, 200, body);
  if (result.status === "error") return { status: result.tooMany ? "too_many" : "error" };
  if (result.status !== "refused") return result;
  const [code] = result.types;
  if (code === "diary_off") return { status: "diary_off" };
  const state = code === "appointment_state" ? result.details[0]?.type : null;
  if (state === "gift_off" || state === "gift_not_due") return { status: state };
  return { status: state === "not_started" ? "gift_not_started" : "error" };
}

// The number, the words, and on or off, all three.
export async function saveGiftRule(
  accessToken: string,
  businessId: string,
  request: GiftRuleRequest,
  options: Options = {},
): Promise<{ status: "ok" } | PressFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const result = await write("PUT", `${base(businessId)}/gift`, accessToken, options, request);
  return result.status === "ok" ? { status: "ok" } : result;
}

// One press of "a suggestion from the AI". `suggestion` null: it did not suggest this time. Nothing is saved.
export async function suggestGiftTerms(
  accessToken: string,
  businessId: string,
  language: GiftLanguage,
  options: Options = {},
): Promise<{ status: "ok"; suggestion: SuggestedGift | null } | PressFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const route = `${base(businessId)}/gift/terms/suggest`;
  const result = await write(
    "POST",
    route,
    accessToken,
    { timeoutMs: SUGGEST_TIMEOUT_MS, ...options },
    { language },
  );
  if (result.status !== "ok") return result;
  const body = result.body;
  if (isRecord(body) && (body.suggestion === null || isRecord(body.suggestion))) {
    return { status: "ok", suggestion: body.suggestion as SuggestedGift | null };
  }
  return { status: "error" };
}

// "Given" (true) or its undo on one appointment. The day is read again for what it shows now.
export async function pressGift(
  accessToken: string,
  businessId: string,
  appointmentId: string,
  given: boolean,
  options: Options = {},
): Promise<{ status: "ok" } | PressFailure> {
  if (!UUID_PATTERN.test(businessId) || !UUID_PATTERN.test(appointmentId)) {
    return { status: "error" };
  }
  const route = `${base(businessId)}/appointments/${appointmentId}/gift`;
  const result = await write("POST", route, accessToken, options, { given });
  return result.status === "ok" ? { status: "ok" } : result;
}
