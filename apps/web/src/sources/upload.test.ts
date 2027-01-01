import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MAX_FILE_BYTES } from "./limits";
import { createUploader, listForm, type Upload, type UploadPaths } from "./upload";
import type { SourceView } from "./view";

// The browser's end of an upload straight to storage (T378), with our two routes and the storage server stood in for.
const BUSINESS = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d";
const ID = "55555555-5555-4555-8555-555555555555";
const SIGNED = "http://127.0.0.1:54328/documents/b/s?X-Amz-Signature=SECRET-MARKER";
const HEADERS = { "content-type": "application/pdf", "if-none-match": "*" };
const NOW = Date.parse("2027-01-01T10:00:00Z");

const PATHS: UploadPaths = {
  start: "/businesses/b/sources/uploads",
  finished: (id) => `/businesses/b/sources/uploads/${id}/finished`,
};

const view = (over: Partial<SourceView> = {}) =>
  ({ id: ID, name: "price.pdf", status: "uploading", ...over }) as SourceView;

const started = (over: Record<string, unknown> = {}) =>
  Response.json(
    {
      source: view(),
      upload: { url: SIGNED, headers: HEADERS, expires_at: "2027-01-01T10:10:00Z", ...over },
    },
    { status: 201 },
  );
const finished = () => Response.json(view({ status: "queued" }));
const refused = (status: number, code: string) => Response.json({ error: { code } }, { status });

// One fake `XMLHttpRequest` for each PUT: the test says how it ends.
class FakeXhr {
  method = "";
  url = "";
  headers: Record<string, string> = {};
  body: unknown = null;
  status = 0;
  withCredentials = true;
  aborted = false;
  upload: { onprogress: ((event: unknown) => void) | null } = { onprogress: null };
  onload: (() => void) | null = null;
  onerror: (() => void) | null = null;
  onabort: (() => void) | null = null;
  open(method: string, url: string) {
    this.method = method;
    this.url = url;
  }
  setRequestHeader(name: string, value: string) {
    this.headers[name] = value;
  }
  send(body: unknown) {
    this.body = body;
  }
  abort() {
    this.aborted = true;
    this.onabort?.();
  }
  progress(loaded: number, total: number) {
    this.upload.onprogress?.({ lengthComputable: true, loaded, total });
  }
  answer(status: number) {
    this.status = status;
    this.onload?.();
  }
  drop() {
    this.onerror?.();
  }
}

function world(answers: (Response | Error)[]) {
  const calls: { url: string; init: RequestInit }[] = [];
  const puts: FakeXhr[] = [];
  const listeners = new Set<unknown>();
  let now = NOW;
  const uploader = createUploader({
    fetch: (async (url: string, init: RequestInit) => {
      calls.push({ url, init });
      const next = answers.shift();
      if (next === undefined) throw new Error(`no answer left for ${url}`);
      if (next instanceof Error) throw next;
      return next;
    }) as typeof fetch,
    xhr: () => {
      const one = new FakeXhr();
      puts.push(one);
      return one as unknown as XMLHttpRequest;
    },
    now: () => now,
    page: () => ({
      addEventListener: (_: string, listener: unknown) => void listeners.add(listener),
      removeEventListener: (_: string, listener: unknown) => void listeners.delete(listener),
    }),
  });
  return {
    uploader,
    calls,
    puts,
    listeners,
    later: (ms: number) => (now += ms),
    state: () => uploader.get(BUSINESS),
  };
}

const file = (name = "price.pdf", size = 1000) => ({ name, size }) as File;
const settle = () => new Promise((resolve) => setImmediate(resolve));

let logged: unknown[][];
beforeEach(() => {
  logged = [];
  for (const level of ["log", "info", "warn", "error", "debug"] as const) {
    vi.spyOn(console, level).mockImplementation((...args) => void logged.push(args));
  }
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
});

