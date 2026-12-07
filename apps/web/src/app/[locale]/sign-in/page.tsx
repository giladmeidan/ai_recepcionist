import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import { isGoogleEnabled } from "../../../auth/auth-settings";
import { DEFAULT_NEXT_PATH, safeNextPath } from "../../../auth/next-path";
import { AuthCard } from "../../../components/auth-card";
import { AuthLink } from "../../../components/auth-link";
import { AuthHeading } from "../../../components/auth-heading";
import { GoogleButton } from "../../../components/google-button";
import { GoogleNotice } from "../../../components/google-notice";
import { SignInWays } from "../../../components/sign-in-ways";
import { routing } from "../../../i18n/routing";

type Props = {
  params: Promise<{ locale: string }>;
  searchParams: Promise<{ next?: string | string[]; error?: string | string[] }>;
};

export async function generateMetadata({ params }: Pick<Props, "params">): Promise<Metadata> {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) return {};
  const t = await getTranslations({ locale, namespace: "SignIn" });
  return { title: t("pageTitle") };
}

// A signed-in user who opens this page sees the form too: signing in again replaces the session.
// (Redirecting them away could loop with an account page that the API refuses.)
//
// "Continue with Google" is shown above the two ways only when Auth says Google is on (T215,
// `isGoogleEnabled`). `?error=google` and `?error=unavailable` are what the Google callback answers
// with; the notice shows above the form until the first answer. Any other value, or a repeated
// parameter, shows nothing.
export default async function SignInPage({ params, searchParams }: Props) {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) notFound();
  const { next: rawNext, error } = await searchParams;
  const notice = error === "google" || error === "unavailable" ? error : null;
  const google = await isGoogleEnabled();
  const next = safeNextPath(rawNext);
  const t = await getTranslations({ locale, namespace: "SignIn" });
  const look = await getTranslations({ locale, namespace: "AuthLook" });

  return (
    <main>
      <AuthCard>
        <AuthHeading title={t("title")} description={look("signInIntro")} />
        <GoogleNotice notice={notice} />
        {google ? <GoogleButton locale={locale} next={next} /> : null}
        <SignInWays
          locale={locale}
          next={next}
          afterPassword={
            /* Its own line, so the Tab order is email, password, submit, forgot, sign-up. No `next`:
               the recovery flow has none. The link's invisible tap area reaches 14 px above and below
               its text, so the sentence under it is 32 px away (28 px would be the least) and the two
               do not overlap. It belongs to the password way, so it is passed in and shown only there. */
            <p className="mt-4 text-small">
              <AuthLink to="/forgot-password" next={DEFAULT_NEXT_PATH}>
                {t("forgotPassword")}
              </AuthLink>
            </p>
          }
        />
        <p className="mt-8 border-t border-border pt-6 text-small text-muted-foreground">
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
