import { useTranslations } from "next-intl";
import { buttonVariants, cn } from "@aibos/ui";
import { getPathname } from "../i18n/navigation";
import type { AppLocale } from "../i18n/locale";
import { AllBusinessesLink } from "./all-businesses-link";

// What the account page shows, for the answer of `GET /v1/me`. Email and id are Latin text inside a
// page that may be right-to-left, so each sits in its own left-to-right isolate. An account can
// have no email (the contract allows null): that is the page's empty state. The way back to the list
// is above the title (T075 D5: the account is reachable from every page now, so it needs one); sign-out
// is the frame's (`account/layout.tsx`), not this page's.
export function AccountDetails({ me }: { me: { id: string; email: string | null } }) {
  const t = useTranslations("Account");
  return (
    <main>
      <AllBusinessesLink />
      <h1 className="text-2xl font-medium">{t("title")}</h1>
      <dl className="mt-6 grid gap-x-8 gap-y-4 sm:grid-cols-[max-content_1fr]">
        <dt className="text-muted-foreground">{t("email")}</dt>
        <dd>
          {me.email === null ? (
            <span className="text-muted-foreground">{t("noEmail")}</span>
          ) : (
            <bdi dir="ltr" className="break-all">
              {me.email}
            </bdi>
          )}
        </dd>
        <dt className="text-muted-foreground">{t("userId")}</dt>
        <dd>
          <bdi dir="ltr" className="font-mono text-sm break-all">
            {me.id}
          </bdi>
        </dd>
      </dl>
    </main>
  );
}

// The account page could not get its data (the API or Auth is down, or its answer was not usable).
// The link reloads the page: a plain anchor, so it is a full request that runs the checks again.
// The alert is on the message, not on `main`, so the page keeps its landmark. When the API or Auth
// keeps failing a signed-in owner can still leave: the frame's sign-out is there in this state too.
export function AccountLoadError({ locale }: { locale: AppLocale }) {
  const t = useTranslations("Account");
  return (
    <main>
      <AllBusinessesLink />
      <h1 className="text-2xl font-medium">{t("title")}</h1>
      <p role="alert" className="mt-2 text-muted-foreground">
        {t("loadError")}
      </p>
      <div className="mt-6">
        <a
          href={getPathname({ href: "/account", locale })}
          className={cn(buttonVariants({ variant: "secondary" }))}
        >
          {t("retry")}
        </a>
      </div>
    </main>
  );
}