describe("what is refused on the screen, with no request", () => {
  it.each([
    [file("a.pdf", MAX_FILE_BYTES + 1), "file_too_large"],
    [file("a.pdf", 0), "file_empty"],
    [file("a.png", 10), "file_type_unsupported"],
    [file("pdf", 10), "file_type_unsupported"],
  ])("%o is %s", async (picked, code) => {
    const w = world([]);
    w.uploader.start(BUSINESS, picked, PATHS);
    await settle();
    expect(w.state()).toMatchObject({ phase: "refused", code, source: null });
    expect(w.calls).toEqual([]);
    expect(w.puts).toEqual([]);
  });

  it("10 MB exactly, and any case of an ending, are sent", async () => {
    const w = world([started()]);
    w.uploader.start(BUSINESS, file("A.PDF", MAX_FILE_BYTES), PATHS);
    await settle();
    expect(w.puts).toHaveLength(1);
  });
});

describe("one upload", () => {
  it("starts with the name and size, puts the file to storage as signed, and says it is finished", async () => {
    const w = world([started(), finished()]);
    const picked = file();
    w.uploader.start(BUSINESS, picked, PATHS);
    expect(w.state()).toMatchObject({ phase: "sending", name: "price.pdf", percent: 0 });
    await settle();

    expect(w.calls[0]!.url).toBe(PATHS.start);
    expect(w.calls[0]!.init.method).toBe("POST");
    expect(w.calls[0]!.init.body).toBe(JSON.stringify({ name: "price.pdf", size: 1000 }));
    expect(w.state()).toMatchObject({ source: view() });

    const put = w.puts[0]!;
    expect([put.method, put.url]).toEqual(["PUT", SIGNED]);
    expect(put.headers).toEqual(HEADERS);
    expect(put.withCredentials).toBe(false);
    expect(put.body).toBe(picked);

    put.progress(400, 1000);
    expect(w.state()).toMatchObject({ phase: "sending", percent: 40 });
    put.answer(200);
    await settle();

    expect(w.calls[1]!.url).toBe(PATHS.finished(ID));
    expect(w.calls[1]!.init.body).toBeUndefined();
    expect(w.state()).toMatchObject({ phase: "done", source: view({ status: "queued" }) });
    // Neither request to our own server holds the file.
    for (const { init } of w.calls) expect(init.body === picked).toBe(false);
  });

  it("the signed address is in nothing the screen is given, and in no log", async () => {
    const w = world([started()]);
    w.uploader.start(BUSINESS, file(), PATHS);
    await settle();
    expect(JSON.stringify(w.state())).not.toContain("SECRET-MARKER");
    w.puts[0]!.drop();
    await settle();
    expect(JSON.stringify(w.state())).not.toContain("SECRET-MARKER");
    expect(JSON.stringify(logged)).not.toContain("SECRET-MARKER");
  });

  it("412 means it is stored already: finished is said", async () => {
    const w = world([started(), finished()]);
    w.uploader.start(BUSINESS, file(), PATHS);
    await settle();
    w.puts[0]!.answer(412);
    await settle();
    expect(w.state()).toMatchObject({ phase: "done" });
  });

  it("one at a time: a second file is not started while one is going", async () => {
    const w = world([started()]);
    w.uploader.start(BUSINESS, file(), PATHS);
    w.uploader.start(BUSINESS, file("other.pdf"), PATHS);
    await settle();
    expect(w.calls).toHaveLength(1);
    expect(w.state()).toMatchObject({ name: "price.pdf" });
  });

  it("asks before the page is closed or reloaded, only while it is going", async () => {
    const w = world([started(), finished()]);
    w.uploader.start(BUSINESS, file(), PATHS);
    expect(w.listeners.size).toBe(1);
    await settle();
    w.puts[0]!.answer(200);
    await settle();
    expect(w.listeners.size).toBe(0);
  });

  it("tells its listeners of each change", async () => {
    const w = world([started()]);
    const heard = vi.fn();
    const stop = w.uploader.subscribe(heard);
    w.uploader.start(BUSINESS, file(), PATHS);
    await settle();
    const so = heard.mock.calls.length;
    expect(so).toBeGreaterThan(0);
    w.puts[0]!.progress(500, 1000);
    w.puts[0]!.progress(501, 1000); // the same whole percent: nothing new
    expect(heard.mock.calls.length).toBe(so + 1);
    stop();
    w.puts[0]!.progress(900, 1000);
    expect(heard.mock.calls.length).toBe(so + 1);
  });
});

