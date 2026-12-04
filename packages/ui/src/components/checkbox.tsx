// The design's checkbox (Knowledge.dc.html): the platform's own box, 18 px, checked in the accent colour. It works
// by keyboard and touch and needs no script. Hand-written (shadcn's Checkbox is a Radix button). The label around it
// is the 44 px a thumb needs; what is in it names the box, else give an `aria-label`.
import * as React from "react";
import { cn } from "../lib/utils";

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
    <label
      data-slot="checkbox"
      className={cn(
        "inline-flex min-h-11 min-w-11 cursor-pointer items-center justify-center gap-2.5 text-sm select-none has-disabled:cursor-not-allowed has-disabled:opacity-50",
        className,
      )}
    >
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
