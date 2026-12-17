import "server-only";
import type { components } from "@aibos/api-contracts";
import { UUID_PATTERN } from "../business/id";
import { isRecord, logShape, read, send, type ReadFailure, type WriteFailure } from "./call";
import type { Options } from "./request";

// "חיבורים" (T318): the business's own WhatsApp number, and the three things the owner does with it. Types are the
// contract's; the guards are shallow, the API checked every field. THE TOKEN: it goes to the API in the body of the
// connect and nowhere else. No answer holds it, and nothing here logs a body, so it is in no return value and no log
// line; the caller does not keep it either.
type Schemas = components["schemas"];

export type WhatsappView = Schemas["WhatsappView"];
export type WhatsappNumber = Schemas["WhatsappNumberCard"];
export type ConnectOutcome = Schemas["WhatsappConnectResult"]["outcome"];
export type WhatsappCheckCode = Schemas["WhatsappCheckResult"]["code"];

const STATUSES: readonly string[] = ["connected", "needs_reconnect"];
const OUTCOMES: readonly string[] = [
  "connected",
  "reconnected",
  "not_set_up",
  "token_refused",
  "number_not_found",
  "unavailable",
  "number_taken",
  "second_number",
] satisfies ConnectOutcome[];
const CHECK_CODES: readonly string[] = [
  "ok",
  "token_refused",
  "number_not_found",
  "unreadable",
  "unavailable",
] satisfies WhatsappCheckCode[];

// The simulator's connection (local only) has an account id of this form; it is never the salon's number. The API
// does not send it as `whatsapp`; a card that arrived with one is dropped here all the same.
const SIMULATOR_PREFIX = "sim.";

function toNumber(card: unknown): WhatsappNumber | null {
  if (!isRecord(card) || !STATUSES.includes(card.status as string)) return null;
  if (typeof card.phone_number_id !== "string") return null;
  return card as WhatsappNumber;
}

function toView(body: unknown): WhatsappView | null {
  if (!isRecord(body) || typeof body.configured !== "boolean") return null;
  const simulator = body.simulator === true;
  const card = body.whatsapp ?? null;
  if (card === null) return { configured: body.configured, whatsapp: null, simulator };
  const number = toNumber(card);
  if (number === null) return null;
  const real = number.phone_number_id.startsWith(SIMULATOR_PREFIX) ? null : number;
  return { configured: body.configured, whatsapp: real, simulator };
}

const base = (businessId: string) => `/v1/businesses/${businessId}/channels/whatsapp`;

// The card: whether connecting works on this machine and the number, if any. Any member.
export async function readWhatsapp(
  accessToken: string,
  businessId: string,
  options: Options = {},
): Promise<{ status: "ok"; view: WhatsappView } | ReadFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const result = await read(base(businessId), accessToken, options, toView);
  return result.status === "ok" ? { status: "ok", view: result.value } : result;
}

// "חיבור": Meta is asked about the number with the token, and only an answer for that number stores anything. A
// refusal is an `outcome`, not a failure (nothing was stored).
export async function connectWhatsapp(
  accessToken: string,
  businessId: string,
  number: { phoneNumberId: string; token: string },
  options: Options = {},
): Promise<{ status: "ok"; outcome: ConnectOutcome } | WriteFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const route = `${base(businessId)}/connect`;
  const result = await send("POST", route, accessToken, options, 200, {
    phone_number_id: number.phoneNumberId,
    access_token: number.token,
  });
  if (result.status === "refused") return { status: "error" };
  if (result.status !== "ok") return result;
  const outcome = isRecord(result.body) ? result.body.outcome : undefined;
  if (OUTCOMES.includes(outcome as string)) {
    return { status: "ok", outcome: outcome as ConnectOutcome };
  }
  logShape("POST", route, 200);
  return { status: "error" };
}

// "בדיקת חיבור": what it found. `unavailable` (Meta did not answer) stores nothing.
export async function checkWhatsapp(
  accessToken: string,
  businessId: string,
  options: Options = {},
): Promise<{ status: "ok"; code: WhatsappCheckCode } | WriteFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const route = `${base(businessId)}/check`;
  const result = await send("POST", route, accessToken, options, 200);
  if (result.status === "refused") return { status: "error" };
  if (result.status !== "ok") return result;
  const code = isRecord(result.body) ? result.body.code : undefined;
  if (CHECK_CODES.includes(code as string)) {
    return { status: "ok", code: code as WhatsappCheckCode };
  }
  logShape("POST", route, 200);
  return { status: "error" };
}

// "ניתוק": the sealed token is deleted and the number stops being routed. The answer is empty (204).
export async function disconnectWhatsapp(
  accessToken: string,
  businessId: string,
  options: Options = {},
): Promise<{ status: "ok" } | WriteFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const result = await send("DELETE", base(businessId), accessToken, options, 204);
  if (result.status === "refused") return { status: "error" };
  return result.status === "ok" ? { status: "ok" } : result;
}