describe("what did not work, and trying again", () => {
  it("a lost connection: trying again puts to the same address, with no second start", async () => {
    const w = world([started(), finished()]);
    w.uploader.start(BUSINESS, file(), PATHS);
    await settle();
    w.puts[0]!.drop();
    await settle();
    expect(w.state()).toMatchObject({ phase: "interrupted", why: "lost" });
    expect(w.listeners.size).toBe(0);

    w.uploader.retry(BUSINESS);
    expect(w.state()).toMatchObject({ phase: "sending" });
    await settle();
    expect(w.puts).toHaveLength(2);
    expect(w.puts[1]!.url).toBe(SIGNED);
    w.puts[1]!.answer(412); // the first one had arrived
    await settle();
    expect(w.calls.map(({ url }) => url)).toEqual([PATHS.start, PATHS.finished(ID)]);
    expect(w.state()).toMatchObject({ phase: "done" });
  });

  it("an address that has run out is not used again: a new upload is started", async () => {
    const w = world([started(), started()]);
    w.uploader.start(BUSINESS, file(), PATHS);
    await settle();
    w.puts[0]!.drop();
    await settle();
    w.later(10 * 60 * 1000);
    w.uploader.retry(BUSINESS);
    await settle();
    expect(w.calls.map(({ url }) => url)).toEqual([PATHS.start, PATHS.start]);
  });

  it("an address that storage refuses on the second try is replaced at once", async () => {
    const w = world([started(), started(), finished()]);
    w.uploader.start(BUSINESS, file(), PATHS);
    await settle();
    w.puts[0]!.drop();
    await settle();
    w.uploader.retry(BUSINESS);
    await settle();
    w.puts[1]!.answer(403);
    await settle();
    expect(w.calls).toHaveLength(2);
    w.puts[2]!.answer(200);
    await settle();
    expect(w.state()).toMatchObject({ phase: "done" });
  });

  it.each([403, 500])(
    "storage answers %i: it failed, and nothing is said finished",
    async (status) => {
      const w = world([started(), started()]);
      w.uploader.start(BUSINESS, file(), PATHS);
      await settle();
      w.puts[0]!.answer(status);
      await settle();
      expect(w.state()).toMatchObject({ phase: "interrupted", why: "failed" });
      expect(w.calls).toHaveLength(1);
      w.uploader.retry(BUSINESS);
      await settle();
      expect(w.calls.map(({ url }) => url)).toEqual([PATHS.start, PATHS.start]);
    },
  );

  it("storage goes silent for a minute: the connection is taken as lost", async () => {
    vi.useFakeTimers();
    const w = world([started()]);
    w.uploader.start(BUSINESS, file(), PATHS);
    await vi.advanceTimersByTimeAsync(0);
    await vi.advanceTimersByTimeAsync(59_000);
    w.puts[0]!.progress(500, 1000); // still moving: the minute starts over
    await vi.advanceTimersByTimeAsync(59_000);
    expect(w.state()).toMatchObject({ phase: "sending" });
    await vi.advanceTimersByTimeAsync(2_000);
    expect(w.puts[0]!.aborted).toBe(true);
    expect(w.state()).toMatchObject({ phase: "interrupted", why: "lost" });
  });

  it.each([
    [refused(503, "unavailable")],
    [refused(503, "api_unreachable")],
    [new TypeError("offline")],
  ])("finished does not get through: only finished is sent again (%s)", async (answer) => {
    const w = world([started(), answer, finished()]);
    w.uploader.start(BUSINESS, file(), PATHS);
    await settle();
    w.puts[0]!.answer(200);
    await settle();
    expect(w.state()).toMatchObject({ phase: "interrupted", why: "unstarted" });
    w.uploader.retry(BUSINESS);
    await settle();
    expect(w.puts).toHaveLength(1);
    expect(w.calls.map(({ url }) => url)).toEqual([
      PATHS.start,
      PATHS.finished(ID),
      PATHS.finished(ID),
    ]);
    expect(w.state()).toMatchObject({ phase: "done" });
  });

  it("finished answers 401: the file is there, so only finished is sent again once signed in", async () => {
    const signedOut = () => refused(401, "unauthenticated");
    const w = world([started(), signedOut(), signedOut(), finished()]);
    w.uploader.start(BUSINESS, file(), PATHS);
    await settle();
    w.puts[0]!.answer(200);
    await settle();
    expect(w.state()).toMatchObject({ phase: "interrupted", why: "signedOut" });
    w.uploader.retry(BUSINESS);
    await settle();
    expect(w.state()).toMatchObject({ phase: "interrupted", why: "signedOut" });
    w.uploader.retry(BUSINESS);
    await settle();
    expect(w.puts).toHaveLength(1);
    expect(w.calls.map(({ url }) => url)).toEqual([
      PATHS.start,
      PATHS.finished(ID),
      PATHS.finished(ID),
      PATHS.finished(ID),
    ]);
    expect(w.state()).toMatchObject({ phase: "done" });
  });

  it.each([
    [refused(429, "upload_limit"), { phase: "refused", code: "upload_limit" }],
    [refused(401, "unauthenticated"), { phase: "refused", code: "unauthenticated" }],
    [refused(415, "file_type_unsupported"), { phase: "refused", code: "file_type_unsupported" }],
    [refused(503, "unavailable"), { phase: "interrupted", why: "unavailable" }],
    [refused(503, "database_unavailable"), { phase: "interrupted", why: "unavailable" }],
    [refused(502, "upstream_error"), { phase: "interrupted", why: "lost" }],
    [new Response("<html>", { status: 200 }), { phase: "interrupted", why: "lost" }],
    [new TypeError("offline"), { phase: "interrupted", why: "lost" }],
  ])("the start answers %s", async (answer, expected) => {
    const w = world([answer as Response]);
    w.uploader.start(BUSINESS, file(), PATHS);
    await settle();
    expect(w.state()).toMatchObject(expected);
    expect(w.puts).toEqual([]);
  });

  it("another file can be chosen instead of trying again", async () => {
    const w = world([started(), started()]);
    w.uploader.start(BUSINESS, file(), PATHS);
    await settle();
    w.puts[0]!.drop();
    await settle();
    w.uploader.start(BUSINESS, file("other.pdf"), PATHS);
    await settle();
    expect(w.state()).toMatchObject({ phase: "sending", name: "other.pdf" });
    expect(w.calls).toHaveLength(2);
  });

  it("a refusal is dropped when the screen is left; a lost upload is kept to try again", async () => {
    const w = world([started()]);
    w.uploader.start(BUSINESS, file("a.png"), PATHS);
    await settle();
    w.uploader.dismiss(BUSINESS);
    expect(w.state()).toBeNull();
    w.uploader.start(BUSINESS, file(), PATHS);
    await settle();
    w.puts[0]!.drop();
    await settle();
    w.uploader.dismiss(BUSINESS);
    expect(w.state()).toMatchObject({ phase: "interrupted" });
  });

  it("an upload whose reading was refused is dropped too, once the screen that showed why is left", async () => {
    const w = world([started(), finished()]);
    w.uploader.start(BUSINESS, file(), PATHS);
    await settle();
    w.puts[0]!.answer(200);
    await settle();
    w.uploader.dismiss(BUSINESS);
    w.uploader.dismiss(BUSINESS, "another-source");
    expect(w.state()).toMatchObject({ phase: "done" });
    w.uploader.dismiss(BUSINESS, ID);
    expect(w.state()).toBeNull();
  });
});

describe("the form the list is read with", () => {
  const source = view();
  it.each<[string, Upload | null, boolean]>([
    ["no upload", null, false],
    ["going", { phase: "sending", name: "a.pdf", percent: 5, source: null }, true],
    ["stopped", { phase: "interrupted", name: "a.pdf", why: "lost", source }, true],
    ["sent", { phase: "done", name: "a.pdf", source }, false],
    ["refused", { phase: "refused", name: "a.pdf", code: "upload_limit", source: null }, false],
    // Stopped by the sign-in itself: its words say so.
    [
      "signed out",
      { phase: "refused", name: "a.pdf", code: "unauthenticated", source: null },
      true,
    ],
  ])("%s: asks to stay: %s", (_, upload, stays) => {
    const form = listForm("he", BUSINESS, upload);
    expect(Object.fromEntries(form)).toEqual({
      locale: "he",
      business: BUSINESS,
      ...(stays ? { stay: "1" } : {}),
    });
  });
});
