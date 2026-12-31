import { useLocale, useTranslations } from "next-intl";
import { Alert, Button, PageHeader } from "@aibos/ui";
import { getPathname } from "../i18n/navigation";
import { BillingCard } from "./billing-parts";

// The demo's stand-in for the payment provider's card page (T460), and it says so. It has no field for a card: only
// which made-up card to use. A plain form, so it works with no script.
const OUTCOMES = ["approve", "decline", "insufficient"] as const;

export function TestCardScreen({ businessId }: { businessId: string }) {
  const t = useTranslations("Billing.testCard");
  const locale = useLocale() as "he" | "en";
  return (
    <main className="flex max-w-2xl flex-col gap-6">
      <PageHeader title={t("title")} />
      <Alert tone="warning" title={t("warningTitle")} data-test-card-warning>
        <p>{t("warning")}</p>
      </Alert>
      <BillingCard className="border-dashed border-warning">
        <form
          method="post"
          action={getPathname({ href: "/auth/billing-card/test", locale })}
          className="flex flex-col gap-3"
        >
          <input type="hidden" name="business" value={businessId} />
          <p className="text-sm font-medium">{t("choose")}</p>
          {OUTCOMES.map((outcome) => (
            <Button
              key={outcome}
              type="submit"
              name="outcome"
              value={outcome}
              variant={outcome === "approve" ? "primary" : "secondary"}
            >
              {t(outcome)}
            </Button>
          ))}
          <Button type="submit" name="outcome" value="cancel" variant="ghost">
            {t("cancel")}
          </Button>
        </form>
      </BillingCard>
    </main>
  );
}
