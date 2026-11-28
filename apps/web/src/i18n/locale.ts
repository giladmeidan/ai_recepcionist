import { routing } from "./routing";

export type AppLocale = (typeof routing.locales)[number];

function isLocale(value: string | null | undefined): value is AppLocale {
  return routing.locales.some((locale) => locale === value);
}

// The locale for code that runs outside the `[locale]` layout (global-not-found). The next-intl
// proxy puts the locale it chose in the `x-next-intl-locale` request header. Anything else is Hebrew.
export function localeFromHeader(value: string | null | undefined): AppLocale {
  return isLocale(value) ? value : routing.defaultLocale;
}

// The locale from a URL path, for code with no provider (global-error). `/en` and `/en/...` are
// English; everything else, including no path at all, is Hebrew.
export function localeFromPathname(pathname: string | null | undefined): AppLocale {
  const first = pathname?.split("/")[1];
  return isLocale(first) ? first : routing.defaultLocale;
}
