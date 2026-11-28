import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import { fetchMe } from "../../../api/me";
import { AuthUnavailableError, redirectToSignIn, requireUser } from "../../../auth/session";
import { AccountDetails, AccountLoadError } from "../../../components/account-view";
import { routing } from "../../../i18n/routing";

type Props = { params: Promise<{ locale: string }> };

// Always the path of this page, never taken from the request: it becomes `next` on the sign-in page.
const PATH = "/account";

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) return {};
  const t = await getTranslations({ locale, namespace: "Account" });
  return { title: t("pageTitle") };
}

// Who the API says the signed-in user is. The session is checked here, on the server, by
// `requireUser`: the proxy refreshes the session but never decides. Reading the cookie makes the
// page dynamic (uncached), so one user's page is never served to another.
export default async function AccountPage({ params }: Props) {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) notFound();

  let accessToken: string;
  try {
    ({ accessToken } = await requireUser(locale, PATH));
  } catch (error) {
    // Auth is down: say so. A redirect here would look like a sign-out.
    if (error instanceof AuthUnavailableError) return <AccountLoadError locale={locale} />;
    throw error;
  }

  const result = await fetchMe(accessToken);
  if (result.status === "unauthenticated") return redirectToSignIn(locale, PATH);
  if (result.status === "error") return <AccountLoadError locale={locale} />;
  return <AccountDetails locale={locale} me={result.me} />;
}
