"use client";

import { useFormStatus } from "react-dom";
import { Button, cn } from "@aibos/ui";

// The submit button of a form whose action is a server action: disabled and showing the pending
// label while the action runs (which also stops a double submit). The labels come in already
// translated. Both labels are laid over each other and the one not shown is `invisible`, so the
// button keeps the width of the longer one and does not jump when the label changes.
//
// A form with several has a `name` and a `value` on each: all are disabled, and the one that was pressed shows its
// pending label. `disabled` is for what else runs on the page.
//
// `endIcon` (T217) is a decorative icon after the label (the sign-in panel's forward chevron): hidden from
// screen readers, so the name stays the label.
export function SubmitButton({
  label,
  pendingLabel,
  accessibleName,
  variant,
  className,
  name,
  value,
  disabled = false,
  endIcon,
  ref,
}: {
  label: string;
  pendingLabel: string;
  // Its name when the label alone does not tell it from the others on the page. It starts with the label.
  accessibleName?: string;
  variant?: React.ComponentProps<typeof Button>["variant"];
  className?: string;
  name?: string;
  value?: string;
  disabled?: boolean;
  endIcon?: React.ReactNode;
  ref?: React.Ref<HTMLButtonElement>;
}) {
  const { pending: running, data } = useFormStatus();
  const pending = running && (name === undefined || data.get(name) === value);
  return (
    <Button
      ref={ref}
      type="submit"
      variant={variant}
      className={className}
      name={name}
      value={value}
      disabled={running || disabled}
      aria-label={accessibleName}
      // T216: busy while it runs, so it keeps its full colour like the kit's loading button.
      aria-busy={pending || undefined}
    >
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
      {endIcon != null && (
        <span aria-hidden="true" className="flex">
          {endIcon}
        </span>
      )}
    </Button>
  );
}
