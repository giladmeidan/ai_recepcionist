"use client";

import { useLocale, useTranslations } from "next-intl";
import { ErrorView } from "../../components/error-view";
import { HeaderFrame } from "../../components/header-frame";
import { getPathname } from "../../i18n/navigation";

// It replaces the page together with the page's own frame, so it has a header of its own. Same for
// `not-found.tsx`.
export default function ErrorPage({ reset }: { error: Error; reset: () => void }) {
  const t = useTranslations("Error");
  const locale = useLocale();

  return (
    <HeaderFrame>
      <ErrorView
        title={t("title")}
        description={t("description")}
        retryLabel={t("retry")}
        homeLabel={t("home")}
        homeHref={getPathname({ href: "/", locale })}
        onRetry={reset}
      />
    </HeaderFrame>
  );
}
