// Where to go after sign-in. `next` comes from the URL, so it is untrusted: only a plain local
// path passes. Anything else (another origin, a scheme, an encoded slash, a query, a fragment, a
// control character, `..`) gives the default. The result is passed to next-intl's `redirect` with
// the form's locale, so it never carries a locale prefix of its own.
export const DEFAULT_NEXT_PATH = "/account";

const LOCAL_PATH = /^\/(?!\/)[A-Za-z0-9._~/-]*$/;

export function safeNextPath(value: unknown): string {
  if (typeof value !== "string" || !LOCAL_PATH.test(value)) return DEFAULT_NEXT_PATH;
  if (value.split("/").includes("..")) return DEFAULT_NEXT_PATH;
  return value;
}
