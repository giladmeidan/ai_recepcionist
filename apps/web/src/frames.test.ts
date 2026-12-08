import { readdirSync, readFileSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import { describe, expect, it } from "vitest";

// T073 D3: the root layout draws no header, because a layout below it could not remove one and the
// dashboard of a business has the sidebar instead. So each page (or a layout between it and
// `[locale]`) puts its frame around itself: `HeaderFrame`, or `AppSidebar` for a business. This test
// is what keeps a new page from shipping with no frame, or with two. Which branch of a file has the
// frame is the job of that file's own tests.
const locale = join(import.meta.dirname, "app", "[locale]");

const uses = (file: string, frame: string) =>
  new RegExp(`<${frame}\\b`).test(
    readFileSync(file, "utf8").replace(/\/\*[\s\S]*?\*\/|\/\/.*$/gm, ""),
  );
// `AppShell` is the header without the language switch: what `HeaderFrame` is made of, and what the
// root layout used before T073. `AuthFrame` (T216) is the signed-out pages' frame, with its own logo
// row: a page in it must not also have the header.
const isFrame = (file: string) =>
  ["HeaderFrame", "AppSidebar", "AppShell", "AuthFrame"].some((frame) => uses(file, frame));

const files = readdirSync(locale, { recursive: true, encoding: "utf8" }).map((file) =>
  join(locale, file),
);
const pages = files.filter((file) => /[/\\]page\.tsx$/.test(file));

// The page itself and every `layout` or `template` between it and `[locale]`, whose own layout is
// checked apart: it is above the error and not-found pages too.
function chain(page: string): string[] {
  const out = [page];
  for (let dir = dirname(page); dir !== locale; dir = dirname(dir)) {
    out.push(
      ...files.filter((file) => dirname(file) === dir && /(layout|template)\.tsx$/.test(file)),
    );
  }
  return out;
}

describe("every page has exactly one frame", () => {
  it("finds the pages this test is meant to read", () => {
    const found = pages.map((page) => relative(locale, dirname(page)));
    expect(found).toEqual(
      expect.arrayContaining(["(shell)", "sign-in", join("businesses", "[id]"), "reset-password"]),
    );
  });

  it.each(pages.map((page) => [relative(locale, page), page]))("%s", (_name, page) => {
    expect(
      chain(page)
        .filter(isFrame)
        .map((file) => relative(locale, file)),
      "the files that put a frame around this page",
    ).toHaveLength(1);
  });

  it("has no frame directly in [locale]: not in the root layout, not in a template beside it", () => {
    const root = ["layout.tsx", "template.tsx"].map((name) => join(locale, name));
    expect(files).toContain(root[0]);
    expect(root.filter((file) => files.includes(file) && isFrame(file))).toEqual([]);
  });

  // Both render directly inside the root layout, never inside a page's frame.
  it.each(["not-found.tsx", "error.tsx"])("%s puts the header around itself", (name) => {
    expect(uses(join(locale, name), "HeaderFrame")).toBe(true);
    expect(uses(join(locale, name), "AppSidebar")).toBe(false);
  });
});
