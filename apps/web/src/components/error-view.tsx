"use client";

import { useEffect, useRef } from "react";
import { Button, buttonVariants, cn } from "@aibos/ui";

// The body of an error page, shared by `[locale]/error.tsx` and `global-error.tsx`. It announces
// itself (role="alert"), moves focus to its heading, and offers a way home besides retrying. The
// home link is a plain anchor on purpose: after an error a full page load is the safe route.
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
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    heading.current?.focus();
  }, []);

  return (
    <main role="alert">
      <h1 ref={heading} tabIndex={-1} className="text-2xl font-semibold outline-none">
        {title}
      </h1>
      <p className="mt-2 text-muted-foreground">{description}</p>
      <div className="mt-6 flex flex-wrap gap-3">
        <Button variant="outline" onClick={onRetry}>
          {retryLabel}
        </Button>
        <a href={homeHref} className={cn(buttonVariants({ variant: "outline" }))}>
          {homeLabel}
        </a>
      </div>
    </main>
  );
}
