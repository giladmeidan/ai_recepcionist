import "server-only";
import type { components } from "@aibos/api-contracts";
import { UUID_PATTERN } from "../business/id";
import { isRecord, read, send, type ReadFailure, type WriteFailure } from "./call";
import type { Options } from "./request";

// "חיוב" (T452): the business's subscription and the buyer's details for a tax invoice. Types are the contract's;
// the guards are shallow, the API checked every field.
type Schemas = components["schemas"];

export type BillingView = Schemas["BillingView"];
export type SubscriptionView = Schemas["SubscriptionView"];
export type AccountView = Schemas["AccountView"];
export type AccountUpdate = Schemas["AccountUpdate"];

const STATUSES: readonly string[] = [
  "trialing",
  "active",
  "past_due",
  "suspended",
  "canceled",
] satisfies SubscriptionView["status"][];

function toView(body: unknown): BillingView | null {
  if (!isRecord(body)) return null;
  if (typeof body.can_edit_account !== "boolean") return null;
  if (typeof body.placeholder_prices !== "boolean") return null;
  const subscription = body.subscription ?? null;
  if (subscription !== null) {
    if (!isRecord(subscription) || !STATUSES.includes(subscription.status as string)) return null;
    if (!Array.isArray(subscription.items) || !isRecord(subscription.period)) return null;
    if (!Array.isArray(subscription.usage)) return null;
  }
  return {
    can_edit_account: body.can_edit_account,
    placeholder_prices: body.placeholder_prices,
    subscription: subscription as SubscriptionView | null,
  };
}

function toAccount(body: unknown): AccountView | null {
  if (!isRecord(body) || typeof body.currency !== "string") return null;
  for (const key of ["legal_name", "tax_number", "address", "billing_email"]) {
    if (body[key] !== null && typeof body[key] !== "string") return null;
  }
  return body as AccountView;
}

const base = (businessId: string) => `/v1/businesses/${businessId}/billing`;

// The subscription and its period, and whether this member may edit the details. Any member.
export async function readBilling(
  accessToken: string,
  businessId: string,
  options: Options = {},
): Promise<{ status: "ok"; view: BillingView } | ReadFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const result = await read(base(businessId), accessToken, options, toView);
  return result.status === "ok" ? { status: "ok", view: result.value } : result;
}

// The billing details. The owner and an administrator only: anyone else gets a 403, which is an error here.
export async function readBillingAccount(
  accessToken: string,
  businessId: string,
  options: Options = {},
): Promise<{ status: "ok"; account: AccountView } | ReadFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const result = await read(`${base(businessId)}/account`, accessToken, options, toAccount);
  return result.status === "ok" ? { status: "ok", account: result.value } : result;
}

// Replaces the four details; an empty one is cleared.
export async function saveBillingAccount(
  accessToken: string,
  businessId: string,
  details: AccountUpdate,
  options: Options = {},
): Promise<{ status: "ok"; account: AccountView } | WriteFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const result = await send(
    "PUT",
    `${base(businessId)}/account`,
    accessToken,
    options,
    200,
    details,
  );
  if (result.status === "refused") return { status: "error" };
  if (result.status !== "ok") return result;
  const account = toAccount(result.body);
  return account === null ? { status: "error" } : { status: "ok", account };
}
