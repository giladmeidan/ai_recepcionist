import { NextResponse, type NextRequest } from "next/server";
import createMiddleware from "next-intl/middleware";
import { routing } from "./i18n/routing";
import { localeFromPathname } from "./i18n/locale";
import { isStaticFilePath, LOCALE_HEADER, malformedPathRewrite } from "./proxy-paths";

const intlProxy = createMiddleware(routing);

function withLocaleHeader(request: NextRequest, locale: string): Headers {
  const headers = new Headers(request.headers);
  headers.set(LOCALE_HEADER, locale);
  return headers;
}

// Next 16 renamed `middleware` to `proxy`. In order:
// 1. A path that cannot be decoded (`/%ZZ`) or that decodes to a control character (`/%00`,
//    `/a%09b`) is rewritten to a path no route matches, so it gets the not-found page, not
//    next-intl's bail-out (a 400 in dev, a plain-text 500 in production) or another page.
// 2. A static-file path goes straight through, so a file in `public/` is served and a missing one
//    gets the not-found page, in English when the URL has the `/en` prefix.
// 3. Everything else goes to next-intl.
// T007 adds the session refresh after the early returns, so a request for an image does not
// refresh the session. The proxy runs twice per request for a one-segment static-file path
// (`/robots.txt`), also under `next start`, so anything added here must be safe to run twice. The
// refresh is a convenience, not the auth gate: protected pages and route handlers must check the
// session on the server.
export default function proxy(request: NextRequest) {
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
      request: { headers: withLocaleHeader(request, localeFromPathname(pathname)) },
    });
  }

  return intlProxy(request);
}

export const config = {
  // Every path except /api/, /trpc/, /_next/ and /_vercel/. Static-file paths are matched too and
  // returned early by the function above.
  matcher: "/((?!api/|trpc/|_next/|_vercel/).*)",
};
