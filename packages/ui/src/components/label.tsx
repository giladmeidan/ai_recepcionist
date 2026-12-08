// Source: shadcn/ui registry, style radix-nova, item "label". The registry version wraps Radix's
// `Label`; this one is a plain `<label>` with the same structure, so the package needs no new
// dependency. Restyled to the mockup's labels (T216): 13 px, the foreground colour, weight 500. The
// caller ties it to its field with `htmlFor`.
import * as React from "react";
import { cn } from "../lib/utils";

function Label({ className, ...props }: React.ComponentProps<"label">) {
  return (
    <label
      data-slot="label"
      className={cn(
        "flex items-center gap-2 text-small font-medium text-foreground select-none group-data-[disabled=true]:pointer-events-none group-data-[disabled=true]:opacity-50 peer-disabled:cursor-not-allowed peer-disabled:opacity-50",
        className,
      )}
      {...props}
    />
  );
}

export { Label };
