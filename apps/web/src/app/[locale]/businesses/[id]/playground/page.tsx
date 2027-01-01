import type { Metadata } from "next";
import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import { canEdit } from "../../../../../business/labels";
import { businessParams, loadBusiness } from "../../../../../business/load";
import { parseBusinessId } from "../../../../../business/id";
import { loadPlayground } from "../../../../../chat/load";
import { CHAT_PARAM, playgroundPath } from "../../../../../chat/paths";
import { DetailsLoadError } from "../../../../../components/details-load-error";
import { Playground } from "../../../../../components/playground";
import { PlaygroundNeverPublished } from "../../../../../components/playground-never-published";
import { routing } from "../../../../../i18n/routing";

type Props = {
  params: Promise<{ locale: string; id: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
};

export async function generateMetadata({ params }: Pick<Props, "params">): Promise<Metadata> {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) return {};
  const t = await getTranslations({ locale, namespace: "Playground" });
  return { title: t("pageTitle") };
}

// The playground: a chat with the receptionist, on a version or (T368, owner and administrator) the draft, picked when
// it starts. The layout above has decided 404, sign-in and the business's own error state; the page reads the role,
// the versions and, when the address
// has `?chat=<id>`, that chat, so a reload shows the same one. There is no `loading.tsx` here or above
// (`route-boundaries.test.ts`).
export default async function PlaygroundPage({ params, searchParams }: Props) {
  const { locale, id } = await businessParams(params);
  const raw = (await searchParams).chat;
  // Only one plain id counts; anything else in the address is a page with no chat.
  const chatId = typeof raw === "string" ? parseBusinessId(raw) : null;
  // In this order: a session that ended goes to sign-in from the first read, and `loadPlayground` comes back here,
  // `loadBusiness` only to the business's first page.
  const data = await loadPlayground(locale, id, chatId);
  const business = await loadBusiness(locale, id);
  if (business.status === "error" || data.status === "error") {
    const t = await getTranslations({ locale, namespace: "Playground" });
    // The retry comes back to the chat named in the address, not to an empty page.
    const path =
      chatId === null ? playgroundPath(id) : `${playgroundPath(id)}?${CHAT_PARAM}=${chatId}`;
    return <DetailsLoadError locale={locale} title={t("title")} path={path} />;
  }
  const canTryDraft = canEdit(business.business.role);
  if (!canTryDraft && !data.versions.some((version) => version.is_live)) {
    return <PlaygroundNeverPublished businessId={id} />;
  }
  const { chat } = data;
  return (
    <Playground
      businessId={id}
      canTryDraft={canTryDraft}
      versions={data.versions}
      truncated={data.truncated}
      initial={
        chat.status === "ok"
          ? {
              chat: {
                id: chat.view.conversation_id,
                version: chat.view.version,
                greeting: chat.view.greeting,
              },
              turns: chat.view.turns,
            }
          : null
      }
      problem={
        (chat.status === "gone" || chat.status === "unreadable") && chatId !== null
          ? { kind: chat.status, chat: chatId }
          : null
      }
    />
  );
}
