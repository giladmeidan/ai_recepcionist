// The design's card (docs/design/README.md, "Card"): 12 px radius, 1 px border, the `card` fill and
// 20 px padding. Hand-written rather than shadcn's `Card` family: no screen needs a header, title or
// content subcomponent yet (each is one class), and a component here holds no text. `cn` merges the
// caller's classes, so `className="p-8"` replaces the default padding.
import * as React from "react";
import { cn } from "../lib/utils";

function Card({ className, ...props }: React.ComponentProps<"div">) {
  return (
    <div
      data-slot="card"
      className={cn("rounded-xl border border-border bg-card p-5", className)}
      {...props}
    />
  );
}

export { Card };
