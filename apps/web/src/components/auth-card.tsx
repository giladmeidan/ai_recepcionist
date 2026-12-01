// The card the sign-in and sign-up pages sit in: title, form and the sentence with the link to the
// other page. No design exists for these screens; this is the shared `Card` (the design's card:
// 12 px radius, 1 px border, `card` fill) with the onboarding form's padding (32 px from `sm`, 20 px
// on a phone, the card's own default), centred in the content column and at most 440 px wide.
import { Card } from "@aibos/ui";

export function AuthCard({ children }: { children: React.ReactNode }) {
  return <Card className="mx-auto w-full max-w-110 sm:p-8">{children}</Card>;
}
