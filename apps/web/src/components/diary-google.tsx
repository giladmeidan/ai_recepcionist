import { useTranslations } from "next-intl";
import { Alert, PageHeader } from "@aibos/ui";

// "יומן" of a business that books through Google (T349): it says so and offers no control.
export function DiaryGoogle() {
  const t = useTranslations("Diary.day");
  return (
    <main className="flex flex-col gap-4">
      <PageHeader title={t("title")} />
      <Alert tone="info">
        <p>{t("google")}</p>
      </Alert>
    </main>
  );
}
