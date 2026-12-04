// The classes of the sent and done messages, on the `role="status"` region that is always in the page
// (T092 D10; no design exists for these screens, so the owner reviews the look). The design's accent
// border and faint accent fill (docs/design/README.md, "Colours"), so a message that matters reads as a
// message and not as a loose line of text. Every visual class is behind `not-empty:`: the region is
// empty until the answer, and an empty one must stay invisible and take no room, while staying in the
// accessibility tree (a live region that already exists is announced reliably when it is filled).
//
// 14 px (`text-sm`), the design's body size; the help line under the sent message keeps its own
// 13 px (`text-small`).
//
// Contrast, measured: `muted-foreground` on `accent-faint` is 4.53:1 (the help line under the sent
// message), on `accent` 4.61:1; `foreground` is well above. Both pass 4.5:1.
export const STATUS_CUE =
  "not-empty:mt-6 not-empty:rounded-lg not-empty:border not-empty:border-accent-border not-empty:bg-accent-faint not-empty:p-4 not-empty:text-sm";

// The same box around a message that gets the focus instead, and is not there until there is one.
export const BOX = "rounded-lg border border-accent-border bg-accent-faint p-4 text-sm";
