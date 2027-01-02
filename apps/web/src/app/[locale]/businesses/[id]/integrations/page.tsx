import type { Metadata } from "next";
import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import { NOTICE_PARAM, parseNotice } from "../../../../../business/calendar-callback";
import {
  businessParams,
  loadBusiness,
  loadDiaryDraftIfRead,
  loadDiaryUse,
  loadIntegrations,
  loadWhatsapp,
} from "../../../../../business/load";
import { canEdit } from "../../../../../business/labels";
import { integrationsPath } from "../../../../../business/sections";
import { DetailsLoadError } from "../../../../../components/details-load-error";
import { IntegrationsScreen } from "../../../../../components/integrations-screen";
import { isLocalSetup } from "../../../../../config/server-env";
import { routing } from "../../../../../i18n/routing";

type Props = { params: Promise<{ locale: string; id: string }> };
type PageProps = Props & {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
};

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) return {};
  const t = await getTranslations({ locale, namespace: "Integrations" });
  return { title: t("pageTitle") };
}

// "חיבורים" (T303, the design's Integrations): the Google Calendar card and (T318) the WhatsApp card. The layout above has decided 404, sign-in
// and the state where the business itself cannot be read. `?calendar=` is the notice the connect's callback
// lands with (an outcome code, never what Google sent); anything else there is ignored. There is no `loading.tsx`
// here or above (`route-boundaries.test.ts`).
export default async function IntegrationsPage({ params, searchParams }: PageProps) {
  const { locale, id } = await businessParams(params);
  const [business, read, whatsapp] = await Promise.all([
    loadBusiness(locale, id),
    loadIntegrations(locale, id),
    loadWhatsapp(locale, id),
  ]);
  if (business.status === "error" || read.status === "error") {
    const t = await getTranslations({ locale, namespace: "Integrations" });
    return (
      <DetailsLoadError
        locale={locale}
        title={t("title")}
        text={t("loadError")}
        path={integrationsPath(id)}
      />
    );
  }
  // Our own diary can be switched on in the local setup only (T348), by who may change it.
  let diary = null;
  if (isLocalSetup() && canEdit(business.business.role)) {
    const [use, draft] = await Promise.all([
      loadDiaryUse(locale, id),
      loadDiaryDraftIfRead(locale, id),
    ]);
    diary = { mode: use?.mode ?? null, paused: use?.paused ?? false, draft };
  }
  const notice = parseNotice((await searchParams)[NOTICE_PARAM]);
  return (
    <IntegrationsScreen
      business={business.business}
      view={read.view}
      whatsapp={whatsapp.status === "ok" ? whatsapp.view : null}
      notice={notice}
      diary={diary}
    />
  );
}
