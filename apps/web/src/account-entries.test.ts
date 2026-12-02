import { readdirSync, readFileSync } from "node:fs";
import { join, relative } from "node:path";
import { describe, expect, it } from "vitest";

// T075 D2/D3: the caller says whether its page has the account link and sign-out, the frame never
// looks (it reads no cookie, so the home page stays static). This test is the list of who says so:
// the files that passed `requireUser`, and no other. A page that is not here and passes `account=`
// would show a sign-out button to a person who may not be signed in; a page that is here and forgets
// it leaves an owner who cannot leave (each file's own test holds that).
const root = join(import.meta.dirname, "app");

const strip = (source: string) => source.replace(/\/\*[\s\S]*?\*\/|\/\/.*$/gm, "");

const files = readdirSync(root, { recursive: true, encoding: "utf8" })
  .filter((file) => /\.tsx?$/.test(file) && !/\.test\.tsx?$/.test(file))
  .map((file) => join(root, file));

const WITH_ENTRIES = [
  join("[locale]", "account", "layout.tsx"),
  join("[locale]", "businesses", "(list)", "layout.tsx"),
  join("[locale]", "businesses", "[id]", "layout.tsx"),
  join("[locale]", "businesses", "new", "page.tsx"),
];

describe("which files give the header the account entries", () => {
  it("finds the files this test is meant to read", () => {
    expect(files.map((file) => relative(root, file))).toEqual(
      expect.arrayContaining([...WITH_ENTRIES, join("[locale]", "sign-in", "layout.tsx")]),
    );
  });

  it("is exactly the layouts and pages that have passed requireUser", () => {
    const passing = files
      .filter((file) => /<HeaderFrame\b[^>]*\baccount=/.test(strip(readFileSync(file, "utf8"))))
      .map((file) => relative(root, file));
    expect(passing.sort()).toEqual([...WITH_ENTRIES].sort());
  });

  it("is never the frame itself: it reads no cookie, header or session", () => {
    const frame = strip(
      readFileSync(join(import.meta.dirname, "components", "header-frame.tsx"), "utf8"),
    );
    expect(frame).not.toMatch(/cookies|headers\(|getClaims|requireUser|getSession|next\/headers/);
  });
});
