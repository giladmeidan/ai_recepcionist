// A native `<select>` with the box of `Input`: the platform's own list works by keyboard and touch and
// needs no script. Hand-written (shadcn's Select is a Radix popup).
//
// The `key`: React does not move an uncontrolled select when its `defaultValue` changes, so after a
// refused save the choice that comes back would be shown as the old default. A new default mounts a
// fresh select (measured in a browser, T072).
import * as React from "react";
import { cn } from "../lib/utils";

function Select({ className, defaultValue, ...props }: React.ComponentProps<"select">) {
  return (
    <select
      key={String(defaultValue ?? "")}
      defaultValue={defaultValue}
      data-slot="select"
      className={cn(
        "h-11 w-full min-w-0 rounded-lg border border-input bg-background px-3 text-base text-foreground transition-[color,background-color,border-color] disabled:pointer-events-none disabled:cursor-not-allowed disabled:opacity-50 aria-invalid:border-destructive sm:text-sm",
        className,
      )}
      {...props}
    />
  );
}

export { Select };
