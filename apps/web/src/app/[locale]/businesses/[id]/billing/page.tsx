import type { Metadata } from "next";
import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import {
  businessParams,
  loadBilling,
  loadBillingAccount,
  loadBillingCard,
  loadBillingPreview,
  loadBillingStatements,
  loadBusiness,
  loadCardSetupState,
} from "../../../../../business/load";
import { parseCardNotice, type CardNoticeKind } from "../../../../../business/card-setup";
import { parseBusinessId } from "../../../../../business/id";
import { billingPath } from "../../../../../business/sections";
import { BillingScreen } from "../../../../../components/billing-screen";
import { DetailsLoadError } from "../../../../../components/details-load-error";
import type { AppLocale } from "../../../../../i18n/locale";
import { routing } from "../../../../../i18n/routing";

type Props = {
  params: Promise<{ locale: string; id: string }>;
  searchParams: Promise<{ card?: string; setup?: string }>;
};

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) return {};
  const t = await getTranslations({ locale, namespace: "Billing" });
  return { title: t("pageTitle") };
}

// "חיוב" (T452): the subscription and the billing details. The layout above has decided 404, sign-in and the state
// where the business itself cannot be read. The details, the preview and the closed statements (T455) are read only
// for a member who may edit the details, the owner and an administrator (the API answers 403 to anyone else). The
// preview and the statements each fail on their own card; only the subscription or the details failing is a page
// error, so a failed estimate never hides the details form. The card on file (T457) is a fourth read with its own card. There is no `loading.tsx` here or above
// (`route-boundaries.test.ts`). After the card page (T460) the address holds a notice (`?card=`).
export default async function BillingPage({ params, searchParams }: Props) {
  const { locale, id } = await businessParams(params);
  const [business, billing] = await Promise.all([
    loadBusiness(locale, id),
    loadBilling(locale, id),
  ]);
  const money = billing.status === "ok" && billing.view.can_edit_account;
  // Before the card is read, so that a card the attempt says is saved is there in that read.
  const notice = money ? await cardNotice(locale, id, await searchParams) : null;
  const [account, preview, statements, card] = money
    ? await Promise.all([
        loadBillingAccount(locale, id),
        loadBillingPreview(locale, id),
        loadBillingStatements(locale, id),
        loadBillingCard(locale, id),
      ])
    : [null, null, null, null];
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
      notice={notice}
      money={
        preview === null || statements === null || card === null
          ? null
          : {
              preview:
                preview.status === "error"
                  ? { status: "error" }
                  : preview.rateable
                    ? { status: "ok", preview: preview.preview }
                    : { status: "unavailable" },
              statements:
                statements.status === "error"
                  ? { status: "error" }
                  : { status: "ok", statements: statements.view.statements },
              card:
                card.status === "error"
                  ? { status: "error" }
                  : { status: "ok", card: card.card, adding: card.adding },
            }
      }
    />
  );
}

async function cardNotice(
  locale: AppLocale,
  id: string,
  query: { card?: string; setup?: string },
): Promise<CardNoticeKind | null> {
  const notice = parseCardNotice(query.card);
  if (notice !== "saving") return notice;
  const attempt = parseBusinessId(query.setup);
  if (attempt === null) return null;
  const read = await loadCardSetupState(locale, id, attempt);
  if (read.status === "error") return "unavailable";
  return read.state;
}
