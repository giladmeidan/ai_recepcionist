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
export function SubmitButton({
  label,
  pendingLabel,
  accessibleName,
  variant,
  className,
  name,
  value,
  disabled = false,
  icon,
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
  // A decorative icon beside the label, on the right of it in both directions (the owner's sign-in
  // design puts the arrow there in Hebrew; in English that is after the label).
  icon?: React.ReactNode;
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
    >
      {icon ? <span className="flex ltr:order-last">{icon}</span> : null}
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
