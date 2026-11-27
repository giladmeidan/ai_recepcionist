import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { hasLocale, NextIntlClientProvider } from "next-intl";
import { getTranslations } from "next-intl/server";
import { LocaleSwitch } from "../../components/locale-switch";
import { getDirection } from "../../i18n/direction";
import { routing } from "../../i18n/routing";
import "../globals.css";

type Props = {
  children: React.ReactNode;
  params: Promise<{ locale: string }>;
};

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
    <html lang={locale} dir={getDirection(locale)}>
      <body className="flex min-h-dvh flex-col">
        <NextIntlClientProvider>
          <header className="flex items-center justify-between gap-4 border-b px-4 py-3 sm:px-6">
            <span className="text-base font-semibold">{t("productName")}</span>
            <LocaleSwitch />
          </header>
          {children}
        </NextIntlClientProvider>
      </body>
    </html>
  );
}
