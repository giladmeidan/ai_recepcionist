import { readdirSync, readFileSync } from "node:fs";
import { join, relative } from "node:path";
import { describe, expect, it } from "vitest";

// Right-to-left layouts need logical utilities (ms, me, ps, pe, inset-s, inset-e, text-start,
// text-end, rounded-s, rounded-e, border-s, border-e, float-start, float-end). This fails on the
// physical ones, in three places:
//  1. Tailwind classes, in any source file (`ml-2`, `pr-(--x)`, `scroll-ml-2`, `text-left`...);
//  2. CSS properties, in `.css` files (`margin-left`, `left: 0`, `text-align: left`...);
//  3. camelCase style properties, in `.ts`/`.tsx`/`.jsx`/`.js` files (`marginLeft`, `paddingRight`...).
// Not caught: a physical class assembled from pieces at run time, and `style={{ left: 0 }}`.
const NOT_PART_OF_A_WORD = String.raw`(?<![\w-])`;
const anywhere = (alternatives: string[], flags = "g") =>
  new RegExp(
    alternatives.map((alternative) => `${NOT_PART_OF_A_WORD}(?:${alternative})`).join("|"),
    flags,
  );

const PHYSICAL_CLASS = anywhere([
  String.raw`-?(?:scroll-)?[mp][lr]-[0-9a-z\[(]`, // margin, padding, scroll margin, scroll padding
  String.raw`-?(?:left|right)-(?:\d|\[|\(|px\b|full\b|auto\b)`, // inset
  String.raw`text-(?:left|right)\b`,
  String.raw`(?:float|clear)-(?:left|right)\b`,
  String.raw`rounded-(?:l|r|tl|tr|bl|br)(?![a-z])`,
  String.raw`border-[lr](?![a-z])`,
]);

const PHYSICAL_CSS = anywhere([
  String.raw`(?:margin|padding|border)-(?:left|right)\b`,
  String.raw`border-(?:top|bottom)-(?:left|right)-radius\b`,
  String.raw`scroll-(?:margin|padding)-(?:left|right)\b`,
  String.raw`(?:left|right)\s*:`,
  String.raw`(?:text-align|float|clear)\s*:\s*(?:left|right)\b`,
]);

const PHYSICAL_STYLE_PROP = anywhere([
  String.raw`(?:margin|padding|border)(?:Left|Right)\b`,
  String.raw`border(?:Top|Bottom)(?:Left|Right)Radius\b`,
]);

function findPhysicalClasses(text: string, file = "x.tsx"): string[] {
  const patterns = file.endsWith(".css")
    ? [PHYSICAL_CLASS, PHYSICAL_CSS]
    : [PHYSICAL_CLASS, PHYSICAL_STYLE_PROP];
  return patterns.flatMap((pattern) => [...text.matchAll(pattern)].map((match) => match[0]));
}

const cls = (...parts: string[]) => parts.join("-");

function sourceFiles(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) return entry.name === "node_modules" ? [] : sourceFiles(path);
    return /\.(tsx?|jsx?|css)$/.test(entry.name) && !/\.test\.[jt]sx?$/.test(entry.name)
      ? [path]
      : [];
  });
}

describe("findPhysicalClasses", () => {
  it("finds physical direction classes, with variants and negative values", () => {
    expect(findPhysicalClasses(`class="${cls("ml", "2")} ${cls("text", "left")}"`)).toEqual([
      cls("ml", "2"),
      cls("text", "left"),
    ]);
    expect(findPhysicalClasses(`hover:${cls("pr", "[3px]")} -${cls("left", "1/2")}`)).toHaveLength(
      2,
    );
    expect(
      findPhysicalClasses(
        `${cls("rounded", "l")} ${cls("rounded", "r", "lg")} ${cls("border", "l")} ${cls("border", "r", "2")}`,
      ),
    ).toHaveLength(4);
  });

  it("finds the CSS-variable forms and the scroll, float and clear utilities", () => {
    for (const bad of [
      `${cls("ml", "(--gap)")}`,
      `${cls("pr", "(length:--x)")}`,
      `${cls("scroll", "ml", "2")}`,
      `${cls("scroll", "pr", "4")}`,
      `${cls("float", "left")}`,
      `${cls("clear", "right")}`,
    ]) {
      expect(findPhysicalClasses(`class="${bad}"`), bad).toHaveLength(1);
    }
  });

  it("finds physical properties in CSS files and style props in code", () => {
    for (const bad of [
      "margin-left: 4px",
      "padding-right: 0",
      "border-left: 1px solid",
      ".a { left: 0 }",
      "text-align: right",
      "float: left",
    ]) {
      expect(findPhysicalClasses(bad, "x.css"), bad).toHaveLength(1);
    }
    expect(findPhysicalClasses("style={{ marginLeft: 4 }}")).toEqual(["marginLeft"]);
    expect(findPhysicalClasses("style={{ paddingRight: 4 }}")).toEqual(["paddingRight"]);
  });

  it("accepts logical classes, logical properties and unrelated words", () => {
    expect(
      findPhysicalClasses(
        "ms-2 me-2 ps-2 pe-2 inset-s-0 text-start text-end rounded-s-lg float-start scroll-ms-2",
      ),
    ).toEqual([]);
    expect(findPhysicalClasses("html-body border-lime-500 rounded-lg text-red-500")).toEqual([]);
    expect(
      findPhysicalClasses(
        "margin-inline-start: 4px; inset-inline-end: 0; text-align: start",
        "x.css",
      ),
    ).toEqual([]);
  });
});

describe("source files", () => {
  const roots = [join(import.meta.dirname), join(import.meta.dirname, "../../../packages/ui/src")];
  const repoRoot = join(import.meta.dirname, "../../..");

  it("use no physical direction classes (apps/web/src and packages/ui/src)", () => {
    const found = roots
      .flatMap(sourceFiles)
      .flatMap((file) =>
        findPhysicalClasses(readFileSync(file, "utf8"), file).map(
          (match) => `${relative(repoRoot, file)}: "${match}" (use the logical form)`,
        ),
      );
    expect(found).toEqual([]);
  });
});
