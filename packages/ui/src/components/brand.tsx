import type * as React from "react";
import { cn } from "../lib/utils";

// The product's logo (redesign plan, decision 4), after the owner's sign-in mockup: two slanted
// facets, navy at the upper left and cobalt at the lower right, offset in height and joined in the
// middle by a light cobalt step, so the three read as one Z-like mark. The outer corners (navy's foot,
// cobalt's head) are rounder than the rest. Colours are token classes, never hex (the favicon,
// apps/web/src/app/icon.svg, is the one copy with hex values). `tone="dark"` is for a navy surface:
// white, the light cobalt, and cobalt for the step. The shapes slant the same way in Hebrew and
// English: a logo is never mirrored, so there is no transform and no `rtl:` class. Server-safe: no
// hooks, no text of its own.
type Tone = "light" | "dark";

// The step, the navy facet, the cobalt facet.
const FACETS: Record<Tone, [string, string, string]> = {
  light: [
    "fill-brand-light stroke-brand-light",
    "fill-primary stroke-primary",
    "fill-brand stroke-brand",
  ],
  dark: [
    "fill-brand stroke-brand",
    "fill-primary-foreground stroke-primary-foreground",
    "fill-brand-light stroke-brand-light",
  ],
};

export function BrandMark({
  tone = "light",
  size = 24,
  className,
}: {
  tone?: Tone;
  // Width and height in px.
  size?: number;
  className?: string;
}) {
  const [step, navy, cobalt] = FACETS[tone];
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      width={size}
      height={size}
      viewBox="0 0 32 32"
      strokeWidth="2"
      strokeLinejoin="round"
      className={cn("shrink-0", className)}
    >
      {/* Two parallelograms, 6.5 wide and 14 tall, slanting up toward the right (0.85 across for
          each unit down), the cobalt one 5 lower and 8 further along; between them, where they
          overlap in height, the step along the same slant, so the three read as one mark. The step is
          drawn first, so the facets cover its stroke. The stroke in each shape's colour rounds its
          corners; a curve rounds the two outer ones (navy's foot, cobalt's head) more. */}
      <path d="M13.41 14.25H21.41L18.44 17.75H10.44z" className={step} />
      <path d="M13.5 6.5H20L8.1 20.5H4.6q-3 0-1.06-2.29z" className={navy} />
      <path d="M23.75 11.5H27.25q3 0 1.06 2.29L18.35 25.5H11.85z" className={cobalt} />
    </svg>
  );
}

// The mark and the product's name. The caller passes the name (from the locale files), so the logo
// has no text of its own. The name is Latin in both catalogues, hence `lang="en"`; drop it if the
// product gets a Hebrew name. The lockup is one left-to-right unit (`dir="ltr"`): the mark stays left
// of the name on a Hebrew page too, as in the mockup; where the lockup sits (the start) is unchanged.
export function BrandLogo({
  name,
  tone = "light",
  size = 24,
  className,
}: {
  name: React.ReactNode;
  tone?: Tone;
  size?: number;
  className?: string;
}) {
  return (
    <span dir="ltr" className={cn("inline-flex items-center gap-2.5", className)}>
      <BrandMark tone={tone} size={size} />
      <span
        lang="en"
        className={cn(
          "text-base font-semibold tracking-tight",
          tone === "dark" ? "text-primary-foreground" : "text-foreground",
        )}
      >
        {name}
      </span>
    </span>
  );
}
