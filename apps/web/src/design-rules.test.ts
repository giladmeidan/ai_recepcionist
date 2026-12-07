import { readdirSync, readFileSync } from "node:fs";
import { join, relative } from "node:path";
import { describe, expect, it } from "vitest";

// The design's rules, kept by a scan of the source (like physical-classes.test.ts), so a screen cannot
// quietly drift from the tokens:
//  - a colour is a token, never a hex value (the one file that defines them is exempt; the favicon,
//    `app/icon.svg`, is a static image with its own two hex colours, and only .ts, .tsx and .css
//    files are scanned);
//  - weights are 400, 500 and 600 (`font-normal`, `font-medium`, `font-semibold`); 700 comes only
//    through the display heading's `text-display` token, so `font-bold` and heavier are refused, and
//    so is anything below 400 (redesign plan, decision 3);
//  - no green anywhere, success included (decision 5): no `emerald` or `green` class or token;
//  - nothing removes the global focus ring (`:focus-visible` in packages/ui/src/styles/globals.css)
//    or replaces it with a box-shadow ring. A Tailwind utility beats `@layer base`, so one stray
//    `outline-none` hides the ring on that element.
// Test files are not scanned (they spell these out to check for them), and neither are comments.
const roots = [join(import.meta.dirname), join(import.meta.dirname, "../../../packages/ui/src")];
const repoRoot = join(import.meta.dirname, "../../..");
const TOKEN_FILE = join(repoRoot, "packages/ui/src/styles/globals.css");
const ERROR_VIEW = join(import.meta.dirname, "components/error-view.tsx");

const HEX = /#[0-9a-fA-F]{8}\b|#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3,4}\b/g;
const WEIGHT = /font-(?:thin|extralight|light|bold|extrabold|black)\b/g;
// A green class or token: `bg-emerald-500`, `text-green-700`, `--color-green`, `green-soft`, or the
// word on its own in a class list. Tailwind's palette has both names; this design has neither.
const GREEN = /(?<![\w])(?:emerald|green)(?![\w])|-(?:emerald|green)(?:-|\b)/gi;
// Every way to hide the global outline, with or without a variant prefix (`focus-visible:outline-0`
// contains `outline-0`): the Tailwind utilities, an arbitrary `[outline:none]` or `[outline:0]`, and
// a box-shadow ring in place of it.
const FOCUS_REMOVED =
  /outline-(?:none|hidden|0|transparent)(?![\w-])|\[outline(?:-width|-style|-color)?:(?:none|0|transparent)|(?:^|[\s"'`:])(?:focus-visible:|focus:)?ring(?:-[\w/[\]()-]+)?(?=[\s"'`]|$)/gm;
// `transition-colors` and `transition-all` (and a bare `transition`, which is `all`) also animate
// `outline-color`. An unfocused element's outline colour is its text colour, so on focus the ring
// would fade in from that colour instead of showing the ring colour at once. List the properties instead:
// `transition-[color,background-color,border-color]`.
const TRANSITION_OF_OUTLINE = /(?<![\w-])transition(?:-all|-colors)?(?![\w[-])/g;
// The heading `error-view.tsx` focuses by script keeps `outline-none` in its own class; nothing else
// in that file may.
const ERROR_HEADING = /(<h1 ref=\{heading\} tabIndex=\{-1\} className="[^"]*?)\s*outline-none/;

function sourceFiles(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) return entry.name === "node_modules" ? [] : sourceFiles(path);
    return /\.(tsx?|css)$/.test(entry.name) && !/\.test\.[jt]sx?$/.test(entry.name) ? [path] : [];
  });
}

function withoutComments(text: string): string {
  return text.replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:])\/\/.*$/gm, "$1");
}

function scan(
  pattern: RegExp,
  prepare: (file: string, text: string) => string = (_, text) => text,
) {
  return roots
    .flatMap(sourceFiles)
    .flatMap((file) =>
      [...prepare(file, withoutComments(readFileSync(file, "utf8"))).matchAll(pattern)].map(
        (match) => `${relative(repoRoot, file)}: "${match[0]}"`,
      ),
    );
}

