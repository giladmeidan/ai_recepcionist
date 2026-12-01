import { notFound } from "next/navigation";
import { hasLocale } from "next-intl";
import { BusinessLoadError } from "../../../../components/business-dashboard";
import { loadBusiness } from "../../../../business/load";
import { parseBusinessId } from "../../../../business/id";
import { routing } from "../../../../i18n/routing";

// The decision that gives a real 404 (or a real 307 to sign-in) for a business, made in a layout
// because a layout runs before any loading boundary below it. No `loading.tsx` may exist above this
// segment (`route-boundaries.test.ts`): a loading boundary starts the response before `notFound()`
// runs, so every not-found would answer 200. For that reason the dashboard also has no streamed
// loading screen of its own.
//
// In order: the id is checked as a UUID first, so a malformed id reaches neither the session check
// nor the API and the answer reveals nothing about any business; then the session; then the API.
// "Not yours" and "does not exist" are the same 404 page. The page reads the same data through
// `loadBusiness` (cached for the request: one API call).
export default async function BusinessLayout({
  children,
  params,
}: {
  children: React.ReactNode;
  params: Promise<{ locale: string; id: string }>;
}) {
  const { locale, id: rawId } = await params;
  if (!hasLocale(routing.locales, locale)) notFound();
  const id = parseBusinessId(rawId);
  if (id === null) notFound();

  const result = await loadBusiness(locale, id);
  if (result.status === "error") return <BusinessLoadError locale={locale} id={id} />;
  return children;
}
