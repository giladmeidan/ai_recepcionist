// The icons of the signed-out pages (T217), drawn like the kit's own (`packages/ui/src/components/
// icons.tsx`): a 16 px grid, a 1.5 px stroke in the text colour, round caps and joins. Decorative:
// `aria-hidden`, the label or the text beside them says what they mean. They are local to the app,
// not the kit (orchestrator, T217), as `locale-switch.tsx` draws its globe.
//
// `ChevronForwardIcon` points along the line, so it mirrors in right-to-left pages (design system,
// section 10); none of the others point, so none of them mirror.
import { cn } from "@aibos/ui";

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
      className={cn("size-4", className)}
    >
      {children}
    </svg>
  );
}

export const EnvelopeIcon = () => (
  <Icon>
    <rect x="1.75" y="3.25" width="12.5" height="9.5" rx="1.75" />
    <path d="M2.25 4.25L8 8.75l5.75-4.5" />
  </Icon>
);

export const LockIcon = () => (
  <Icon>
    <rect x="2.75" y="7" width="10.5" height="7.25" rx="1.75" />
    <path d="M5 7V5a3 3 0 0 1 6 0v2M8 10v1.5" />
  </Icon>
);

// The code field's: a key, for "the code is the key to the account".
export const KeyIcon = () => (
  <Icon>
    <circle cx="5.25" cy="10.75" r="3" />
    <path d="M7.4 8.6L13.25 2.75M11.25 4.75l1.75 1.75M9.75 6.25l1.25 1.25" />
  </Icon>
);

// "Show password": an open eye.
export const EyeIcon = () => (
  <Icon>
    <path d="M1.5 8S3.75 3.5 8 3.5 14.5 8 14.5 8 12.25 12.5 8 12.5 1.5 8 1.5 8z" />
    <circle cx="8" cy="8" r="2" />
  </Icon>
);

// "Hide password": the eye struck through.
export const EyeOffIcon = () => (
  <Icon>
    <path d="M6.6 3.65A6.4 6.4 0 0 1 8 3.5C12.25 3.5 14.5 8 14.5 8a11 11 0 0 1-1.7 2.3M4.3 4.9C2.45 6.1 1.5 8 1.5 8S3.75 12.5 8 12.5a6.5 6.5 0 0 0 3.2-.85M6.6 6.6a2 2 0 0 0 2.8 2.8M2 2l12 12" />
  </Icon>
);

// Forward, along the line: right in English, left in Hebrew.
export const ChevronForwardIcon = () => (
  <Icon className="rtl:-scale-x-100">
    <path d="M6 3.5L10.5 8 6 12.5" />
  </Icon>
);

// The language link of the page no route matches, like the language switch's globe.
export const GlobeIcon = () => (
  <Icon>
    <circle cx="8" cy="8" r="6.25" />
    <path d="M1.75 8h12.5M8 1.75c1.7 1.7 2.5 3.8 2.5 6.25S9.7 12.55 8 14.25C6.3 12.55 5.5 10.45 5.5 8S6.3 3.45 8 1.75z" />
  </Icon>
);

// The not-found page's tile: a compass, for "this address leads nowhere".
export const CompassIcon = () => (
  <Icon>
    <circle cx="8" cy="8" r="6.25" />
    <path d="M10.5 5.5L9 9 5.5 10.5 7 7z" />
  </Icon>
);
