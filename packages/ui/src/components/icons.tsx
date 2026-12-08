// The kit's stroke icons (16 px grid, 1.5 px round stroke in the text colour). Decorative: `aria-hidden`, and the
// text beside them says what they mean.
//
// The alert and badge icons take their size from their slot. The shared set below (T221: every stroke icon two or
// more screens draw) is 16 px unless a class says otherwise; `StrokeIcon` is the same frame for an icon one screen
// draws itself. Only the forward chevron points along the line, so only it mirrors in right-to-left pages
// (docs/design-system.md, section 10).
import type * as React from "react";
import { cn } from "../lib/utils";

function Icon({ children, className }: { children: React.ReactNode; className?: string }) {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
    >
      {children}
    </svg>
  );
}

export const CheckIcon = ({ className }: { className?: string }) => (
  <Icon className={className}>
    <path d="M3.5 8.5l3 3 6-7" />
  </Icon>
);

export const InfoIcon = ({ className }: { className?: string }) => (
  <Icon className={className}>
    <circle cx="8" cy="8" r="6.25" />
    <path d="M8 7.25v4M8 4.75v.25" />
  </Icon>
);

export const SuccessIcon = () => (
  <Icon>
    <circle cx="8" cy="8" r="6.25" />
    <path d="M5.5 8.25l1.75 1.75 3.25-3.75" />
  </Icon>
);

export const WarningIcon = () => (
  <Icon>
    <path d="M8 2.25l6 10.5H2zM8 6.5v2.75M8 11v.25" />
  </Icon>
);

export const DangerIcon = ({ className }: { className?: string }) => (
  <Icon className={className}>
    <circle cx="8" cy="8" r="6.25" />
    <path d="M8 4.75v3.75M8 11v.25" />
  </Icon>
);

type IconProps = { className?: string };

// The frame of every shared icon, and of an icon one screen draws itself.
export function StrokeIcon({ children, className }: { children: React.ReactNode } & IconProps) {
  return <Icon className={cn("size-4", className)}>{children}</Icon>;
}

// Forward, along the line: right in English, left in Hebrew. A submit's chevron, a row that opens a page.
export const ChevronForwardIcon = ({ className }: IconProps) => (
  <StrokeIcon className={cn(className, "rtl:-scale-x-100")}>
    <path d="M6 3.5L10.5 8 6 12.5" />
  </StrokeIcon>
);

// Down: a select, something that folds open. Never mirrored.
export const ChevronDownIcon = ({ className }: IconProps) => (
  <StrokeIcon className={className}>
    <path d="M4 6l4 4 4-4" />
  </StrokeIcon>
);

// The language switch.
export const GlobeIcon = ({ className }: IconProps) => (
  <StrokeIcon className={className}>
    <circle cx="8" cy="8" r="6.25" />
    <path d="M1.75 8h12.5M8 1.75c1.7 1.7 2.5 3.8 2.5 6.25S9.7 12.55 8 14.25C6.3 12.55 5.5 10.45 5.5 8S6.3 3.45 8 1.75z" />
  </StrokeIcon>
);

// An e-mail address, and the sign-in code sent to one.
export const EnvelopeIcon = ({ className }: IconProps) => (
  <StrokeIcon className={className}>
    <rect x="1.75" y="3.25" width="12.5" height="9.5" rx="1.75" />
    <path d="M2.25 4.25L8 8.75l5.75-4.5" />
  </StrokeIcon>
);

// A password.
export const LockIcon = ({ className }: IconProps) => (
  <StrokeIcon className={className}>
    <rect x="2.75" y="7" width="10.5" height="7.25" rx="1.75" />
    <path d="M5 7V5a3 3 0 0 1 6 0v2M8 10v1.5" />
  </StrokeIcon>
);

// "Show password": an open eye.
export const EyeIcon = ({ className }: IconProps) => (
  <StrokeIcon className={className}>
    <path d="M1.5 8S3.75 3.5 8 3.5 14.5 8 14.5 8 12.25 12.5 8 12.5 1.5 8 1.5 8z" />
    <circle cx="8" cy="8" r="2" />
  </StrokeIcon>
);

// "Hide password": the eye struck through.
export const EyeOffIcon = ({ className }: IconProps) => (
  <StrokeIcon className={className}>
    <path d="M6.6 3.65A6.4 6.4 0 0 1 8 3.5C12.25 3.5 14.5 8 14.5 8a11 11 0 0 1-1.7 2.3M4.3 4.9C2.45 6.1 1.5 8 1.5 8S3.75 12.5 8 12.5a6.5 6.5 0 0 0 3.2-.85M6.6 6.6a2 2 0 0 0 2.8 2.8M2 2l12 12" />
  </StrokeIcon>
);

// The setup agent: a chat bubble.
export const ChatIcon = ({ className }: IconProps) => (
  <StrokeIcon className={className}>
    <path d="M3 3h10v7H7l-3 3v-3H3z" />
  </StrokeIcon>
);

// The playground: a flask, for a try-out.
export const FlaskIcon = ({ className }: IconProps) => (
  <StrokeIcon className={className}>
    <path d="M6 2h4M7 2v4l-4 7a1 1 0 0 0 1 1.5h8a1 1 0 0 0 1-1.5l-4-7V2" />
  </StrokeIcon>
);
