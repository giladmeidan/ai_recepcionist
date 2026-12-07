import { notFound } from "next/navigation";
import { hasLocale } from "next-intl";
import { AuthUnavailableError, requireUser } from "../../../../auth/session";
import { BusinessesLoadError } from "../../../../components/businesses-view";
import { HeaderFrame } from "../../../../components/header-frame";
import { routing } from "../../../../i18n/routing";

// The session check for the businesses page, before its loading state starts to stream (the same
// reason as `account/layout.tsx`: a redirect thrown inside the page arrives after `loading.tsx` as a
// 200 with a meta refresh; thrown here it is a real 307). The page checks again, because it needs
// the token; `requireUser` is cached for the request. This layout is in the `(list)` group, which
// holds only the list page, so the list's `loading.tsx` does not also wrap `businesses/[id]`.
export default async function BusinessesLayout({
  children,
  params,
}: {
  children: React.ReactNode;
  params: Promise<{ locale: string }>;
}) {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) notFound();

  try {
    await requireUser(locale, "/businesses");
  } catch (error) {
    if (error instanceof AuthUnavailableError) {
      return (
        <HeaderFrame account="link" look="app">
          <BusinessesLoadError locale={locale} />
        </HeaderFrame>
      );
    }
    throw error;
  }
  return (
    <HeaderFrame account="link" look="app">
      {children}
    </HeaderFrame>
  );
}
