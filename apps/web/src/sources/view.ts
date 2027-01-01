import type { components } from "@aibos/api-contracts";
import type { RelayErrorCode } from "../chat/failure";

// The words of the document upload (T206, T378): which message a refusal gets, which a failed source gets, and what a
// source's status and counts say. No React here; `components/sources-panel.tsx` draws them, and `view.test.ts`
// checks that every key is in both catalogues.
type Schemas = components["schemas"];
export type SourceView = Schemas["SourceView"];
export type EntryKind = Schemas["ReviewKind"];
export type SourceStatus = Schemas["SourceStatus"];
type ApiErrorCode = Schemas["ErrorCode"];

// The codes the API refuses an upload with, each with the words of its own (`Documents.refusal.*`). `tsc` fails
// when the contract gains one that is not here.
type UploadCode = Extract<ApiErrorCode, `file_${string}` | "unavailable" | "upload_limit">;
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
  upload_limit: "uploadLimit",
} as const satisfies Record<UploadCode, string>;

// The rest: what our routes or the API say about the person, not the file. Anything else is "unavailable".
const OTHER: Partial<Record<ApiErrorCode | RelayErrorCode, DocumentRefusal>> = {
  payload_too_large: "fileTooLarge",
  unauthenticated: "signedOut",
  forbidden: "forbidden",
};

export type DocumentRefusal = (typeof OWN)[UploadCode] | "signedOut" | "forbidden";

export function refusalOfUpload(code: string): DocumentRefusal {
  if (Object.hasOwn(OWN, code)) return OWN[code as UploadCode];
  if (Object.hasOwn(OTHER, code)) return OTHER[code as keyof typeof OTHER]!;
  return "unavailable";
}

// Why a file's source failed (`knowledge_sources.failure_code`, `modules/sources/extract.py` and `intake.py`), and
// what to say: a key under `Documents`. What the worker refuses in the file has the words the screen refuses it with.
// A code this page does not know is the general one: a newer API never leaves a failed document without words.
const FAILURES = {
  file_empty: "refusal.fileEmpty",
  file_too_large: "refusal.fileTooLarge",
  file_too_long: "refusal.fileTooLong",
  file_is_image: "refusal.fileIsImage",
  file_no_text: "refusal.fileNoText",
  file_encrypted: "refusal.fileEncrypted",
  file_type_unsupported: "refusal.fileTypeUnsupported",
  file_unreadable: "refusal.fileUnreadable",
  duplicate: "failure.duplicate",
  upload_missing: "failure.uploadMissing",
  upload_unfinished: "failure.uploadUnfinished",
  storage_unavailable: "failure.storageUnavailable",
  model_unavailable: "failure.modelUnavailable",
  model_budget: "failure.modelBudget",
  model_refused: "failure.modelRefused",
  model_failed: "failure.modelFailed",
  model_cut_off: "failure.modelCutOff",
  timed_out: "failure.timedOut",
  internal_error: "failure.internalError",
} as const;
export type FailureWords = (typeof FAILURES)[keyof typeof FAILURES];

export function failureOf(code: string | null): FailureWords {
  return code !== null && Object.hasOwn(FAILURES, code)
    ? FAILURES[code as keyof typeof FAILURES]
    : "failure.internalError";
}

// Why the reading of this file's source refused it, or failed; null while it has not, or it ended another way. The
// upload's own card keeps saying it (T378): the row that says it may be off the screen.
export function readingFailure(id: string, sources: readonly SourceView[]): FailureWords | null {
  const row = sources.find((one) => one.id === id);
  return row?.status === "failed" ? failureOf(row.failure_code) : null;
}

// A reading is going on. A stalled one is not: nothing moves it.
export const isActive = (source: Pick<SourceView, "status">): boolean =>
  source.status === "queued" || source.status === "reading";
// It will still change by itself, so the screen asks again every 2 seconds: also a file not yet said to be here
// (`uploading`, which after 15 minutes the API shows as unfinished).
export const isPending = (source: Pick<SourceView, "status">): boolean =>
  source.status === "uploading" || isActive(source);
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

