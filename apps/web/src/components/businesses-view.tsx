import { useTranslations } from "next-intl";
import { buttonVariants, Card, cn } from "@aibos/ui";
import type { BusinessView } from "../api/businesses";
import { ROLE_LABEL_KEY } from "../business/labels";
import { getPathname, Link } from "../i18n/navigation";
import type { AppLocale } from "../i18n/locale";
import { APP_PRIMARY_CLASS } from "./app-button";
import { CategoryIcon, ChevronEndIcon, PlusIcon } from "./business-icons";

// The page's title, larger than the other pages' (the owner's businesses design, 2026-12).
const TITLE_CLASS = "text-2xl font-medium tracking-tight sm:text-3xl";

// The create button: the kit's primary button in the app look's deep emerald (`app-button.ts`).
export const CREATE_CLASS = cn(buttonVariants(), APP_PRIMARY_CLASS, "px-5 text-base");

// The way to the create page: the primary button, a link (a page, not an action).
function CreateBusinessLink() {
  const t = useTranslations("Businesses");
  return (
    <Link href="/businesses/new" className={CREATE_CLASS}>
      <PlusIcon className="size-5" />
      <span>{t("createCta")}</span>
    </Link>
  );
}

// What the businesses page shows, for the answer of `GET /v1/businesses`. Business names are free
// text that may be Hebrew or Latin, so each sits in `<bdi>` and cannot reorder the text around it;
// it wraps (`wrap-anywhere` on its block) so a 120-character name never widens the page. The category and the role
// are labels from the catalogue, never the raw codes. Each row is the kit's `Card`: the category's
// icon in an emerald tile at the start, the name over its category and role, and a chevron at the end
// that points the way the page reads (mirrored in Hebrew).
export function BusinessesList({ businesses }: { businesses: BusinessView[] }) {
  const t = useTranslations("Businesses");
  const categories = useTranslations("Categories");

  // The call to action is in the page header, at its end, when there are businesses (it wraps under
  // the title on a phone). With none, the empty text tells the owner to create the first one, and the
  // button sits under that text instead.
  if (businesses.length === 0) {
    return (
      <main>
        <h1 className={TITLE_CLASS}>{t("title")}</h1>
        <p className="mt-3 max-w-xl text-muted-foreground">{t("empty")}</p>
        <div className="mt-8">
          <CreateBusinessLink />
        </div>
      </main>
    );
  }

  return (
    <main>
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-4">
        <h1 className={TITLE_CLASS}>{t("title")}</h1>
        <CreateBusinessLink />
      </div>
      <ul className="mt-8 flex flex-col gap-3 sm:gap-4">
        {businesses.map((business) => (
          <li key={business.id} className="min-w-0">
            <Link href={`/businesses/${business.id}`} className="group block rounded-2xl">
              <Card
                className={cn(
                  "flex items-center gap-4 rounded-2xl bg-card/70 p-4 shadow-lg shadow-black/20 backdrop-blur-sm sm:gap-5 sm:px-6 sm:py-5",
                  "transition-[background-color,border-color,box-shadow,translate,scale] duration-200",
                  "group-hover:-translate-y-px group-hover:border-accent-border/60 group-hover:bg-card group-hover:shadow-xl group-hover:shadow-primary/5",
                  "group-active:translate-y-0 group-active:scale-[0.995] group-active:bg-secondary motion-reduce:transition-none motion-reduce:group-hover:translate-y-0",
                )}
              >
                <span
                  aria-hidden="true"
                  className="flex size-12 shrink-0 items-center justify-center rounded-xl border border-accent-border/30 bg-accent/70 text-accent-foreground transition-[border-color] group-hover:border-accent-border/60 sm:size-14"
                >
                  <CategoryIcon category={business.category} className="size-6 sm:size-7" />
                </span>
                <span className="min-w-0 flex-1">
                  {/* The block inherits the page's direction, so a Latin name in Hebrew aligns to the
                      start like the category line below it; the `<bdi>` inside only isolates the
                      name's own text and stays inline. */}
                  <span className="block text-base font-medium wrap-anywhere text-foreground sm:text-lg">
                    <bdi>{business.name}</bdi>
                  </span>
                  <span className="mt-1 flex flex-wrap gap-x-2 text-small text-muted-foreground">
                    <span>{categories(business.category)}</span>
                    <span aria-hidden="true">·</span>
                    <span>{t(ROLE_LABEL_KEY[business.role])}</span>
                  </span>
                </span>
                <ChevronEndIcon className="size-5 text-muted-foreground transition-[color,translate] group-hover:translate-x-0.5 group-hover:text-primary rtl:-scale-x-100 rtl:group-hover:-translate-x-0.5 motion-reduce:transition-none" />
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
// available: when the API keeps failing, a signed-in owner can still leave, through the frame's
// button (`businesses/(list)/layout.tsx`), not one of this state's own (T075 D4).
export function BusinessesLoadError({ locale }: { locale: AppLocale }) {
  const t = useTranslations("Businesses");
  return (
    <main>
      <h1 className={TITLE_CLASS}>{t("title")}</h1>
      <p role="alert" className="mt-3 text-muted-foreground">
        {t("loadError")}
      </p>
      <div className="mt-6">
        <a
          href={getPathname({ href: "/businesses", locale })}
          className={cn(buttonVariants({ variant: "secondary" }))}
        >
          {t("retry")}
        </a>
      </div>
    </main>
  );
}
