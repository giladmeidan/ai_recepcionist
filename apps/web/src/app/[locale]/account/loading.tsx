import { useTranslations } from "next-intl";

// Shown while the account page checks the session and asks the API. Same text as the shell's.
export default function Loading() {
  const t = useTranslations("Loading");

  return (
    <main>
      <p role="status" className="text-muted-foreground">
        {t("label")}
      </p>
    </main>
  );
}
