import { refusalBeforeUpload } from "./limits";
import type { SourceView } from "./view";

// The browser's end of an upload straight to file storage (T378). No React here.
//
// Three steps: our route starts it (a name and a size; the answer is the source, `uploading`, and a signed address),
// the file is `PUT` to that address with `XMLHttpRequest` (`fetch` reports no progress), with exactly the signed
// headers and no cookies, and our route is told it is finished. The file never reaches a server of ours.
//
// An upload is kept HERE, outside the screen that started it: a move between pages keeps this module (T371), so the
// upload goes on, says "finished" when it is done, and is found again by the screen that comes back. A closed or
// reloaded page ends it: the browser asks first, and the source that stays `uploading` is shown as unfinished after
// 15 minutes. One file at a time for each business.
//
// THE SIGNED ADDRESS IS A SECRET for its 10 minutes. It is held in memory only, in the private record of the job:
// never in what the screen is given, never in a log, a message or an address of ours.

// Why an upload stopped in a way that trying again may fix. `lost`: no answer; `failed`: storage did not take the
// file; `unavailable`: our server cannot take it now; `unstarted`: the file is there, "finished" did not get through;
// `signedOut`: the file is there, "finished" was refused because the sign-in ran out (it works after signing in).
export type Interrupted = "lost" | "failed" | "unavailable" | "unstarted" | "signedOut";

// What the screen is given. `source` is the row as our server last said it, once it exists.
export type Upload =
  | { phase: "sending"; name: string; percent: number; source: SourceView | null }
  | { phase: "done"; name: string; source: SourceView }
  // `code` is the refusal's: nothing to try again with this file as it is.
  | { phase: "refused"; name: string; code: string; source: SourceView | null }
  | { phase: "interrupted"; name: string; why: Interrupted; source: SourceView | null };

// Our own two routes, with the locale already on them (`paths.ts`).
export type UploadPaths = { start: string; finished: (sourceId: string) => string };

// The form the list of sources is read with (`actions.ts`). Signed out, that read leaves for the sign-in page, which would
// take along the words of an upload this tab holds and its way to try again: while one is going or stopped, by the
// sign-in too, the form asks to be answered instead.
export function listForm(locale: string, businessId: string, upload: Upload | null): FormData {
  const data = new FormData();
  data.set("locale", locale);
  data.set("business", businessId);
  const stays =
    upload?.phase === "sending" ||
    upload?.phase === "interrupted" ||
    (upload?.phase === "refused" && upload.code === "unauthenticated");
  if (stays) data.set("stay", "1");
  return data;
}

// Stopped because the sign-in ran out. Until it is tried again the screens ask for no list: there is nobody to read it
// for.
export const signedOutMidway = (upload: Upload | null): boolean =>
  upload?.phase === "interrupted" && upload.why === "signedOut";

type Page = Pick<Window, "addEventListener" | "removeEventListener">;
export type UploadDeps = {
  fetch?: typeof fetch;
  xhr?: () => XMLHttpRequest;
  now?: () => number;
  page?: () => Page | null;
};

export type Uploader = {
  get(businessId: string): Upload | null;
  subscribe(listener: () => void): () => void;
  // Ignored while an upload of the business is going.
  start(businessId: string, file: File, paths: UploadPaths): void;
  // An interrupted one goes on from the step that did not work.
  retry(businessId: string): void;
  // Forgets a refusal, once the screen that showed it is left. `readFailed`: the source whose reading that screen said
  // was refused; its finished upload is forgotten the same way.
  dismiss(businessId: string, readFailed?: string): void;
};

// A connection that has moved nothing for this long is taken as lost.
const SILENCE_MS = 60_000;

type Slot = {
  sourceId: string;
  url: string;
  headers: Record<string, string>;
  expiresAt: number;
};
type Job = { file: File; paths: UploadPaths; slot: Slot | null; stored: boolean };

