import { clsx, type ClassValue } from "clsx";
import { extendTailwindMerge } from "tailwind-merge";

// The design's own steps, declared in styles/globals.css: `text-small` is a font size (13 px) and
// `rounded-tile` a radius (10 px). Without this, tailwind-merge reads `text-small` as a text colour
// and drops one of `text-small` and `text-muted-foreground`.
const twMerge = extendTailwindMerge({
  extend: {
    classGroups: {
      "font-size": [{ text: ["small"] }],
      rounded: [{ rounded: ["tile"] }],
    },
  },
});

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}
