"use client";

import { useFormStatus } from "react-dom";
import { Button } from "@aibos/ui";

// The submit button of a form whose action is a server action: disabled and showing the pending
// label while the action runs. The labels come in already translated. Disabled-while-pending also
// stops a double submit.
export function SubmitButton({
  label,
  pendingLabel,
  variant,
  className,
}: {
  label: string;
  pendingLabel: string;
  variant?: React.ComponentProps<typeof Button>["variant"];
  className?: string;
}) {
  const { pending } = useFormStatus();
  return (
    <Button type="submit" variant={variant} className={className} disabled={pending}>
      {pending ? pendingLabel : label}
    </Button>
  );
}
