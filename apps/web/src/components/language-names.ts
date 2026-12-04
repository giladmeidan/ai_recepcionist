import { useFormatter, useLocale } from "next-intl";

// Languages by their codes, each by its name in the page's language: "Hebrew and Russian". One with no known name is
// its code.
export function useLanguageNames() {
  const format = useFormatter();
  const names = new Intl.DisplayNames([useLocale()], { type: "language" });
  return (codes: readonly string[]) => format.list(codes.map((code) => names.of(code) ?? code));
}
