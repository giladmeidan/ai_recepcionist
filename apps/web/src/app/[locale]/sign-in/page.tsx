import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import { safeNextPath } from "../../../auth/next-path";
import { AuthCard } from "../../../components/auth-card";
import { AuthLink } from "../../../components/auth-link";
import { SignInForm } from "../../../components/sign-in-form";
import { routing } from "../../../i18n/routing";

type Props = {
  params: Promise<{ locale: string }>;
  searchParams: Promise<{ next?: string | string[] }>;
};

export async function generateMetadata({ params }: Pick<Props, "params">): Promise<Metadata> {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) return {};
  const t = await getTranslations({ locale, namespace: "SignIn" });
  return { title: t("pageTitle") };
}

// A signed-in user who opens this page sees the form too: signing in again replaces the session.
// (Redirecting them away could loop with an account page that the API refuses.)
export default async function SignInPage({ params, searchParams }: Props) {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) notFound();
  const { next: rawNext } = await searchParams;
  const next = safeNextPath(rawNext);
  const t = await getTranslations({ locale, namespace: "SignIn" });

  return (
    <main>
      <AuthCard>
        <h1 className="text-2xl font-medium">{t("title")}</h1>
        <SignInForm locale={locale} next={next} />
        <p className="mt-6 text-small text-muted-foreground">
          {t.rich("noAccount", {
            link: (chunks) => (
              <AuthLink to="/sign-up" next={next}>
                {chunks}
              </AuthLink>
            ),
          })}
        </p>
      </AuthCard>
    </main>
  );
}
