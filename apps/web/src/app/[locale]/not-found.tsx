import type { Metadata } from "next";
import { getLocale, getTranslations } from "next-intl/server";
import { HeaderFrame } from "../../components/header-frame";
import { NotFoundView } from "../../components/not-found-view";
import { getPathname } from "../../i18n/navigation";

export async function generateMetadata(): Promise<Metadata> {
  const t = await getTranslations("NotFound");
  return { title: t("pageTitle") };
}

// Inside the root layout, outside every page's frame (see `error.tsx`).
export default async function NotFoundPage() {
  const t = await getTranslations("NotFound");
  const locale = await getLocale();

  return (
    <HeaderFrame>
      <NotFoundView
        title={t("title")}
        description={t("description")}
        homeLabel={t("home")}
        homeHref={getPathname({ href: "/", locale })}
      />
    </HeaderFrame>
  );
}
