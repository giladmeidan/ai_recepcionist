// The box every text field shares (Input, Select, Textarea): white on the page and on a card, a
// control's edge at 3:1 (`border-input`) that darkens on hover, 10 px radius, 16 px text on phones so
// iOS does not zoom into the field on focus and 14 px from `sm`. The transition lists its properties
// (`transition-colors` would also animate the outline colour). No focus or invalid ring: the global
// `:focus-visible` rule draws the focus ring, and an invalid field only turns its border red (the
// `aria-invalid` variant comes after `hover` in the CSS, so it stays red under the pointer).
export const FIELD_BOX =
  "w-full min-w-0 rounded-lg border border-input bg-card text-base text-foreground transition-[color,background-color,border-color] hover:border-muted-foreground disabled:pointer-events-none disabled:cursor-not-allowed disabled:opacity-50 aria-invalid:border-destructive sm:text-sm";
