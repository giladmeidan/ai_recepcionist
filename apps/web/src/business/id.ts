// The id in `/businesses/<id>`. It comes from the URL, so it is untrusted: only the canonical
// hyphenated form of a UUID passes, and it is returned in lower case. The dashboard checks it before
// anything else, so a malformed id never reaches the session check or the API, and the `next` path
// of a sign-in redirect is built from this value, never from the raw request path.
export const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

export function parseBusinessId(value: unknown): string | null {
  if (typeof value !== "string") return null;
  const id = value.toLowerCase();
  return UUID_PATTERN.test(id) ? id : null;
}
