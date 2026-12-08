// The lines under a field. Both need an `id`, for the field's `aria-describedby`.
//
// FieldHint: what to type, in the secondary text colour.
// FieldError: what is wrong, in the danger colour with an icon at the start, so it is not told by colour
// alone. It may stay in the page empty (a live region that already exists is announced reliably when it
// is filled): empty, it draws no icon and takes no room (`not-empty:`). The caller decides its `role`
// (`alert` for an error that appears after a submit) and its text; this has none of its own.
import * as React from "react";
import { cn } from "../lib/utils";

type LineProps = Omit<React.ComponentProps<"p">, "id"> & { id: string };

function FieldHint({ className, ...props }: LineProps) {
  return (
    <p
      data-slot="field-hint"
      className={cn("text-small text-muted-foreground", className)}
      {...props}
    />
  );
}

function FieldError({ className, children, ...props }: LineProps) {
  const filled = children != null && children !== false && children !== "";
  return (
    <p
      data-slot="field-error"
      className={cn(
        "flex items-start gap-1.5 text-small font-medium text-destructive not-empty:mt-1.5",
        className,
      )}
      {...props}
    >
      {filled && (
        <svg
          aria-hidden="true"
          viewBox="0 0 16 16"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.5"
          strokeLinecap="round"
          className="mt-0.5 size-3.5 shrink-0"
        >
          <circle cx="8" cy="8" r="6.25" />
          <path d="M8 4.75v3.75M8 11v.25" />
        </svg>
      )}
      {children}
    </p>
  );
}

export { FieldError, FieldHint };
