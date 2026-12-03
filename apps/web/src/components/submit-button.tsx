"use client";

import { useFormStatus } from "react-dom";
import { Button, cn } from "@aibos/ui";

// The submit button of a form whose action is a server action: disabled and showing the pending
// label while the action runs (which also stops a double submit). The labels come in already
// translated. Both labels are laid over each other and the one not shown is `invisible`, so the
// button keeps the width of the longer one and does not jump when the label changes.
export function SubmitButton({
  label,
  pendingLabel,
  variant,
  className,
  ref,
}: {
  label: string;
  pendingLabel: string;
  variant?: React.ComponentProps<typeof Button>["variant"];
  className?: string;
  ref?: React.Ref<HTMLButtonElement>;
}) {
  const { pending } = useFormStatus();
  return (
    <Button ref={ref} type="submit" variant={variant} className={className} disabled={pending}>
      <span className="inline-grid">
        <span
          className={cn("col-start-1 row-start-1", pending && "invisible")}
          aria-hidden={pending || undefined}
        >
          {label}
        </span>
        <span
          className={cn("col-start-1 row-start-1", !pending && "invisible")}
          aria-hidden={!pending || undefined}
        >
          {pendingLabel}
        </span>
      </span>
    </Button>
  );
}
