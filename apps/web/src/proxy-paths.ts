import { type AppLocale } from "./i18n/locale";
import { routing } from "./i18n/routing";

// next-intl's internal request header; `global-not-found.tsx` reads the locale from it and the
// proxy writes it for the paths next-intl does not handle.
export const LOCALE_HEADER = "x-next-intl-locale";

// Paths that end in one of these file extensions are files in `public/` (or typos of them). Other
// dotted paths such as /users/jane.doe are not. Add an extension here when a new kind of file goes
// into `public/`. The match is case-sensitive.
export const STATIC_FILE =
  /\.(?:ico|png|jpe?g|gif|svg|webp|avif|txt|xml|json|webmanifest|css|js|map|woff2?|ttf|otf)$/;

export function isStaticFilePath(pathname: string): boolean {
  return STATIC_FILE.test(pathname);
}

// The language of the proxy's own 404s, read from the raw path the way next-intl reads it for a page:
// the first segment decoded with `decodeURI` and compared without regard to case, so `/%65n/...` and
// `/EN/...` are English. Only that segment is decoded: a path that cannot be decoded elsewhere
// (`/En/%ZZ`) still has its language. `/en%2Fx` (`%2F` stays encoded), `/%2565n` and `/eng` are Hebrew.
// `localeFromPathname` (global-error, no decoding) is a different, stricter reader on purpose.
export function localeFromRawPath(pathname: string): AppLocale {
  const first = pathname.split("/")[1] ?? "";
  let decoded: string;
  try {
    decoded = decodeURI(first).toLowerCase();
  } catch {
    return routing.defaultLocale;
  }
  return routing.locales.find((locale) => locale === decoded) ?? routing.defaultLocale;
}

function hasLocalePrefix(pathname: string): boolean {
  const first = pathname.split("/")[1];
  return routing.locales.some((locale) => locale === first);
}

// Unicode category Cc: U+0000-U+001F, U+007F-U+009F.
const CONTROL_CHARACTER = /\p{Cc}/u;
// The line separator U+2028 and the paragraph separator U+2029, written as escapes on purpose.
const LINE_TERMINATOR = /[\u2028\u2029]/;
// A space at the end of the path, with or without slashes after it. next-intl removes one trailing
// slash before it builds its target, so `/en/a%20/` has to be caught here too.
const TRAILING_SPACE = / \/*$/;

function isMalformed(pathname: string): boolean {
  try {
    const decoded = decodeURI(pathname);
    return (
      CONTROL_CHARACTER.test(decoded) ||
      LINE_TERMINATOR.test(decoded) ||
      TRAILING_SPACE.test(decoded)
    );
  } catch {
    return true;
  }
}

// Four kinds of path are "malformed" here. All get the not-found page, in the language the URL
// asks for, by a rewrite to a path no route matches, with every `%` escaped:
// - A path that cannot be decoded (`/%ZZ`). next-intl hands it to Next, which answers 400 in dev and
//   a plain-text 500 under `next start`.
// - A path that decodes to a control character (`/%00`, `/%0A`, `/a%09b`). next-intl's own
//   `sanitizePathname` removes tab, LF and CR anywhere in the decoded path (`/a%09b` would be
//   served as `/ab`: two URLs, one page), and the WHATWG URL parser in its `new URL(...)` strips
//   C0 controls and spaces at the ends (`/%00` would become the home page). No path in this app has
//   a reason to contain a control character.
// - A path that decodes to a space at its end, with or without slashes after it (`/en/sign-in%20`,
//   `/en/sign-in%20/`). The same URL parser strips that space from next-intl's rewrite target, so
//   `/en/sign-in%20` would be served as `/en/sign-in`. A space anywhere else is kept by the parser,
//   so it is a different URL and is left alone, and so is other whitespace (NBSP, U+3000, BOM).
// - A path that decodes to U+2028 or U+2029 anywhere. next-intl's `getNormalizedPathname` matches
//   `^(prefixes)/(.*)`, and `.` stops at a line terminator, so everything from the first one on is
//   dropped (`/en/sign-in%E2%80%A8` would be served as `/en/sign-in`, `/en/%E2%80%A8sign-in` as the
//   home page).
// Repeated slashes and backslashes are not handled here: Next answers them with a 308 to the
// collapsed path before the proxy runs (T024 measured this on 16.4.6; re-measure on an upgrade).
// The language of the 404 is `localeFromRawPath`'s (T038); the target keeps the raw path under the
// canonical `/he/` or `/en/` prefix (`/%65n/sign-in%20` becomes `/en/%2565n/sign-in%2520`).
// Returns null for any other path. The result always starts with `/he/` or `/en/`: a rewrite target
// that began with `//` or a scheme would make Next fetch from another host.
export function malformedPathRewrite(
  pathname: string,
): { locale: AppLocale; pathname: string } | null {
  if (!isMalformed(pathname)) return null;
  const locale = localeFromRawPath(pathname);
  const prefixed = hasLocalePrefix(pathname) ? pathname : `/${locale}${pathname}`;
  return { locale, pathname: prefixed.replaceAll("%", "%25") };
}

// The recovery callback (`app/[locale]/auth/recovery/route.ts`), with or without a locale prefix:
// `/auth/recovery`, `/en/auth/recovery`, `/he/auth/recovery`. The proxy does not refresh the session
// on it (T092 D4). The check is on the raw path, which `proxy.ts` warns against for a branch that
// protects something; here a spelling it misses (`/%61uth/recovery`) only brings the refresh back,
// which is the safe direction, so the raw path is enough. Exact: `/auth/recovery-x` and a trailing
// slash are not the callback.
const RECOVERY_CALLBACK = new RegExp(`^(?:/(?:${routing.locales.join("|")}))?/auth/recovery$`);

export function isRecoveryCallbackPath(pathname: string): boolean {
  return RECOVERY_CALLBACK.test(pathname);
}

// The Google callback (`app/[locale]/auth/google/route.ts`, T215), same rules as the recovery one:
// no refresh on it, because the exchange reads the PKCE verifier cookie and a refresh of an expired
// session that Auth refuses would remove every verifier from the request first. Exact, raw path,
// with or without a locale prefix. T303: the calendar's callback (`app/[locale]/auth/google-calendar/route.ts`,
// Google's fixed redirect URI `/auth/google-calendar`) is the same branch: the proxy neither redirects nor refreshes
// on it, and the handler reads the session itself.
const GOOGLE_CALLBACK = new RegExp(
  `^(?:/(?:${routing.locales.join("|")}))?/auth/google(?:-calendar)?$`,
);

export function isGoogleCallbackPath(pathname: string): boolean {
  return GOOGLE_CALLBACK.test(pathname);
}
