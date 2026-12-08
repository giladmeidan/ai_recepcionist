// What a list or a screen shows when it has nothing yet: an icon in a soft cobalt tile, a title, a
// line that says what to do, and the action that does it, centred. The title is an `h2` by default;
// pass `titleAs` to fit the page's outline. No text of its own; the icon is decorative.
import * as React from "react";
import { cn } from "../lib/utils";

function EmptyState({
  icon,
  title,
  description,
  action,
  titleAs: Title = "h2",
  className,
  ...props
}: Omit<React.ComponentProps<"div">, "title" | "children"> & {
  icon?: React.ReactNode;
  title: React.ReactNode;
  description?: React.ReactNode;
  // A button or a link (or a few).
  action?: React.ReactNode;
  titleAs?: "h2" | "h3" | "p";
}) {
  return (
    <div
      data-slot="empty-state"
      className={cn("flex flex-col items-center gap-2 px-6 py-10 text-center", className)}
      {...props}
    >
      {icon != null && (
        <span
          aria-hidden="true"
          className="mb-2 flex size-12 items-center justify-center rounded-tile bg-accent text-brand [&_svg:not([class*='size-'])]:size-6"
        >
          {icon}
        </span>
      )}
      <Title className="text-h3 text-foreground">{title}</Title>
      {description != null && (
        <p className="max-w-prose text-sm text-muted-foreground">{description}</p>
      )}
      {action != null && <div className="mt-3 flex flex-wrap justify-center gap-2">{action}</div>}
    </div>
  );
}

export { EmptyState };
