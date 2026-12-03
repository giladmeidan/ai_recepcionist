// Source: shadcn/ui registry, style radix-nova, item "textarea", adapted like `input.tsx`: the same box,
// text size, transition and invalid border. It grows with its text (`field-sizing-content`) from about
// three lines; where a browser does not know that property, it keeps `rows` and scrolls.
import * as React from "react";
import { cn } from "../lib/utils";

function Textarea({ className, ...props }: React.ComponentProps<"textarea">) {
  return (
    <textarea
      data-slot="textarea"
      className={cn(
        "field-sizing-content min-h-22 w-full min-w-0 rounded-lg border border-input bg-background px-3 py-2.5 text-base text-foreground transition-[color,background-color,border-color] placeholder:text-muted-foreground disabled:pointer-events-none disabled:cursor-not-allowed disabled:opacity-50 aria-invalid:border-destructive sm:text-sm",
        className,
      )}
      {...props}
    />
  );
}

export { Textarea };
