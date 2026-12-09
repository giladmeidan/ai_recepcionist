"use client";

import { useActionState, useEffect, useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Alert, Button, buttonVariants, cn } from "@aibos/ui";
import { orUnavailable } from "../business/or-unavailable";
import { publishAction, type PublishState } from "../business/publish-action";
import { detailsPath, receptionistPath } from "../business/sections";
import { getPathname } from "../i18n/navigation";
import { completeSetupAction } from "../setup/actions";
import { setupPath } from "../setup/paths";
import { settingsAnchor, type PublishWarning as Warned } from "../setup/view";
import { useCatalog } from "./setup-parts";
import { CueIcon, STATUS_CUE } from "./status-cue";
import { SubmitButton } from "./submit-button";

const START: PublishState = { status: "idle" };
const publish = orUnavailable<PublishState>(publishAction, () => ({ status: "unavailable" }));
// Where each refusal is put right. Too much text has no one place.
const FIX = { no_services: "services", no_weekly_hours: "hours" } as const;
const LINK = "font-medium text-brand underline underline-offset-4 hover:text-brand-hover";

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

// What the warning lists (T203 decision 10, D6): the critical requirements still missing that the setup agent asks, apart
// the ones set on the receptionist's screen (T223), and apart the ones the owner said there is none of. Null: nothing
// critical is missing, or it could not be read, and the button publishes at once.
export type PublishWarning = Warned | null;

// The warning before a publish with critical facts missing: what is missing, by the catalog's names, then "publish
// anyway" (the form's submit) or "go to setup". It takes the focus when it opens, and gives it back to the button
// when it is closed. The kit's warning `Alert` inside the form, under the button (not a dialog: the heading takes the
// focus and the box stays part of the form); no role, since the focus says it.
function Warning({
  warning,
  businessId,
  onCancel,
}: {
  warning: NonNullable<PublishWarning>;
  businessId: string;
  onCancel: () => void;
}) {
  const t = useTranslations("Publish");
  const describe = useTranslations("Receptionist.suggest.describe");
  const locale = useLocale();
  const catalog = useCatalog();
  const heading = useRef<HTMLHeadingElement>(null);
  const [going, setGoing] = useState(false);
  useEffect(() => heading.current?.focus(), []);
  const names = (ids: string[]) => ids.flatMap((id) => catalog(id, "label") ?? []);
  const setup = getPathname({ href: setupPath(businessId), locale });
  // The receptionist's settings, at the card of the first one missing (the page top when it has none).
  const anchor = settingsAnchor(warning.settings[0] ?? "");
  const settings =
    getPathname({ href: receptionistPath(businessId), locale }) + (anchor ? `#${anchor}` : "");
  // The link works on its own; with the script it first moves the session back to the step that asks the first
  // missing critical item (from READY), so the setup screen opens on that question.
  async function complete(event: React.MouseEvent<HTMLAnchorElement>) {
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) {
      return;
    }
    event.preventDefault();
    if (going) return;
    setGoing(true);
    const data = new FormData();
    data.set("locale", locale);
    data.set("business", businessId);
    await completeSetupAction(data).catch(() => null);
    window.location.assign(setup);
  }
  return (
    <Alert
      tone="warning"
      className="mt-4"
      title={
        <h2 ref={heading} tabIndex={-1}>
          {t("warning.title")}
        </h2>
      }
    >
      <div className="flex flex-col gap-3">
        {warning.missing.length > 0 && (
          <div>
            <p>{t("warning.missing")}</p>
            <ul className="mt-1 list-disc ps-5">
              {names(warning.missing).map((name) => (
                <li key={name}>{name}</li>
              ))}
            </ul>
          </div>
        )}
        {warning.settings.length > 0 && (
          <div>
            <p>{t("warning.settings", { describe: describe("label") })}</p>
            <ul className="mt-1 list-disc ps-5">
              {names(warning.settings).map((name) => (
                <li key={name}>{name}</li>
              ))}
            </ul>
          </div>
        )}
        {warning.saidNone.length > 0 && (
          <div>
            <p>{t("warning.saidNone")}</p>
            <ul className="mt-1 list-disc ps-5">
              {names(warning.saidNone).map((name) => (
                <li key={name}>{name}</li>
              ))}
            </ul>
          </div>
        )}
        <div className="flex flex-wrap gap-2 pt-1">
          <SubmitButton label={t("warning.anyway")} pendingLabel={t("pending")} />
          {warning.missing.length > 0 && (
            <a
              href={setup}
              aria-disabled={going || undefined}
              onClick={complete}
              className={buttonVariants({ variant: "secondary" })}
            >
              {t("warning.toSetup")}
            </a>
          )}
          {warning.settings.length > 0 && (
            <a href={settings} className={buttonVariants({ variant: "secondary" })}>
              {t("warning.toSettings")}
            </a>
          )}
          <Button type="button" variant="ghost" onClick={onCancel}>
            {t("warning.cancel")}
          </Button>
        </div>
      </div>
    </Alert>
  );
}

// The publish button and what came of it. The two regions are always in the page, empty until there is an
// answer (a live region that already exists is announced reliably). They come after the button, so from it
// Tab goes on to the links of a refusal. With a warning the button opens it first; the publish is its "anyway".
export function PublishForm({
  businessId,
  warning = null,
  children,
}: {
  businessId: string;
  warning?: PublishWarning;
  children: React.ReactNode;
}) {
  const t = useTranslations("Publish");
  const locale = useLocale();
  const [state, formAction] = useActionState(publish, START);
  const [asking, setAsking] = useState(false);

  // The button is disabled while the action runs, and a disabled button loses focus: give it back, unless
  // the person has gone somewhere else. Not on the mount.
  const button = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (state.status !== "idle" && document.activeElement === document.body) {
      button.current?.focus({ preventScroll: true });
    }
  }, [state]);
  // An answer closes the warning.
  const [answered, setAnswered] = useState(state);
  if (answered !== state) {
    setAnswered(state);
    setAsking(false);
  }

  return (
    <form action={formAction}>
      <input type="hidden" name="locale" value={locale} />
      <input type="hidden" name="business" value={businessId} />
      <div className="flex flex-wrap items-center justify-between gap-4">
        {children}
        {warning === null ? (
          <SubmitButton ref={button} label={t("submit")} pendingLabel={t("pending")} />
        ) : (
          <Button
            ref={button}
            type="button"
            aria-expanded={asking}
            disabled={asking}
            onClick={() => setAsking(true)}
          >
            {t("submit")}
          </Button>
        )}
      </div>
      {warning !== null && asking && (
        <Warning
          warning={warning}
          businessId={businessId}
          onCancel={() => {
            setAsking(false);
            setTimeout(() => button.current?.focus(), 0);
          }}
        />
      )}
      <div role="alert" className="text-sm text-destructive not-empty:mt-4">
        <Problem state={state} businessId={businessId} />
      </div>
      <p role="status" className={cn(STATUS_CUE, "not-empty:mt-4")}>
        {(state.status === "published" || state.status === "unchanged") && <CueIcon />}
        {state.status === "published" && t("done", { version: state.version })}
        {state.status === "unchanged" && t("unchanged", { version: state.version })}
      </p>
    </form>
  );
}
