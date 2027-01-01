import "server-only";
import type { components } from "@aibos/api-contracts";
import { UUID_PATTERN } from "../business/id";
import { isRecord, read, type ReadFailure } from "./call";
import { apiRequest, logFailure, type Options } from "./request";

// The uploaded documents of a business (T206). The upload itself is not here: the browser posts the file to the
// route handler (`sources/relay.ts`), which holds the session. This is the list, read by the pages and by the
// poll. Types are the contract's; the guard is shallow, the API checked every field.
type Schemas = components["schemas"];
export type SourceView = Schemas["SourceView"];
export type SourceStatus = Schemas["SourceStatus"];
export type UploadedSource = Schemas["UploadedSource"];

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
