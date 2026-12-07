// The product's main green button (the owner's sign-in design, 2026-12): the emerald fill with a soft
// gradient and glow. The owner wants this exact green on every main button, signed in or not. The
// auth forms add their full width and height (`AUTH_SUBMIT_CLASS`); the app look's buttons lay it
// over the kit's primary button, so its size, focus and disabled rules stay.
export const BRAND_GREEN_CLASS =
  "rounded-xl border-primary bg-linear-to-b from-primary-hover to-primary text-base shadow-lg shadow-primary/15 hover:from-primary-hover hover:to-primary-hover";

// The main button of the signed-in pages in the app look: the same green.
export const APP_PRIMARY_CLASS = BRAND_GREEN_CLASS;
