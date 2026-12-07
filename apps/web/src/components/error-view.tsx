"use client";

import { useEffect, useRef } from "react";
import { Button, buttonVariants, cn } from "@aibos/ui";

// The body of an error page, shared by `[locale]/error.tsx` and `global-error.tsx`. It announces
// itself (role="alert"), moves focus to its heading, and offers a way home besides retrying. The
// home link is a plain anchor on purpose: after an error a full page load is the safe route. Retrying
// is the one thing to do, so it is the kit's primary (navy) button; the way home is secondary (T216).
export function ErrorView({
  title,
  description,
  retryLabel,
  homeLabel,
  homeHref,
  onRetry,
}: {
  title: string;
  description: string;
  retryLabel: string;
  homeLabel: string;
  homeHref: string;
  onRetry: () => void;
}) {
  // The heading is focused by script (`tabIndex={-1}`, not in the Tab order) so a screen reader reads
  // it; a ring around a title would look like a control, so its class turns the outline off. It is
  // the one place the global focus rule is switched off (design-rules.test.ts allows that class on
  // this heading only, not on the buttons or the link below).
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    heading.current?.focus();
  }, []);

  return (
    <main role="alert">
      <h1 ref={heading} tabIndex={-1} className="text-2xl font-medium outline-none">
        {title}
      </h1>
      <p className="mt-2 text-muted-foreground">{description}</p>
      <div className="mt-6 flex flex-wrap gap-3">
        <Button onClick={onRetry}>{retryLabel}</Button>
        <a href={homeHref} className={cn(buttonVariants({ variant: "secondary" }))}>
          {homeLabel}
        </a>
      </div>
    </main>
  );
}
