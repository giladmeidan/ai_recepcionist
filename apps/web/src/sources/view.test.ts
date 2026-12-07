import { describe, expect, it } from "vitest";
import en from "../../messages/en.json";
import he from "../../messages/he.json";
import {
  failureOf,
  isActive,
  notAdded,
  refusalOfUpload,
  typeOf,
  withSource,
  type SourceView,
} from "./view";

const source = (over: Partial<SourceView> = {}): SourceView => ({
  id: "55555555-5555-4555-8555-555555555555",
  kind: "file",
  name: "מחירון.pdf",
  file_type: "pdf",
  size_bytes: 1000,
  status: "done",
  failure_code: null,
  pages: 2,
  characters: 800,
  pages_without_text: 0,
  suggested_count: 0,
  known_count: 0,
  dropped_count: 0,
  over_cap_count: 0,
  rejected_before_count: 0,
  address: null,
  pages_not_read: 0,
  suggested_kinds: {},
  finished_at: null,
  created_at: "2026-12-06T10:00:00Z",
  updated_at: "2026-12-06T10:01:00Z",
  ...over,
});

// Every code the API refuses an upload with has a message of its own, in both languages (criterion 16: a photo, a
// scan, an 11 MB file each get theirs).
const CODES = [
  "file_empty",
  "file_too_large",
  "file_too_long",
  "file_is_image",
  "file_no_text",
  "file_encrypted",
  "file_type_unsupported",
  "file_unreadable",
  "unavailable",
  "upload_in_progress",
  "upload_limit",
] as const;

describe.each([
  ["he", he],
  ["en", en],
] as const)("the words of an upload in %s", (_locale, catalogue) => {
  const refusals = catalogue.Documents.refusal as Record<string, string>;
  const failures = catalogue.Documents.failure as Record<string, string>;

  it("each of the eleven refusal codes has its own message", () => {
    const keys = CODES.map((code) => refusalOfUpload(code));
    expect(new Set(keys).size).toBe(CODES.length);
    for (const key of keys) expect(refusals[key], key).toBeTruthy();
  });

  it("a person's refusals and a code that is not known have words too", () => {
    for (const code of ["unauthenticated", "forbidden", "payload_too_large", "nope", null]) {
      expect(refusals[refusalOfUpload(code)], String(code)).toBeTruthy();
    }
    expect(refusalOfUpload("payload_too_large")).toBe("fileTooLarge");
    expect(refusalOfUpload("unauthenticated")).toBe("signedOut");
    expect(refusalOfUpload("internal_error")).toBe("unavailable");
    // A dropped connection may have come after the server stored the file: not "not saved" (review U5).
    for (const code of [null, "api_unreachable", "upstream_error"]) {
      expect(refusalOfUpload(code)).toBe("unsure");
    }
  });

  it("each failure the job can leave on a source, and one it cannot, has words", () => {
    const codes = [
      "model_unavailable",
      "model_budget",
      "model_refused",
      "model_failed",
      "model_cut_off",
      "timed_out",
      "internal_error",
      "something_new",
      null,
    ];
    for (const code of codes) expect(failures[failureOf(code)], String(code)).toBeTruthy();
    expect(new Set(codes.slice(0, 7).map(failureOf)).size).toBe(7);
  });

  it("a refusal never invites a photo", () => {
    for (const text of Object.values(refusals)) expect(text).not.toMatch(/צלמ|תצלו|photo|snap/i);
  });
});

describe("what is shown of a source", () => {
  it("only a queued or reading one is asked about again", () => {
    expect(
      ["queued", "reading", "done", "failed", "stalled"].map((status) =>
        isActive({ status } as never),
      ),
    ).toEqual([true, true, false, false, false]);
  });

  it("what was not added keeps its reasons apart and leaves out the zeros", () => {
    expect(notAdded(source())).toEqual([]);
    expect(
      notAdded(source({ dropped_count: 2, over_cap_count: 0, rejected_before_count: 1 })),
    ).toEqual([
      { reason: "dropped", count: 2 },
      { reason: "rejectedBefore", count: 1 },
    ]);
  });

  it("a source the poll brings again replaces its row; a new one comes first", () => {
    const a = source();
    const b = source({ id: "66666666-6666-4666-8666-666666666666" });
    expect(withSource([a], source({ status: "failed" }))).toEqual([source({ status: "failed" })]);
    expect(withSource([a], b)).toEqual([b, a]);
  });

  it("the type is the API's, or nothing", () => {
    expect(typeOf("docx")).toBe("docx");
    expect(typeOf("exe")).toBeNull();
    expect(typeOf(null)).toBeNull();
  });
});
