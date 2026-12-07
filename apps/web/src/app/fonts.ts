import { Heebo, IBM_Plex_Mono, Inter } from "next/font/google";

// The owner's fonts (redesign plan, decision 3; docs/design-system.md): Inter for Latin, Heebo for
// Hebrew, IBM Plex Mono for technical details (IDs). Weights 400, 500 and 600; 700 is loaded only for
// the display heading (`text-display`), and design-rules.test.ts refuses `font-bold` anywhere else.
// `next build` downloads the files from Google Fonts once and serves them from our own host, so the
// browser never calls Google; it also means the build needs network (see apps/web/README.md).
//
// Inter and Heebo are variable fonts. A weight list makes next/font ask Google for those weights only
// (`wght@400;500;600;700`), and Google answers with one variable file per subset shared by every
// listed weight, so the list costs no extra download; it keeps the browser from drawing a weight the
// design does not use (docs/references/web-i18n-rtl.md, 2026-12-08).
//
// `--font-sans` (packages/ui/src/styles/globals.css) is Inter, then Heebo. Every Inter face has a
// unicode-range with no Hebrew in it, so a Hebrew letter passes over Inter to Heebo, as long as Inter
// brings no "Inter Fallback" face: next/font makes that a local Arial with no unicode-range, and Arial
// has Hebrew letters, so it would catch them before Heebo. Webpack drops the face for
// `adjustFontFallback: false`; Turbopack (what `next build` uses) still adds one unless `fallback` is
// given, so both are set. `make build` then writes `--font-inter: "Inter"` alone (checked 2026-12-08,
// docs/references/web-i18n-rtl.md). Heebo keeps its metric fallback.
//
// `next/font` reads these calls at compile time, so every option is written out as a literal; a
// shared object spread into the calls would be refused.
export const inter = Inter({
  subsets: ["latin"],
  weight: ["400", "500", "600", "700"],
  display: "swap",
  fallback: [],
  adjustFontFallback: false,
  variable: "--font-inter",
});

export const heebo = Heebo({
  subsets: ["hebrew", "latin"],
  weight: ["400", "500", "600", "700"],
  display: "swap",
  variable: "--font-heebo",
});

export const plexMono = IBM_Plex_Mono({
  subsets: ["latin"],
  weight: ["400", "500"],
  display: "swap",
  variable: "--font-plex-mono",
});

// The classes for `<html>`: they define the three variables for the whole document.
export const fontVariables = [inter.variable, heebo.variable, plexMono.variable].join(" ");
