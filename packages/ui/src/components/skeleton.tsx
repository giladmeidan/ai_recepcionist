// A grey shape where content will be, while it loads. It pulses gently, and stands still under
// reduced motion (`motion-safe:`). Hidden from assistive technology: the region that loads says so
// itself (`aria-busy`, or a status line). Give it the size of what it stands for.
import * as React from "react";
import { cn } from "../lib/utils";

function Skeleton({ className, ...props }: React.ComponentProps<"div">) {
  return (
    <div
      data-slot="skeleton"
      aria-hidden="true"
      className={cn("rounded-md bg-muted motion-safe:animate-pulse", className)}
      {...props}
    />
  );
}

export { Skeleton };
