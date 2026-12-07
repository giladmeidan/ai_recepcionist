import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import { safeNextPath } from "../../../auth/next-path";
import { AuthCard } from "../../../components/auth-card";
import { AuthHeading } from "../../../components/auth-heading";
import { AuthLink } from "../../../components/auth-link";
import { SignUpForm } from "../../../components/sign-in-form";
import { routing } from "../../../i18n/routing";

type Props = {
  params: Promise<{ locale: string }>;
  searchParams: Promise<{ next?: string | string[] }>;
};

export async function generateMetadata({ params }: Pick<Props, "params">): Promise<Metadata> {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) return {};
  const t = await getTranslations({ locale, namespace: "SignUp" });
  return { title: t("pageTitle") };
}

// A signed-in user who opens this page sees the form too: signing up replaces the session, as
// signing in does.
export default async function SignUpPage({ params, searchParams }: Props) {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) notFound();
  const { next: rawNext } = await searchParams;
  const next = safeNextPath(rawNext);
  const t = await getTranslations({ locale, namespace: "SignUp" });
  const look = await getTranslations({ locale, namespace: "AuthLook" });

  return (
    <main>
      <AuthCard>
        <AuthHeading title={t("title")} description={look("signUpIntro")} />
        <SignUpForm locale={locale} next={next} />
        <p className="mt-8 border-t border-border pt-6 text-small text-muted-foreground">
          {t.rich("haveAccount", {
            link: (chunks) => (
              <AuthLink to="/sign-in" next={next}>
                {chunks}
              </AuthLink>
            ),
          })}
        </p>
      </AuthCard>
    </main>
  );
}
