"use client";

import { useLocale, useTranslations } from "next-intl";
import { ErrorView } from "../../components/error-view";
import { getPathname } from "../../i18n/navigation";

export default function ErrorPage({ reset }: { error: Error; reset: () => void }) {
  const t = useTranslations("Error");
  const locale = useLocale();

  return (
    <ErrorView
      title={t("title")}
      description={t("description")}
      retryLabel={t("retry")}
      homeLabel={t("home")}
      homeHref={getPathname({ href: "/", locale })}
      onRetry={reset}
    />
  );
}
