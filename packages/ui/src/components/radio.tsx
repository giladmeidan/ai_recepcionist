// A radio button: the platform's own, 18 px, chosen in navy like `Checkbox`, inside a 44 px label that
// names it. Radios with the same `name` are one group (one Tab stop, arrow keys inside); put them in a
// `<fieldset>` with a `<legend>`. For two to four short choices drawn as one control, see
// `SegmentedControl`.
import * as React from "react";
import { cn } from "../lib/utils";
import { CHOICE_LABEL } from "./choice-label";

function Radio({ className, children, ...props }: Omit<React.ComponentProps<"input">, "type">) {
  return (
    <label data-slot="radio" className={cn(CHOICE_LABEL, "justify-center", className)}>
      <input
        type="radio"
        className="size-4.5 shrink-0 cursor-[inherit] accent-primary"
        {...props}
      />
      {children}
    </label>
  );
}

export { Radio };
