import { useTranslations } from "next-intl";
import { PageHeader } from "@aibos/ui";
import type { SubscriptionView } from "../api/billing";
import { billingPath } from "../business/sections";
import { Link } from "../i18n/navigation";
import { CardIcon } from "./billing-icons";
import { BillingCard, CardHead } from "./billing-parts";
import { CardSetupForm } from "./card-setup-form";

// The step before the payment provider (T460): what will be charged and when, that the card is typed only there, and
// the tick that allows the automatic charge.
export function CardSetupScreen({
  businessId,
  replacing,
  status,
}: {
  businessId: string;
  replacing: boolean;
  status: SubscriptionView["status"] | null;
}) {
  const t = useTranslations("Billing.cardSetup");
  const points = [
    "charge",
    status === "trialing" && "trial",
    (status === "past_due" || status === "suspended") && "unpaid",
    replacing && "replaced",
    "provider",
  ] as const;
  return (
    <main className="flex max-w-2xl flex-col gap-6">
      <PageHeader title={t(replacing ? "replaceTitle" : "addTitle")} description={t("lead")} />
      <BillingCard>
        <CardHead icon={<CardIcon />} title={t("howTitle")} />
        <ul className="flex list-disc flex-col gap-2 ps-5 text-sm">
          {points.map(
            (point) =>
              point && (
                <li key={point} data-point={point}>
                  {t(point)}
                </li>
              ),
          )}
        </ul>
        <CardSetupForm businessId={businessId} />
      </BillingCard>
      <Link
        href={billingPath(businessId)}
        className="w-fit text-sm font-medium text-brand underline-offset-4 hover:underline"
      >
        {t("back")}
      </Link>
    </main>
  );
}
