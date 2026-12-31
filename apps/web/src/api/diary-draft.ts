import "server-only";
import type { components } from "@aibos/api-contracts";
import { UUID_PATTERN } from "../business/id";
import { isRecord, logShape, read, type ReadFailure } from "./call";
import { writeDiary, type DiaryFailure, type Unchecked } from "./diary";
import type { Method, Options } from "./request";

// The draft of our diary (T351). Types are the contract's; the guards are shallow, the API checked every field.
// Nothing here logs a body: it holds names and the owner's own words.
type Schemas = components["schemas"];

export type DraftStatus = Schemas["DraftStatus"];
export type DraftView = Schemas["DraftView"];
export type DraftConfirmed = Schemas["DraftConfirmed"];

// The API reads the notes with a model, for up to 60 seconds.
export const MAKE_TIMEOUT_MS = 75_000;

const ITEM_ID = new RegExp(
  `^(cancel|(hours|services|length):${UUID_PATTERN.source.replace(/^\^|\$$/g, "")})$`,
  "i",
);

const route = (businessId: string, path = "") => `/v1/businesses/${businessId}/diary/draft${path}`;

const isView = (body: unknown): body is DraftView =>
  isRecord(body) && Array.isArray(body.people) && Array.isArray(body.open_items);

export async function readDraftStatus(
  accessToken: string,
  businessId: string,
  options: Options = {},
): Promise<{ status: "ok"; draft: DraftStatus } | ReadFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const result = await read(route(businessId), accessToken, options, (body) =>
    isRecord(body) && typeof body.offer === "boolean" && typeof body.allowed === "boolean"
      ? (body as DraftStatus)
      : null,
  );
  return result.status === "ok" ? { status: "ok", draft: result.value } : result;
}

async function answered<T>(
  method: Exclude<Method, "GET">,
  path: string,
  accessToken: string,
  businessId: string,
  options: Options,
  expected: number | number[],
  parse: (body: unknown) => T | null,
  body?: unknown,
): Promise<{ status: "ok"; value: T } | DiaryFailure | Unchecked> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const to = route(businessId, path);
  const result = await writeDiary(method, to, accessToken, options, expected, body);
  if (result.status !== "ok") return result;
  const value = parse(result.body);
  if (value !== null) return { status: "ok", value };
  logShape(method, to, [expected].flat()[0]!);
  return { status: "error" };
}

const view = (body: unknown) => (isView(body) ? body : null);
const nothing = () => true;

// 200 is a draft that was already there: pressing again makes no second one.
export const makeDraft = (
  accessToken: string,
  businessId: string,
  request: Schemas["DraftRequest"],
  options: Options = {},
) =>
  answered(
    "POST",
    "",
    accessToken,
    businessId,
    { timeoutMs: MAKE_TIMEOUT_MS, ...options },
    [201, 200],
    view,
    request,
  );

export async function answerDraftItem(
  accessToken: string,
  businessId: string,
  itemId: string,
  answer: unknown,
  options: Options = {},
) {
  if (!ITEM_ID.test(itemId)) return { status: "error" } as const;
  const path = `/items/${encodeURIComponent(itemId)}`;
  return answered("PUT", path, accessToken, businessId, options, 200, view, answer);
}

export async function setDraftPerson(
  accessToken: string,
  businessId: string,
  employeeId: string,
  included: boolean,
  options: Options = {},
) {
  if (!UUID_PATTERN.test(employeeId)) return { status: "error" } as const;
  const path = `/people/${employeeId}`;
  return answered("PUT", path, accessToken, businessId, options, 200, view, { included });
}

export const declineDraft = (accessToken: string, businessId: string, options: Options = {}) =>
  answered("POST", "/decline", accessToken, businessId, options, 204, nothing);

export const discardDraft = (accessToken: string, businessId: string, options: Options = {}) =>
  answered("POST", "/discard", accessToken, businessId, options, 204, nothing);

export const confirmDraft = (accessToken: string, businessId: string, options: Options = {}) =>
  answered("POST", "/confirm", accessToken, businessId, options, 200, (body) =>
    isRecord(body) && Array.isArray(body.added) && Array.isArray(body.lengths)
      ? (body as DraftConfirmed)
      : null,
  );
