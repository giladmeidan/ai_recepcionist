import { notFound } from "next/navigation";
import { hasLocale } from "next-intl";
import { AuthUnavailableError, requireUser } from "../../../auth/session";
import { AccountLoadError } from "../../../components/account-view";
import { HeaderFrame } from "../../../components/header-frame";
import { routing } from "../../../i18n/routing";

// The session check for everything under `/account`, before the page's loading state starts to
// stream. A redirect thrown inside the page arrives after `loading.tsx` has been sent, as a 200
// with a meta refresh; thrown here it is a real 307. The page checks again (it needs the token,
// and a layout does not re-render on a client-side navigation), so this is a second check of the
// same request: `requireUser` is cached for the request. The frame carries the link to the account
// (the current page) and sign-out for every state of the page, Auth-down included (T075).
export default async function AccountLayout({
  children,
  params,
}: {
  children: React.ReactNode;
  params: Promise<{ locale: string }>;
}) {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) notFound();

  try {
    await requireUser(locale, "/account");
  } catch (error) {
    if (error instanceof AuthUnavailableError) {
      return (
        <HeaderFrame account="current" look="app">
          <AccountLoadError locale={locale} />
        </HeaderFrame>
      );
    }
    throw error;
  }
  return (
    <HeaderFrame account="current" look="app">
      {children}
    </HeaderFrame>
  );
}
