import "server-only";
import type { components } from "@aibos/api-contracts";
import { UUID_PATTERN } from "../business/id";
import { isRecord, logShape, read, send, type ReadFailure } from "./call";
import type { DiaryFailure } from "./diary";
import type { Method, Options } from "./request";

// The salon's waiting list (T394; `diary/waitlist_routes.py`). Types are the contract's; the guards are shallow, the API
// checked every field. Nothing here logs a body: it holds names and phones.
type Schemas = components["schemas"];

export type WaitlistView = Schemas["WaitlistView"];
export type WaitlistRow = Schemas["WaitlistRow"];
export type WaitlistRequest = Schemas["WaitlistRequest"];
export type WaitlistAdded = Schemas["WaitlistAdded"];
export type WaitlistCount = Schemas["WaitlistCount"];

export type WaitlistFailure =
  // 409: the list was turned off, or the salon books through Google now.
  DiaryFailure | { status: "waitlist_off" | "diary_off" };

const base = (businessId: string) => `/v1/businesses/${businessId}/diary/waitlist`;
const known = (...ids: string[]) => ids.every((id) => UUID_PATTERN.test(id));

export async function readWaitlist(
  accessToken: string,
  businessId: string,
  options: Options = {},
): Promise<{ status: "ok"; list: WaitlistView } | ReadFailure> {
  if (!known(businessId)) return { status: "error" };
  const result = await read(base(businessId), accessToken, options, (body) =>
    isRecord(body) && typeof body.on === "boolean" && Array.isArray(body.rows)
      ? (body as WaitlistView)
      : null,
  );
  return result.status === "ok" ? { status: "ok", list: result.value } : result;
}

export async function countWaitlist(
  accessToken: string,
  businessId: string,
  options: Options = {},
): Promise<{ status: "ok"; count: WaitlistCount } | ReadFailure> {
  if (!known(businessId)) return { status: "error" };
  const result = await read(`${base(businessId)}/count`, accessToken, options, (body) =>
    isRecord(body) && typeof body.waiting === "number" && typeof body.fits === "number"
      ? { waiting: body.waiting, fits: body.fits }
      : null,
  );
  return result.status === "ok" ? { status: "ok", count: result.value } : result;
}

async function write(
  method: Exclude<Method, "GET">,
  route: string,
  accessToken: string,
  options: Options,
  expected: number,
  body?: unknown,
): Promise<{ status: "ok"; body: unknown } | WaitlistFailure> {
  const result = await send(method, route, accessToken, options, expected, body);
  if (result.status === "error") return { status: result.tooMany ? "too_many" : "error" };
  if (result.status !== "refused") return result;
  const [code] = result.types;
  if (code === "diary_paused") return { status: "paused" };
  return code === "waitlist_off" || code === "diary_off" ? { status: code } : { status: "error" };
}

// The same number and treatment again replaces the first request; the answer says so, and the days as they are stored.
export async function addToWaitlist(
  accessToken: string,
  businessId: string,
  request: WaitlistRequest,
  options: Options = {},
): Promise<{ status: "ok"; added: WaitlistAdded } | WaitlistFailure> {
  if (!known(businessId)) return { status: "error" };
  const result = await write("POST", base(businessId), accessToken, options, 201, request);
  if (result.status !== "ok") return result;
  const body = result.body;
  if (isRecord(body) && isRecord(body.row) && typeof body.replaced === "boolean") {
    return { status: "ok", added: body as WaitlistAdded };
  }
  logShape("POST", base(businessId), 201);
  return { status: "error" };
}

// "We phoned" about the free time that was shown, or its undo.
export async function markCalled(
  accessToken: string,
  businessId: string,
  waitlistId: string,
  request: Schemas["WaitlistCallRequest"],
  options: Options = {},
): Promise<{ status: "ok" } | WaitlistFailure> {
  if (!known(businessId, waitlistId)) return { status: "error" };
  const route = `${base(businessId)}/${waitlistId}/called`;
  const result = await write("POST", route, accessToken, options, 200, request);
  return result.status === "ok" ? { status: "ok" } : result;
}

export async function removeFromWaitlist(
  accessToken: string,
  businessId: string,
  waitlistId: string,
  options: Options = {},
): Promise<{ status: "ok" } | WaitlistFailure> {
  if (!known(businessId, waitlistId)) return { status: "error" };
  const route = `${base(businessId)}/${waitlistId}`;
  const result = await write("DELETE", route, accessToken, options, 204);
  return result.status === "ok" ? { status: "ok" } : result;
}

export async function switchWaitlist(
  accessToken: string,
  businessId: string,
  on: boolean,
  options: Options = {},
): Promise<{ status: "ok" } | WaitlistFailure> {
  if (!known(businessId)) return { status: "error" };
  const route = `${base(businessId)}/switch`;
  const result = await write("PUT", route, accessToken, options, 200, { on });
  return result.status === "ok" ? { status: "ok" } : result;
}
