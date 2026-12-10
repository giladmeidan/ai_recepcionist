import { useLocale, useTranslations } from "next-intl";
import { buttonVariants, Card, cn, EmptyState } from "@aibos/ui";
import { publishPath } from "../business/sections";
import { getPathname } from "../i18n/navigation";
import { ChatIcon } from "./chat-parts";

// Nothing is published, so there is nothing for a receptionist to answer from. The page says so, as an empty state,
// and links to the publish screen (T307).
export function PlaygroundNeverPublished({ businessId }: { businessId: string }) {
  const t = useTranslations("Playground");
  const locale = useLocale();
  return (
    <main className="flex flex-col gap-5">
      <header>
        <h1 className="text-h1">{t("title")}</h1>
        <p className="mt-1.5 max-w-prose text-muted-foreground">{t("intro")}</p>
      </header>
      <Card className="p-0">
        <EmptyState
          icon={<ChatIcon />}
          title={t("neverPublished")}
          titleAs="p"
          action={
            <a
              href={getPathname({ href: publishPath(businessId), locale })}
              className={cn(buttonVariants())}
            >
              {t("neverPublishedLink")}
            </a>
          }
        />
      </Card>
    </main>
  );
}
