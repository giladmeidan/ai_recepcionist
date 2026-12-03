"use client";

import { useActionState, useEffect, useRef } from "react";
import { useLocale, useTranslations } from "next-intl";
import { cn } from "@aibos/ui";
import { orUnavailable } from "../business/or-unavailable";
import { publishAction, type PublishState } from "../business/publish-action";
import { detailsPath } from "../business/sections";
import { getPathname } from "../i18n/navigation";
import { STATUS_CUE } from "./status-cue";
import { SubmitButton } from "./submit-button";

const START: PublishState = { status: "idle" };
const publish = orUnavailable<PublishState>(publishAction, () => ({ status: "unavailable" }));
// Where each refusal is put right. Too much text has no one place.
const FIX = { no_services: "services", no_weekly_hours: "hours" } as const;
const LINK = "font-medium text-primary underline underline-offset-4 hover:text-primary-hover";

function Problem({ state, businessId }: { state: PublishState; businessId: string }) {
  const t = useTranslations("Publish");
  const locale = useLocale();
  switch (state.status) {
    case "refused":
      return (
        <>
          <p>{t("refused")}</p>
          <ul className="mt-1 list-disc ps-5">
            {state.reasons.map((reason) => (
              <li key={reason}>
                {reason === "document_too_large"
                  ? t(`reasons.${reason}`)
                  : t.rich(`reasons.${reason}`, {
                      link: (text) => (
                        <a
                          href={getPathname({ href: detailsPath(businessId, FIX[reason]), locale })}
                          className={LINK}
                        >
                          {text}
                        </a>
                      ),
                    })}
              </li>
            ))}
          </ul>
        </>
      );
    case "forbidden":
      return t("ownerOnly");
    case "unavailable":
      return t("errorUnavailable");
    case "error":
      return t("errorGeneric");
    default:
      return null;
  }
}

// The publish button and what came of it. The two regions are always in the page, empty until there is an
// answer (a live region that already exists is announced reliably). They come after the button, so from it
// Tab goes on to the links of a refusal.
export function PublishForm({
  businessId,
  children,
}: {
  businessId: string;
  children: React.ReactNode;
}) {
  const t = useTranslations("Publish");
  const locale = useLocale();
  const [state, formAction] = useActionState(publish, START);

  // The button is disabled while the action runs, and a disabled button loses focus: give it back, unless
  // the person has gone somewhere else. Not on the mount.
  const button = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (state.status !== "idle" && document.activeElement === document.body) {
      button.current?.focus({ preventScroll: true });
    }
  }, [state]);

  return (
    <form action={formAction}>
      <input type="hidden" name="locale" value={locale} />
      <input type="hidden" name="business" value={businessId} />
      <div className="flex flex-wrap items-center justify-between gap-4">
        {children}
        <SubmitButton ref={button} label={t("submit")} pendingLabel={t("pending")} />
      </div>
      <div role="alert" className="text-sm text-destructive not-empty:mt-4">
        <Problem state={state} businessId={businessId} />
      </div>
      <p role="status" className={cn(STATUS_CUE, "not-empty:mt-4")}>
        {state.status === "published" && t("done", { version: state.version })}
        {state.status === "unchanged" && t("unchanged", { version: state.version })}
      </p>
    </form>
  );
}
