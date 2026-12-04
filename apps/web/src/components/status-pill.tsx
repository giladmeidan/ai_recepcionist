import { cn } from "@aibos/ui";

// The design's status pill: 22 px, a text colour on its own soft fill.
const TONES = {
  approved: "bg-accent text-accent-foreground",
  neutral: "bg-muted text-muted-foreground",
  warning: "bg-warning-soft text-warning",
  danger: "bg-destructive-soft text-destructive",
} as const;

export function StatusPill({
  tone,
  children,
}: {
  tone: keyof typeof TONES;
  children: React.ReactNode;
}) {
  return (
    <span
      className={cn(
        "inline-flex h-5.5 shrink-0 items-center rounded-sm px-2 text-xs font-normal whitespace-nowrap",
        TONES[tone],
      )}
    >
      {children}
    </span>
  );
}
