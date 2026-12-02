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

const read = (file: string) => strip(readFileSync(file, "utf8"));

// A signed-in page or layout, by what it does: it calls `requireUser(` or `loadBusiness(` (the two
// session checks that end in a page) and builds a frame with `<HeaderFrame`. `reset-password` has a
// frame of its own but checks `requireRecoverySession(`, not a signed-in owner: D2 gives it no entries,
// and this rule does not match it, so it needs no exception.
const hasSessionCheck = (source: string) => /\b(?:requireUser|loadBusiness)\(/.test(source);
const frames = (source: string) => source.match(/<HeaderFrame\b[^>]*>/g) ?? [];
const signedIn = files.filter((file) => {
  const source = read(file);
  return hasSessionCheck(source) && frames(source).length > 0;
});
const rel = (list: string[]) => list.map((file) => relative(root, file)).sort();

describe("which files give the header the account entries", () => {
  it("finds the files this test is meant to read", () => {
    expect(rel(signedIn)).toEqual(
      rel([
        join(root, "[locale]", "account", "layout.tsx"),
        join(root, "[locale]", "businesses", "(list)", "layout.tsx"),
        join(root, "[locale]", "businesses", "[id]", "layout.tsx"),
        join(root, "[locale]", "businesses", "new", "page.tsx"),
      ]),
    );
    expect(files.map((file) => relative(root, file))).toEqual(
      expect.arrayContaining([join("[locale]", "sign-in", "layout.tsx")]),
    );
  });

  // The way a signed-in page loses its sign-out: a new page that checks the session and draws a
  // plain `<HeaderFrame>`. Every frame in such a file is checked, not one per file: a layout has an
  // error branch and a normal branch, and each is a screen an owner may be on.
  it.each(signedIn.map((file) => [relative(root, file), file]))(
    "%s: every <HeaderFrame> passes account",
    (_name, file) => {
      const without = frames(read(file!)).filter((tag) => !/\baccount=/.test(tag));
      expect(without, "frames with no account prop").toEqual([]);
    },
  );

  it("is never a file that has not passed a session check", () => {
    const passing = files.filter((file) => /<HeaderFrame\b[^>]*\baccount=/.test(read(file)));
    expect(rel(passing)).toEqual(rel(signedIn));
  });

  it("is never the frame itself: it reads no cookie, header or session", () => {
    const frame = read(join(import.meta.dirname, "components", "header-frame.tsx"));
    expect(frame).not.toMatch(/cookies|headers\(|getClaims|requireUser|getSession|next\/headers/);
  });
});
