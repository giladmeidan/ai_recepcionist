// The design's checkbox: the platform's own box, 18 px, checked in navy (`accent-primary`, the colour
// of a selection in the mockup: the chosen segment, the primary action; cobalt is for links and focus).
// It works by keyboard and touch and needs no script. Hand-written (shadcn's Checkbox is a Radix
// button). The label around it is the 44 px a thumb needs (`choice-label.ts`).
import * as React from "react";
import { cn } from "../lib/utils";
import { CHOICE_LABEL } from "./choice-label";

function Checkbox({
  className,
  children,
  indeterminate = false,
  ...props
}: Omit<React.ComponentProps<"input">, "type" | "ref"> & {
  // Some of what it stands for is checked. A property of the element, with no attribute.
  indeterminate?: boolean;
}) {
  return (
    <label data-slot="checkbox" className={cn(CHOICE_LABEL, "justify-center", className)}>
      <input
        type="checkbox"
        ref={(input) => {
          if (input) input.indeterminate = indeterminate;
        }}
        className="size-4.5 shrink-0 cursor-[inherit] accent-primary"
        {...props}
      />
      {children}
    </label>
  );
}

export { Checkbox };
