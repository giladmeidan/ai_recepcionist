import type { Metadata } from "next";
import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import { businessParams, loadBilling, loadBillingCard } from "../../../../../../business/load";
import { billingCardPath, billingPath } from "../../../../../../business/sections";
import { CardSetupScreen } from "../../../../../../components/card-setup-screen";
import { DetailsLoadError } from "../../../../../../components/details-load-error";
import { redirect } from "../../../../../../i18n/navigation";
import { routing } from "../../../../../../i18n/routing";

type Props = { params: Promise<{ locale: string; id: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) return {};
  const t = await getTranslations({ locale, namespace: "Billing.cardSetup" });
  return { title: t("pageTitle") };
}

// Adding or replacing the card (T460): the consent step. Only for the owner and an administrator, and only where a
// card can be added; anyone else is sent back to "חיוב", which says what they may see.
export default async function BillingCardPage({ params }: Props) {
  const { locale, id } = await businessParams(params);
  const billing = await loadBilling(locale, id);
  const mayEdit = billing.status === "ok" && billing.view.can_edit_account;
  const card = mayEdit ? await loadBillingCard(locale, id) : null;
  if (billing.status === "error" || card?.status === "error") {
    const t = await getTranslations({ locale, namespace: "Billing" });
    return (
      <DetailsLoadError
        locale={locale}
        title={t("title")}
        text={t("loadError")}
        path={billingCardPath(id)}
      />
    );
  }
  if (card === null || card.adding === "unavailable") {
    return redirect({ href: billingPath(id), locale });
  }
  return (
    <CardSetupScreen
      businessId={id}
      replacing={card.card !== null}
      status={billing.view.subscription?.status ?? null}
    />
  );
}
