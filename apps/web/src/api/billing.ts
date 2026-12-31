import "server-only";
import type { components } from "@aibos/api-contracts";
import { UUID_PATTERN } from "../business/id";
import { isRecord, read, send, type ReadFailure, type WriteFailure } from "./call";
import { apiRequest, logFailure, type Options } from "./request";

// "חיוב" (T452): the business's subscription and the buyer's details for a tax invoice. Types are the contract's;
// the guards are shallow, the API checked every field.
type Schemas = components["schemas"];

export type BillingView = Schemas["BillingView"];
export type SubscriptionView = Schemas["SubscriptionView"];
export type AccountView = Schemas["AccountView"];
export type AccountUpdate = Schemas["AccountUpdate"];
export type PreviewView = Schemas["PreviewView"];
export type StatementView = Schemas["StatementView"];
export type StatementsView = Schemas["StatementsView"];
export type LineView = Schemas["LineView"];
export type PaymentView = Schemas["PaymentView"];
export type CardView = Schemas["CardView"];
// Whether a card can be added here (T460): not at all, at the payment provider, or on the app's marked test page.
export type CardAdding = Schemas["CardResponse"]["adding"];
export type ConsentVersion = Schemas["CardSetupRequest"]["consent_version"];
export type CardSetupState = Schemas["CardSetupState"]["state"];
export type TestCardOutcome = Schemas["TestCardRequest"]["outcome"];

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
    if (!Array.isArray(subscription.usage) || !Array.isArray(subscription.trial_usage)) return null;
    if (subscription.trial_end_day !== null && typeof subscription.trial_end_day !== "string") {
      return null;
    }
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

const isMoney = (value: unknown) => typeof value === "number" && Number.isInteger(value);

function lineOk(line: unknown): boolean {
  return (
    isRecord(line) &&
    typeof line.kind === "string" &&
    isMoney(line.amount_minor) &&
    typeof line.currency === "string"
  );
}

function totalsOk(body: Record<string, unknown>): boolean {
  return (
    typeof body.currency === "string" &&
    isMoney(body.net_minor) &&
    isMoney(body.vat_minor) &&
    isMoney(body.gross_minor) &&
    isMoney(body.vat_basis_points) &&
    isMoney(body.carry_forward_minor) &&
    isRecord(body.period) &&
    Array.isArray(body.lines) &&
    body.lines.every(lineOk) &&
    Array.isArray(body.limits_exceeded)
  );
}

// `preview` is null before a subscription starts.
function toPreview(body: unknown): PreviewView | null | undefined {
  if (!isRecord(body) || !("preview" in body)) return undefined;
  if (body.preview === null) return null;
  const preview = body.preview;
  if (!isRecord(preview) || !totalsOk(preview)) return undefined;
  if (!Array.isArray(preview.usage) || !Array.isArray(preview.trial_usage)) return undefined;
  if (typeof preview.as_of !== "string" || typeof preview.placeholder_prices !== "boolean") {
    return undefined;
  }
  return preview as PreviewView;
}

// What a statement says of its payment (T457): a state and how many tries.
const PAYMENT_STATES: readonly string[] = [
  "paid",
  "checking",
  "retrying",
  "exhausted",
  "refused",
  "held",
  "ready",
  "waiting",
  "nothing_to_charge",
] satisfies PaymentView["state"][];

function paymentOk(payment: unknown): boolean {
  return (
    isRecord(payment) &&
    PAYMENT_STATES.includes(payment.state as string) &&
    typeof payment.attempts === "number"
  );
}

const SETUP_STATES: readonly string[] = [
  "saved",
  "superseded",
  "failed",
  "saving",
] satisfies CardSetupState[];

const ADDING: readonly string[] = ["unavailable", "provider", "test"] satisfies CardAdding[];

// `card` is null until one is saved. Never a token: the API has none to give.
function toCard(body: unknown): { card: CardView | null; adding: CardAdding } | null {
  if (!isRecord(body) || !("card" in body) || !ADDING.includes(body.adding as string)) return null;
  const adding = body.adding as CardAdding;
  if (body.card === null) return { card: null, adding };
  const card = body.card;
  if (
    !isRecord(card) ||
    typeof card.last_four !== "string" ||
    typeof card.provider !== "string" ||
    typeof card.expiry_month !== "number" ||
    typeof card.expiry_year !== "number"
  ) {
    return null;
  }
  return { card: card as CardView, adding };
}

function toStatements(body: unknown): StatementsView | null {
  if (!isRecord(body) || !Array.isArray(body.statements)) return null;
  if (typeof body.placeholder_prices !== "boolean") return null;
  const ok = body.statements.every(
    (statement) =>
      isRecord(statement) &&
      typeof statement.id === "string" &&
      totalsOk(statement) &&
      paymentOk(statement.payment),
  );
  return ok ? (body as StatementsView) : null;
}

