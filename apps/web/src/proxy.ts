import { NextResponse, type NextRequest } from "next/server";
import createMiddleware from "next-intl/middleware";
import { routing } from "./i18n/routing";
import {
  isGoogleCallbackPath,
  isRecoveryCallbackPath,
  isStaticFilePath,
  LOCALE_HEADER,
  localeFromRawPath,
  malformedPathRewrite,
} from "./proxy-paths";
import { AUTH_DOWN_HEADER } from "./auth/auth-timeout";
import { refreshSession } from "./proxy-session";

const intlProxy = createMiddleware(routing);

function withLocaleHeader(request: NextRequest, locale: string): Headers {
  const headers = new Headers(request.headers);
  headers.set(LOCALE_HEADER, locale);
  return headers;
}

// Next 16 renamed `middleware` to `proxy`. In order:
// 1. A path that cannot be decoded (`/%ZZ`), that decodes to a control character (`/%00`,
//    `/a%09b`), to U+2028 or U+2029, or that ends in a space (`/en/sign-in%20`) is rewritten to a
//    path no route matches, so it gets the not-found page, not next-intl's bail-out (a 400 in dev,
//    a plain-text 500 in production) or another page. Without it, next-intl or the URL parser
//    serves the path with something missing: a control character or a trailing space is stripped,
//    and next-intl's `getNormalizedPathname` matches the path with `(.*)`, where `.` stops at
//    U+2028 and U+2029, so everything from the first one on is dropped (`/en/%E2%80%A8sign-in`
//    was the English home page). Repeated slashes and backslashes never get here: Next answers
//    them with a 308 first.
// 2. A static-file path goes straight through, so a file in `public/` is served and a missing one
//    gets the not-found page, in English when the URL has the `/en` prefix. The language of steps 1
//    and 2 is `localeFromRawPath`: the first segment decoded and compared without regard to case,
//    as next-intl does (`/%65n/x.json`, `/EN/x.json` are English; T038).
// 3. The recovery and Google callbacks go to next-intl alone, with no refresh (see the branch below).
// 4. The session is refreshed (`proxy-session.ts`), then next-intl routes the request, then the
//    refreshed cookies are copied onto whatever next-intl answered with.
// The refresh goes after the early returns, so a request for an image or a malformed path never
// touches Auth. The proxy runs twice per request for a one-segment static-file path
// (`/robots.txt`), also under `next start`; those return in step 2, and the refresh is safe to run
// twice anyway. The refresh is a convenience, not the auth gate: this function never redirects or
// answers on the session's account, and protected pages and server actions check the session
// themselves (`requireUser`). `request.nextUrl.pathname` is the raw path, so it is used for
// steps 1, 2 and 3. Steps 1 and 2 are safe on it by design. Step 3 (the recovery callback) is safe
// because a spelling it misses (`/%61uth/recovery`) only brings the refresh back, which is the safe
// direction. A branch that PROTECTS something, or skips something that matters the other way, must use
// next-intl's decoded path or the rewrite target, or `/%65n/account` and `/en/account` would be treated
// differently.
// Dot segments: `request.nextUrl` is built with the WHATWG URL parser, which resolves `.`, `..`, `%2e`
// and `%2e%2e` before this function runs (`/en/%2e%2e/sign-in` is `/sign-in`), and next-intl receives
// the resolved path. No branch here has to handle them; `proxy.test.ts` pins it (T038).
// The framing headers (`frame-ancestors 'none'`, `X-Frame-Options: DENY`) are not set here: this function
// does not run for `/_next/` and `/api/`. They are in `next.config.ts` `headers()` and reach every
// response of this function (rewrites, `next` and redirects) and of Next's pages, assets and 404s. The
// exception is Next's own internal 308s (repeated or trailing slash), which carry neither; their
// target has both (T038).
export default async function proxy(request: NextRequest) {
  // Only the refresh below may set this header: a value from the client is never passed on.
  request.headers.delete(AUTH_DOWN_HEADER);
  const { pathname } = request.nextUrl;

  const malformed = malformedPathRewrite(pathname);
  if (malformed) {
    // Set only `pathname` on a copy of the raw request URL (as next-intl does for its rewrites): the
    // target stays on this origin. `request.nextUrl.clone()` is not the same: with `-H 127.0.0.1`
    // it names `localhost`, Next takes that for another host and fetches the rewrite from it.
    const url = new URL(request.url);
    url.pathname = malformed.pathname;
    return NextResponse.rewrite(url, {
      request: { headers: withLocaleHeader(request, malformed.locale) },
    });
  }

  if (isStaticFilePath(pathname)) {
    // Always set the header, Hebrew too: it overwrites one the client sent, so the URL alone picks
    // the language of the not-found page.
    return NextResponse.next({
      request: { headers: withLocaleHeader(request, localeFromRawPath(pathname)) },
    });
  }

  // The recovery callback reads the PKCE verifier cookie, and a refresh of an expired session whose
  // refresh token Auth refuses would remove every verifier from the request first (T092 D4, P6.1).
  // It also would refresh the old session while the handler writes the new one. So the callback
  // gets next-intl's routing and nothing else. `x-aibos-auth-down` is never set here: the handler's
  // exchange has its own 3 s deadline. The branch is on the raw path: see `isRecoveryCallbackPath`.
  // The Google callback (T215) reads the verifier cookie the same way, so it is the same branch.
  if (isRecoveryCallbackPath(pathname) || isGoogleCallbackPath(pathname)) return intlProxy(request);

  // Refresh first, so the request next-intl forwards already carries the new cookie and the page
  // rendered in this same request sees the new session.
  const carryCookies = await refreshSession(request);
  return carryCookies(intlProxy(request));
}

export const config = {
  // Every path except /api/, /trpc/, /_next/ and /_vercel/. Static-file paths are matched too and
  // returned early by the function above.
  matcher: "/((?!api/|trpc/|_next/|_vercel/).*)",
};
