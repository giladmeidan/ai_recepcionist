// The card the sign-in, sign-up and password-recovery pages sit in, after the owner's sign-in design
// (2026-12): the product's mark and name on top, then the page's title, form and the sentence with the
// link to the other page. A 16 px radius, a 1 px border and the `card` fill a little see-through over
// the page's ambient light, with a soft shadow; 20 px padding on a phone, 48 px across from `sm`, kept compact so the
// whole card fits a laptop's screen without scrolling.
// Centred by the frame (`AppShell`'s auth look), at most 600 px wide.
import { useTranslations } from "next-intl";
import { Card, cn } from "@aibos/ui";
import { BrandMark } from "./auth-icons";

// The classes of the card's main button (the full-width emerald one with the soft gradient). Shared by
// every auth form's submit button so they look the same.
export const AUTH_SUBMIT_CLASS =
  "h-11 w-full rounded-xl border-primary bg-linear-to-b from-primary-hover to-primary text-base shadow-lg shadow-primary/15 hover:from-primary-hover hover:to-primary-hover";

export function AuthCard({ children }: { children: React.ReactNode }) {
  const t = useTranslations("Header");
  return (
    <Card
      className={cn(
        "relative mx-auto w-full max-w-150 rounded-2xl border-border bg-card/85 p-5 shadow-2xl shadow-background/60 backdrop-blur-md",
        "sm:px-12 sm:pt-7 sm:pb-6",
      )}
    >
      <div
        dir="ltr"
        className="mb-3 flex items-center justify-center gap-2 short:hidden"
        aria-hidden="true"
      >
        <BrandMark className="size-8" />
        {/* The product name is Latin in both catalogues; the header already says it to a screen
            reader, so this one is decoration. */}
        <span lang="en" className="text-lg font-medium">
          {t("productName")}
        </span>
      </div>
      {children}
    </Card>
  );
}

// The sentence under the form with the link to the other page ("no account yet? sign up"): centred,
// with a faint line on each side, as in the design.
export function AuthFooter({ children }: { children: React.ReactNode }) {
  return (
    <div className="mt-5 flex items-center gap-4 text-small text-muted-foreground">
      <span aria-hidden="true" className="h-px flex-1 bg-border" />
      <p className="text-center text-foreground/80">{children}</p>
      <span aria-hidden="true" className="h-px flex-1 bg-border" />
    </div>
  );
}

// A field with a line icon inside it, on the start side of the page (the right in Hebrew). The field
// itself is `dir="ltr"` (addresses, passwords), so its padding is set from the page's direction: the
// side of the field the icon sits on gets the room.
export function IconInput({
  icon,
  children,
}: {
  icon: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <div className="relative rtl:[&_input]:pe-11 ltr:[&_input]:ps-11">
      {children}
      <span className="pointer-events-none absolute inset-y-0 start-3.5 flex items-center text-muted-foreground">
        {icon}
      </span>
    </div>
  );
}

// The class every auth field adds to the shared `Input`: a little taller and rounder, on the page fill.
export const AUTH_INPUT_CLASS = "h-11 rounded-lg bg-background/70";
