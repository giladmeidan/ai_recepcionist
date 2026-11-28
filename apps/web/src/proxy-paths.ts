import { localeFromPathname, type AppLocale } from "./i18n/locale";
import { routing } from "./i18n/routing";

// next-intl's internal request header; `global-not-found.tsx` reads the locale from it and the
// proxy writes it for the paths next-intl does not handle.
export const LOCALE_HEADER = "x-next-intl-locale";

// Paths that end in one of these file extensions are files in `public/` (or typos of them). Other
// dotted paths such as /users/jane.doe are not. Add an extension here when a new kind of file goes
// into `public/`. The match is case-sensitive.
const STATIC_FILE =
  /\.(?:ico|png|jpe?g|gif|svg|webp|avif|txt|xml|json|webmanifest|css|js|map|woff2?|ttf|otf)$/;

export function isStaticFilePath(pathname: string): boolean {
  return STATIC_FILE.test(pathname);
}

function hasLocalePrefix(pathname: string): boolean {
  const first = pathname.split("/")[1];
  return routing.locales.some((locale) => locale === first);
}

// Unicode category Cc: U+0000-U+001F, U+007F-U+009F.
const CONTROL_CHARACTER = /\p{Cc}/u;

function isMalformed(pathname: string): boolean {
  try {
    return CONTROL_CHARACTER.test(decodeURI(pathname));
  } catch {
    return true;
  }
}

// Two kinds of path are "malformed" here. Both get the not-found page, in the language the URL
// asks for, by a rewrite to a path no route matches, with every `%` escaped:
// - A path that cannot be decoded (`/%ZZ`). next-intl hands it to Next, which answers 400 in dev and
//   a plain-text 500 under `next start`.
// - A path that decodes to a control character (`/%00`, `/%0A`, `/a%09b`). next-intl's own
//   `sanitizePathname` removes tab, LF and CR anywhere in the decoded path (`/a%09b` would be
//   served as `/ab`: two URLs, one page), and the WHATWG URL parser in its `new URL(...)` strips
//   C0 controls and spaces at the ends (`/%00` would become the home page). No path in this app has
//   a reason to contain a control character.
// Returns null for any other path. The result always starts with `/he/` or `/en/`: a rewrite target
// that began with `//` or a scheme would make Next fetch from another host.
export function malformedPathRewrite(
  pathname: string,
): { locale: AppLocale; pathname: string } | null {
  if (!isMalformed(pathname)) return null;
  const locale = localeFromPathname(pathname);
  const prefixed = hasLocalePrefix(pathname) ? pathname : `/${locale}${pathname}`;
  return { locale, pathname: prefixed.replaceAll("%", "%25") };
}
