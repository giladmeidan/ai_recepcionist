// The top of a screen: the title (the page's `h1`, at the `h1` step), a line under it, and the screen's
// actions at the end. When the actions do not fit beside the title (a phone) they wrap under it.
// `titleProps` reach the heading (an id, a ref and `tabIndex={-1}` to move the focus to it). No text
// of its own.
import * as React from "react";
import { cn } from "../lib/utils";

function PageHeader({
  title,
  description,
  actions,
  titleProps,
  className,
  ...props
}: Omit<React.ComponentProps<"div">, "title" | "children"> & {
  title: React.ReactNode;
  description?: React.ReactNode;
  actions?: React.ReactNode;
  titleProps?: React.ComponentProps<"h1">;
}) {
  return (
    <div
      data-slot="page-header"
      className={cn("flex flex-wrap items-start justify-between gap-x-6 gap-y-4", className)}
      {...props}
    >
      <div className="min-w-0 flex-[1_1_20rem]">
        <h1 {...titleProps} className={cn("text-h1 text-foreground", titleProps?.className)}>
          {title}
        </h1>
        {description != null && (
          <p className="mt-1.5 max-w-prose text-muted-foreground">{description}</p>
        )}
      </div>
      {actions != null && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export { PageHeader };
