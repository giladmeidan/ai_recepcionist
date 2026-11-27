const RTL_LOCALES: ReadonlySet<string> = new Set(["he"]);

export type Direction = "rtl" | "ltr";

// The `dir` attribute for a locale: Hebrew is rtl, English is ltr.
export function getDirection(locale: string): Direction {
  return RTL_LOCALES.has(locale) ? "rtl" : "ltr";
}
