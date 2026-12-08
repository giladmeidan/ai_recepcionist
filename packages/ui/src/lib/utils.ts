import { clsx, type ClassValue } from "clsx";
import { extendTailwindMerge } from "tailwind-merge";

// The design's own steps, declared in styles/globals.css: the type scale (`text-display` ...
// `text-overline`) are font sizes, `rounded-tile` and `rounded-panel` radii, `duration-fast` ...
// durations, `ease-standard` ... easings and `z-sticky` ... layers. Without this, tailwind-merge reads
// `text-small` as a text colour and drops one of `text-small` and `text-muted-foreground`.
const twMerge = extendTailwindMerge({
  extend: {
    classGroups: {
      "font-size": [
        { text: ["display", "h1", "h2", "h3", "body", "small", "caption", "overline"] },
      ],
      rounded: [{ rounded: ["tile", "panel"] }],
      duration: [{ duration: ["fast", "base", "slow"] }],
      ease: [{ ease: ["standard", "enter", "exit"] }],
      z: [{ z: ["sticky", "dropdown", "overlay", "modal", "toast"] }],
    },
  },
});

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}
