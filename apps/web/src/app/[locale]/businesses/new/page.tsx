import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { hasLocale, useTranslations } from "next-intl";
import { getTranslations } from "next-intl/server";
import { buttonVariants, Card, cn } from "@aibos/ui";
import { AuthUnavailableError, requireUser } from "../../../../auth/session";
import { timeZoneOptions } from "../../../../business/rules";
import { AllBusinessesLink } from "../../../../components/all-businesses-link";
import { CreateBusinessForm } from "../../../../components/create-business-form";
import { HeaderFrame } from "../../../../components/header-frame";
import { getPathname } from "../../../../i18n/navigation";
import type { AppLocale } from "../../../../i18n/locale";
import { routing } from "../../../../i18n/routing";

type Props = { params: Promise<{ locale: string }> };

// Always the path of this page, never taken from the request: it becomes `next` on the sign-in page.
const PATH = "/businesses/new";

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) return {};
  const t = await getTranslations({ locale, namespace: "CreateBusiness" });
  return { title: t("pageTitle") };
}

// The page could not check the session because Auth is down. The same shape as the businesses
// page's error state: the title, a line that is an alert and a plain link that reloads this page (a
// full request, so every check runs again). Sign-out is the header's (T075 D4). No form: there is no
// session to create for.
function CreateBusinessUnavailable({ locale }: { locale: AppLocale }) {
  const t = useTranslations("CreateBusiness");
  const businesses = useTranslations("Businesses");
  // Not `errorUnavailable`, which says "your details are still here": nothing has been typed yet.
  const loadError = t("loadError");
  return (
    <main className="mx-auto w-full max-w-xl">
      <AllBusinessesLink />
      <h1 className="text-2xl font-medium">{t("title")}</h1>
      <p role="alert" className="mt-2 text-muted-foreground">
        {loadError}
      </p>
      <div className="mt-6">
        <a
          href={getPathname({ href: PATH, locale })}
          className={cn(buttonVariants({ variant: "secondary" }))}
        >
          {businesses("retry")}
        </a>
      </div>
    </main>
  );
}

function CreateBusinessPage({ locale }: { locale: AppLocale }) {
  const t = useTranslations("CreateBusiness");
  return (
    <main className="mx-auto w-full max-w-xl">
      <AllBusinessesLink />
      <h1 className="text-2xl font-medium">{t("title")}</h1>
      <Card className="mt-6 sm:p-8">
        {/* The zone list is computed here, on the server, and passed down: the browser's own list
            can differ, and the action checks against this one. */}
        <CreateBusinessForm locale={locale} timeZones={timeZoneOptions()} />
      </Card>
    </main>
  );
}

// The create-business form for a signed-in user. It sits beside `(list)/` and `[id]/`, not in
// `(list)`, so the list's session layout and `loading.tsx` do not wrap it; it has no loading boundary
// of its own, so the redirect `requireUser` throws is a real 307. Reading the cookie makes the page
// dynamic. The web decides no access: the API creates the business under the user's own token.
//
// It has the header, not the sidebar (the design's onboarding screen has none, and there is no
// business yet to name), so the page has the link back to the list (T073 D1). The page wraps itself,
// because `route-boundaries.test.ts` allows no layout here, and passes `account="link"` on both of its
// branches: the header's account link and sign-out are the only way out of the Auth-down state.
export default async function NewBusinessPage({ params }: Props) {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) notFound();

  try {
    await requireUser(locale, PATH);
  } catch (error) {
    // Auth is down: say so. A redirect here would look like a sign-out.
    if (error instanceof AuthUnavailableError) {
      return (
        <HeaderFrame account="link" look="app">
          <CreateBusinessUnavailable locale={locale} />
        </HeaderFrame>
      );
    }
    throw error;
  }
  return (
    <HeaderFrame account="link" look="app">
      <CreateBusinessPage locale={locale} />
    </HeaderFrame>
  );
}
