import { useTranslations } from "next-intl";
import { buttonVariants, Card, cn } from "@aibos/ui";
import type { BusinessView } from "../api/businesses";
import { ROLE_LABEL_KEY } from "../business/labels";
import { getPathname, Link } from "../i18n/navigation";
import type { AppLocale } from "../i18n/locale";
import { SignOutButton } from "./sign-out-button";

// The way to the create page: the primary button, a link (a page, not an action).
function CreateBusinessLink() {
  const t = useTranslations("Businesses");
  return (
    <Link href="/businesses/new" className={buttonVariants()}>
      {t("createCta")}
    </Link>
  );
}

// What the businesses page shows, for the answer of `GET /v1/businesses`. Business names are free
// text that may be Hebrew or Latin, so each sits in `<bdi>` and cannot reorder the text around it;
// it wraps (`wrap-anywhere` on its block) so a 120-character name never widens the page. The category and the role
// are labels from the catalogue, never the raw codes.
export function BusinessesList({ businesses }: { businesses: BusinessView[] }) {
  const t = useTranslations("Businesses");
  const categories = useTranslations("Categories");

  // The call to action is in the page header, at its end, when there are businesses (it wraps under
  // the title on a phone). With none, the empty text tells the owner to create the first one, and the
  // button sits under that text instead.
  if (businesses.length === 0) {
    return (
      <main>
        <h1 className="text-2xl font-medium">{t("title")}</h1>
        <p className="mt-2 text-muted-foreground">{t("empty")}</p>
        <div className="mt-6">
          <CreateBusinessLink />
        </div>
      </main>
    );
  }

  return (
    <main>
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-3">
        <h1 className="text-2xl font-medium">{t("title")}</h1>
        <CreateBusinessLink />
      </div>
      <ul className="mt-6 flex flex-col gap-5">
        {businesses.map((business) => (
          <li key={business.id} className="min-w-0">
            <Link href={`/businesses/${business.id}`} className="block rounded-xl">
              <Card className="transition-[background-color] hover:bg-secondary">
                {/* The block inherits the page's direction, so a Latin name in Hebrew aligns to the
                      start like the category line below it; the `<bdi>` inside only isolates the
                      name's own text and stays inline. */}
                <span className="block text-base font-medium wrap-anywhere">
                  <bdi>{business.name}</bdi>
                </span>
                <span className="mt-1 flex flex-wrap gap-x-2 text-small text-muted-foreground">
                  <span>{categories(business.category)}</span>
                  <span aria-hidden="true">·</span>
                  <span>{t(ROLE_LABEL_KEY[business.role])}</span>
                </span>
              </Card>
            </Link>
          </li>
        ))}
      </ul>
    </main>
  );
}

// The businesses page could not get its data (the API or Auth is down, or its answer was not
// usable). The link reloads the page: a plain anchor, so it is a full request that runs the checks
// again. The alert is on the message, not on `main`, so the page keeps its landmark. Sign-out stays
// available: when the API keeps failing, a signed-in owner can still leave.
export function BusinessesLoadError({ locale }: { locale: AppLocale }) {
  const t = useTranslations("Businesses");
  return (
    <main>
      <h1 className="text-2xl font-medium">{t("title")}</h1>
      <p role="alert" className="mt-2 text-muted-foreground">
        {t("loadError")}
      </p>
      <div className="mt-6 flex flex-wrap gap-3">
        <a
          href={getPathname({ href: "/businesses", locale })}
          className={cn(buttonVariants({ variant: "secondary" }))}
        >
          {t("retry")}
        </a>
        <SignOutButton locale={locale} />
      </div>
    </main>
  );
}