// The list with the row our own upload was answered with (`upload.ts`). A row the list already has is replaced only
// while it waits for its file (or was shown as unfinished and "finished" was said after all): from then on the list's
// own poll is newer than an answer kept from before.
export function withUploaded(list: SourceView[], one: SourceView): SourceView[] {
  const row = list.find(({ id }) => id === one.id);
  const waits =
    row === undefined ||
    row.status === "uploading" ||
    (row.failure_code === "upload_unfinished" && one.status !== "uploading");
  return waits ? withSource(list, one) : list;
}

// The file types the API reports, as a word for the row.
export const TYPE_WORDS = { pdf: "pdf", docx: "docx", txt: "txt", csv: "csv" } as const;
export const typeOf = (type: string | null): keyof typeof TYPE_WORDS | null =>
  type !== null && Object.hasOwn(TYPE_WORDS, type) ? (type as keyof typeof TYPE_WORDS) : null;

// --- Websites (T207) ---------------------------------------------------------------------------------------------

export const isWebsite = (source: Pick<SourceView, "kind">): boolean => source.kind === "website";

// The codes the API refuses a website with (`Website.refusal.*`). Anything it says that is not here is "unavailable":
// the address was not stored, and nothing more is known.
const WEBSITE_REFUSALS = {
  address_invalid: "addressInvalid",
  website_in_progress: "inProgress",
  upload_limit: "limit",
  unavailable: "unavailable",
  forbidden: "forbidden",
  unauthenticated: "signedOut",
} as const;
// Our routes' codes for "whether it arrived is not known".
const UNSURE = ["api_unreachable", "upstream_error"];
export type WebsiteRefusal =
  (typeof WEBSITE_REFUSALS)[keyof typeof WEBSITE_REFUSALS] | "unsure" | "required";

export function refusalOfWebsite(code: string | null): WebsiteRefusal {
  if (code === null || UNSURE.includes(code)) return "unsure";
  return Object.hasOwn(WEBSITE_REFUSALS, code)
    ? WEBSITE_REFUSALS[code as keyof typeof WEBSITE_REFUSALS]
    : "unavailable";
}

// Why a website's reading failed (`knowledge_sources.failure_code`, `modules/sources/website_job.py`), and what to say.
// A website has its own words for every code, the model's too: a file's say "upload the file again".
const WEBSITE_FAILURES = {
  address_invalid: "addressInvalid",
  website_unreachable: "unreachable",
  blocked_address: "blocked",
  website_off_domain: "offDomain",
  website_robots: "robots",
  website_not_html: "notHtml",
  website_no_text: "noText",
  model_unavailable: "modelUnavailable",
  model_budget: "modelBudget",
  model_refused: "modelRefused",
  model_failed: "modelFailed",
  model_cut_off: "modelCutOff",
  timed_out: "timedOut",
  internal_error: "internalError",
} as const;
export type WebsiteFailureWords = (typeof WEBSITE_FAILURES)[keyof typeof WEBSITE_FAILURES];

export function websiteFailureOf(code: string | null): WebsiteFailureWords {
  return code !== null && Object.hasOwn(WEBSITE_FAILURES, code)
    ? WEBSITE_FAILURES[code as keyof typeof WEBSITE_FAILURES]
    : "internalError";
}

// How an address that was given came out, in words: new (`duplicate` false), or an address already in the list. `before`
// is that row as the screen had it. An address being read ("again"): the reading carries on. One that had failed or got
// stuck ("restarted"): the API started a new reading, which is not a carrying on. Anything else of a duplicate (the list
// was out of date) is "already read".
export function addedAs(
  before: Pick<SourceView, "status"> | undefined,
  result: { source: Pick<SourceView, "status">; duplicate: boolean },
): { duplicate: boolean; again: boolean; restarted: boolean } {
  const known = result.duplicate && before !== undefined;
  return {
    duplicate: result.duplicate,
    again: known && isActive(before),
    restarted: known && !isActive(before) && isActive(result.source),
  };
}

// Has the reading of this source ended (done, failed or stuck) in the list as it is now? The form's "added, reading
// starts" line is said only until it has (T207 review U3). A source not in the list is not over.
export const readingOver = (id: string, sources: readonly Pick<SourceView, "id" | "status">[]) =>
  sources.some((one) => one.id === id && !isActive(one));

