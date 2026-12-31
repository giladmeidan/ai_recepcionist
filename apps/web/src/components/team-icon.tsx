import { StrokeIcon } from "@aibos/ui";

// A person, for "צוות" (T348): the sidebar's entry and the screen's empty state.
export function TeamIcon({ className }: { className?: string }) {
  return (
    <StrokeIcon className={className}>
      <circle cx="8" cy="5" r="2.5" />
      <path d="M3 14c0-2.8 2.2-4.5 5-4.5s5 1.7 5 4.5" />
    </StrokeIcon>
  );
}
