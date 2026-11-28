import { getPathname } from "./navigation";
import type { AppLocale } from "./locale";

// The href of the language switch: the same page in the target locale, with the query string kept
// (`search` is `URLSearchParams.toString()` or `location.search` without the `?`). The `#hash` is
// not kept.
export function switchHref(pathname: string, search: string, target: AppLocale): string {
  const path = getPathname({ href: pathname, locale: target });
  return search === "" ? path : `${path}?${search}`;
}
