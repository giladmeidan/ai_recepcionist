import type { Metadata } from "next";
import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import { Alert, PageHeader } from "@aibos/ui";
import { canEdit } from "../../../../../../business/labels";
import { businessParams, loadBusiness, loadDiaryMode } from "../../../../../../business/load";
import { diarySwitchPath } from "../../../../../../business/sections";
import { DetailsLoadError } from "../../../../../../components/details-load-error";
import { DiarySwitchScreen } from "../../../../../../components/diary-switch-screen";
import { isLocalSetup } from "../../../../../../config/server-env";
import { routing } from "../../../../../../i18n/routing";

type Props = { params: Promise<{ locale: string; id: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) return {};
  const t = await getTranslations({ locale, namespace: "Diary" });
  return { title: t("switch.pageTitle") };
}

// The switch between Google Calendar and our own diary (T354). `loadBusiness` decides 404 and sign-in. An operator and a
// viewer are told who may switch and nothing is read for them; the API refuses them too. The lists are read by the page
// in the browser: Google can take half a minute, and the page is not kept waiting for it. There is no `loading.tsx` here
// or above (`route-boundaries.test.ts`).
export default async function DiarySwitchPage({ params }: Props) {
  const { locale, id } = await businessParams(params);
  const t = await getTranslations({ locale, namespace: "Diary" });
  const business = await loadBusiness(locale, id);
  if (business.status === "error") {
    return (
      <DetailsLoadError
        locale={locale}
        title={t("switch.title.unknown")}
        text={t("switch.problems.load")}
        path={diarySwitchPath(id)}
      />
    );
  }
  if (!canEdit(business.business.role)) {
    return (
      <main className="flex flex-col gap-4">
        <PageHeader title={t("switch.title.unknown")} />
        <Alert tone="info" data-read-only>
          <p>{t("switch.readOnly")}</p>
        </Alert>
      </main>
    );
  }
  return (
    <DiarySwitchScreen
      businessId={id}
      timeZone={business.business.time_zone}
      mode={await loadDiaryMode(locale, id)}
      local={isLocalSetup()}
    />
  );
}
