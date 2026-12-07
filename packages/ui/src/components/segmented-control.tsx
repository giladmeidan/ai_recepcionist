// Two to four short, exclusive choices drawn as one control (the mockup's "password / code by email").
// A group of native radios, so it works by keyboard (one Tab stop, arrow keys between choices), by
// touch and in a form with no script. Each choice is a 44 px segment; the chosen one is navy with white
// text, like the mockup, and also semibold, so the choice is not told by colour alone.
//
// Each radio has no look of its own (`appearance-none`) and covers its segment, so the global focus
// outline draws around the segment. Uncontrolled with `defaultValue` (no script needed), or controlled
// with `value` and `onValueChange`. Name the group with `aria-label` or `aria-labelledby`. Server-safe:
// no state of its own.
import * as React from "react";
import { cn } from "../lib/utils";

type SegmentedOption = {
  value: string;
  label: React.ReactNode;
  // Decorative, before the label.
  icon?: React.ReactNode;
  disabled?: boolean;
};

type Named = { "aria-label": string } | { "aria-labelledby": string };

function SegmentedControl({
  name,
  options,
  defaultValue,
  value,
  onValueChange,
  disabled,
  required,
  className,
  ...props
}: Omit<React.ComponentProps<"div">, "defaultValue" | "onChange" | "role"> & {
  name: string;
  options: readonly SegmentedOption[];
  defaultValue?: string;
  value?: string;
  onValueChange?: (value: string) => void;
  disabled?: boolean;
  required?: boolean;
} & Named) {
  const controlled = value !== undefined;
  return (
    <div
      role="radiogroup"
      data-slot="segmented-control"
      className={cn(
        "inline-grid auto-cols-fr grid-flow-col rounded-lg border border-border bg-secondary",
        className,
      )}
      {...props}
    >
      {options.map((option) => (
        <label
          key={option.value}
          className="relative flex min-h-11 cursor-pointer items-center justify-center gap-2 rounded-lg px-4 text-sm font-medium whitespace-nowrap text-muted-foreground transition-[color,background-color] select-none hover:text-foreground has-checked:bg-primary has-checked:font-semibold has-checked:text-primary-foreground has-disabled:cursor-not-allowed has-disabled:opacity-50 [&_svg:not([class*='size-'])]:size-4"
        >
          <input
            type="radio"
            name={name}
            value={option.value}
            disabled={disabled || option.disabled}
            required={required}
            {...(controlled
              ? {
                  checked: option.value === value,
                  onChange: () => onValueChange?.(option.value),
                }
              : { defaultChecked: option.value === defaultValue })}
            className="absolute inset-0 cursor-[inherit] appearance-none rounded-[inherit]"
          />
          {option.icon != null && (
            <span aria-hidden="true" className="flex">
              {option.icon}
            </span>
          )}
          {option.label}
        </label>
      ))}
    </div>
  );
}

export { SegmentedControl };
export type { SegmentedOption };
