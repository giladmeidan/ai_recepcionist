import { localeFromPathname, type AppLocale } from "./i18n/locale";
import { routing } from "./i18n/routing";

// next-intl's internal request header; `global-not-found.tsx` reads the locale from it (as
// `x-next-intl-locale`) and the proxy writes it for the paths next-intl does not handle.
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

// next-intl cannot decode a path such as `/%ZZ` and hands it to Next, which answers 400 in dev and
// a plain-text 500 under `next start`. Instead, the proxy rewrites it to a path no route matches,
// with every `%` escaped, so Next shows the not-found page in the language the URL asks for.
// Returns null for a path that decodes. The result always starts with `/he/` or `/en/`: a rewrite
// target that began with `//` or a scheme would make Next fetch from another host.
export function malformedPathRewrite(
  pathname: string,
): { locale: AppLocale; pathname: string } | null {
  try {
    decodeURI(pathname);
    return null;
  } catch {
    const locale = localeFromPathname(pathname);
    const prefixed = hasLocalePrefix(pathname) ? pathname : `/${locale}${pathname}`;
    return { locale, pathname: prefixed.replaceAll("%", "%25") };
  }
}
