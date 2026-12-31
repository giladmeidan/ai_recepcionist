import type { Metadata } from "next";
import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import { businessParams, loadBusiness } from "../../../../../business/load";
import { canEdit } from "../../../../../business/labels";
import { ConversationsLive } from "../../../../../components/conversations-live";
import { DetailsLoadError } from "../../../../../components/details-load-error";
import { loadConversations } from "../../../../../conversations/load";
import { conversationsPath, parseQuery } from "../../../../../conversations/params";
import { getPathname } from "../../../../../i18n/navigation";
import { routing } from "../../../../../i18n/routing";

type Props = {
  params: Promise<{ locale: string; id: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
};

export async function generateMetadata({ params }: Pick<Props, "params">): Promise<Metadata> {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) return {};
  const t = await getTranslations({ locale, namespace: "Conversations" });
  return { title: t("pageTitle") };
}

// "שיחות" (T309, the design's Calls): the customers who wrote on WhatsApp and the chat opened. The layout above has decided
// 404, sign-in and the business's own error state; the page reads the list and the chat the address names (`?chat=`, with
// `?filter=` and `?cursor=` for the list), so a reload and a shared link show the same. With no `?chat=` no chat is open,
// only the list (T327). There is no `loading.tsx` here or above (`route-boundaries.test.ts`).
export default async function ConversationsPage({ params, searchParams }: Props) {
  const { locale, id } = await businessParams(params);
  const query = parseQuery(await searchParams);
  const [business, data] = await Promise.all([
    loadBusiness(locale, id),
    loadConversations(locale, id, query),
  ]);
  const t = await getTranslations({ locale, namespace: "Conversations" });
  return (
    <ConversationsLive
      view={conversationsPath(id, query)}
      waitingUrl={getPathname({ href: `/businesses/${id}/conversations/waiting`, locale })}
      draw={
        business.status === "error" || data.status === "error"
          ? null
          : {
              businessId: id,
              timeZone: business.business.time_zone,
              manage: canEdit(business.business.role),
              page: data.page,
              query: { filter: query.filter, cursor: query.cursor },
              chosen: data.chosen,
              detail: data.detail,
              detailProblem: data.detailProblem,
            }
      }
      fallback={
        <DetailsLoadError
          locale={locale}
          title={t("title")}
          text={t("loadError")}
          path={conversationsPath(id)}
        />
      }
    />
  );
}
