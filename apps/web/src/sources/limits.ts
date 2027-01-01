// What the upload of a document is held to, as the API holds it (`modules/sources/limits.py`, `service.py`): the API
// decides, and these are the numbers the words beside the button and in a refusal are made with (`LIMIT_VALUES`, the
// ICU arguments of `Documents.*`), so a sentence never says what the code does not. `limits.test.ts` reads the API's
// own constants and fails when the two differ.
export const MAX_FILE_MB = 10;
export const MAX_FILE_BYTES = MAX_FILE_MB * 1024 * 1024;
export const MAX_PDF_PAGES = 30;
export const MAX_CHARACTERS = 60_000;
export const DAILY_UPLOAD_CAP = 50;
export const MAX_NAME_CHARS = 1000;
// The name's ending, any case, decides which files are sent at all (`EXTENSION_TYPES`): what the file picker offers.
// What the file really is, the worker reads from its bytes.
export const EXTENSIONS = [".pdf", ".docx", ".txt", ".csv"] as const;
export const ACCEPT = EXTENSIONS.join(",");

// What is refused before any request, with the code the API would give (`refuse_before_upload`, in its order). The
// name is read as the API cleans it: dots and spaces at the end do not count.
export function refusalBeforeUpload(
  name: string,
  size: number,
): "file_type_unsupported" | "file_empty" | "file_too_large" | null {
  const cleaned = name.replace(/[\s.]+$/, "").toLowerCase();
  if (!EXTENSIONS.some((ending) => cleaned.endsWith(ending))) return "file_type_unsupported";
  if (size === 0) return "file_empty";
  return size > MAX_FILE_BYTES ? "file_too_large" : null;
}

export const LIMIT_VALUES = {
  size: MAX_FILE_MB,
  pages: MAX_PDF_PAGES,
  characters: MAX_CHARACTERS,
  count: DAILY_UPLOAD_CAP,
} as const;
