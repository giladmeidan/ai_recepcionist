import { useTranslations } from "next-intl";
import { Alert, Badge, buttonVariants, Card, cn, EmptyState, PageHeader } from "@aibos/ui";
import type { BusinessView } from "../api/businesses";
import { ROLE_LABEL_KEY } from "../business/labels";
import { getPathname, Link } from "../i18n/navigation";
import type { AppLocale } from "../i18n/locale";

// The way to the create page: the primary button, a link (a page, not an action).
function CreateBusinessLink() {
  const t = useTranslations("Businesses");
  return (
    <Link href="/businesses/new" className={buttonVariants()}>
      {t("createCta")}
    </Link>
  );
}

// The first letter of the name, for the tile (as the sidebar's). `Array.from` so a letter outside the BMP stays
// whole.
function initial(name: string): string {
  return (Array.from(name.trim())[0] ?? "").toUpperCase();
}

// A row's tile: the sidebar's navy tile with the business's first letter. Decorative: the name is beside it.
const TILE =
  "flex size-9 shrink-0 items-center justify-center rounded-lg bg-primary text-sm font-semibold text-primary-foreground";

// What the businesses page shows, for the answer of `GET /v1/businesses`. Business names are free
// text that may be Hebrew or Latin, so each sits in `<bdi>` and cannot reorder the text around it;
// it wraps (`wrap-anywhere` on its block) so a 120-character name never widens the page. The category and the role
// are labels from the catalogue, never the raw codes.
//
// T218: one card holds the list, one row per business with a hairline between rows (design system 14); each row is
// one link: the tile, the name over the category, the role as a neutral badge and a chevron that mirrors in RTL.
// The call to action is the page header's when there are businesses (it wraps under the title on a phone); with
// none, the empty state holds it instead, so the page has it once.
export function BusinessesList({ businesses }: { businesses: BusinessView[] }) {
  const t = useTranslations("Businesses");
  const categories = useTranslations("Categories");

  if (businesses.length === 0) {
    return (
      <main>
        <PageHeader title={t("title")} description={t("lead")} />
        <Card className="mt-8 p-0">
          <EmptyState
            icon={<StoreIcon />}
            title={t("emptyTitle")}
            description={t("empty")}
            action={<CreateBusinessLink />}
          />
        </Card>
      </main>
    );
  }

  return (
    <main>
      <PageHeader title={t("title")} description={t("lead")} actions={<CreateBusinessLink />} />
      <Card className="mt-8 p-0">
        <ul className="flex flex-col">
          {businesses.map((business) => (
            <li key={business.id} className="group min-w-0 border-t first:border-t-0">
              <Link
                href={`/businesses/${business.id}`}
                className="flex min-h-16 items-center gap-3 px-4 py-3 transition-[background-color] group-first:rounded-t-xl group-last:rounded-b-xl hover:bg-secondary sm:gap-4 sm:px-5"
              >
                <span aria-hidden="true" className={TILE}>
                  {initial(business.name)}
                </span>
                <span className="min-w-0 flex-1">
                  {/* The block inherits the page's direction, so a Latin name in Hebrew aligns to the
                      start like the category line below it; the `<bdi>` inside only isolates the
                      name's own text and stays inline. */}
                  <span className="block text-sm font-medium text-foreground wrap-anywhere">
                    <bdi>{business.name}</bdi>
                  </span>
                  <span className="block text-small text-muted-foreground">
                    {categories(business.category)}
                  </span>
                </span>
                <Badge tone="neutral">{t(ROLE_LABEL_KEY[business.role])}</Badge>
                <svg
                  aria-hidden="true"
                  viewBox="0 0 16 16"
                  strokeWidth="1.5"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  className="size-4 shrink-0 fill-none stroke-muted-foreground rtl:-scale-x-100"
                >
                  <path d="M6 3l5 5-5 5" />
                </svg>
              </Link>
            </li>
          ))}
        </ul>
      </Card>
    </main>
  );
}

// A shop front: the empty list's icon. Decorative.
function StoreIcon() {
  return (
    <svg
      viewBox="0 0 16 16"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      className="fill-none stroke-current"
    >
      <path d="M2.5 6.5V13.5h11V6.5M1.5 6.5l1.5-4h10l1.5 4zM6.5 13.5v-4h3v4" />
    </svg>
  );
}

// The businesses page could not get its data (the API or Auth is down, or its answer was not
// usable). The link reloads the page: a plain anchor, so it is a full request that runs the checks
// again. The live region is the message inside the danger alert, not `main`, so the page keeps its landmark.
// Sign-out stays available: when the API keeps failing, a signed-in owner can still leave, through the frame's
// button (`businesses/(list)/layout.tsx`), not one of this state's own (T075 D4).
export function BusinessesLoadError({ locale }: { locale: AppLocale }) {
  const t = useTranslations("Businesses");
  return (
    <main>
      <PageHeader title={t("title")} />
      <Alert
        tone="danger"
        className="mt-6"
        actions={
          <a
            href={getPathname({ href: "/businesses", locale })}
            className={cn(buttonVariants({ variant: "secondary" }))}
          >
            {t("retry")}
          </a>
        }
      >
        <p role="alert">{t("loadError")}</p>
      </Alert>
    </main>
  );
}
