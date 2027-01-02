import { StrokeIcon } from "@aibos/ui";

// A handset, for a link that dials (T394).
export function PhoneIcon({ className }: { className?: string }) {
  return (
    <StrokeIcon className={className}>
      <path d="M5.5 2.5h-2A1.5 1.5 0 0 0 2 4.1 10.5 10.5 0 0 0 11.9 14a1.5 1.5 0 0 0 1.6-1.5v-2l-3-1.2-1.2 1.4a8 8 0 0 1-4-4l1.4-1.2z" />
    </StrokeIcon>
  );
}
