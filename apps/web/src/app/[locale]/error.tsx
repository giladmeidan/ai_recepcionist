"use client";

import { useTranslations } from "next-intl";
import { Button } from "@aibos/ui";

export default function ErrorPage({ reset }: { error: Error; reset: () => void }) {
  const t = useTranslations("Error");

  return (
    <main className="flex-1 px-4 py-10 sm:px-6">
      <h1 className="text-2xl font-semibold">{t("title")}</h1>
      <p className="mt-2 text-muted-foreground">{t("description")}</p>
      <Button variant="outline" className="mt-6" onClick={reset}>
        {t("retry")}
      </Button>
    </main>
  );
}
