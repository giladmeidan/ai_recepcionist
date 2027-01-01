import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import en from "../../messages/en.json";
import he from "../../messages/he.json";
import {
  addedAs,
  canReadAgain,
  failureOf,
  heardOf,
  isActive,
  isPending,
  isToday,
  notAdded,
  placeOf,
  prefillAddress,
  readingFailure,
  readingOver,
  refusalOfUpload,
  refusalOfWebsite,
  saidOf,
  typeOf,
  websiteFailureOf,
  withSource,
  withUploaded,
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

// Every code the start of an upload is refused with has a message of its own, in both languages.
const CODES = [
  "file_empty",
  "file_too_large",
  "file_type_unsupported",
  "unavailable",
  "upload_limit",
] as const;

// Every code a file's source can fail with: the refusals the worker finds in the bytes (the API's own list), what
// happened to the upload or the storage, and the reading's own.
const REFUSALS = [
  ...readFileSync(
    path.resolve(import.meta.dirname, "../../../api/src/aibos_api/modules/sources/limits.py"),
    "utf8",
  )
    .split("class Refusal(StrEnum):")[1]!
    .split("\n\n\n")[0]!
    .matchAll(/= "(file_[a-z_]+)"/g),
].map((found) => found[1]!);
const FAILED = [
  ...REFUSALS,
  "duplicate",
  "upload_missing",
  "upload_unfinished",
  "storage_unavailable",
  "model_unavailable",
  "model_budget",
  "model_refused",
  "model_failed",
  "model_cut_off",
  "timed_out",
  "internal_error",
];

const at = (catalogue: unknown, key: string) =>
  key.split(".").reduce((value, part) => (value as Record<string, unknown>)?.[part], catalogue);

describe.each([
  ["he", he],
  ["en", en],
] as const)("the words of an upload in %s", (_locale, catalogue) => {
  const refusals = catalogue.Documents.refusal as Record<string, string>;

  it("each refusal before the upload has its own message", () => {
    const keys = CODES.map((code) => refusalOfUpload(code));
    expect(new Set(keys).size).toBe(CODES.length);
    for (const key of keys) expect(refusals[key], key).toBeTruthy();
  });

  it("a person's refusals and a code that is not known have words too", () => {
    for (const code of ["unauthenticated", "forbidden", "payload_too_large", "nope"]) {
      expect(refusals[refusalOfUpload(code)], code).toBeTruthy();
    }
    expect(refusalOfUpload("payload_too_large")).toBe("fileTooLarge");
    expect(refusalOfUpload("unauthenticated")).toBe("signedOut");
    expect(refusalOfUpload("internal_error")).toBe("unavailable");
  });

  it("each failure a file's source can end with has words of its own, and one it cannot, too", () => {
    expect(REFUSALS).toHaveLength(8);
    const keys = FAILED.map(failureOf);
    expect(new Set(keys).size).toBe(FAILED.length);
    for (const key of [...keys, failureOf("something_new"), failureOf(null)]) {
      expect(at(catalogue.Documents, key), key).toBeTruthy();
    }
    expect(failureOf("something_new")).toBe("failure.internalError");
  });

  it("a refusal never invites a photo", () => {
    for (const text of Object.values(refusals)) expect(text).not.toMatch(/צלמ|תצלו|photo|snap/i);
  });
});

describe("what is shown of a source", () => {
  it("one being uploaded, queued or read is asked about again; only the last two are being read", () => {
    const all = ["uploading", "queued", "reading", "done", "failed", "stalled"] as const;
    expect(all.filter((status) => isPending({ status }))).toEqual([
      "uploading",
      "queued",
      "reading",
    ]);
    expect(all.filter((status) => isActive({ status }))).toEqual(["queued", "reading"]);
  });

  it("an upload's own answer adds its row, and replaces it only while it waits for the file", () => {
    const sent = source({ status: "queued" });
    const uploading = source({ status: "uploading" });
    const unfinished = source({ status: "failed", failure_code: "upload_unfinished" });
    const done = source({ status: "done" });
    expect(withUploaded([], uploading)).toEqual([uploading]);
    expect(withUploaded([uploading], sent)).toEqual([sent]);
    // Accepted at any age: "finished" said late moves a source the list already showed as unfinished.
    expect(withUploaded([unfinished], sent)).toEqual([sent]);
    // The list has moved on: the answer kept from before must not take it back.
    expect(withUploaded([done], sent)).toEqual([done]);
    expect(withUploaded([unfinished], uploading)).toEqual([unfinished]);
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

// --- Websites (T207) ---

describe.each([
  ["he", he],
  ["en", en],
] as const)("the words of a website in %s", (_locale, catalogue) => {
  const refusals = catalogue.Website.refusal as Record<string, string>;
  const failures = catalogue.Website.failure as Record<string, string>;

  it("each code the API refuses an address with has a message of its own; one it does not know has the general one", () => {
    const codes = [
      "address_invalid",
      "website_in_progress",
      "upload_limit",
      "unavailable",
      "forbidden",
      "unauthenticated",
    ];
    const keys = codes.map(refusalOfWebsite);
    expect(new Set(keys).size).toBe(codes.length);
    for (const key of [...keys, "unsure", "required"]) expect(refusals[key], key).toBeTruthy();
    expect(refusalOfWebsite("internal_error")).toBe("unavailable");
    // A dropped connection may have come after the address was stored: not "nothing was saved".
    for (const code of [null, "api_unreachable", "upstream_error"]) {
      expect(refusalOfWebsite(code)).toBe("unsure");
    }
  });

  it("each code a reading can fail with has its own words, and one that is not known has the general ones", () => {
    const codes = [
      "address_invalid",
      "website_unreachable",
      "blocked_address",
      "website_off_domain",
      "website_robots",
      "website_not_html",
      "website_no_text",
      "model_unavailable",
      "model_budget",
      "model_refused",
      "model_failed",
      "model_cut_off",
      "timed_out",
      "internal_error",
    ];
    for (const code of codes) expect(failures[websiteFailureOf(code)], code).toBeTruthy();
    expect(new Set(codes.map(websiteFailureOf)).size).toBe(codes.length);
    expect(websiteFailureOf("something_new")).toBe("internalError");
    expect(websiteFailureOf(null)).toBe("internalError");
  });

  it("a page that needs JavaScript offers the upload of a file; none of them invites an upload of a file's words for a website", () => {
    expect(failures.noText).toMatch(catalogue === he ? /כקובץ/ : /as a file/);
    for (const text of Object.values(failures))
      expect(text).not.toMatch(/the file again|הקובץ שוב/);
  });
});

describe("what is shown of a website", () => {
  it("'read today' is the same calendar day in the business's own time zone", () => {
    const now = new Date("2026-12-07T23:30:00Z"); // 01:30 on the 8th in Jerusalem
    expect(isToday("2026-12-07T22:30:00Z", now, "Asia/Jerusalem")).toBe(true); // 00:30 on the 8th
    expect(isToday("2026-12-07T21:30:00Z", now, "Asia/Jerusalem")).toBe(false); // 23:30 on the 7th
    expect(isToday("2026-12-07T21:30:00Z", now, "UTC")).toBe(true);
    expect(isToday("not a time", now, "UTC")).toBe(false);
  });

  it("the page of a suggestion is the host and the path, with no scheme, query or link", () => {
    expect(placeOf("https://dana-salon.example/prices?ref=nav")).toBe("dana-salon.example/prices");
    expect(placeOf("https://dana-salon.example/")).toBe("dana-salon.example");
    expect(
      placeOf("https://dana-salon.example/%D7%9E%D7%97%D7%99%D7%A8%D7%95%DB%AF"),
    ).not.toContain("%25");
    expect(placeOf("https://dana.example/%D7%9E%D7%97%D7%99%D7%A8")).toBe("dana.example/מחיר");
    expect(placeOf("not an address")).toBe("not an address");
    expect(placeOf("javascript:alert(1)")).toBe("javascript:alert(1)");
  });

  it("a path with a control or direction mark stays encoded, so it cannot reorder the line or pass for another", () => {
    expect(placeOf("https://dana.example/a%E2%80%AEb")).toBe("dana.example/a%E2%80%AEb");
    expect(placeOf("https://dana.example/a%0Ab")).toBe("dana.example/a%0Ab");
    expect(placeOf("https://dana.example/%E0%A4%A")).toBe("dana.example/%E0%A4%A"); // not valid UTF-8
  });

  it("the form starts with the Brain's website only when it plainly is an address", () => {
    expect(prefillAddress("www.dana.co.il")).toBe("www.dana.co.il");
    expect(prefillAddress(" https://dana.co.il/he ")).toBe("https://dana.co.il/he");
    for (const bad of [
      null,
      undefined,
      "",
      "אין לנו אתר",
      "dana",
      "127.0.0.1",
      "http://10.0.0.1/x",
      "a b.co.il",
      "dana.",
      "x".repeat(2001) + ".co",
    ]) {
      expect(prefillAddress(bad), String(bad)).toBe("");
    }
  });

  it("what the chat says of a source comes from its row: kinds in the Brain's order, nothing, or why it failed", () => {
    const done = source({
      kind: "website",
      suggested_count: 5,
      suggested_kinds: { policy: 1, service: 3, hours: 1, mystery: 4 },
    });
    expect(saidOf(done)).toEqual({
      kind: "found",
      total: 5,
      kinds: [
        { kind: "hours", count: 1 },
        { kind: "service", count: 3 },
        { kind: "policy", count: 1 },
      ],
    });
    expect(saidOf(source({ suggested_count: 0 }))).toEqual({ kind: "nothing" });
    expect(
      saidOf(source({ kind: "website", status: "failed", failure_code: "website_no_text" })),
    ).toEqual({ kind: "failed", website: true, words: "noText" });
    expect(saidOf(source({ status: "failed", failure_code: "model_cut_off" }))).toEqual({
      kind: "failed",
      website: false,
      words: "failure.modelCutOff",
    });
    for (const status of ["queued", "reading", "stalled"] as const) {
      expect(saidOf(source({ status }))).toBeNull();
    }
  });
});

describe("asking again, reading again, and what a screen reader hears (T207 review U2, U3, U5, Q11)", () => {
  it("an address in the list: being read carries on, a failed or stuck one starts anew, a new one is new", () => {
    const queued = source({ kind: "website", status: "queued" });
    const reading = source({ kind: "website", status: "reading" });
    const failed = source({ kind: "website", status: "failed" });
    const stalled = source({ kind: "website", status: "stalled" });
    expect(addedAs(undefined, { source: queued, duplicate: false })).toEqual({
      duplicate: false,
      again: false,
      restarted: false,
    });
    for (const before of [queued, reading]) {
      expect(addedAs(before, { source: before, duplicate: true })).toEqual({
        duplicate: true,
        again: true,
        restarted: false,
      });
    }
    for (const before of [failed, stalled]) {
      expect(addedAs(before, { source: queued, duplicate: true })).toEqual({
        duplicate: true,
        again: false,
        restarted: true,
      });
    }
    // The list was out of date: a duplicate that the screen did not have is only "already there".
    expect(addedAs(undefined, { source: queued, duplicate: true })).toEqual({
      duplicate: true,
      again: false,
      restarted: false,
    });
    // A done site read once more is a new reading (a new row), not a duplicate.
    expect(
      addedAs(source({ kind: "website", status: "done" }), { source: queued, duplicate: false }),
    ).toEqual({ duplicate: false, again: false, restarted: false });
  });

  it("a stuck website is announced in a website's words; everything else in the document's", () => {
    expect(heardOf(source({ kind: "website", status: "stalled" }))).toBe("stalledWebsite");
    expect(heardOf(source({ kind: "file", status: "stalled" }))).toBe("stalled");
    expect(heardOf(source({ kind: "website", status: "failed" }))).toBe("failed");
    expect(heardOf(source({ kind: "website", status: "done" }))).toBe("done");
  });

  it("only a failed or stuck website that has its address can be read again", () => {
    const site = (over: Partial<SourceView>) =>
      source({ kind: "website", address: "https://dana.example/", ...over });
    expect(canReadAgain(site({ status: "failed" }))).toBe(true);
    expect(canReadAgain(site({ status: "stalled" }))).toBe(true);
    for (const status of ["queued", "reading", "done"] as const) {
      expect(canReadAgain(site({ status }))).toBe(false);
    }
    expect(canReadAgain(site({ status: "failed", address: null }))).toBe(false);
    expect(canReadAgain(source({ status: "failed" }))).toBe(false); // a file
  });

  it("the 'added, reading starts' line is over once that source's row is done, failed or stuck", () => {
    const list = (status: SourceView["status"]) => [
      source({ id: "a" }),
      source({ id: "b", status }),
    ];
    for (const status of ["done", "failed", "stalled"] as const) {
      expect(readingOver("b", list(status))).toBe(true);
    }
    for (const status of ["queued", "reading"] as const) {
      expect(readingOver("b", list(status))).toBe(false);
    }
    // The row that is done is another: this one is not in the list yet.
    expect(readingOver("c", list("done"))).toBe(false);
  });

  it("a file's reading that ended refused says why; no other ending does", () => {
    const list = (status: SourceView["status"]) => [
      source({ id: "a", status: "failed", failure_code: "duplicate" }),
      source({ id: "b", status, failure_code: "file_encrypted" }),
    ];
    expect(readingFailure("b", list("failed"))).toBe("refusal.fileEncrypted");
    for (const status of ["uploading", "queued", "reading", "done", "stalled"] as const) {
      expect(readingFailure("b", list(status)), status).toBeNull();
    }
    expect(readingFailure("c", list("failed"))).toBeNull();
  });
});
