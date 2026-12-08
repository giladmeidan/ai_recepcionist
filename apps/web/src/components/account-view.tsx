import { useId } from "react";
import { useTranslations } from "next-intl";
import { Alert, buttonVariants, Card, cn, PageHeader } from "@aibos/ui";
import { getPathname } from "../i18n/navigation";
import type { AppLocale } from "../i18n/locale";
import { AllBusinessesLink } from "./all-businesses-link";

// One row of the details: the label, and its value beside it from `sm` (under it on a phone), with a hairline
// between rows.
const ROW = "grid gap-1 border-t px-5 py-4 first:border-t-0 sm:grid-cols-[10rem_1fr] sm:gap-x-6";

// What the account page shows, for the answer of `GET /v1/me`. Email and id are Latin text inside a
// page that may be right-to-left, so each sits in its own left-to-right isolate. An account can
// have no email (the contract allows null): that is the page's empty state, in secondary text. The way back to the
// list is above the title (T075 D5: the account is reachable from every page now, so it needs one); sign-out
// is the frame's (`account/layout.tsx`), not this page's. T218: a settings layout: the page header, then the
// details as definition rows on a card under their own heading; the user id in mono.
export function AccountDetails({ me }: { me: { id: string; email: string | null } }) {
  const t = useTranslations("Account");
  const heading = useId();
  return (
    <main>
      <AllBusinessesLink />
      <PageHeader title={t("title")} description={t("lead")} />
      <section aria-labelledby={heading} className="mt-8">
        <Card className="p-0">
          <h2 id={heading} className="border-b px-5 py-4 text-h3">
            {t("detailsTitle")}
          </h2>
          <dl className="text-sm">
            <div className={ROW}>
              <dt className="text-muted-foreground">{t("email")}</dt>
              <dd className="min-w-0">
                {me.email === null ? (
                  <span className="text-muted-foreground">{t("noEmail")}</span>
                ) : (
                  <bdi dir="ltr" className="[overflow-wrap:anywhere]">
                    {me.email}
                  </bdi>
                )}
              </dd>
            </div>
            <div className={ROW}>
              <dt className="text-muted-foreground">{t("userId")}</dt>
              <dd className="min-w-0">
                <bdi dir="ltr" className="font-mono text-small break-all">
                  {me.id}
                </bdi>
              </dd>
            </div>
          </dl>
        </Card>
      </section>
    </main>
  );
}

// The account page could not get its data (the API or Auth is down, or its answer was not usable).
// The link reloads the page: a plain anchor, so it is a full request that runs the checks again.
// The live region is the message inside the danger alert, not `main`, so the page keeps its landmark. When the API
// or Auth keeps failing a signed-in owner can still leave: the frame's sign-out is there in this state too.
export function AccountLoadError({ locale }: { locale: AppLocale }) {
  const t = useTranslations("Account");
  return (
    <main>
      <AllBusinessesLink />
      <PageHeader title={t("title")} />
      <Alert
        tone="danger"
        className="mt-6"
        actions={
          <a
            href={getPathname({ href: "/account", locale })}
            className={cn(buttonVariants({ variant: "secondary" }))}
          >
            {t("retry")}
          </a>
        }
      >
        <p role="alert">{t("loadError")}</p>
      </Alert>
    </main>
  );
}
