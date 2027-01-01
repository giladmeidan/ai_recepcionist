import "server-only";
import type { components } from "@aibos/api-contracts";
import { UUID_PATTERN } from "../business/id";
import { isRecord, logShape, read, type ReadFailure } from "./call";
import { apiRequest, logFailure, type Options } from "./request";

// The uploaded documents of a business (T206): the list, read by the pages and by the poll, and the two calls of an
// upload (T378; the file itself goes from the browser straight to storage, never through here). Types are the
// contract's; the guard is shallow, the API checked every field.
type Schemas = components["schemas"];
export type SourceView = Schemas["SourceView"];
export type SourceStatus = Schemas["SourceStatus"];
export type UploadedSource = Schemas["UploadedSource"];
export type StartedUpload = Schemas["StartedUpload"];

const STATUSES: readonly SourceStatus[] = [
  "uploading",
  "queued",
  "reading",
  "done",
  "failed",
  "stalled",
];

function toList(value: unknown): SourceView[] | null {
  if (!isRecord(value) || !Array.isArray(value.sources)) return null;
  const sound = value.sources.every(
    (one) =>
      isRecord(one) &&
      typeof one.id === "string" &&
      typeof one.name === "string" &&
      STATUSES.includes(one.status as SourceStatus),
  );
  return sound ? (value.sources as SourceView[]) : null;
}

// The uploaded documents, newest first. Every member may read.
export async function readSources(
  accessToken: string,
  businessId: string,
  options: Options = {},
): Promise<{ status: "ok"; sources: SourceView[] } | ReadFailure> {
  if (!UUID_PATTERN.test(businessId)) return { status: "error" };
  const result = await read(`/v1/businesses/${businessId}/sources`, accessToken, options, toList);
  return result.status === "ok" ? { status: "ok", sources: result.value } : result;
}

// What one call of an upload came to. `refused` is what the browser is to be told: the API's status, code and request
// id, never its words. No answer is 503 `api_unreachable`; an answer that is not ours is 502 `upstream_error`.
export type UploadCall<T> =
  | { status: "ok"; value: T }
  | { status: "refused"; httpStatus: number; code: string; requestId?: string };

const SAFE_TOKEN = /^[A-Za-z0-9._-]{1,64}$/;
const plain = (value: unknown): string | undefined =>
  typeof value === "string" && SAFE_TOKEN.test(value) ? value : undefined;

// A body is never logged: the start's holds the signed address, a secret while it lives.
async function uploadCall<T>(
  route: string,
  accessToken: string,
  options: Options,
  expected: number,
  parse: (body: unknown) => T | null,
  body?: unknown,
): Promise<UploadCall<T>> {
  const answer = await apiRequest("POST", route, accessToken, options, body);
  if (answer.kind === "none") {
    return { status: "refused", httpStatus: 503, code: "api_unreachable" };
  }
  const odd = { status: "refused", httpStatus: 502, code: "upstream_error" } as const;
  if (answer.kind === "redirect") return odd;
  if (answer.status === expected) {
    const value = parse(answer.body);
    if (value !== null) return { status: "ok", value };
    logShape("POST", route, expected);
    return odd;
  }
  logFailure("POST", route, answer);
  const error = isRecord(answer.body) && isRecord(answer.body.error) ? answer.body.error : null;
  const code = plain(error?.code);
  if (code === undefined || answer.status < 400) return odd;
  const requestId = plain(error?.request_id);
  return {
    status: "refused",
    httpStatus: answer.status,
    code,
    ...(requestId === undefined ? {} : { requestId }),
  };
}

const toSource = (value: unknown): SourceView | null =>
  isRecord(value) &&
  typeof value.id === "string" &&
  typeof value.name === "string" &&
  STATUSES.includes(value.status as SourceStatus)
    ? (value as SourceView)
    : null;

function toStarted(value: unknown): StartedUpload | null {
  if (!isRecord(value) || !isRecord(value.upload)) return null;
  const source = toSource(value.source);
  const { url, headers, expires_at } = value.upload;
  if (source === null || typeof url !== "string" || typeof expires_at !== "string") return null;
  if (!isRecord(headers) || !Object.values(headers).every((one) => typeof one === "string")) {
    return null;
  }
  return { source, upload: { url, headers: headers as Record<string, string>, expires_at } };
}

// Starts an upload: the source as `uploading` and the signed address to put the file to. The API decides who may.
export async function startUpload(
  accessToken: string,
  businessId: string,
  file: { name: string; size: number },
  options: Options = {},
): Promise<UploadCall<StartedUpload>> {
  const route = `/v1/businesses/${businessId}/sources/uploads`;
  return uploadCall(route, accessToken, options, 201, toStarted, file);
}

// Says the file is in storage: the source is queued to be read. Safe to say again.
export async function finishUpload(
  accessToken: string,
  businessId: string,
  sourceId: string,
  options: Options = {},
): Promise<UploadCall<SourceView>> {
  const route = `/v1/businesses/${businessId}/sources/uploads/${sourceId}/finished`;
  return uploadCall(route, accessToken, options, 200, toSource);
}

// What asking for a website came to. `refused`: nothing was stored; `code` is the envelope's, and null when no answer
// came (then whether it was stored is not known). The address itself is never logged (a log line holds a route, a
// status and a code).
export type WebsiteAdded =
  | { status: "ok"; source: SourceView; duplicate: boolean }
  | { status: "refused"; code: string | null }
  | { status: "unauthenticated" };

export async function addWebsite(
  accessToken: string,
  businessId: string,
  address: string,
  options: Options = {},
): Promise<WebsiteAdded> {
  if (!UUID_PATTERN.test(businessId)) return { status: "refused", code: "not_found" };
  const route = `/v1/businesses/${businessId}/sources/website`;
  const answer = await apiRequest("POST", route, accessToken, options, { address });
  if (answer.kind !== "answer") return { status: "refused", code: null };
  if (answer.status === 401) return { status: "unauthenticated" };
  if (answer.status === 200 || answer.status === 201) {
    const body = answer.body;
    const source = isRecord(body) ? body.source : null;
    if (isRecord(source) && typeof source.id === "string" && typeof source.name === "string") {
      return {
        status: "ok",
        source: source as SourceView,
        duplicate: isRecord(body) && body.duplicate === true,
      };
    }
    console.error(
      "[web] POST /v1/businesses/{id}/sources/website answered with a body that is not ours",
    );
    return { status: "refused", code: null };
  }
  logFailure("POST", route, answer);
  const code = isRecord(answer.body) && isRecord(answer.body.error) ? answer.body.error.code : null;
  return { status: "refused", code: typeof code === "string" ? code : "unavailable" };
}
