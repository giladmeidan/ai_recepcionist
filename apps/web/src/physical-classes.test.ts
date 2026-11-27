import { readdirSync, readFileSync } from "node:fs";
import { join, relative } from "node:path";
import { describe, expect, it } from "vitest";

// Right-to-left layouts need logical utilities (ms, me, ps, pe, inset-s, inset-e, text-start,
// text-end, rounded-s, rounded-e, border-s, border-e). This fails on the physical ones.
const NOT_PART_OF_A_WORD = String.raw`(?<![\w-])`;
const PHYSICAL = new RegExp(
  [
    String.raw`-?(?:m|p)[lr]-[0-9a-z\[]`, // margin and padding
    String.raw`-?(?:left|right)-(?:\d|\[|\(|px\b|full\b|auto\b)`, // inset
    String.raw`text-(?:left|right)\b`,
    String.raw`rounded-(?:l|r|tl|tr|bl|br)(?![a-z])`,
    String.raw`border-[lr](?![a-z])`,
  ]
    .map((alternative) => `${NOT_PART_OF_A_WORD}(?:${alternative})`)
    .join("|"),
  "g",
);

function findPhysicalClasses(text: string): string[] {
  return [...text.matchAll(PHYSICAL)].map((match) => match[0]);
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

  it("accepts logical classes and unrelated words", () => {
    expect(
      findPhysicalClasses("ms-2 me-2 ps-2 pe-2 inset-s-0 text-start text-end rounded-s-lg"),
    ).toEqual([]);
    expect(findPhysicalClasses("html-body border-lime-500 rounded-lg text-red-500")).toEqual([]);
  });
});

describe("source files", () => {
  const roots = [join(import.meta.dirname), join(import.meta.dirname, "../../../packages/ui/src")];
  const repoRoot = join(import.meta.dirname, "../../..");

  it("use no physical direction classes (apps/web/src and packages/ui/src)", () => {
    const found = roots
      .flatMap(sourceFiles)
      .flatMap((file) =>
        findPhysicalClasses(readFileSync(file, "utf8")).map(
          (match) => `${relative(repoRoot, file)}: "${match}" (use the logical form)`,
        ),
      );
    expect(found).toEqual([]);
  });
});
