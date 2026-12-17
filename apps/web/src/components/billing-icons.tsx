import { StrokeIcon, cn } from "@aibos/ui";
import type * as React from "react";

// The icons of "חיוב" (T459): 16 px strokes in the kit's frame, decorative (the text beside each says what it
// means). None points along the line, so none mirrors.
type IconProps = { className?: string };

// The plan: a shop front with an awning.
export const StoreIcon = ({ className }: IconProps) => (
  <StrokeIcon className={className}>
    <path d="M2.5 6.5V13.5h11V6.5M2 3h12l.5 2.2a1.6 1.6 0 0 1-3 .6 1.6 1.6 0 0 1-3 0 1.6 1.6 0 0 1-3 0 1.6 1.6 0 0 1-3-.6z" />
    <path d="M6.5 13.5V10h3v3.5" />
  </StrokeIcon>
);

export const CalendarIcon = ({ className }: IconProps) => (
  <StrokeIcon className={className}>
    <rect x="2.5" y="3.5" width="11" height="10" rx="1.5" />
    <path d="M2.5 6.5h11M5.5 2v3M10.5 2v3" />
  </StrokeIcon>
);

// Usage: three bars.
export const BarsIcon = ({ className }: IconProps) => (
  <StrokeIcon className={className}>
    <path d="M4 13V9M8 13V4M12 13V7" />
  </StrokeIcon>
);

// A WhatsApp message: a round bubble.
export const BubbleIcon = ({ className }: IconProps) => (
  <StrokeIcon className={className}>
    <path d="M8 2.5a5.5 5.5 0 0 0-4.8 8.2L2.5 13.5l2.9-.7A5.5 5.5 0 1 0 8 2.5z" />
  </StrokeIcon>
);

// The receptionist's replies: a spark.
export const SparkIcon = ({ className }: IconProps) => (
  <StrokeIcon className={className}>
    <path d="M7 2.5l1.2 3.3 3.3 1.2-3.3 1.2L7 11.5 5.8 8.2 2.5 7l3.3-1.2zM12 10.5l.5 1.5 1.5.5-1.5.5-.5 1.5-.5-1.5-1.5-.5 1.5-.5z" />
  </StrokeIcon>
);

export const CardIcon = ({ className }: IconProps) => (
  <StrokeIcon className={className}>
    <rect x="1.5" y="3.5" width="13" height="9" rx="1.5" />
    <path d="M1.5 6.5h13M4 10h3" />
  </StrokeIcon>
);

export const DocumentIcon = ({ className }: IconProps) => (
  <StrokeIcon className={className}>
    <path d="M4 1.75h5.5L12.5 4.75v9.5H4z" />
    <path d="M9.5 1.75v3h3M6 8h4.5M6 10.75h4.5" />
  </StrokeIcon>
);

export const DownloadIcon = ({ className }: IconProps) => (
  <StrokeIcon className={className}>
    <path d="M8 2.5v7M5 6.5l3 3 3-3M3 13.5h10" />
  </StrokeIcon>
);

// The details for a tax invoice: a building.
export const BuildingIcon = ({ className }: IconProps) => (
  <StrokeIcon className={className}>
    <path d="M3 14V2.5h7V14M10 6.5h3V14M1.5 14h13M5.5 5h2M5.5 8h2M5.5 11h2" />
  </StrokeIcon>
);

export const PencilIcon = ({ className }: IconProps) => (
  <StrokeIcon className={className}>
    <path d="M10.5 2.5l3 3-8 8H2.5v-3z" />
  </StrokeIcon>
);

export const ClockIcon = ({ className }: IconProps) => (
  <StrokeIcon className={className}>
    <circle cx="8" cy="8" r="6" />
    <path d="M8 4.75V8l2 1.5" />
  </StrokeIcon>
);

// A soft cobalt tile around an icon: the head of every card on this page.
export function IconTile({
  children,
  className,
}: {
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <span
      aria-hidden="true"
      className={cn(
        "flex size-10 shrink-0 items-center justify-center rounded-tile bg-accent text-brand [&_svg]:size-5",
        className,
      )}
    >
      {children}
    </span>
  );
}
