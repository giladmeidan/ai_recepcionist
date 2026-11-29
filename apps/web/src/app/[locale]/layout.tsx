import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { hasLocale, NextIntlClientProvider } from "next-intl";
import { getTranslations } from "next-intl/server";
import { AppShell } from "../../components/app-shell";
import { LocaleSwitch } from "../../components/locale-switch";
import { getDirection } from "../../i18n/direction";
import { routing } from "../../i18n/routing";
import { fontVariables } from "../fonts";
import "../globals.css";

type Props = {
  children: React.ReactNode;
  params: Promise<{ locale: string }>;
};

// Only the locales from generateStaticParams are valid first segments; any other (`/robots.txt`,
// which the proxy no longer hides) gets global-not-found on the server. In Next 16.4.6 this applies
// to the whole `[locale]` route tree (`next/dist/build/static-paths/app.js:708-711`): a child page
// with its own `generateStaticParams` will 404 params it did not generate, and its own
// `dynamicParams = true` cannot undo it. Not available with `cacheComponents`: turning that on
// brings the empty error shell back for those paths.
export const dynamicParams = false;

export function generateStaticParams() {
  return routing.locales.map((locale) => ({ locale }));
}

export async function generateMetadata({ params }: Pick<Props, "params">): Promise<Metadata> {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) return {};
  const t = await getTranslations({ locale, namespace: "Metadata" });
  return { title: t("title") };
}

export default async function LocaleLayout({ children, params }: Props) {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) notFound();
  const t = await getTranslations({ locale, namespace: "Header" });

  return (
    <html lang={locale} dir={getDirection(locale)} className={fontVariables}>
      <body className="flex min-h-dvh flex-col">
        <NextIntlClientProvider>
          <AppShell productName={t("productName")} headerEnd={<LocaleSwitch />}>
            {children}
          </AppShell>
        </NextIntlClientProvider>
      </body>
    </html>
  );
}
