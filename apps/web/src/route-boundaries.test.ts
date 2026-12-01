import { existsSync, readdirSync } from "node:fs";
import { join, relative } from "node:path";
import { describe, expect, it } from "vitest";

// A `loading.tsx` starts the response before the page and the layouts under it have run, so a
// `notFound()` or a redirect thrown below it arrives too late: the status is already 200 (measured
// on Next 16.4.6, see `[locale]/(shell)/loading.tsx`). The dashboard of one business must answer a
// real 404 for another user's business, so no loading boundary may sit above its layout. This test
// stands in for the status check an e2e test will make (T013): it fails when one is added.
const app = join(import.meta.dirname, "app");
const locale = join(app, "[locale]");
const businesses = join(locale, "businesses");
const dashboard = join(businesses, "[id]");

function loadingFiles(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) return loadingFiles(path);
    return /^loading\.(tsx|ts|jsx|js)$/.test(entry.name) ? [relative(app, path)] : [];
  });
}

describe("no loading boundary above the dashboard's 404 decision", () => {
  it.each([
    ["app/", app],
    ["app/[locale]/", locale],
    ["app/[locale]/businesses/", businesses],
    ["app/[locale]/businesses/[id]/", dashboard],
  ])("has no loading file directly in %s", (_name, dir) => {
    const own = readdirSync(dir).filter((file) => /^loading\./.test(file));
    expect(own).toEqual([]);
  });

  it("finds the dashboard layout that makes the decision", () => {
    expect(existsSync(join(dashboard, "layout.tsx"))).toBe(true);
  });

  it("keeps the list's loading state in a group of its own, away from the dashboard", () => {
    expect(loadingFiles(businesses)).toEqual([
      join("[locale]", "businesses", "(list)", "loading.tsx"),
    ]);
  });
});
