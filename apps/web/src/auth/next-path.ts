// Where to go after sign-in. `next` comes from the URL, so it is untrusted: only a plain local
// path passes. The result is passed to next-intl's `redirect` with the form's locale, so it never
// carries a locale prefix of its own. In Hebrew there is no prefix at all, so the path is sent as it
// is: `/.//evil.example` would be read by the browser as the protocol-relative `//evil.example`.
// That is why every segment must be a real name: no empty segment (`//`), no `.` or `..`, and no
// segment that starts with a dot. Anything else (another origin, a scheme, an encoded slash, a
// query, a fragment, a control character) gives the default.
export const DEFAULT_NEXT_PATH = "/businesses";

const SEGMENT = /^[A-Za-z0-9_~-][A-Za-z0-9._~-]*$/;

export function safeNextPath(value: unknown): string {
  if (typeof value !== "string" || !value.startsWith("/")) return DEFAULT_NEXT_PATH;
  if (value === "/") return value;
  const segments = value.slice(1).split("/");
  return segments.every((segment) => SEGMENT.test(segment)) ? value : DEFAULT_NEXT_PATH;
}
