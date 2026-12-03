import { useLocale, useTranslations } from "next-intl";
import { buttonVariants, cn } from "@aibos/ui";
import { detailsPath } from "../business/sections";
import { getPathname } from "../i18n/navigation";

// Nothing is published, so there is nothing for a receptionist to answer from. The page says so and links to
// where the owner's publish button is (the details page).
export function PlaygroundNeverPublished({ businessId }: { businessId: string }) {
  const t = useTranslations("Playground");
  const locale = useLocale();
  return (
    <main className="flex flex-col gap-5">
      <header>
        <h1 className="text-2xl font-medium">{t("title")}</h1>
        <p className="mt-1 text-sm text-muted-foreground">{t("intro")}</p>
      </header>
      <div className="flex flex-wrap items-center gap-4 rounded-xl bg-warning-soft px-4 py-3 text-sm text-warning">
        <p className="min-w-0 flex-1 basis-60">{t("neverPublished")}</p>
        <a
          href={getPathname({ href: detailsPath(businessId), locale })}
          className={cn(buttonVariants({ variant: "secondary" }))}
        >
          {t("neverPublishedLink")}
        </a>
      </div>
    </main>
  );
}
