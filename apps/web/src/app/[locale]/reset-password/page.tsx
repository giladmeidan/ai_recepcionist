import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { hasLocale } from "next-intl";
import { getTranslations } from "next-intl/server";
import {
  AuthUnavailableError,
  redirectToForgotPassword,
  requireRecoverySession,
} from "../../../auth/session";
import { DEFAULT_NEXT_PATH } from "../../../auth/next-path";
import { AuthCard } from "../../../components/auth-card";
import { AuthHeading } from "../../../components/auth-heading";
import { AuthLink } from "../../../components/auth-link";
import { HeaderFrame } from "../../../components/header-frame";
import { ResetPasswordForm } from "../../../components/reset-password-form";
import { routing } from "../../../i18n/routing";

type Props = { params: Promise<{ locale: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) return {};
  const t = await getTranslations({ locale, namespace: "ResetPassword" });
  return { title: t("pageTitle") };
}

// Where the emailed link lands after the callback (`../auth/recovery/route.ts`) has made a recovery
// session. The page shows the form only to a fresh recovery session (`requireRecoverySession`, T092
// D6): anything else, a normal sign-in included, goes to the forgot page to ask for a link. The
// server action checks again; this check only decides what is shown. The page reads no query: there
// is no `next` in this flow, and nothing from the URL reaches it. Reading the cookie makes it dynamic
// (never cached), and it has no `loading.tsx` above or beside it: the redirect would arrive after a
// 200 (`route-boundaries.test.ts`).
//
// When Auth cannot be asked (down, slow, not configured) the page is not a redirect, which would look
// like a rejected link: it says so, and a reload works once Auth is back (D7).
//
// The page puts the header around itself, in both states: the same rule allows no layout here.
export default async function ResetPasswordPage({ params }: Props) {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) notFound();
  const t = await getTranslations({ locale, namespace: "ResetPassword" });
  const errors = await getTranslations({ locale, namespace: "AuthErrors" });

  let email: string | null;
  let account: string | undefined;
  try {
    const { claims } = await requireRecoverySession(locale);
    email = typeof claims.email === "string" && claims.email !== "" ? claims.email : null;
    account = typeof claims.sub === "string" && claims.sub !== "" ? claims.sub : undefined;
  } catch (error) {
    if (!(error instanceof AuthUnavailableError)) throw error;
    const forgot = await getTranslations({ locale, namespace: "ForgotPassword" });
    return (
      <HeaderFrame>
        <main>
          <AuthCard>
            <AuthHeading title={t("title")} />
            <p role="alert" className="mt-3 text-small font-medium text-destructive">
              {errors("resetUnavailable")}
            </p>
            {/* A way out of the card: the existing "back to sign in" link (no new copy). */}
            <p className="mt-8 border-t border-border pt-6 text-small text-muted-foreground">
              {forgot.rich("backToSignIn", {
                link: (chunks) => (
                  <AuthLink to="/sign-in" next={DEFAULT_NEXT_PATH}>
                    {chunks}
                  </AuthLink>
                ),
              })}
            </p>
          </AuthCard>
        </main>
      </HeaderFrame>
    );
  }

  // A verified session always has a `sub`; if not, the gate's answer is the same as for no session.
  if (!account) return redirectToForgotPassword(locale);

  return (
    <HeaderFrame>
      <main>
        <AuthCard>
          <AuthHeading title={t("title")} />
          {email ? (
            <p className="mt-2 text-small text-muted-foreground">
              {/* The approved message names the tag and the argument alike (`<email>{email}</email>`),
                and a rich-text value cannot be both. The tag's function ignores its content and
                shows the email itself, isolated so it reads left to right inside Hebrew, and wrapped
                so a long address cannot widen the card (as the forgot page's sent message does). */}
              {t.rich("forAccount", {
                email: () => (
                  <bdi dir="ltr" className="inline-block max-w-full [overflow-wrap:anywhere]">
                    {email}
                  </bdi>
                ),
              })}
            </p>
          ) : null}
          <ResetPasswordForm locale={locale} account={account} email={email} />
        </AuthCard>
      </main>
    </HeaderFrame>
  );
}
