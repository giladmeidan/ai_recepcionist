// A message in a box across the content: a notice, the result of an action, a warning before one, an
// error. Four tones, each a soft fill with a hairline of its colour and an icon at the start: `info`
// (the faint cobalt), `success` (cobalt with a check: no green), `warning`, `danger`. A title (in the
// tone's colour, weight 600) and a body (the foreground colour) are slots; actions sit at the end, or
// under the text on a phone.
//
// The role is the caller's, because only the caller knows how the message arrives:
//  - `role="status"` for news after an action the user took (polite: read after what is being said);
//  - `role="alert"` for an error or a warning that needs attention now (read at once);
//  - no role for a message that is part of the page when it loads (a draft banner): it is read with
//    the page. A live region must already be in the page before it is filled to be announced.
// No text of its own; the icon is decorative.
import * as React from "react";
import { cn } from "../lib/utils";
import { DangerIcon, InfoIcon, SuccessIcon, WarningIcon } from "./icons";

const TONES = {
  info: {
    box: "border-accent-border bg-accent-faint",
    icon: "text-brand",
    title: "text-foreground",
  },
  success: { box: "border-accent-border bg-accent", icon: "text-success", title: "text-success" },
  warning: {
    box: "border-warning/30 bg-warning-soft",
    icon: "text-warning",
    title: "text-warning",
  },
  danger: {
    box: "border-destructive/30 bg-destructive-soft",
    icon: "text-destructive",
    title: "text-destructive",
  },
} as const;

const ICONS = {
  info: <InfoIcon />,
  success: <SuccessIcon />,
  warning: <WarningIcon />,
  danger: <DangerIcon />,
};

type AlertTone = keyof typeof TONES;

function Alert({
  tone = "info",
  title,
  icon,
  actions,
  className,
  children,
  ...props
}: Omit<React.ComponentProps<"div">, "title"> & {
  tone?: AlertTone;
  // A line above the body. May hold a heading element (it is wrapped in a div).
  title?: React.ReactNode;
  // Replaces the tone's icon; `null` draws none.
  icon?: React.ReactNode;
  // Buttons or links at the end.
  actions?: React.ReactNode;
}) {
  const look = TONES[tone];
  const shown = icon === undefined ? ICONS[tone] : icon;
  return (
    <div
      data-slot="alert"
      data-tone={tone}
      className={cn(
        "flex gap-3 rounded-xl border p-4 text-sm text-foreground",
        look.box,
        className,
      )}
      {...props}
    >
      {shown != null && (
        <span aria-hidden="true" className={cn("mt-0.75 shrink-0 [&_svg]:size-4", look.icon)}>
          {shown}
        </span>
      )}
      <div className="flex min-w-0 flex-1 flex-col gap-3 sm:flex-row sm:items-start">
        <div className="min-w-0 flex-1">
          {title != null && <div className={cn("font-semibold", look.title)}>{title}</div>}
          {children != null && <div className={title != null ? "mt-1" : undefined}>{children}</div>}
        </div>
        {actions != null && <div className="flex shrink-0 flex-wrap gap-2">{actions}</div>}
      </div>
    </div>
  );
}

export { Alert };
export type { AlertTone };