// What a screen reader hears when a reading that was going on ends: done, failed or stuck. A stuck website has words of
// its own (`Website.announce.stalled`): a website is read again from its address, never "uploaded again" (T207 review U2).
export type Heard = "done" | "failed" | "stalled" | "stalledWebsite";
export function heardOf(source: Pick<SourceView, "kind" | "status">): Heard {
  if (source.status === "stalled") return isWebsite(source) ? "stalledWebsite" : "stalled";
  return source.status === "failed" ? "failed" : "done";
}

// A failed or stalled website can be read again from its stored address (T207 review U5).
export const canReadAgain = (source: Pick<SourceView, "kind" | "status" | "address">): boolean =>
  isWebsite(source) &&
  (source.status === "failed" || source.status === "stalled") &&
  source.address !== null;

// Is `iso` (a moment) on the same calendar day as `now` in the business's time zone? "נקרא היום" says it.
export function isToday(iso: string, now: Date, timeZone: string): boolean {
  const day = new Intl.DateTimeFormat("en-CA", { timeZone, dateStyle: "short" });
  const then = new Date(iso);
  return !Number.isNaN(then.getTime()) && day.format(then) === day.format(now);
}

// The Brain's kinds in the order a sentence lists them.
const KIND_ORDER: readonly EntryKind[] = [
  "location",
  "hours",
  "service",
  "employee",
  "policy",
  "faq",
  "preferences",
];

// What the setup chat says of a source that ended (a file or a website), worked out from its row alone: never from a
// model (ADR-025 decision 6). Null for one that is still going on, or stalled (nothing ended it).
export type Said =
  | { kind: "found"; total: number; kinds: { kind: EntryKind; count: number }[] }
  | { kind: "nothing" }
  | { kind: "failed"; website: true; words: WebsiteFailureWords }
  | { kind: "failed"; website: false; words: FailureWords };

export function saidOf(source: SourceView): Said | null {
  if (source.status === "failed") {
    return isWebsite(source)
      ? { kind: "failed", website: true, words: websiteFailureOf(source.failure_code) }
      : { kind: "failed", website: false, words: failureOf(source.failure_code) };
  }
  if (source.status !== "done") return null;
  if (source.suggested_count <= 0) return { kind: "nothing" };
  const kinds = KIND_ORDER.flatMap((kind) => {
    const count = source.suggested_kinds[kind] ?? 0;
    return count > 0 ? [{ kind, count }] : [];
  });
  return { kind: "found", total: source.suggested_count, kinds };
}

// When a source ended, for the chat's order: the time it finished, else the last time its row changed.
export const endedAt = (source: SourceView): string => source.finished_at ?? source.updated_at;

// The page of a website suggestion, as the owner reads it: the host and the path, with no scheme, no query and no
// fragment. The stored address is percent-encoded; it is shown decoded when the decoded text holds no control or
// direction mark (one could reorder the line or pass for another path). Anything that is not an http(s) address is
// shown as it is.
export function placeOf(place: string): string {
  let url: URL;
  try {
    url = new URL(place);
  } catch {
    return place;
  }
  if (url.protocol !== "http:" && url.protocol !== "https:") return place;
  const path = url.pathname === "/" ? "" : url.pathname;
  const plain = `${url.host}${path}`;
  try {
    const decoded = decodeURIComponent(plain);
    return /[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]/u.test(decoded) ? plain : decoded;
  } catch {
    return plain;
  }
}

// The address the form starts with: the Brain's website, when it plainly is an address. This is a hint for a field the
// person can change, never the rule: the API decides what an address may be (`modules/sources/website.py`), and says so
// when this one is not.
export function prefillAddress(website: string | null | undefined): string {
  const typed = (website ?? "").trim();
  if (typed === "" || typed.length > 2000 || /\s/.test(typed)) return "";
  const match = /^(?:https?:\/\/)?([^/:@?#]+)(?:[/?#].*)?$/i.exec(typed);
  const host = match?.[1] ?? "";
  if (!host.includes(".") || host.endsWith(".") || /^[0-9.]+$/.test(host)) return "";
  return typed;
}
