import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { describe, expect, it } from "vitest";

// A "use server" module may export only async functions (and types, which vanish). Anything else, an array or an
// object, reaches a client component as a server reference instead of the value: the billing form's field list did
// exactly that and crashed the page on the server (T452, CI's e2e of 2026-12-16). Unit tests import the module
// directly and never see it, so this reads every "use server" file under src and checks its exports by text.

const SRC = join(__dirname, "..");

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return name === "node_modules" ? [] : files(path);
    return /\.(ts|tsx)$/.test(name) && !/\.test\.tsx?$/.test(name) ? [path] : [];
  });
}

const ALLOWED =
  /^export\s+(async\s+function\b|type\b|interface\b|\{\s*type\b|type\s*\{)|^export\s+\{[^}]*\}\s+from\b.*$/;

function badExports(source: string): string[] {
  const bad: string[] = [];
  for (const line of source.split("\n")) {
    if (!line.startsWith("export ")) continue;
    if (/^export\s+\{[^}]*\}\s+from\b/.test(line)) {
      // a re-export is allowed only when every name in it is a type
      const names = line.slice(line.indexOf("{") + 1, line.indexOf("}")).split(",");
      if (line.startsWith("export type {") || names.every((n) => n.trim().startsWith("type ")))
        continue;
      bad.push(line);
      continue;
    }
    if (!ALLOWED.test(line)) bad.push(line);
  }
  return bad;
}

describe('"use server" modules', () => {
  const servers = files(SRC).filter((path) =>
    /^\s*["']use server["'];?/.test(readFileSync(path, "utf8")),
  );

  it("are found", () => {
    expect(servers.length).toBeGreaterThan(10);
  });

  it.each(servers.map((path) => [relative(SRC, path), path]))(
    "%s exports only async functions and types",
    (_, path) => {
      expect(badExports(readFileSync(path, "utf8"))).toEqual([]);
    },
  );

  it("refuses a constant, a plain function and a value re-export", () => {
    expect(
      badExports(
        [
          'export const FIELDS = ["a"] as const;',
          "export function sync() {}",
          'export { x } from "./x";',
          "export async function ok() {}",
          "export type T = string;",
          'export type { U } from "./u";',
        ].join("\n"),
      ),
    ).toEqual([
      'export const FIELDS = ["a"] as const;',
      "export function sync() {}",
      'export { x } from "./x";',
    ]);
  });
});
