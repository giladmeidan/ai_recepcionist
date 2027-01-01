import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import { businessParams, loadBillingCard } from "../../../../../../business/load";
import { TestCardScreen } from "../../../../../../components/test-card-screen";
import { routing } from "../../../../../../i18n/routing";

type Props = { params: Promise<{ locale: string; id: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) return {};
  const t = await getTranslations({ locale, namespace: "Billing.testCard" });
  return { title: t("pageTitle") };
}

// The demo's marked test card page (T460): not found unless the API says the demo gateway is on here. The API reads
// the card for the owner and an administrator only, so anyone else gets not found too.
export default async function TestCardPage({ params }: Props) {
  const { locale, id } = await businessParams(params);
  const card = await loadBillingCard(locale, id);
  if (card.status !== "ok" || card.adding !== "test") notFound();
  return <TestCardScreen businessId={id} />;
}
