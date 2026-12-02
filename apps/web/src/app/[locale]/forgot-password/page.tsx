import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import { DEFAULT_NEXT_PATH } from "../../../auth/next-path";
import { AuthCard } from "../../../components/auth-card";
import { AuthLink } from "../../../components/auth-link";
import { ForgotPasswordForm } from "../../../components/forgot-password-form";
import { routing } from "../../../i18n/routing";

type Props = { params: Promise<{ locale: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) return {};
  const t = await getTranslations({ locale, namespace: "ForgotPassword" });
  return { title: t("pageTitle") };
}

// There is no `next` in this flow: the page does not read the query, and no link or field carries
// one. The end of the flow is the fixed businesses page.
export default async function ForgotPasswordPage({ params }: Props) {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) notFound();
  const t = await getTranslations({ locale, namespace: "ForgotPassword" });

  return (
    <main>
      <AuthCard>
        <h1 className="text-2xl font-medium">{t("title")}</h1>
        <p className="mt-3 text-small text-muted-foreground">{t("intro")}</p>
        <ForgotPasswordForm locale={locale} />
        <p className="mt-6 text-small text-muted-foreground">
          {t.rich("backToSignIn", {
            link: (chunks) => (
              <AuthLink to="/sign-in" next={DEFAULT_NEXT_PATH}>
                {chunks}
              </AuthLink>
            ),
          })}
        </p>
      </AuthCard>
    </main>
  );
}
