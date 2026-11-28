import { defineRouting } from "next-intl/routing";

// Hebrew is served at `/` and English at `/en`. With detection off, the URL alone decides the
// locale: a browser set to English still gets Hebrew at `/`.
export const routing = defineRouting({
  locales: ["he", "en"],
  defaultLocale: "he",
  localePrefix: "as-needed",
  localeDetection: false,
  // Nothing reads NEXT_LOCALE while detection is off, so do not set it.
  localeCookie: false,
});
