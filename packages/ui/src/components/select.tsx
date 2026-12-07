// A native `<select>` with the box of `Input`: the platform's own list works by keyboard and touch and
// needs no script. Hand-written (shadcn's Select is a Radix popup). The platform's arrow is replaced
// (`appearance-none`) by a chevron at the end, placed with `end-3`, so it is at the left in Hebrew and
// at the right in English; a chevron pointing down needs no mirroring. It lets the pointer through to
// the select and fades with it when the select is disabled.
//
// The `key`: React does not move an uncontrolled select when its `defaultValue` changes, so after a
// refused save the choice that comes back would be shown as the old default. A new default mounts a
// fresh select (measured in a browser, T072).
//
// The wrapper takes the select's `dir`, like `Input`'s: a `dir="ltr"` select on a Hebrew page (a time
// zone) then has its chevron at its own end, where its `pe-10` keeps room for it.
import * as React from "react";
import { cn } from "../lib/utils";
import { FIELD_BOX } from "./field-box";

function Select({
  className,
  containerClassName,
  defaultValue,
  ...props
}: React.ComponentProps<"select"> & {
  // Classes for the wrapper that holds the select and its chevron.
  containerClassName?: string;
}) {
  return (
    <div
      data-slot="select-group"
      dir={props.dir}
      className={cn("relative min-w-0", containerClassName)}
    >
      <select
        key={String(defaultValue ?? "")}
        defaultValue={defaultValue}
        data-slot="select"
        className={cn(FIELD_BOX, "peer h-11 appearance-none ps-3 pe-10", className)}
        {...props}
      />
      <svg
        aria-hidden="true"
        viewBox="0 0 16 16"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
        strokeLinejoin="round"
        className="pointer-events-none absolute inset-y-0 end-3 my-auto size-4 text-muted-foreground peer-disabled:opacity-50"
      >
        <path d="M4 6l4 4 4-4" />
      </svg>
    </div>
  );
}

export { Select };
