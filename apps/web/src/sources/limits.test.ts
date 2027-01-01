import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import en from "../../messages/en.json";
import he from "../../messages/he.json";
import {
  DAILY_UPLOAD_CAP,
  LIMIT_VALUES,
  EXTENSIONS,
  MAX_CHARACTERS,
  MAX_FILE_BYTES,
  MAX_PDF_PAGES,
} from "./limits";

// The words say what `limits.ts` says, and `limits.ts` says what the API holds (read from its own files, so a change
// in the API that this side does not follow fails here).
const api = (file: string) =>
  readFileSync(
    path.resolve(import.meta.dirname, "../../../api/src/aibos_api/modules/sources", file),
    "utf8",
  );
const constant = (source: string, name: string): number => {
  const found = new RegExp(`^${name} = ([0-9_ *]+)$`, "m").exec(source);
  if (found === null) throw new Error(`no ${name}`);
  return Function(`return ${found[1]!.replaceAll("_", "")}`)() as number;
};

describe("the limits in the words", () => {
  it("are the API's own", () => {
    const limits = api("limits.py");
    expect(MAX_FILE_BYTES).toBe(constant(limits, "MAX_BYTES"));
    expect(MAX_PDF_PAGES).toBe(constant(limits, "MAX_PDF_PAGES"));
    expect(MAX_CHARACTERS).toBe(constant(limits, "MAX_CHARACTERS"));
    expect(DAILY_UPLOAD_CAP).toBe(constant(api("limits.py"), "DAILY_UPLOAD_CAP"));
  });

  it("the endings the screen sends are the API's own", () => {
    const table = /^EXTENSION_TYPES = \{([^}]*)\}/m.exec(api("limits.py"))![1]!;
    expect([...table.matchAll(/"(\.[a-z]+)":/g)].map((found) => found[1])).toEqual([...EXTENSIONS]);
  });

  it.each([
    ["he", he],
    ["en", en],
  ])("are arguments of the %s sentences, never typed into them", (_locale, catalogue) => {
    const d = catalogue.Documents as unknown as { hint: string; refusal: Record<string, string> };
    expect(d.hint).toContain("{size}");
    expect(d.hint).toContain("{pages}");
    expect(d.refusal.fileTooLarge).toContain("{size}");
    expect(d.refusal.fileTooLong).toContain("{pages}");
    expect(d.refusal.fileTooLong).toContain("{characters");
    expect(d.refusal.uploadLimit).toContain("{count}");
    for (const text of [d.hint, ...Object.values(d.refusal)]) {
      expect(text).not.toMatch(/\b(10|30|50)\b|60,000/);
    }
    expect(LIMIT_VALUES).toEqual({ size: 10, pages: 30, characters: 60000, count: 50 });
  });
});
