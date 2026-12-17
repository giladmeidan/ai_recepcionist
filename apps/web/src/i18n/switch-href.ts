import { safeNextPath } from "../auth/next-path";
import { getPathname } from "./navigation";
import type { AppLocale } from "./locale";

// The query string of the link, with `next` (the sign-in and sign-up pages' return address, untrusted:
// it comes from the URL) kept only when there is exactly one and it is already a plain local path
// (`safeNextPath` gives it back unchanged). Otherwise every `next` is dropped and the page uses its
// default. Every other parameter is kept as it was, in order. The check does not change a link without
// `next`: that one is returned as it came.
function safeSearch(search: string): string {
  const params = new URLSearchParams(search);
  if (!params.has("next")) return search;
  const values = params.getAll("next");
  const value = values[0] ?? "";
  const keep = values.length === 1 && safeNextPath(value) === value;
  if (keep) return search;
  params.delete("next");
  return params.toString();
}

// The href of the language switch: the same page in the target locale, with the query string kept
// (`search` is `URLSearchParams.toString()` or `location.search` without the `?`) apart from an unsafe
// `next` (T038). The `#hash` is not kept.
export function switchHref(pathname: string, search: string, target: AppLocale): string {
  const path = getPathname({ href: pathname, locale: target });
  const query = safeSearch(search);
  return query === "" ? path : `${path}?${query}`;
}
