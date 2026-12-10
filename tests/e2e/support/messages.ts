import { readFileSync } from "node:fs";
import path from "node:path";

// Copy comes from the web app's own catalogues, never from a test: a reworded message must not
// break a test, and the tests must not invent text. Read only.
export type Locale = "he" | "en";

const DIR = path.resolve(__dirname, "../../../apps/web/messages");
const cache = new Map<Locale, unknown>();

function catalogue(locale: Locale): unknown {
  let loaded = cache.get(locale);
  if (loaded === undefined) {
    loaded = JSON.parse(readFileSync(path.join(DIR, `${locale}.json`), "utf8")) as unknown;
    cache.set(locale, loaded);
  }
  return loaded;
}

// `msg("he", "Dashboard.title", { name: "X" })`. `{x}` is filled from `values`. A plural of two forms,
// `{n, plural, one {..} other {..}}` (`#` is the number), takes `one` for 1 and `other` for the rest. A rich-text tag with
// no content, such as `<name></name>`, becomes its value; a tag with content keeps the content.
export function msg(locale: Locale, key: string, values: Record<string, string> = {}): string {
  let node: unknown = catalogue(locale);
  for (const part of key.split(".")) {
    if (typeof node !== "object" || node === null || !(part in node)) {
      throw new Error(`no message ${locale}:${key}`);
    }
    node = (node as Record<string, unknown>)[part];
  }
  if (typeof node !== "string") throw new Error(`message ${locale}:${key} is not a string`);
  const value = (name: string): string => {
    const found = values[name];
    if (found === undefined) throw new Error(`message ${locale}:${key} needs a value for ${name}`);
    return found;
  };
  return node
    .replace(
      /\{(\w+),\s*plural,\s*one \{([^{}]*)\}\s*other \{([^{}]*)\}\}/g,
      (_, name: string, one: string, other: string) =>
        (value(name) === "1" ? one : other).replaceAll("#", value(name)),
    )
    .replace(/<(\w+)><\/\1>/g, (_, tag: string) => value(tag))
    .replace(/<(\w+)>(.*?)<\/\1>/g, "$2")
    .replace(/\{(\w+),\s*number\}/g, (_, name: string) => value(name))
    .replace(/\{(\w+)\}/g, (_, name: string) => value(name));
}

export const he = (key: string, values?: Record<string, string>) => msg("he", key, values);
export const en = (key: string, values?: Record<string, string>) => msg("en", key, values);
