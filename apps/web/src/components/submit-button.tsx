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
// `type="button"` with `onClick` and `busy` is a Save that is not inside the form it sends (the receptionist's
// settings page, T301): the page says when it is busy, since `useFormStatus` only knows the form it is in. `idle` is
// a button with nothing to do yet: it says so (`aria-disabled`) and does nothing, but it can still hold the focus, which
// goes to it after a save that left nothing more to save.
//
// `endIcon` (T217) is a decorative icon after the label (the sign-in panel's forward chevron): hidden from
// screen readers, so the name stays the label. It is drawn inside each label's layer, not after the grid:
// the shown label and its icon are centred together, so the shorter label's chevron does not sit apart
// across the room the hidden longer one keeps. Without it the markup is what it was.
//
// `startIcon` (T366) is the same before the label, at the start of the button (the sidebar's sign-out). It has no
// wrapper, so a class that hides it takes its gap away too.
export function SubmitButton({
  label,
  pendingLabel,
  accessibleName,
  variant,
  className,
  name,
  value,
  disabled = false,
  startIcon,
  endIcon,
  describedBy,
  type = "submit",
  onClick,
  busy,
  idle = false,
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
  // Decorative: it says `aria-hidden` itself.
  startIcon?: React.ReactNode;
  endIcon?: React.ReactNode;
  // The id of the text that says why it is disabled (T307).
  describedBy?: string;
  type?: "submit" | "button";
  onClick?: () => void;
  busy?: boolean;
  idle?: boolean;
  ref?: React.Ref<HTMLButtonElement>;
}) {
  const { pending: running, data } = useFormStatus();
  const pending = busy ?? (running && (name === undefined || data.get(name) === value));
  const icon = endIcon != null && (
    <span aria-hidden="true" className="flex">
      {endIcon}
    </span>
  );
  const layout = [
    endIcon != null && "inline-flex items-center justify-center gap-2",
    startIcon != null && "flex items-center gap-2.5",
  ];
  return (
    <Button
      ref={ref}
      type={type}
      onClick={idle ? undefined : onClick}
      aria-disabled={idle || undefined}
      variant={variant}
      className={cn(className, idle && "cursor-default opacity-50")}
      name={name}
      value={value}
      disabled={(busy ?? running) || disabled}
      aria-label={accessibleName}
      aria-describedby={describedBy}
      // T216: busy while it runs, so it keeps its full colour like the kit's loading button.
      aria-busy={pending || undefined}
    >
      <span className="inline-grid">
        <span
          className={cn("col-start-1 row-start-1", layout, pending && "invisible")}
          aria-hidden={pending || undefined}
        >
          {startIcon}
          {label}
          {icon}
        </span>
        <span
          className={cn("col-start-1 row-start-1", layout, !pending && "invisible")}
          aria-hidden={!pending || undefined}
        >
          {startIcon}
          {pendingLabel}
          {icon}
        </span>
      </span>
    </Button>
  );
}