// The answers of our own routes. `code` is the envelope's; `lost` is no answer, or one that is not ours.
type Answered = { kind: "ok"; body: unknown } | { kind: "lost" } | { kind: "error"; code: string };
const LOST = ["api_unreachable", "upstream_error"];
const UNAVAILABLE = ["unavailable", "auth_unavailable", "database_unavailable"];

type Put = { kind: "stored" } | { kind: "lost" } | { kind: "rejected"; status: number };

export function createUploader(deps: UploadDeps = {}): Uploader {
  const shown = new Map<string, Upload>();
  const jobs = new Map<string, Job>();
  const listeners = new Set<() => void>();
  const now = deps.now ?? Date.now;
  const page = deps.page ?? (() => (typeof window === "undefined" ? null : window));

  // The browser's own question before a page with an upload going is closed or reloaded.
  let asking = false;
  const ask = (event: Event) => {
    event.preventDefault();
  };

  function publish(businessId: string, upload: Upload | null) {
    if (upload === null) shown.delete(businessId);
    else shown.set(businessId, upload);
    const going = [...shown.values()].some((one) => one.phase === "sending");
    if (going !== asking) {
      asking = going;
      if (going) page()?.addEventListener("beforeunload", ask);
      else page()?.removeEventListener("beforeunload", ask);
    }
    for (const listener of listeners) listener();
  }

  async function post(url: string, body?: unknown): Promise<Answered> {
    try {
      const response = await (deps.fetch ?? fetch)(url, {
        method: "POST",
        headers: {
          accept: "application/json",
          ...(body === undefined ? {} : { "content-type": "application/json" }),
        },
        body: body === undefined ? undefined : JSON.stringify(body),
        cache: "no-store",
        credentials: "same-origin",
      });
      const answer: unknown = await response.json().catch(() => null);
      if (response.ok) return answer === null ? { kind: "lost" } : { kind: "ok", body: answer };
      const code = (answer as { error?: { code?: unknown } } | null)?.error?.code;
      return typeof code === "string" && !LOST.includes(code)
        ? { kind: "error", code }
        : { kind: "lost" };
    } catch {
      return { kind: "lost" };
    }
  }

  function put(slot: Slot, file: File, onPercent: (percent: number) => void): Promise<Put> {
    return new Promise((resolve) => {
      let timer: ReturnType<typeof setTimeout> | undefined;
      const end = (result: Put) => {
        clearTimeout(timer);
        resolve(result);
      };
      try {
        const request = (deps.xhr ?? (() => new XMLHttpRequest()))();
        const stillThere = () => {
          clearTimeout(timer);
          timer = setTimeout(() => request.abort(), SILENCE_MS);
        };
        request.open("PUT", slot.url);
        request.withCredentials = false;
        for (const [name, value] of Object.entries(slot.headers)) {
          request.setRequestHeader(name, value);
        }
        request.upload.onprogress = (event) => {
          stillThere();
          const total = event.lengthComputable && event.total > 0 ? event.total : file.size;
          onPercent(Math.min(100, Math.floor((event.loaded / total) * 100)));
        };
        request.onload = () => {
          const { status } = request;
          // 412: the file is there already (the address allows one write).
          end(
            (status >= 200 && status < 300) || status === 412
              ? { kind: "stored" }
              : { kind: "rejected", status },
          );
        };
        request.onerror = () => end({ kind: "lost" });
        request.onabort = () => end({ kind: "lost" });
        stillThere();
        request.send(file);
      } catch {
        // The class of the error could name the address: nothing of it is kept.
        end({ kind: "lost" });
      }
    });
  }

  function slotOf(body: unknown): { source: SourceView; slot: Slot } | null {
    const { source, upload } = (body ?? {}) as {
      source?: SourceView;
      upload?: { url?: unknown; headers?: unknown; expires_at?: unknown };
    };
    if (typeof source?.id !== "string" || typeof upload?.url !== "string") return null;
    if (typeof upload.headers !== "object" || upload.headers === null) return null;
    return {
      source,
      slot: {
        sourceId: source.id,
        url: upload.url,
        headers: upload.headers as Record<string, string>,
        expiresAt: Date.parse(String(upload.expires_at)),
      },
    };
  }

  async function run(businessId: string, job: Job, source: SourceView | null) {
    const { file, paths } = job;
    const name = file.name;
    const sending = (percent: number) =>
      publish(businessId, { phase: "sending", name, percent, source });
    const interrupted = (why: Interrupted) =>
      publish(businessId, { phase: "interrupted", name, why, source });
    const refused = (code: string) => publish(businessId, { phase: "refused", name, code, source });

    for (;;) {
      // An address kept from an earlier try (a lost connection): used again, while it lives.
      if (job.slot !== null && !job.stored && !(job.slot.expiresAt > now())) job.slot = null;
      const reused = job.slot !== null;
      if (job.slot === null) {
        const answer = await post(paths.start, { name, size: file.size });
        if (answer.kind === "lost") return interrupted("lost");
        if (answer.kind === "error") {
          return UNAVAILABLE.includes(answer.code)
            ? interrupted("unavailable")
            : refused(answer.code);
        }
        const taken = slotOf(answer.body);
        if (taken === null) return interrupted("lost");
        job.slot = taken.slot;
        source = taken.source;
        sending(0);
      }
      if (job.stored) break;
      let last = 0;
      const answer = await put(job.slot, file, (percent) => {
        if (percent !== last) sending((last = percent));
      });
      if (answer.kind === "lost") return interrupted("lost");
      if (answer.kind === "stored") break;
      job.slot = null;
      // The kept address ran out on the way (the browser's clock is not the server's): a new one, once.
      if (!(reused && answer.status === 403)) return interrupted("failed");
    }
    job.stored = true;
    sending(100);

    const answer = await post(paths.finished(job.slot!.sourceId));
    if (answer.kind === "ok") {
      const taken = answer.body as SourceView;
      if (typeof taken?.id !== "string") return interrupted("unstarted");
      jobs.delete(businessId);
      return publish(businessId, { phase: "done", name, source: taken });
    }
    // The file is there, so this is not a refusal of it: "finished" is sent again once the person has signed in.
    if (answer.kind === "error" && answer.code === "unauthenticated") {
      return interrupted("signedOut");
    }
    return answer.kind === "lost" ||
      UNAVAILABLE.includes(answer.code) ||
      answer.code === "internal_error"
      ? interrupted("unstarted")
      : refused(answer.code);
  }

  const going = (businessId: string) => shown.get(businessId)?.phase === "sending";

  return {
    get: (businessId) => shown.get(businessId) ?? null,
    subscribe(listener) {
      listeners.add(listener);
      return () => void listeners.delete(listener);
    },
    start(businessId, file, paths) {
      if (going(businessId)) return;
      jobs.delete(businessId);
      const name = file.name;
      // Said here, before any request; the server decides again.
      const code = refusalBeforeUpload(name, file.size);
      if (code !== null) {
        publish(businessId, { phase: "refused", name, code, source: null });
        return;
      }
      const job: Job = { file, paths, slot: null, stored: false };
      jobs.set(businessId, job);
      publish(businessId, { phase: "sending", name, percent: 0, source: null });
      void run(businessId, job, null);
    },
    retry(businessId) {
      const upload = shown.get(businessId);
      const job = jobs.get(businessId);
      if (upload?.phase !== "interrupted" || job === undefined) return;
      publish(businessId, {
        phase: "sending",
        name: upload.name,
        percent: job.stored ? 100 : 0,
        source: upload.source,
      });
      void run(businessId, job, upload.source);
    },
    dismiss(businessId, readFailed) {
      const upload = shown.get(businessId);
      const over =
        upload?.phase === "refused" ||
        (upload?.phase === "done" && upload.source.id === readFailed);
      if (!over) return;
      jobs.delete(businessId);
      publish(businessId, null);
    },
  };
}

// The one the screens share.
export const uploader = createUploader();
