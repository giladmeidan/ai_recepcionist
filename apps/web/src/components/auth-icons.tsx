// The two icons of the signed-out pages that one screen each draws (T217): the code step's key and the not-found
// page's compass, in the kit's frame (`StrokeIcon`). The ones two or more screens use are the kit's own
// (`packages/ui/src/components/icons.tsx`, T221). Decorative: the label or the text beside them says what they mean.
// Neither points along the line, so neither mirrors.
import { StrokeIcon } from "@aibos/ui";

// The code field's: a key, for "the code is the key to the account".
export const KeyIcon = () => (
  <StrokeIcon>
    <circle cx="5.25" cy="10.75" r="3" />
    <path d="M7.4 8.6L13.25 2.75M11.25 4.75l1.75 1.75M9.75 6.25l1.25 1.25" />
  </StrokeIcon>
);

// The not-found page's tile: a compass, for "this address leads nowhere".
export const CompassIcon = () => (
  <StrokeIcon>
    <circle cx="8" cy="8" r="6.25" />
    <path d="M10.5 5.5L9 9 5.5 10.5 7 7z" />
  </StrokeIcon>
);
