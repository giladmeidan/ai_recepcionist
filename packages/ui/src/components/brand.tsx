import type * as React from "react";
import { cn } from "../lib/utils";

// The product's logo (redesign plan, decision 4): two slanted, rounded facets, navy above and cobalt
// below, offset, after the owner's sign-in mockup. Colours are token classes, never hex (the favicon,
// apps/web/src/app/icon.svg, is the one copy with hex values). `tone="dark"` is for a navy surface:
// white and the light cobalt. The shapes slant the same way in Hebrew and English: a logo is never
// mirrored, so there is no transform and no `rtl:` class. Server-safe: no hooks, no text of its own.
type Tone = "light" | "dark";

const FACETS: Record<Tone, [string, string]> = {
  light: ["fill-primary stroke-primary", "fill-brand stroke-brand"],
  dark: [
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
  const [navy, cobalt] = FACETS[tone];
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
      {/* Two parallelograms, 8 wide and 14 tall, slanting up toward the right; the stroke in the same
          colour rounds their corners. */}
      <path d="M11 6.5h8l-8 14H3z" className={navy} />
      <path d="M21 11.5h8l-8 14h-8z" className={cobalt} />
    </svg>
  );
}

// The mark and the product's name. The caller passes the name (from the locale files), so the logo
// has no text of its own. The name is Latin in both catalogues, hence `lang="en"`; drop it if the
// product gets a Hebrew name.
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
    <span className={cn("inline-flex items-center gap-2.5", className)}>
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
