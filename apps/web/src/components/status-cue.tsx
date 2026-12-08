import { InfoIcon } from "@aibos/ui";

// The classes of the sent and done messages, on the `role="status"` region that is always in the page
// (T092 D10). The kit's soft cobalt look of an info `Alert` (docs/design-system.md, T220): the faint cobalt fill, its
// cobalt-tint hairline, 12 px corners and 16 px padding, so a message that matters reads as a message and not as a
// loose line of text. Every visual class is behind `not-empty:`: the region is empty until the answer, and an empty
// one must stay invisible and take no room, while staying in the accessibility tree (a live region that already
// exists is announced reliably when it is filled). It is not the kit's `Alert` itself for that reason: an `Alert`
// always draws its box.
//
// 14 px (`text-sm`), the kit's alert text; the help line under the sent message keeps its own 13 px (`text-small`).
//
// Contrast (tokens.test.ts): `foreground` on `accent-faint` is 16.55:1, `muted-foreground` (the help line) 5.48:1.
//
// T221: the info Alert's icon at the start (`CueIcon`, drawn by the caller with the message), so the three places
// that say "it was sent" or "it is done" read alike: the forgot and reset pages, publishing and the code step. The
// icon sits in the box's start padding, so a message of several paragraphs needs no wrapper.
export const STATUS_CUE =
  "not-empty:relative not-empty:mt-6 not-empty:rounded-xl not-empty:border not-empty:border-accent-border not-empty:bg-accent-faint not-empty:p-4 not-empty:ps-11 not-empty:text-sm";

// The same box around a message that gets the focus instead, and is not there until there is one.
export const BOX = "rounded-xl border border-accent-border bg-accent-faint p-4 text-sm";

// The same box for a message that is always there (the code step's "we sent a code"), with room for the icon.
export const CUE_BOX = `relative ${BOX} ps-11`;

// The cue's icon, first in the box, beside the message's first line. Decorative: the words say it.
export function CueIcon() {
  return <InfoIcon className="absolute start-4 top-4.75 size-4 text-brand" />;
}
