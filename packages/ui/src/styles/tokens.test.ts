import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

// The design tokens are the one place a hex colour may live (the light navy-and-cobalt identity,
// owner decision of 2026-12-08, docs/plan/redesign-plan.md). This test reads `globals.css` as text:
// it pins every value, the `@theme` mapping that turns each token into a Tailwind class, the type
// scale, radii, shadows, motion and layers, the light colour scheme, the focus and reduced-motion
// rules and the contrast of every pair of colours that text, a control's edge or the ring is drawn in.
const source = readFileSync(join(import.meta.dirname, "globals.css"), "utf8");
// Comments out: a sentence with a colon in it must not read as a declaration.
const css = source.replace(/\/\*[\s\S]*?\*\//g, "");

const TOKENS = {
  background: "#F7F8FA",
  foreground: "#101828",
  card: "#FFFFFF",
  "card-foreground": "#101828",
  popover: "#FFFFFF",
  "popover-foreground": "#101828",
  secondary: "#F0F2F5",
  "secondary-foreground": "#101828",
  muted: "#E8EBF0",
  "muted-foreground": "#5B6577",
  "subtle-foreground": "#98A2B3",
  primary: "#14284B",
  "primary-hover": "#1E3A6B",
  "primary-active": "#0B1A33",
  "primary-foreground": "#FFFFFF",
  brand: "#245BDB",
  "brand-hover": "#1D4BB8",
  "brand-light": "#4679E8",
  "brand-foreground": "#FFFFFF",
  accent: "#EAF0FD",
  "accent-foreground": "#1D4BB8",
  "accent-border": "#BFD0F7",
  "accent-faint": "#F4F7FE",
  success: "#1D4BB8",
  "success-soft": "#EAF0FD",
  info: "#1D4BB8",
  "info-soft": "#EAF0FD",
  warning: "#B54708",
  "warning-soft": "#FFFAEB",
  destructive: "#B42318",
  "destructive-soft": "#FEF3F2",
  border: "#E4E7EC",
  input: "#878FA0",
  ring: "#245BDB",
} as const;
type Token = keyof typeof TOKENS;

// The dimming behind a dialog: the foreground navy-black at 45 %.
const OVERLAY = "rgba(16, 24, 40, 0.45)";

// 4 px progress bars and chips, 6 px pills, 10 px controls (and icon tiles), 12 px cards and
// panels, 16 px large cards, 20 px the sign-in panel.
const RADII = {
  sm: "4px",
  md: "6px",
  lg: "10px",
  tile: "10px",
  xl: "12px",
  "2xl": "16px",
  panel: "20px",
} as const;

// size / line height / weight / letter spacing. 700 is the display heading's alone.
const TYPE = {
  display: ["2.75rem", "1.15", "700", "-0.02em"],
  h1: ["1.75rem", "1.25", "600", "-0.01em"],
  h2: ["1.25rem", "1.35", "600", "-0.005em"],
  h3: ["1rem", "1.5", "600", "0em"],
  body: ["1rem", "1.6", "400", "0em"],
  small: ["0.8125rem", "1.5", "400", "0em"],
  caption: ["0.75rem", "1.5", "400", "0em"],
  overline: ["0.75rem", "1.4", "600", "0.06em"],
} as const;

// Cool-tinted: the foreground navy-black (16 24 40), never pure black.
const SHADOWS = {
  xs: "0 1px 2px rgba(16, 24, 40, 0.05)",
  sm: "0 1px 3px rgba(16, 24, 40, 0.08), 0 1px 2px rgba(16, 24, 40, 0.04)",
  md: "0 4px 12px -2px rgba(16, 24, 40, 0.08), 0 2px 4px -2px rgba(16, 24, 40, 0.04)",
  lg: "0 16px 40px -8px rgba(20, 40, 75, 0.14), 0 4px 12px -4px rgba(16, 24, 40, 0.06)",
} as const;

const DURATIONS = { fast: "120ms", base: "180ms", slow: "280ms" } as const;
const EASINGS = {
  standard: "cubic-bezier(0.2, 0, 0, 1)",
  enter: "cubic-bezier(0, 0, 0.2, 1)",
  exit: "cubic-bezier(0.4, 0, 1, 1)",
} as const;
const LAYERS = { sticky: "10", dropdown: "20", overlay: "30", modal: "40", toast: "50" } as const;

// The text between `selector {` and its matching `}`, counting nested braces. Spaces in the
// selector match any run of white space (prettier puts each part of a selector list on its own line).
function block(selector: string, text = css): string {
  const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/ /g, "\\s*");
  const match = new RegExp(`(?:^|[\\s;}])${escaped}\\s*\\{`).exec(text);
  expect(match, `${selector} block`).not.toBeNull();
  const brace = match!.index + match![0].length - 1;
  let depth = 0;
  for (let index = brace; index < text.length; index += 1) {
    if (text[index] === "{") depth += 1;
    if (text[index] === "}" && --depth === 0) return text.slice(brace + 1, index);
  }
  throw new Error(`${selector} is not closed`);
}

