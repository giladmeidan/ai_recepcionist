import "server-only";
import type { components } from "@aibos/api-contracts";
import { UUID_PATTERN } from "../business/id";
import { isRecord, read, type ReadFailure } from "./call";
import type { Options } from "./request";

// The dashboard's numbers (T366): the last 7 days, the same stretch a week earlier, and the WhatsApp bookings of today
// and tomorrow. Types are the contract's; the guard is shallow, the API checked every field. It holds customers' names:
// nothing of it is logged.
export type Overview = components["schemas"]["OverviewView"];

function toOverview(body: unknown): Overview | null {
  if (!isRecord(body) || typeof body.has_chats !== "boolean") return null;
  const { week, today, previous } = body;
  if (!isRecord(week) || !Array.isArray(week.days)) return null;
  if (!isRecord(today) || !Array.isArray(today.items) || typeof body.tomorrow !== "number") {
    return null;
  }
  return previous === null || isRecord(previous) ? (body as Overview) : null;
}

// Any member.
export async function readBusinessOverview(
  accessToken: string,
  businessId: string,
  options: Options = {},
): Promise<{ status: "ok"; overview: Overview } | ReadFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const route = `/v1/businesses/${businessId}/overview`;
  const result = await read(route, accessToken, options, toOverview);
  return result.status === "ok" ? { status: "ok", overview: result.value } : result;
}
