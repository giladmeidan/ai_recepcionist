// Source: shadcn/ui registry, style radix-nova, item "textarea", adapted like `input.tsx`: the same box
// (`field-box.ts`). It grows with its text (`field-sizing-content`) from about three lines; where a
// browser does not know that property, it keeps `rows` and scrolls.
import * as React from "react";
import { cn } from "../lib/utils";
import { FIELD_BOX } from "./field-box";

function Textarea({ className, ...props }: React.ComponentProps<"textarea">) {
  return (
    <textarea
      data-slot="textarea"
      className={cn(
        FIELD_BOX,
        "field-sizing-content min-h-22 px-3 py-2.5 placeholder:text-muted-foreground",
        className,
      )}
      {...props}
    />
  );
}

export { Textarea };
