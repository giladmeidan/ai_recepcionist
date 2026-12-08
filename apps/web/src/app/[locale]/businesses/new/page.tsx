import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { useId } from "react";
import { hasLocale, useTranslations } from "next-intl";
import { getTranslations } from "next-intl/server";
import { Alert, buttonVariants, Card, cn, PageHeader } from "@aibos/ui";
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
// page's error state: the title, then the danger alert whose message is the live region, with a plain link that
// reloads this page (a full request, so every check runs again). Sign-out is the header's (T075 D4). No form: there
// is no session to create for.
function CreateBusinessUnavailable({ locale }: { locale: AppLocale }) {
  const t = useTranslations("CreateBusiness");
  const businesses = useTranslations("Businesses");
  // Not `errorUnavailable`, which says "your details are still here": nothing has been typed yet.
  const loadError = t("loadError");
  return (
    <main>
      <AllBusinessesLink />
      <PageHeader title={t("title")} />
      <Alert
        tone="danger"
        className="mt-6"
        actions={
          <a
            href={getPathname({ href: PATH, locale })}
            className={cn(buttonVariants({ variant: "secondary" }))}
          >
            {businesses("retry")}
          </a>
        }
      >
        <p role="alert">{loadError}</p>
      </Alert>
    </main>
  );
}

// What happens after the form, in the order the owner meets it (the design's onboarding panel). Each step's icon
// is the design's 16 px stroke; the text says it all, so the icons are hidden.
const NEXT_STEPS = [
  { key: "interview", icon: <path d="M3 3h10v7H7l-3 3v-3H3z" /> },
  {
    key: "sources",
    icon: <path d="M4 1.5h5.5L12.5 4.5v10h-8.5zM9.5 1.5v3h3M6.5 8h4M6.5 10.5h4" />,
  },
  { key: "publish", icon: <path d="M3.5 8.5l3 3 6-7" /> },
  { key: "try", icon: <path d="M6 2h4M7 2v4l-4 7a1 1 0 0 0 1 1.5h8a1 1 0 0 0 1-1.5l-4-7V2" /> },
] as const;

function WhatHappensNext() {
  const t = useTranslations("CreateBusiness");
  const id = useId();
  return (
    <aside aria-labelledby={id}>
      <Card>
        <h2 id={id} className="text-h3">
          {t("nextTitle")}
        </h2>
        <ol className="mt-4 flex flex-col gap-4">
          {NEXT_STEPS.map((step) => (
            <li key={step.key} className="flex items-start gap-3">
              <span
                aria-hidden="true"
                className="flex size-9 shrink-0 items-center justify-center rounded-tile bg-accent text-brand"
              >
                <svg
                  viewBox="0 0 16 16"
                  strokeWidth="1.5"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  className="size-4 fill-none stroke-current"
                >
                  {step.icon}
                </svg>
              </span>
              <span className="flex min-w-0 flex-col gap-0.5">
                <span className="text-sm font-medium">{t(`next.${step.key}.title`)}</span>
                <span className="text-small text-muted-foreground">
                  {t(`next.${step.key}.text`)}
                </span>
              </span>
            </li>
          ))}
        </ol>
        <p className="mt-5 border-t pt-4 text-small text-muted-foreground">{t("nextNote")}</p>
      </Card>
    </aside>
  );
}

// T218: the design's onboarding layout: the page header, the form on a card and, beside it from `lg` (under it on
// a phone), what happens next. The column is the header frame's (768 px), so the panel is narrow beside the form.
function CreateBusinessPage({ locale }: { locale: AppLocale }) {
  const t = useTranslations("CreateBusiness");
  const formTitle = useId();
  return (
    <main>
      <AllBusinessesLink />
      <PageHeader title={t("title")} description={t("lead")} />
      <div className="mt-8 grid gap-5 lg:grid-cols-[minmax(0,1fr)_15rem] lg:items-start">
        <section aria-labelledby={formTitle}>
          <Card className="sm:p-8">
            <h2 id={formTitle} className="text-h3">
              {t("formTitle")}
            </h2>
            <p className="mt-1 mb-6 text-sm text-muted-foreground">{t("formLead")}</p>
            {/* The zone list is computed here, on the server, and passed down: the browser's own list
                can differ, and the action checks against this one. */}
            <CreateBusinessForm locale={locale} timeZones={timeZoneOptions()} />
          </Card>
        </section>
        <WhatHappensNext />
      </div>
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
        <HeaderFrame account="link">
          <CreateBusinessUnavailable locale={locale} />
        </HeaderFrame>
      );
    }
    throw error;
  }
  return (
    <HeaderFrame account="link">
      <CreateBusinessPage locale={locale} />
    </HeaderFrame>
  );
}
