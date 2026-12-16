import type { Metadata } from "next";
import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import {
  businessParams,
  loadBilling,
  loadBillingAccount,
  loadBusiness,
} from "../../../../../business/load";
import { billingPath } from "../../../../../business/sections";
import { BillingScreen } from "../../../../../components/billing-screen";
import { DetailsLoadError } from "../../../../../components/details-load-error";
import { routing } from "../../../../../i18n/routing";

type Props = { params: Promise<{ locale: string; id: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) return {};
  const t = await getTranslations({ locale, namespace: "Billing" });
  return { title: t("pageTitle") };
}

// "חיוב" (T452): the subscription and the billing details. The layout above has decided 404, sign-in and the state
// where the business itself cannot be read. The details are read only for a member who may edit them (the API
// answers 403 to anyone else). There is no `loading.tsx` here or above (`route-boundaries.test.ts`).
export default async function BillingPage({ params }: Props) {
  const { locale, id } = await businessParams(params);
  const [business, billing] = await Promise.all([
    loadBusiness(locale, id),
    loadBilling(locale, id),
  ]);
  const account =
    billing.status === "ok" && billing.view.can_edit_account
      ? await loadBillingAccount(locale, id)
      : null;
  if (
    business.status === "error" ||
    billing.status === "error" ||
    (account !== null && account.status === "error")
  ) {
    const t = await getTranslations({ locale, namespace: "Billing" });
    return (
      <DetailsLoadError
        locale={locale}
        title={t("title")}
        text={t("loadError")}
        path={billingPath(id)}
      />
    );
  }
  return (
    <BillingScreen
      business={business.business}
      view={billing.view}
      account={account === null ? null : account.account}
    />
  );
}
