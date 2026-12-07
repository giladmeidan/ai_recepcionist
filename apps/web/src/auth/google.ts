import type { AppLocale } from "../i18n/locale";
import { getPathname } from "../i18n/navigation";
import { safeNextPath } from "./next-path";

// "Continue with Google" (T215): pure helpers. The start action is in `google-actions.ts`, the return
// in `app/[locale]/auth/google/route.ts`.

// What the button's form shows after a press that could not start the flow.
export type GoogleStartState = { error: "googleUnavailable" | null };

// Where Google's round trip ends: the origin the page was served from (checked by the caller) and
// the callback's own path in the person's language, carrying the already checked `next`. Auth adds
// `sb_flow_id` itself (the library's `appendPkceFlowIdToRedirects`).
export function googleRedirectUrl(origin: string, locale: AppLocale, next: string): string {
  const path = getPathname({ href: { pathname: "/auth/google", query: { next } }, locale });
  return `${origin}${path}`;
}

// True when the checked origin names the host the request came to: the host a proxy forwarded, else
// `Host` (the same rule as the chat relay's `sameOrigin`, and the one Next uses for its own action
// check). A foreign `Origin` on a forged post gets the notice and no call to Auth (criterion 3).
export function originIsThisHost(
  origin: string,
  headers: { get(name: string): string | null },
): boolean {
  const first = (value: string | null) => value?.split(",")[0]?.trim() || null;
  const host = first(headers.get("x-forwarded-host")) ?? first(headers.get("host"));
  if (host === null) return false;
  try {
    return new URL(origin).host === host;
  } catch {
    return false;
  }
}

// True only for Auth's own `/authorize` address, on the Supabase origin the app is configured with.
// The action sends the browser to the address the library built; this keeps a surprise out of it.
export function isAuthorizeUrl(value: unknown, supabaseUrl: string): boolean {
  if (typeof value !== "string") return false;
  try {
    const url = new URL(value);
    const base = new URL(supabaseUrl);
    return (
      url.origin === base.origin &&
      url.pathname === "/auth/v1/authorize" &&
      url.username === "" &&
      url.password === "" &&
      url.hash === ""
    );
  } catch {
    return false;
  }
}

// The `next` of the callback's own query: exactly one, and a plain local path, else the default.
// Checked here again, because the query is a request like any other, whatever the action sent.
export function callbackNext(search: URLSearchParams): string {
  const all = search.getAll("next");
  return safeNextPath(all.length === 1 ? all[0] : undefined);
}
