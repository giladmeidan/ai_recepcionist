import type { Metadata } from "next";
import { getLocale, getTranslations } from "next-intl/server";
import { NotFoundView } from "../../components/not-found-view";
import { getPathname } from "../../i18n/navigation";

export async function generateMetadata(): Promise<Metadata> {
  const t = await getTranslations("NotFound");
  return { title: t("pageTitle") };
}

export default async function NotFoundPage() {
  const t = await getTranslations("NotFound");
  const locale = await getLocale();

  return (
    <NotFoundView
      title={t("title")}
      description={t("description")}
      homeLabel={t("home")}
      homeHref={getPathname({ href: "/", locale })}
    />
  );
}
