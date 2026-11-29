// The card the sign-in and sign-up pages sit in: title, form and the sentence with the link to the
// other page. No design exists for these screens; this is the design's card (12 px radius, 1 px
// border, `card` fill) with the onboarding form's padding (32 px, 20 px on a phone), centred in the
// content column and at most 440 px wide. T046 adds a shared `Card` to `packages/ui`; this moves
// onto it then.
export function AuthCard({ children }: { children: React.ReactNode }) {
  return (
    <div className="mx-auto w-full max-w-110 rounded-xl border border-border bg-card p-5 sm:p-8">
      {children}
    </div>
  );
}
