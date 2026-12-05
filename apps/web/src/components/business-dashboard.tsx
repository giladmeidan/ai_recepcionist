import { useLocale, useTranslations } from "next-intl";
import { buttonVariants, Card } from "@aibos/ui";
import type { BusinessView } from "../api/businesses";
import { canEdit, ROLE_LABEL_KEY } from "../business/labels";
import { getPathname } from "../i18n/navigation";
import { setupPath } from "../setup/paths";
import { setupCard, type OnboardingState } from "../setup/view";

// What the dashboard shows, for the answer of `GET /v1/businesses/{id}`: only what the API holds
// about a business (the design's KPIs and charts come with later phases). The name is user content,
// rendered as text inside `<bdi>`; the time zone is a Latin name inside a page that may be
// right-to-left, so it has its own left-to-right isolate.
//
// Until the setup is READY the dashboard links to the setup agent (T203, owner decision 5), and at READY to its publish
// while no version was ever published; only for someone who may answer (`setupCard`). `setup` is the session's
// state, or null when it could not be read (then no card: the sidebar has it); `published` is null when not known.
export function BusinessDashboard({
  business,
  setup = null,
  published = null,
}: {
  business: BusinessView;
  setup?: OnboardingState | null;
  published?: boolean | null;
}) {
  const t = useTranslations("Dashboard");
  const locale = useLocale();
  const roles = useTranslations("Businesses");
  const categories = useTranslations("Categories");
  const card = setup === null ? null : setupCard(setup, published, canEdit(business.role));
  const words = {
    start: { title: "setupTitle", text: "setupText", link: "setupStart" },
    continue: { title: "setupTitle", text: "setupText", link: "setupLink" },
    publish: { title: "publishTitle", text: "publishText", link: "publishLink" },
  } as const;

  return (
    <main>
      <h1 className="text-2xl font-medium wrap-anywhere">
        {t.rich("title", { name: () => <bdi>{business.name}</bdi> })}
      </h1>
      {card !== null && (
        <Card className="mt-6 flex flex-wrap items-center justify-between gap-3">
          <div className="min-w-0">
            <h2 className="text-[15px] font-medium">{t(words[card].title)}</h2>
            <p className="text-small text-muted-foreground">{t(words[card].text)}</p>
          </div>
          <a
            href={getPathname({ href: setupPath(business.id), locale })}
            className={buttonVariants({ variant: "default" })}
          >
            {t(words[card].link)}
          </a>
        </Card>
      )}
      <Card className="mt-6">
        <dl className="grid gap-4">
          <div className="grid gap-1 sm:grid-cols-[9rem_1fr] sm:gap-x-8">
            <dt className="text-muted-foreground">{t("timeZone")}</dt>
            <dd>
              <bdi dir="ltr">{business.time_zone}</bdi>
            </dd>
          </div>
          <div className="grid gap-1 sm:grid-cols-[9rem_1fr] sm:gap-x-8">
            <dt className="text-muted-foreground">{t("category")}</dt>
            <dd>{categories(business.category)}</dd>
          </div>
          <div className="grid gap-1 sm:grid-cols-[9rem_1fr] sm:gap-x-8">
            <dt className="text-muted-foreground">{t("role")}</dt>
            <dd>{roles(ROLE_LABEL_KEY[business.role])}</dd>
          </div>
        </dl>
      </Card>
    </main>
  );
}
