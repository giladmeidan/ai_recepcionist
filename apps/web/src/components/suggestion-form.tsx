"use client";

import { useActionState, useEffect, useId, useRef } from "react";
import { useLocale, useTranslations } from "next-intl";
import { buttonVariants, Card, cn } from "@aibos/ui";
import type { FormValues } from "../business/details-forms";
import { orUnavailable } from "../business/or-unavailable";
import { detailsPath } from "../business/sections";
import { approveEditedAction, type EditedState } from "../business/suggestion-actions";
import {
  changedValues,
  STARTED,
  SUGGESTION_FORMS,
  type SuggestionFormName,
} from "../business/suggestion-forms";
import { getPathname } from "../i18n/navigation";
import { FIELDS } from "./details-fields";
import { FormContext, PROBLEM } from "./form-fields";
import { SubmitButton } from "./submit-button";
import { useAnswerFocus } from "./use-answer-focus";

const START: EditedState = { status: "idle" };
const approve = orUnavailable<EditedState>(approveEditedAction, (formData) => ({
  status: "refused",
  changed: changedValues(SUGGESTION_FORMS[formData.get("form") as SuggestionFormName], formData),
  fields: {},
  problem: "unavailable",
}));

// The form of one suggestion, like `DetailsForm`: it starts with what approving would make now (`values`), and after a
// refusal with what the person changed over that. `seen` is the entry beside it, as it is drawn now.
export function SuggestionForm({
  businessId,
  proposalId,
  form,
  seen,
  values,
}: {
  businessId: string;
  proposalId: string;
  form: SuggestionFormName;
  seen: string;
  values: FormValues;
}) {
  const t = useTranslations("Suggestions");
  const details = useTranslations("DetailsForm");
  const locale = useLocale();
  const id = useId();
  const [state, formAction, pending] = useActionState(approve, START);
  const { element, button } = useAnswerFocus(state);
  const refused = state.status === "refused" ? state : null;
  const problem = refused?.problem;
  const Fields = FIELDS[form];
  return (
    <form ref={element} action={formAction} noValidate>
      <input type="hidden" name="locale" value={locale} />
      <input type="hidden" name="business" value={businessId} />
      <input type="hidden" name="proposal" value={proposalId} />
      <input type="hidden" name="form" value={form} />
      <input type="hidden" name="seen" value={seen} />
      <input type="hidden" name={STARTED} value={JSON.stringify(values)} />
      <Card className="p-4 sm:p-5">
        <h2 className="mb-4 text-base font-medium">{t("form")}</h2>
        <fieldset disabled={pending} className="flex min-w-0 flex-col gap-4.5">
          <FormContext
            value={{
              id,
              values: { ...values, ...refused?.changed },
              problems: refused?.fields ?? {},
              readOnly: false,
            }}
          >
            <Fields />
          </FormContext>
          <div>
            <p role="alert" className={cn(PROBLEM, "not-empty:mt-0 not-empty:mb-3")}>
              {problem === "changed"
                ? t("changedEdited")
                : problem === "unavailable"
                  ? details("problems.unavailable")
                  : problem && t(`problems.${problem}`)}
            </p>
            <SubmitButton ref={button} label={t("save")} pendingLabel={t("approving")} />
          </div>
        </fieldset>
      </Card>
    </form>
  );
}

// The page of a suggestion that does not wait any more: also what a save finds when somebody else was first. So it
// takes the focus that the form had.
export function NotWaiting({ businessId, more }: { businessId: string; more: boolean }) {
  const t = useTranslations("Suggestions");
  const locale = useLocale();
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => box.current?.focus(), []);
  return (
    <Card className="max-w-2xl">
      <div ref={box} tabIndex={-1}>
        <p className="text-base font-medium">{t(more ? "notShown" : "handled")}</p>
        <p className="mt-1 text-sm text-muted-foreground">
          {t(more ? "notShownText" : "handledText")}
        </p>
      </div>
      <a
        href={getPathname({ href: detailsPath(businessId), locale })}
        className={cn(buttonVariants({ variant: "secondary" }), "mt-4")}
      >
        {t("back")}
      </a>
    </Card>
  );
}
