import { existsSync, readdirSync, readFileSync } from "node:fs";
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

  // T072: the create page's real 307 (signed out) and its 200 (signed in) depend on where it lives.
  // It must be a sibling of `(list)` and `[id]`: under `(list)` the list's session layout and
  // `loading.tsx` would wrap it, and with a loading file of its own a redirect would arrive after the
  // loading shell. The static `new` segment then wins over `[id]`.
  it("keeps the create page beside (list) and [id], with no layout or loading file of its own", () => {
    const create = join(businesses, "new");
    expect(existsSync(join(create, "page.tsx"))).toBe(true);
    expect(existsSync(join(businesses, "(list)", "new"))).toBe(false);
    expect(existsSync(join(dashboard, "new"))).toBe(false);
    expect(readdirSync(create).filter((file) => /^(layout|loading|template)\./.test(file))).toEqual(
      [],
    );
  });

  // T092 D6: the reset page redirects a person who has no fresh recovery session. With a `loading`,
  // `layout` or `template` file beside it the redirect would arrive after the loading shell's 200, and
  // the page's real 307 (which E1 and the real-stack checks rely on) would be lost.
  it("keeps the reset page free of loading, layout and template files", () => {
    const reset = join(locale, "reset-password");
    expect(existsSync(join(reset, "page.tsx"))).toBe(true);
    expect(readdirSync(reset).filter((file) => /^(loading|layout|template)\./.test(file))).toEqual(
      [],
    );
  });

  it("keeps the list's loading state in a group of its own, away from the dashboard", () => {
    expect(loadingFiles(businesses)).toEqual([
      join("[locale]", "businesses", "(list)", "loading.tsx"),
    ]);
  });

  // A `<Suspense>` around `{children}` in a layout above the dashboard is a boundary too: it would
  // start the response before `notFound()` runs, exactly like a `loading.tsx`. The language switch
  // has a Suspense of its own (`locale-switch.tsx`, for `useSearchParams`) that does not wrap the
  // page, so the check is for a Suspense that contains `{children}`, not for any Suspense.
  it.each([
    ["app/layout", join(app, "layout.tsx")],
    ["app/[locale]/layout", join(locale, "layout.tsx")],
    ["app/[locale]/businesses/layout", join(businesses, "layout.tsx")],
    ["app/[locale]/businesses/[id]/layout", join(dashboard, "layout.tsx")],
    ["app/[locale]/businesses/[id]/page", join(dashboard, "page.tsx")],
  ])("has no <Suspense> around the page in %s", (_name, file) => {
    if (!existsSync(file)) return;
    const source = readFileSync(file, "utf8").replace(/\/\*[\s\S]*?\*\/|\/\/.*$/gm, "");
    expect(source).not.toMatch(/<Suspense[\s>][\s\S]*\{children\}[\s\S]*<\/Suspense>/);
  });

  it("finds the files this test is meant to read (the root layouts exist)", () => {
    expect(existsSync(join(locale, "layout.tsx"))).toBe(true);
    expect(existsSync(join(dashboard, "page.tsx"))).toBe(true);
  });

  // Not-found for a business is the `[locale]` not-found page, the same as for an unknown URL
  // under the locale. A `not-found.tsx` inside `businesses/` would give the dashboard its own 404
  // body, and the three cases of A9 (another user's business, an unknown id, a malformed id) must
  // stay one page.
  it("has no not-found file of its own inside businesses/", () => {
    const found = (dir: string): string[] =>
      readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
        const path = join(dir, entry.name);
        if (entry.isDirectory()) return found(path);
        return /^not-found\./.test(entry.name) ? [relative(app, path)] : [];
      });
    expect(found(businesses)).toEqual([]);
    expect(existsSync(join(locale, "not-found.tsx"))).toBe(true);
  });
});
