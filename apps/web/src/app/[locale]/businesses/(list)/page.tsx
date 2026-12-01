import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import { listBusinesses } from "../../../../api/businesses";
import { AuthUnavailableError, redirectToSignIn, requireUser } from "../../../../auth/session";
import { BusinessesList, BusinessesLoadError } from "../../../../components/businesses-view";
import { routing } from "../../../../i18n/routing";

type Props = { params: Promise<{ locale: string }> };

// Always the path of this page, never taken from the request: it becomes `next` on the sign-in page.
const PATH = "/businesses";

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) return {};
  const t = await getTranslations({ locale, namespace: "Businesses" });
  return { title: t("pageTitle") };
}

// The businesses the API says the signed-in user belongs to. The session is checked on the server by
// `requireUser`; reading the cookie makes the page dynamic, so one user's list is never served to
// another. The web decides no access: it shows what the API answers for the user's own token.
export default async function BusinessesPage({ params }: Props) {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) notFound();

  let accessToken: string;
  try {
    ({ accessToken } = await requireUser(locale, PATH));
  } catch (error) {
    // Auth is down: say so. A redirect here would look like a sign-out.
    if (error instanceof AuthUnavailableError) return <BusinessesLoadError locale={locale} />;
    throw error;
  }

  const result = await listBusinesses(accessToken);
  if (result.status === "unauthenticated") return redirectToSignIn(locale, PATH);
  if (result.status === "error") return <BusinessesLoadError locale={locale} />;
  return <BusinessesList businesses={result.businesses} />;
}
