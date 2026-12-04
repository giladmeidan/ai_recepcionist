"use client";

import { useActionState, useEffect, useId, useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Card, cn } from "@aibos/ui";
import {
  deleteEntryAction,
  saveDetailsAction,
  type DeleteState,
  type SaveState,
} from "../business/details-actions";
import {
  formOf,
  typedValues,
  type FormName,
  type FormValues,
  type ListForm,
} from "../business/details-forms";
import { orUnavailable } from "../business/or-unavailable";
import { FIELDS } from "./details-fields";
import { FormContext, PROBLEM } from "./form-fields";
import { STATUS_CUE } from "./status-cue";
import { SubmitButton } from "./submit-button";
import { UndoOffer } from "./undo";

// No line of a form is wider than is easy to fill in and to read (672 px), however wide the page.
const WIDTH = "max-w-2xl";
const START: SaveState = { status: "idle" };
const KEEP: DeleteState = { status: "idle" };
const save = orUnavailable<SaveState>(saveDetailsAction, (formData) => ({
  status: "refused",
  values: typedValues(formOf(formData.get("form") as FormName), formData),
  fields: {},
  problem: "unavailable",
}));
const remove = orUnavailable<DeleteState>(deleteEntryAction, () => ({
  status: "refused",
  problem: "unavailable",
}));

// The hidden fields every action reads: what is saved or deleted, and in which business.
function Target({
  form,
  businessId,
  entryId,
}: {
  form: FormName;
  businessId: string;
  entryId: string | null;
}) {
  return (
    <>
      <input type="hidden" name="locale" value={useLocale()} />
      <input type="hidden" name="business" value={businessId} />
      <input type="hidden" name="form" value={form} />
      {entryId !== null && <input type="hidden" name="entry" value={entryId} />}
    </>
  );
}

// The shell of every form of the details pages: its fields in a card, the button, and what came of it. The
// fields start from `stored` and, after a refused save, from what was typed. While the action runs the
// whole form is disabled (its values were read when it was sent), which also loses the focus: an error gives
// it to its first field, anything else to the button. A save that can be undone offers it under the card, in a
// form of its own; after it the fields start again from what is stored then. The browser's own checks are off (`noValidate`): their
// words are in the browser's language.
export function DetailsForm({
  form,
  businessId,
  entryId = null,
  stored,
  readOnly,
}: {
  form: FormName;
  businessId: string;
  entryId?: string | null;
  stored: FormValues;
  readOnly: boolean;
}) {
  const t = useTranslations("DetailsForm");
  const id = useId();
  const [state, formAction, pending] = useActionState(save, START);
  const element = useRef<HTMLFormElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const refused = state.status === "refused" ? state : null;
  const saved = state.status === "saved" ? state : null;
  const [undone, setUndone] = useState<string>();
  const wasUndone = undone !== undefined && undone === saved?.change;

  useEffect(() => {
    if (state.status === "idle") return;
    const field = element.current?.querySelector<HTMLElement>('[aria-invalid="true"]');
    if (field) {
      const closed = field.closest("details");
      if (closed) closed.open = true;
      field.focus();
    } else {
      // The message is just above the button.
      button.current?.focus();
    }
  }, [state]);

  const Fields = FIELDS[form];
  const fields = (
    <FormContext
      value={{
        id,
        values: refused?.values ?? stored,
        problems: refused?.fields ?? {},
        readOnly,
      }}
    >
      <Fields key={undone} />
    </FormContext>
  );
  if (readOnly) {
    return (
      <Card className={WIDTH}>
        <dl className="flex flex-col gap-4">{fields}</dl>
      </Card>
    );
  }
  return (
    <div className={cn(WIDTH, "flex flex-col gap-4")}>
      <form ref={element} action={formAction} noValidate>
        <Target form={form} businessId={businessId} entryId={entryId} />
        <Card className="p-4 sm:p-5">
          <fieldset disabled={pending} className="flex min-w-0 flex-col gap-4.5">
            {fields}
            <div>
              <p role="alert" className={cn(PROBLEM, "not-empty:mt-0 not-empty:mb-3")}>
                {refused?.problem && t(`problems.${refused.problem}`)}
              </p>
              <SubmitButton ref={button} label={t("save")} pendingLabel={t("pending")} />
              <p role="status" className={cn(STATUS_CUE, "not-empty:mt-4")}>
                {saved && !wasUndone && !pending && t("saved")}
              </p>
            </div>
          </fieldset>
        </Card>
      </form>
      {saved?.change && (
        <UndoOffer
          key={saved.change}
          businessId={businessId}
          section={formOf(form).section}
          change={saved.change}
          onUndone={setUndone}
        />
      )}
    </div>
  );
}

// Deleting one entry of a list: a native `<details>` asks first, so it works by keyboard, by touch and with
// no script.
export function DeleteEntry({
  form,
  businessId,
  entryId,
}: {
  form: ListForm;
  businessId: string;
  entryId: string;
}) {
  const t = useTranslations("DetailsForm");
  const [state, formAction] = useActionState(remove, KEEP);
  const button = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (state.status === "refused") button.current?.focus();
  }, [state]);
  return (
    <details>
      <summary className="inline-flex h-11 w-fit cursor-pointer items-center rounded-lg border px-4.5 text-sm font-medium text-destructive transition-[background-color] hover:bg-destructive-soft">
        {t("delete.open")}
      </summary>
      <form action={formAction} className="mt-4">
        <Target form={form} businessId={businessId} entryId={entryId} />
        <p className="mb-3 text-sm">{t("delete.question")}</p>
        <p role="alert" className={cn(PROBLEM, "not-empty:mt-0 not-empty:mb-3")}>
          {state.status === "refused" && t(`problems.${state.problem}`)}
        </p>
        <SubmitButton
          ref={button}
          variant="destructive"
          label={t("delete.confirm")}
          pendingLabel={t("delete.pending")}
        />
      </form>
    </details>
  );
}
