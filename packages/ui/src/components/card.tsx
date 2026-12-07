// The design's card: a white panel with a 1 px hairline, 12 px radius, the faintest shadow and 20 px
// padding. `variant="panel"` is the raised panel of the sign-in screens (the mockup's form): 20 px
// radius, the large soft shadow, more padding. Hand-written rather than shadcn's `Card` family: no
// screen needs a header, title or content subcomponent (each is one class), and a component here holds
// no text. `cn` merges the caller's classes, so `className="p-8"` replaces the default padding.
import * as React from "react";
import { cva } from "class-variance-authority";
import { cn } from "../lib/utils";

const cardVariants = cva("border border-border bg-card text-card-foreground", {
  variants: {
    variant: {
      default: "rounded-xl p-5 shadow-xs",
      panel: "rounded-panel p-6 shadow-lg sm:p-10",
    },
  },
  defaultVariants: { variant: "default" },
});

function Card({
  className,
  variant = "default",
  ...props
}: React.ComponentProps<"div"> & { variant?: "default" | "panel" }) {
  return (
    <div
      data-slot="card"
      data-variant={variant}
      className={cn(cardVariants({ variant }), className)}
      {...props}
    />
  );
}

export { Card };
