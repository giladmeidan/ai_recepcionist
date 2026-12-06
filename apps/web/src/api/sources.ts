import "server-only";
import type { components } from "@aibos/api-contracts";
import { UUID_PATTERN } from "../business/id";
import { isRecord, read, type ReadFailure } from "./call";
import type { Options } from "./request";

// The uploaded documents of a business (T206). The upload itself is not here: the browser posts the file to the
// route handler (`sources/relay.ts`), which holds the session. This is the list, read by the pages and by the
// poll. Types are the contract's; the guard is shallow, the API checked every field.
type Schemas = components["schemas"];
export type SourceView = Schemas["SourceView"];
export type SourceStatus = Schemas["SourceStatus"];
export type UploadedSource = Schemas["UploadedSource"];

const STATUSES: readonly SourceStatus[] = ["queued", "reading", "done", "failed", "stalled"];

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
