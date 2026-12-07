// A small label of state or count: 22 px, 12 px text at weight 500, its tone's text colour on its own
// soft fill (every pair is pinned at 4.5:1 or more in styles/tokens.test.ts). Corners of 6 px
// (`rounded-md`), not a full pill: the look is architectural, soft rectangles like the controls; a
// caller that wants a round count passes `rounded-full`. Success is the cobalt pair (no green), the
// same as `brand`, so `check` adds a check mark that tells it apart without colour. `StatusPill` is the
// same component by the name the screens use. No text of its own.
import * as React from "react";
import { cn } from "../lib/utils";
import { CheckIcon } from "./icons";

const TONES = {
  neutral: "bg-muted text-muted-foreground",
  brand: "bg-accent text-accent-foreground",
  success: "bg-success-soft text-success",
  warning: "bg-warning-soft text-warning",
  danger: "bg-destructive-soft text-destructive",
} as const;

type BadgeTone = keyof typeof TONES;

function Badge({
  tone = "neutral",
  check = false,
  icon,
  className,
  children,
  ...props
}: React.ComponentProps<"span"> & {
  tone?: BadgeTone;
  // A check mark before the text (for a success).
  check?: boolean;
  // Any other icon before the text; decorative.
  icon?: React.ReactNode;
}) {
  return (
    <span
      data-slot="badge"
      data-tone={tone}
      className={cn(
        "inline-flex h-5.5 shrink-0 items-center gap-1 rounded-md px-2 text-caption font-medium whitespace-nowrap [&_svg]:size-3 [&_svg]:shrink-0",
        TONES[tone],
        className,
      )}
      {...props}
    >
      {check ? <CheckIcon /> : icon}
      {children}
    </span>
  );
}

const StatusPill = Badge;

export { Badge, StatusPill };
export type { BadgeTone };
