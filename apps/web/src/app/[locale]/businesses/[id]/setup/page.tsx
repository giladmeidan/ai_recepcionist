import type { Metadata } from "next";
import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import {
  businessParams,
  loadBusiness,
  loadLiveVersion,
  loadSources,
  loadWaitingCount,
  loadWebsiteGuess,
} from "../../../../../business/load";
import { canEdit, canPublish } from "../../../../../business/labels";
import { DetailsLoadError } from "../../../../../components/details-load-error";
import { DiaryOffer } from "../../../../../components/diary-draft-offer";
import { SetupScreen } from "../../../../../components/setup-screen";
import { routing } from "../../../../../i18n/routing";
import { loadSetup } from "../../../../../setup/load";
import { setupPath } from "../../../../../setup/paths";

type Props = { params: Promise<{ locale: string; id: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) return {};
  const t = await getTranslations({ locale, namespace: "Setup" });
  return { title: t("pageTitle") };
}

// The setup screen (T203): the setup agent's chat beside the Brain's panel. The layout above has decided 404, sign-in
// and the business's own error state; here the session, the readiness or the interview can still be missing, which
// is the page's error state with a retry. There is no `loading.tsx` here or above (`route-boundaries.test.ts`).
export default async function SetupPage({ params }: Props) {
  const { locale, id } = await businessParams(params);
  const [business, data] = await Promise.all([loadBusiness(locale, id), loadSetup(locale, id)]);
  if (business.status === "error" || data.status === "error") {
    const t = await getTranslations({ locale, namespace: "Setup" });
    return (
      <DetailsLoadError
        locale={locale}
        title={t("title")}
        path={setupPath(id)}
        text={t("loadError")}
      />
    );
  }
  const { role } = business.business;
  const [waiting, sources, website, live] = await Promise.all([
    canEdit(role) ? loadWaitingCount(locale, id) : null,
    loadSources(locale, id),
    canEdit(role) ? loadWebsiteGuess(locale, id) : "",
    loadLiveVersion(locale, id),
  ]);
  return (
    <SetupScreen
      businessId={id}
      writes={canEdit(role)}
      publishes={canPublish(role)}
      session={data.session}
      readiness={data.readiness}
      turns={data.interview.turns}
      question={data.interview.open_question}
      moves={data.interview.moves}
      waiting={waiting}
      sources={sources}
      timeZone={business.business.time_zone}
      website={website}
      live={live.status === "ok" ? live.live : null}
      diaryOffer={canEdit(role) ? <DiaryOffer businessId={id} /> : null}
    />
  );
}