// What the current period would cost now (T455). Owner and administrator only. `rateable: false` is the API's
// stable `billing_not_rateable` (a price the catalog lost): the page says so and stays up, it is not a failure of
// the page.
export async function readBillingPreview(
  accessToken: string,
  businessId: string,
  options: Options = {},
): Promise<{ status: "ok"; preview: PreviewView | null; rateable: boolean } | ReadFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const route = `${base(businessId)}/preview`;
  const answer = await apiRequest("GET", route, accessToken, options);
  if (answer.kind !== "answer") return { status: "error" };
  if (answer.status === 401) return { status: "unauthenticated" };
  if (answer.status === 404) return { status: "not_found" };
  if (
    answer.status === 409 &&
    (answer.body as { error?: { code?: unknown } } | null)?.error?.code === "billing_not_rateable"
  ) {
    return { status: "ok", preview: null, rateable: false };
  }
  if (answer.status !== 200) {
    logFailure("GET", route, answer);
    return { status: "error" };
  }
  const preview = toPreview(answer.body);
  return preview === undefined ? { status: "error" } : { status: "ok", preview, rateable: true };
}

// The closed statements, newest first, at most 24. Owner and administrator only.
export async function readBillingStatements(
  accessToken: string,
  businessId: string,
  options: Options = {},
): Promise<{ status: "ok"; view: StatementsView } | ReadFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const result = await read(`${base(businessId)}/statements`, accessToken, options, toStatements);
  return result.status === "ok" ? { status: "ok", view: result.value } : result;
}

// The card on file (T457): its last four digits and expiry, or null, and whether one can be added here (T460).
// Owner and administrator only.
export async function readBillingCard(
  accessToken: string,
  businessId: string,
  options: Options = {},
): Promise<{ status: "ok"; card: CardView | null; adding: CardAdding } | ReadFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const result = await read(`${base(businessId)}/card`, accessToken, options, toCard);
  return result.status === "ok" ? { status: "ok", ...result.value } : result;
}

export type CardFinished =
  { status: "saving"; attemptId: string } | { status: "expired" | "invalid" };
export type TestCardChosen =
  { status: "chosen"; attempt: string } | { status: "expired" | "invalid" };

// `expired` and `invalid`, the two ways an attempt is refused.
const refusal = (status: unknown): { status: "expired" | "invalid" } | null =>
  status === "expired" || status === "invalid" ? { status } : null;

// The owner adds or replaces the card (T460). The attempt is sealed by the API: it travels in request bodies (and
// the web's httpOnly cookie), never in an address.
async function post<T>(
  accessToken: string,
  businessId: string,
  tail: string,
  body: unknown,
  options: Options,
  parse: (answer: Record<string, unknown>) => T | null,
): Promise<{ status: "ok"; value: T } | WriteFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const route = `${base(businessId)}/card/${tail}`;
  const result = await send("POST", route, accessToken, options, 200, body);
  if (result.status === "refused") return { status: "error" };
  if (result.status !== "ok") return result;
  const value = isRecord(result.body) ? parse(result.body) : null;
  return value === null ? { status: "error" } : { status: "ok", value };
}

export function startCardSetup(
  accessToken: string,
  businessId: string,
  consentVersion: ConsentVersion,
  options: Options = {},
) {
  return post(
    accessToken,
    businessId,
    "setup",
    { consent_version: consentVersion },
    options,
    ({ redirect_url, attempt, test_page }) =>
      typeof redirect_url === "string" &&
      typeof attempt === "string" &&
      typeof test_page === "boolean"
        ? { redirectUrl: redirect_url, attempt, testPage: test_page }
        : null,
  );
}

// `saving`: the card is being looked up at the provider. `expired` or `invalid`: nothing was saved.
export function finishCardSetup(
  accessToken: string,
  businessId: string,
  attempt: string,
  options: Options = {},
) {
  return post<CardFinished>(accessToken, businessId, "finish", { attempt }, options, (body) =>
    body.status === "saving" &&
    typeof body.attempt_id === "string" &&
    UUID_PATTERN.test(body.attempt_id)
      ? { status: "saving", attemptId: body.attempt_id }
      : refusal(body.status),
  );
}

// The demo's test page only: the outcome chosen there, sealed into a new attempt.
export function chooseTestCard(
  accessToken: string,
  businessId: string,
  attempt: string,
  outcome: TestCardOutcome,
  options: Options = {},
) {
  const sent = { attempt, outcome };
  return post<TestCardChosen>(accessToken, businessId, "test", sent, options, (body) =>
    body.status === "chosen" && typeof body.attempt === "string"
      ? { status: "chosen", attempt: body.attempt }
      : refusal(body.status),
  );
}

// Where one attempt stands.
export async function readCardSetupState(
  accessToken: string,
  businessId: string,
  attemptId: string,
  options: Options = {},
): Promise<{ status: "ok"; state: CardSetupState } | ReadFailure> {
  if (!UUID_PATTERN.test(businessId) || !UUID_PATTERN.test(attemptId)) return { status: "error" };
  const route = `${base(businessId)}/card/setup/${attemptId}`;
  const result = await read(route, accessToken, options, (body) =>
    isRecord(body) && SETUP_STATES.includes(body.state as string)
      ? (body.state as CardSetupState)
      : null,
  );
  return result.status === "ok" ? { status: "ok", state: result.value } : result;
}
