import { useTranslations } from "next-intl";

export default function Loading() {
  const t = useTranslations("Loading");

  return (
    <main className="flex-1 px-4 py-10 sm:px-6">
      <p role="status" className="text-muted-foreground">
        {t("label")}
      </p>
    </main>
  );
}
