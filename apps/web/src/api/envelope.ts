// The error code and request id of the API's error envelope, for the server log. They come from a
// response body, so they are untrusted: only a short plain token is logged (letters, digits, `.`, `_`,
// `-`, at most 64 characters); anything else, such as a newline that would forge a second log line,
// is logged as `-`.
const SAFE_TOKEN = /^[A-Za-z0-9._-]{1,64}$/;

function token(value: unknown): string {
  return typeof value === "string" && SAFE_TOKEN.test(value) ? value : "-";
}

export function describeEnvelope(body: unknown): string {
  const error = (body as { error?: { code?: unknown; request_id?: unknown } } | null)?.error;
  return `code=${token(error?.code)} request_id=${token(error?.request_id)}`;
}
