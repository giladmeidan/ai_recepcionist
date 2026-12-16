import { Card, cn } from "@aibos/ui";
import type * as React from "react";
import { IconTile } from "./billing-icons";

// The frame every card of "חיוב" shares (T459): a white card with a faint cobalt edge, and a head of an icon tile,
// a title, an optional line under it and an optional thing at the end (a badge).
export function BillingCard({ className, ...props }: React.ComponentProps<typeof Card>) {
  return (
    <Card className={cn("flex flex-col gap-4 border-accent-border/70 p-5", className)} {...props} />
  );
}

export function CardHead({
  icon,
  title,
  lead,
  aside,
  level = "h2",
}: {
  icon: React.ReactNode;
  title: React.ReactNode;
  lead?: React.ReactNode;
  aside?: React.ReactNode;
  level?: "h2" | "h3";
}) {
  const Heading = level;
  return (
    <div className="flex items-start gap-3">
      <IconTile>{icon}</IconTile>
      <div className="flex min-w-0 flex-1 flex-col gap-0.5">
        <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
          <Heading className="text-h3 text-foreground">{title}</Heading>
          {aside}
        </div>
        {lead != null && <p className="text-small text-muted-foreground">{lead}</p>}
      </div>
    </div>
  );
}
