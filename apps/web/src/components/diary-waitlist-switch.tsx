"use client";

import { useId } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Card, FieldHint, Switch } from "@aibos/ui";
import { switchWaitlistAction } from "../business/diary-waitlist-actions";
import { waitlistPath } from "../business/sections";
import { getPathname } from "../i18n/navigation";
import { useActionForm, useDiaryAction } from "./diary-staff-status";
import { useWaitlistProblem } from "./diary-waitlist-problem";

// The waiting list's switch in "הגדרת התורים" (T394), a card of its own that saves at the press. It says what is true
// now: the salon adds the customers, nobody is sent a message, and the receptionist does not offer the list yet.
export function WaitlistSwitch({
  businessId,
  manage,
  on,
}: {
  businessId: string;
  // The owner or an administrator.
  manage: boolean;
  on: boolean;
}) {
  const t = useTranslations("Diary.waitlist.switch");
  const shared = useTranslations("Diary.results");
  const problemText = useWaitlistProblem();
  const actionForm = useActionForm(businessId);
  const locale = useLocale();
  const id = useId();
  const [state, save, saving] = useDiaryAction(switchWaitlistAction);
  const problem = problemText(state);
  return (
    <Card className="flex flex-col gap-3" data-waitlist-switch={on ? "on" : "off"}>
      <h2 className="text-h3 text-foreground">{t("title")}</h2>
      <div className="flex flex-col gap-1">
        <Switch
          checked={on}
          disabled={!manage || saving}
          aria-busy={saving || undefined}
          onChange={(event) => save(actionForm({ on: `${event.target.checked}` }))}
          aria-describedby={`${id}-hint`}
        >
          {t("label")}
        </Switch>
        <FieldHint id={`${id}-hint`}>{t("hint")}</FieldHint>
      </div>
      <ul className="list-disc ps-5 text-sm text-muted-foreground">
        {(["adds", "message", "kinds", "off"] as const).map((key) => (
          <li key={key}>{t(key)}</li>
        ))}
      </ul>
      {on && (
        <p>
          <a
            href={getPathname({ href: waitlistPath(businessId), locale })}
            className="inline-flex min-h-11 items-center text-sm font-medium text-brand underline underline-offset-2 hover:text-brand-hover"
          >
            {t("open")}
          </a>
        </p>
      )}
      <p role="status" className={state.status === "switched" ? "text-sm" : "sr-only"}>
        {state.status === "switched" ? shared("saved") : null}
      </p>
      <p role="alert" className={problem === null ? "sr-only" : "text-sm text-destructive"}>
        {problem}
      </p>
    </Card>
  );
}
