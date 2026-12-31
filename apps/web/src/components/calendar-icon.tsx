import { StrokeIcon } from "@aibos/ui";

// A calendar, for "יומן" (T349) in the sidebar.
export function CalendarIcon({ className }: { className?: string }) {
  return (
    <StrokeIcon className={className}>
      <rect x="2" y="3" width="12" height="11" rx="1.5" />
      <path d="M2 6.5h12M5 1.5v3M11 1.5v3" />
    </StrokeIcon>
  );
}
