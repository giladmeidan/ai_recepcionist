import type { components } from "@aibos/api-contracts";
import type { RelayErrorCode } from "../chat/failure";

// The words of the document upload (T206): which message a refusal gets, which a failed reading gets, and what a
// source's status and counts say. No React here; `components/sources-panel.tsx` draws them, and `view.test.ts`
// checks that every key is in both catalogues.
type Schemas = components["schemas"];
export type SourceView = Schemas["SourceView"];
export type SourceStatus = Schemas["SourceStatus"];
type ApiErrorCode = Schemas["ErrorCode"];

// The codes the API refuses an upload with, each with the words of its own (`Documents.refusal.*`). `tsc` fails
// when the contract gains one that is not here.
type UploadCode = Extract<
  ApiErrorCode,
  `file_${string}` | "unavailable" | "upload_in_progress" | "upload_limit"
>;
const OWN = {
  file_empty: "fileEmpty",
  file_too_large: "fileTooLarge",
  file_too_long: "fileTooLong",
  file_is_image: "fileIsImage",
  file_no_text: "fileNoText",
  file_encrypted: "fileEncrypted",
  file_type_unsupported: "fileTypeUnsupported",
  file_unreadable: "fileUnreadable",
  unavailable: "unavailable",
  upload_in_progress: "uploadInProgress",
  upload_limit: "uploadLimit",
} as const satisfies Record<UploadCode, string>;

// The rest: what the relay or the API says about the person, not the file. Anything else is "unavailable".
const OTHER: Partial<Record<ApiErrorCode | RelayErrorCode, DocumentRefusal>> = {
  payload_too_large: "fileTooLarge",
  unauthenticated: "signedOut",
  forbidden: "forbidden",
};

export type DocumentRefusal =
  | (typeof OWN)[UploadCode]
  | "signedOut"
  | "forbidden"
  // The connection broke, or the answer was not the API's: the file may have been stored (`isUnclear`,
  // `chat/failure.ts`), so "not saved" would not be true.
  | "unsure";

const UNSURE = ["api_unreachable", "upstream_error"];

export function refusalOfUpload(code: string | null): DocumentRefusal {
  if (code === null || UNSURE.includes(code)) return "unsure";
  if (Object.hasOwn(OWN, code)) return OWN[code as UploadCode];
  if (Object.hasOwn(OTHER, code)) return OTHER[code as keyof typeof OTHER]!;
  return "unavailable";
}

// Why a reading failed (`knowledge_sources.failure_code`, `modules/sources/extract.py`), and what to say. A code this
// page does not know is the general one: a newer API never leaves a failed document without words.
const FAILURES = {
  model_unavailable: "modelUnavailable",
  model_budget: "modelBudget",
  model_refused: "modelRefused",
  model_failed: "modelFailed",
  model_cut_off: "modelCutOff",
  timed_out: "timedOut",
  internal_error: "internalError",
} as const;
export type FailureWords = (typeof FAILURES)[keyof typeof FAILURES];

export function failureOf(code: string | null): FailureWords {
  return code !== null && Object.hasOwn(FAILURES, code)
    ? FAILURES[code as keyof typeof FAILURES]
    : "internalError";
}

// A reading is going on, so the screen asks again every 2 seconds. A stalled one is not: nothing moves it.
export const isActive = (source: Pick<SourceView, "status">): boolean =>
  source.status === "queued" || source.status === "reading";
export const POLL_MS = 2000;

// What a finished reading did not add, with the reason of each; zero ones are left out.
export type NotAdded = { reason: "dropped" | "overCap" | "rejectedBefore"; count: number };
export function notAdded(source: SourceView): NotAdded[] {
  return (
    [
      { reason: "dropped", count: source.dropped_count },
      { reason: "overCap", count: source.over_cap_count },
      { reason: "rejectedBefore", count: source.rejected_before_count },
    ] as const
  ).filter(({ count }) => count > 0);
}

// The list as it is after one source is known: replaced where it is, first where it is new.
export function withSource(list: readonly SourceView[], one: SourceView): SourceView[] {
  return list.some(({ id }) => id === one.id)
    ? list.map((old) => (old.id === one.id ? one : old))
    : [one, ...list];
}

// The file types the API reports, as a word for the row.
export const TYPE_WORDS = { pdf: "pdf", docx: "docx", txt: "txt", csv: "csv" } as const;
export const typeOf = (type: string | null): keyof typeof TYPE_WORDS | null =>
  type !== null && Object.hasOwn(TYPE_WORDS, type) ? (type as keyof typeof TYPE_WORDS) : null;