describe("design rules (source scan)", () => {
  it("finds the source files it is meant to scan", () => {
    const files = roots.flatMap(sourceFiles).map((file) => relative(repoRoot, file));
    expect(files).toContain("apps/web/src/components/sign-in-form.tsx");
    expect(files).toContain("packages/ui/src/components/button.tsx");
    expect(files).toContain("packages/ui/src/styles/globals.css");
  });

  it("writes no hex colour outside the token file", () => {
    expect(scan(HEX, (file, text) => (file === TOKEN_FILE ? "" : text))).toEqual([]);
  });

  it("uses font weights 400, 500 and 600 only (700 only through text-display)", () => {
    expect(scan(WEIGHT)).toEqual([]);
  });

  it("names no green colour, class or token (emerald, green)", () => {
    expect(scan(GREEN)).toEqual([]);
  });

  it("removes no focus ring and draws no box-shadow one, except on the heading focused by script", () => {
    const found = scan(FOCUS_REMOVED, (file, text) =>
      file === ERROR_VIEW ? text.replace(ERROR_HEADING, "$1") : text,
    );
    expect(found).toEqual([]);
  });

  it("keeps the one allowed exception to the one heading", () => {
    const text = withoutComments(readFileSync(ERROR_VIEW, "utf8"));
    expect(text.match(/outline-none/g)).toHaveLength(1);
    expect(text).toMatch(ERROR_HEADING);
  });

  it("transitions no element's outline colour (no transition-colors, transition-all or bare transition)", () => {
    expect(scan(TRANSITION_OF_OUTLINE)).toEqual([]);
  });

  it("uses no arbitrary radius clamp", () => {
    expect(scan(/rounded-\[min\(/g)).toEqual([]);
  });
});

describe("the scans catch what they are meant to", () => {
  const hits = (pattern: RegExp, text: string) => [...text.matchAll(pattern)].length;

  it("hex colours, not anchors", () => {
    expect(hits(HEX, 'color: "#3FB984"')).toBe(1);
    expect(hits(HEX, "bg-[#fff] text-[#E9EEEB]")).toBe(2);
    expect(hits(HEX, 'href="#main"')).toBe(0);
  });

  it("weights above 600 and below 400", () => {
    for (const bad of [
      "font-bold",
      "font-extrabold",
      "font-black",
      "font-light",
      "font-extralight",
      "font-thin",
      "text-sm md:font-bold",
    ]) {
      expect(hits(WEIGHT, bad), bad).toBe(1);
    }
    expect(hits(WEIGHT, "font-medium font-normal font-semibold font-sans font-mono")).toBe(0);
  });

  it("green and emerald, in classes and tokens, not other words", () => {
    for (const bad of [
      "bg-emerald-500",
      "text-green-700",
      "hover:bg-green-50",
      "border-emerald",
      "--color-green: var(--green);",
      "var(--emerald-soft)",
      "fill-Green-600",
      '"green"',
    ]) {
      expect(hits(GREEN, bad), bad).toBeGreaterThan(0);
    }
    for (const fine of ["evergreen", "greenhouse", "text-brand", "bg-success-soft", "screen"]) {
      expect(hits(GREEN, fine), fine).toBe(0);
    }
  });

  it("a removed or faked focus ring, not the words around it", () => {
    for (const bad of [
      "outline-none",
      "outline-hidden",
      'className="focus-visible:ring-2"',
      'className="a focus-visible:ring-ring"',
      'className="ring-3 ring-destructive/20"',
      "aria-invalid:ring-3",
    ]) {
      expect(hits(FOCUS_REMOVED, bad), bad).toBeGreaterThan(0);
    }
    for (const bad of [
      "outline-0",
      "focus-visible:outline-0",
      "sm:outline-transparent",
      "[outline:none]",
      "focus-visible:[outline:0]",
      "[outline-style:none]",
    ]) {
      expect(hits(FOCUS_REMOVED, bad), bad).toBeGreaterThan(0);
    }
    for (const fine of [
      "string-case",
      "ringtone",
      "focus-visible:outline-2",
      "forcing",
      "outline-offset-0",
    ]) {
      expect(hits(FOCUS_REMOVED, fine), fine).toBe(0);
    }
  });

  it("a transition that animates the outline colour, not one that lists its properties", () => {
    for (const bad of [
      "transition",
      "transition-all",
      "transition-colors",
      "a transition-colors b",
    ]) {
      expect(hits(TRANSITION_OF_OUTLINE, bad), bad).toBe(1);
    }
    for (const fine of [
      "transition-[color,background-color,border-color]",
      "transition-opacity",
      "transition-transform",
      "translate-y-px",
    ]) {
      expect(hits(TRANSITION_OF_OUTLINE, fine), fine).toBe(0);
    }
  });
});
