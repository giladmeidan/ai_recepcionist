import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import { DEFAULT_NEXT_PATH } from "../../../auth/next-path";
import { AuthCard } from "../../../components/auth-card";
import { AuthHeading } from "../../../components/auth-heading";
import { AuthLink } from "../../../components/auth-link";
import { ForgotPasswordForm } from "../../../components/forgot-password-form";
import { routing } from "../../../i18n/routing";

type Props = {
  params: Promise<{ locale: string }>;
  searchParams: Promise<{ error?: string | string[] }>;
};

export async function generateMetadata({ params }: Pick<Props, "params">): Promise<Metadata> {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) return {};
  const t = await getTranslations({ locale, namespace: "ForgotPassword" });
  return { title: t("pageTitle") };
}

// There is no `next` in this flow: the page reads one thing from the query, `error`, and no link or
// field carries a `next`. The end of the flow is the fixed businesses page. `?error=link` and
// `?error=unavailable` are what the recovery callback (and the reset page, for a session that is no
// longer usable) answer with; the form shows the matching notice until the first answer (T092 D9).
// Any other value, or a repeated parameter, shows nothing.
export default async function ForgotPasswordPage({ params, searchParams }: Props) {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) notFound();
  const { error } = await searchParams;
  const notice = error === "link" || error === "unavailable" ? error : null;
  const t = await getTranslations({ locale, namespace: "ForgotPassword" });

  return (
    <main>
      <AuthCard>
        <AuthHeading title={t("title")} description={t("intro")} />
        <ForgotPasswordForm locale={locale} notice={notice} />
        <p className="mt-8 border-t border-border pt-6 text-small text-muted-foreground">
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
