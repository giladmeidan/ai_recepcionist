import { notFound } from "next/navigation";
import { hasLocale } from "next-intl";
import { AuthUnavailableError, currentSession } from "../../../auth/session";
import { AuthFrame } from "../../../components/auth-frame";
import { redirect } from "../../../i18n/navigation";
import { routing } from "../../../i18n/routing";

// T228: `/` and `/en` are for a visitor, so a signed-in person goes to their businesses. The check is here,
// above `loading.tsx`, so the redirect is a real 307 (thrown inside the page it would arrive after a 200).
// Reading the session makes both pages rendered per request, never stored by a shared cache.
//
// It protects nothing: `/businesses` checks the session for itself. So when the session cannot be checked
// the welcome page is shown. Only that error is caught: the redirect, and Next's "this page is dynamic"
// signal, are thrown errors too.
export default async function HomeLayout({
  children,
  params,
}: {
  children: React.ReactNode;
  params: Promise<{ locale: string }>;
}) {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) notFound();

  let signedIn = false;
  try {
    signedIn = (await currentSession()) !== null;
  } catch (error) {
    if (!(error instanceof AuthUnavailableError)) throw error;
  }
  if (signedIn) redirect({ href: "/businesses", locale });
  return <AuthFrame>{children}</AuthFrame>;
}