// Declarations of one block, `--name: value` (a custom property or any other property).
function declarations(body: string): Map<string, string> {
  const map = new Map<string, string>();
  for (const match of body.matchAll(/([-\w]+)\s*:\s*([^;{}]+);/g)) {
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

  it.each([...Object.keys(TOKENS), "overlay"])(
    "--%s becomes a Tailwind colour in @theme inline",
    (name) => {
      expect(theme.get(`--color-${name}`)).toBe(`var(--${name})`);
    },
  );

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

  it("writes every colour as six-digit hex, except the overlay scrim", () => {
    expect(root.get("--overlay")).toBe(OVERLAY);
  });

  it("has success in cobalt, the same pair as info: no green (decision 5)", () => {
    expect(TOKENS.success).toBe(TOKENS["accent-foreground"]);
    expect(TOKENS["success-soft"]).toBe(TOKENS.accent);
    expect(TOKENS.info).toBe(TOKENS.success);
  });

  it("draws the focus ring in the brand cobalt", () => {
    expect(TOKENS.ring).toBe(TOKENS.brand);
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
  it.each(Object.entries(TYPE))(
    "text-%s is %s, line height %s, weight %s, tracking %s",
    (name, [size, lineHeight, weight, tracking]) => {
      expect(theme.get(`--text-${name}`)).toBe(size);
      expect(theme.get(`--text-${name}--line-height`)).toBe(lineHeight);
      expect(theme.get(`--text-${name}--font-weight`)).toBe(weight);
      expect(theme.get(`--text-${name}--letter-spacing`)).toBe(tracking);
    },
  );

  it("has no step the design does not list", () => {
    const steps = [...theme.keys()].filter(
      (name) => /^--text-[\w-]+$/.test(name) && !name.includes("--", 2),
    );
    expect(steps.sort()).toEqual(
      Object.keys(TYPE)
        .map((name) => `--text-${name}`)
        .sort(),
    );
  });

  it("gives weight 700 to the display heading only", () => {
    const bold = [...theme.entries()].filter(
      ([name, value]) => name.endsWith("--font-weight") && value === "700",
    );
    expect(bold.map(([name]) => name)).toEqual(["--text-display--font-weight"]);
  });

  it("maps the fonts the layout provides (Inter for Latin, then Heebo for Hebrew; Plex Mono)", () => {
    // Inter's subset is Latin only and it has no metric fallback (fonts.ts), so a Hebrew letter
    // passes over it to Heebo instead of landing in "Inter Fallback" (Arial, which has Hebrew).
    expect(theme.get("--font-sans")).toBe(
      "var(--font-inter), var(--font-heebo), ui-sans-serif, system-ui, sans-serif",
    );
    expect(theme.get("--font-mono")).toBe("var(--font-plex-mono), ui-monospace, monospace");
  });
});

describe("shadows, motion and layers", () => {
  it.each(Object.entries(SHADOWS))("--shadow-%s is cool-tinted and subtle", (name, value) => {
    expect(theme.get(`--shadow-${name}`)).toBe(value);
  });

  it.each(Object.entries(DURATIONS))(
    "--duration-%s is %s, the class duration-%s",
    (name, value) => {
      expect(root.get(`--duration-${name}`)).toBe(value);
      expect(theme.get(`--transition-duration-${name}`)).toBe(`var(--duration-${name})`);
    },
  );

  it.each(Object.entries(EASINGS))("--ease-%s is %s", (name, value) => {
    expect(theme.get(`--ease-${name}`)).toBe(value);
  });

  it.each(Object.entries(LAYERS))("--z-%s is %s, the class z-%s", (name, value) => {
    expect(root.get(`--z-${name}`)).toBe(value);
    expect(theme.get(`--z-index-${name}`)).toBe(`var(--z-${name})`);
  });

  it("turns every animation and transition off when the system asks for reduced motion", () => {
    const media = block("@media (prefers-reduced-motion: reduce)");
    const rule = declarations(block("*, ::before, ::after", media));
    expect(rule.get("animation-duration")).toBe("0.01ms !important");
    expect(rule.get("animation-iteration-count")).toBe("1 !important");
    expect(rule.get("transition-duration")).toBe("0.01ms !important");
    expect(rule.get("transition-delay")).toBe("0s !important");
    expect(rule.get("scroll-behavior")).toBe("auto !important");
  });
});

describe("light only", () => {
  it(":root says color-scheme: light", () => {
    expect(root.get("color-scheme")).toBe("light");
  });

  it("has no .dark selector and no prefers-color-scheme", () => {
    expect(css).not.toMatch(/\.dark\b/);
    expect(css).not.toContain("prefers-color-scheme");
  });

  it("has no gradient", () => {
    expect(css).not.toMatch(/gradient\(/);
  });
});

describe("base styles", () => {
  it("draws the focus ring as a 2 px solid outline in the ring colour, 2 px away", () => {
    const rule = declarations(block(":focus-visible"));
    expect(rule.get("outline")).toBe("2px solid var(--ring)");
    expect(rule.get("outline-offset")).toBe("2px");
  });

  it("puts the page ground, text colour, font and the Hebrew line height on the body", () => {
    const body = block("body");
    expect(body).toContain("bg-background");
    expect(body).toContain("text-foreground");
    expect(body).toContain("font-sans");
    expect(body).toContain("leading-[1.6]");
  });

  it("drops the overline's letter-spacing in Hebrew (the utility's tracking variable, so a tracking class still wins)", () => {
    expect(declarations(block(".text-overline:lang(he)")).get("--tw-tracking")).toBe("0em");
  });

  it("selects text with the cobalt tint, in the foreground colour", () => {
    const rule = declarations(block("::selection"));
    expect(rule.get("background")).toBe("var(--accent-border)");
    expect(rule.get("color")).toBe("var(--foreground)");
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

function ratio(foreground: Token, background: Token): number {
  const [a, b] = [luminance(TOKENS[foreground]), luminance(TOKENS[background])];
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
}

// Text (and an icon that carries meaning) on a fill: 4.5:1.
const TEXT_PAIRS: [Token, Token][] = [
  ["foreground", "background"],
  ["foreground", "card"],
  ["foreground", "secondary"],
  ["foreground", "muted"],
  ["foreground", "accent"],
  ["foreground", "accent-faint"],
  ["foreground", "accent-border"],
  // An Alert's body text on its tone's fill (warning and danger; info is accent-faint, success accent).
  ["foreground", "success-soft"],
  ["foreground", "info-soft"],
  ["foreground", "warning-soft"],
  ["foreground", "destructive-soft"],
  ["card-foreground", "card"],
  ["popover-foreground", "popover"],
  ["secondary-foreground", "secondary"],
  ["muted-foreground", "background"],
  ["muted-foreground", "card"],
  ["muted-foreground", "secondary"],
  ["muted-foreground", "muted"],
  ["muted-foreground", "accent-faint"],
  ["primary", "background"],
  ["primary", "card"],
  ["primary", "accent"],
  ["primary", "accent-faint"],
  ["primary-hover", "background"],
  ["primary-hover", "card"],
  ["primary-foreground", "primary"],
  ["primary-foreground", "primary-hover"],
  ["primary-foreground", "primary-active"],
  ["brand", "background"],
  ["brand", "card"],
  ["brand", "accent"],
  ["brand", "accent-faint"],
  ["brand-hover", "background"],
  ["brand-hover", "card"],
  ["brand-foreground", "brand"],
  ["brand-foreground", "brand-hover"],
  ["accent-foreground", "accent"],
  ["accent-foreground", "accent-faint"],
  ["accent-foreground", "card"],
  ["success", "success-soft"],
  // The success Alert's icon and title on its accent box.
  ["success", "accent"],
  ["success", "card"],
  ["success", "background"],
  ["info", "info-soft"],
  ["info", "card"],
  ["info", "background"],
  ["warning", "warning-soft"],
  ["warning", "card"],
  ["warning", "background"],
  ["destructive", "destructive-soft"],
  ["destructive", "card"],
  ["destructive", "background"],
];

// A control's edge and the focus ring against what they sit on: 3:1 (WCAG 1.4.11).
const EDGE_PAIRS: [Token, Token][] = [
  ["ring", "background"],
  ["ring", "card"],
  ["input", "background"],
  ["input", "card"],
];

describe("contrast (WCAG 2.x)", () => {
  // The ratios are computed from TOKENS; the first block of this file checks that every value in
  // the css file equals TOKENS, so they are the shipped ratios.
  it.each(TEXT_PAIRS)("%s on %s is at least 4.5:1", (foreground, background) => {
    expect(ratio(foreground, background)).toBeGreaterThanOrEqual(4.5);
  });

  it.each(EDGE_PAIRS)("%s on %s is at least 3:1", (foreground, background) => {
    expect(ratio(foreground, background)).toBeGreaterThanOrEqual(3);
  });

  it("keeps the disabled-only grey below readable contrast (so nothing uses it for text)", () => {
    expect(ratio("subtle-foreground", "card")).toBeLessThan(4.5);
  });

  it("prints the ratios (for the build log)", () => {
    const lines = [...TEXT_PAIRS, ...EDGE_PAIRS].map(
      ([a, b]) => `${a} on ${b}: ${ratio(a, b).toFixed(2)}`,
    );
    console.info(lines.join("\n"));
    expect(lines.length).toBeGreaterThan(0);
  });
});
