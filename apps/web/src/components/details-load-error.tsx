import { useTranslations } from "next-intl";
import { buttonVariants, cn } from "@aibos/ui";
import { getPathname } from "../i18n/navigation";
import type { AppLocale } from "../i18n/locale";

// A details page whose data could not be read, inside the business's own frame (the business itself was
// read, so there is a sidebar). `title` is the page's own, and the link is to the page itself: a plain
// anchor, so every check runs again. `text` is what could not be read, when it is not the business's details.
export function DetailsLoadError({
  locale,
  title,
  path,
  text,
}: {
  locale: AppLocale;
  title: string;
  path: string;
  text?: string;
}) {
  const t = useTranslations("Dashboard");
  const businesses = useTranslations("Businesses");
  return (
    <main>
      <h1 className="text-2xl font-medium">{title}</h1>
      <p role="alert" className="mt-2 text-muted-foreground">
        {text ?? t("loadError")}
      </p>
      <div className="mt-6">
        <a
          href={getPathname({ href: path, locale })}
          className={cn(buttonVariants({ variant: "secondary" }))}
        >
          {businesses("retry")}
        </a>
      </div>
    </main>
  );
}
