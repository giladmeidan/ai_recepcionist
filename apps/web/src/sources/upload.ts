import { MAX_FILE_BYTES } from "./limits";
import type { SourceView } from "./view";

// The browser's end of an upload: one POST of the file itself to the relay (`sources/relay.ts`), its name in the
// query. No React here.
export type UploadOutcome =
  // The API took it. `duplicate`: the same bytes were there before, nothing was added.
  | { kind: "uploaded"; source: SourceView; duplicate: boolean }
  // Nothing was stored. `code` is the envelope's, when there was one.
  | { kind: "refused"; code: string | null };

export async function uploadFile(
  url: string,
  file: File,
  fetcher: typeof fetch = fetch,
): Promise<UploadOutcome> {
  // The API refuses it too, but a file of 11 MB is not worth sending to hear that.
  if (file.size > MAX_FILE_BYTES) return { kind: "refused", code: "file_too_large" };
  let response: Response;
  try {
    response = await fetcher(`${url}?${new URLSearchParams({ name: file.name })}`, {
      method: "POST",
      headers: { "content-type": "application/octet-stream", accept: "application/json" },
      body: file,
      cache: "no-store",
      credentials: "same-origin",
    });
  } catch {
    return { kind: "refused", code: null };
  }
  const body: unknown = await response.json().catch(() => null);
  if (response.ok) {
    const { source, duplicate } = (body ?? {}) as { source?: SourceView; duplicate?: unknown };
    return source !== undefined && typeof source.id === "string"
      ? { kind: "uploaded", source, duplicate: duplicate === true }
      : { kind: "refused", code: null };
  }
  const code = (body as { error?: { code?: unknown } } | null)?.error?.code;
  return { kind: "refused", code: typeof code === "string" ? code : null };
}
