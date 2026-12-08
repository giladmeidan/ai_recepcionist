// An on/off switch: a native checkbox with `role="switch"`, so it works by keyboard, touch and a form
// with no script, and a screen reader says "on" or "off". The platform's box is replaced
// (`appearance-none`) by a 40 x 24 track (the control's grey edge colour off, navy on) and a white
// thumb drawn by the element after it. The thumb is placed by `inset-inline-start`, so it moves toward
// the end of the line: to the left in Hebrew, to the right in English, with no `rtl:` variant.
//
// The global focus outline draws on the track (the input itself). Both have a transparent border: in
// forced-colours mode the fills go, the borders show, and the thumb's place still tells the state.
import * as React from "react";
import { cn } from "../lib/utils";
import { CHOICE_LABEL } from "./choice-label";

function Switch({
  className,
  children,
  ...props
}: Omit<React.ComponentProps<"input">, "type" | "role">) {
  return (
    <label data-slot="switch" className={cn(CHOICE_LABEL, className)}>
      <span className="relative inline-flex shrink-0">
        <input
          type="checkbox"
          role="switch"
          className="peer h-6 w-10 cursor-[inherit] appearance-none rounded-full border border-transparent bg-input transition-[background-color] duration-base ease-standard hover:bg-muted-foreground checked:bg-primary checked:hover:bg-primary-hover"
          {...props}
        />
        <span
          aria-hidden="true"
          className="pointer-events-none absolute start-0.5 top-0.5 size-5 rounded-full border border-transparent bg-card shadow-xs transition-[inset-inline-start] duration-base ease-standard peer-checked:start-4.5"
        />
      </span>
      {children}
    </label>
  );
}

export { Switch };
