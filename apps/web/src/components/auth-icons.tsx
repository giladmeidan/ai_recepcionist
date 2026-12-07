// The small line icons of the sign-in screens (the owner's sign-in design, 2026-12): 20 px, a 1.75 px
// stroke in the text colour of where they sit. Drawn here rather than taken from an icon package: the
// app has none, and these few do not justify one. All are decoration (`aria-hidden`): the text next to
// each names what it is.
import { cn } from "@aibos/ui";

type IconProps = { className?: string };

export function Icon({ className, children }: IconProps & { children: React.ReactNode }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.75}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
      className={cn("size-5 shrink-0", className)}
    >
      {children}
    </svg>
  );
}

export function MailIcon(props: IconProps) {
  return (
    <Icon {...props}>
      <rect x="3" y="5" width="18" height="14" rx="2" />
      <path d="m3.5 6.5 8.5 6.5 8.5-6.5" />
    </Icon>
  );
}

export function LockIcon({ filled = false, ...props }: IconProps & { filled?: boolean }) {
  return (
    <Icon {...props}>
      <rect
        x="4.5"
        y="10.5"
        width="15"
        height="10"
        rx="2"
        fill={filled ? "currentColor" : "none"}
      />
      <path d="M8 10.5V7.5a4 4 0 0 1 8 0v3" />
      {filled ? null : <path d="M12 14.5v2" />}
    </Icon>
  );
}

export function KeyIcon(props: IconProps) {
  return (
    <Icon {...props}>
      <circle cx="8" cy="15" r="4" />
      <path d="m10.8 12.2 8.7-8.7M16.5 6.5l2.5 2.5M14 9l2 2" />
    </Icon>
  );
}

export function GlobeIcon(props: IconProps) {
  return (
    <Icon {...props}>
      <circle cx="12" cy="12" r="9" />
      <path d="M3 12h18M12 3c2.5 2.7 3.8 5.7 3.8 9s-1.3 6.3-3.8 9c-2.5-2.7-3.8-5.7-3.8-9S9.5 5.7 12 3Z" />
    </Icon>
  );
}

export function ChevronDownIcon(props: IconProps) {
  return (
    <Icon {...props}>
      <path d="m7 10 5 5 5-5" />
    </Icon>
  );
}

// Points right on the screen in both directions: the design puts it on the right of the button's
// text in Hebrew, so the caller places it, not this icon.
export function ArrowRightIcon(props: IconProps) {
  return (
    <Icon {...props}>
      <path d="M5 12h14M13 6l6 6-6 6" />
    </Icon>
  );
}

// The product's mark on the auth card: three overlapping discs in the accent's shades. The colours are
// the tokens (`fill-*`), so no colour value is written here.
export function BrandMark({ className }: IconProps) {
  return (
    <svg
      viewBox="0 0 40 40"
      aria-hidden="true"
      focusable="false"
      className={cn("size-11 shrink-0", className)}
    >
      <circle cx="20" cy="13" r="9.5" className="fill-primary-hover opacity-90" />
      <circle cx="13" cy="25" r="10" className="fill-primary" />
      <circle cx="27" cy="25.5" r="9.5" className="fill-accent-border opacity-90" />
    </svg>
  );
}
