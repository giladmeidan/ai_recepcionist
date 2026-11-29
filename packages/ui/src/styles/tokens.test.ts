import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

// The design tokens are the one place a hex colour may live (docs/design/README.md, "V1 soft
// charcoal"). This test reads `globals.css` as text: it pins every value, the `@theme` mapping that
// turns each token into a Tailwind class, the radii, dark-only, the focus rule and the contrast of
// every pair of colours that text is drawn in.
const source = readFileSync(join(import.meta.dirname, "globals.css"), "utf8");
// Comments out: a sentence with a colon in it must not read as a declaration.
const css = source.replace(/\/\*[\s\S]*?\*\//g, "");

const TOKENS = {
  background: "#17191A",
  foreground: "#E9EEEB",
  card: "#1F2223",
  "card-foreground": "#E9EEEB",
  secondary: "#262A2B",
  "secondary-foreground": "#E9EEEB",
  muted: "#2A2E2D",
  "muted-foreground": "#8E9692",
  "subtle-foreground": "#5B6460",
  primary: "#3FB984",
  "primary-hover": "#5FD3A0",
  "primary-foreground": "#0D1F17",
  accent: "#1C3027",
  "accent-foreground": "#3FB984",
  "accent-border": "#2E7D5B",
  "accent-faint": "#23302A",
  destructive: "#E07A7A",
  "destructive-soft": "#352020",
  warning: "#D9A54A",
  "warning-soft": "#33291A",
  info: "#79A9E0",
  "info-soft": "#1D2838",
  border: "#2C302F",
  input: "#2C302F",
  ring: "#3FB984",
} as const;

const RADII = { sm: "4px", md: "6px", lg: "8px", tile: "10px", xl: "12px" } as const;

// The text between `selector {` and its matching `}` (the blocks in this file do not nest).
function block(selector: string): string {
  const start = css.indexOf(`${selector} {`);
  expect(start, `${selector} block`).toBeGreaterThanOrEqual(0);
  return css.slice(start, css.indexOf("}", start));
}

// Declarations of one block, `--name: value` (a custom property or any other property).
function declarations(body: string): Map<string, string> {
  const map = new Map<string, string>();
  for (const match of body.matchAll(/([-\w]+)\s*:\s*([^;]+);/g)) {
    map.set(match[1]!, match[2]!.replace(/\s+/g, " ").trim());
  }
  return map;
}

const root = declarations(block(":root"));
const theme = declarations(block("@theme inline"));

describe("colour tokens", () => {
  it.each(Object.entries(TOKENS))("--%s is %s", (name, value) => {
    expect(root.get(`--${name}`)?.toUpperCase()).toBe(value);
  });

  it.each(Object.keys(TOKENS))("--%s becomes a Tailwind colour in @theme inline", (name) => {
    expect(theme.get(`--color-${name}`)).toBe(`var(--${name})`);
  });

  it("has no token the design does not list", () => {
    const colours = [...root.keys()].filter(
      (name) => name.startsWith("--") && /^#[0-9a-f]{6}$/i.test(root.get(name)!),
    );
    expect(colours.sort()).toEqual(
      Object.keys(TOKENS)
        .map((name) => `--${name}`)
        .sort(),
    );
  });
});

describe("radius tokens", () => {
  it.each(Object.entries(RADII))("--radius-%s is %s", (name, value) => {
    expect(theme.get(`--radius-${name}`)).toBe(value);
  });

  it("drops the old --radius arithmetic", () => {
    expect(css).not.toMatch(/--radius:/);
    expect(css).not.toContain("calc(var(--radius)");
  });
});

describe("type scale", () => {
  it("has the one 13 px step, for labels, hints and errors", () => {
    expect(theme.get("--text-small")).toBe("0.8125rem");
  });

  it("maps the fonts the layout provides (Plex Hebrew, Plex, system; Plex Mono, monospace)", () => {
    expect(theme.get("--font-sans")).toBe(
      "var(--font-plex-sans-hebrew), var(--font-plex-sans), ui-sans-serif, system-ui, sans-serif",
    );
    expect(theme.get("--font-mono")).toBe("var(--font-plex-mono), ui-monospace, monospace");
  });
});

describe("dark only", () => {
  it(":root says color-scheme: dark", () => {
    expect(root.get("color-scheme")).toBe("dark");
  });

  it("has no .dark selector and no prefers-color-scheme", () => {
    expect(css).not.toMatch(/\.dark\b/);
    expect(css).not.toContain("prefers-color-scheme");
  });
});

describe("base styles", () => {
  it("draws the focus ring as a 2 px solid outline in the ring colour, 2 px away", () => {
    const rule = declarations(block(":focus-visible"));
    expect(rule.get("outline")).toBe("2px solid var(--ring)");
    expect(rule.get("outline-offset")).toBe("2px");
  });

  it("puts the page ground, text colour and font on the body", () => {
    const body = block("body");
    expect(body).toContain("bg-background");
    expect(body).toContain("text-foreground");
    expect(body).toContain("font-sans");
  });

  it("selects text with the accent border colour", () => {
    const rule = block("::selection");
    expect(rule).toContain("var(--accent-border)");
    expect(rule).toContain("var(--foreground)");
  });
});

// WCAG 2.x contrast ratio from sRGB hex values.
function luminance(hex: string): number {
  const [r, g, b] = [1, 3, 5].map((index) => {
    const channel = parseInt(hex.slice(index, index + 2), 16) / 255;
    return channel <= 0.03928 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
  }) as [number, number, number];
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function ratio(foreground: keyof typeof TOKENS, background: keyof typeof TOKENS): number {
  const [a, b] = [luminance(TOKENS[foreground]), luminance(TOKENS[background])];
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
}

// The ratios are computed from TOKENS. They are the shipped ratios because the first test of the
// contrast block checks, with this function, that every value in the css file equals TOKENS.
function fromFile(name: keyof typeof TOKENS): string {
  return root.get(`--${name}`)!;
}

const TEXT_PAIRS: [keyof typeof TOKENS, keyof typeof TOKENS][] = [
  ["foreground", "background"],
  ["foreground", "card"],
  ["foreground", "secondary"],
  ["foreground", "accent-faint"],
  ["muted-foreground", "background"],
  ["muted-foreground", "card"],
  ["muted-foreground", "muted"],
  ["primary", "background"],
  ["primary", "card"],
  ["primary-hover", "background"],
  ["primary-hover", "card"],
  ["primary-foreground", "primary"],
  ["primary-foreground", "primary-hover"],
  ["accent-foreground", "accent"],
  ["destructive", "background"],
  ["destructive", "card"],
  ["destructive", "destructive-soft"],
  ["warning", "warning-soft"],
  ["info", "info-soft"],
];

describe("contrast (WCAG 2.x)", () => {
  it("the file's values equal the pinned ones, so the ratios below are the shipped ones", () => {
    for (const name of Object.keys(TOKENS) as (keyof typeof TOKENS)[]) {
      expect(fromFile(name).toUpperCase()).toBe(TOKENS[name]);
    }
  });

  it.each(TEXT_PAIRS)("%s on %s is at least 4.5:1", (foreground, background) => {
    expect(ratio(foreground, background)).toBeGreaterThanOrEqual(4.5);
  });

  it.each([
    ["ring", "background"],
    ["ring", "card"],
  ] as const)("%s on %s is at least 3:1", (foreground, background) => {
    expect(ratio(foreground, background)).toBeGreaterThanOrEqual(3);
  });

  it("prints the ratios (for the build log)", () => {
    const pairs: [keyof typeof TOKENS, keyof typeof TOKENS][] = [
      ...TEXT_PAIRS,
      ["ring", "background"],
      ["ring", "card"],
    ];
    const lines = pairs.map(([a, b]) => `${a} on ${b}: ${ratio(a, b).toFixed(2)}`);
    console.info(lines.join("\n"));
    expect(lines.length).toBeGreaterThan(0);
  });
});
