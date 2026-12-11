"use client";

import { useActionState, useContext, useEffect, useId, useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Alert, buttonVariants, Card, cn } from "@aibos/ui";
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
import { SaveGroupContext } from "./receptionist-save";
import { SubmitButton } from "./submit-button";
import { UndoOffer } from "./undo";
import { useAnswerFocus } from "./use-answer-focus";
import { useUnsaved } from "./use-unsaved";

// No line of a form is wider than is easy to fill in and to read (672 px), however wide the page.
export const WIDTH = "max-w-2xl";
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

// The shell of every form of the details pages: its fields on the page ground (a page's single form is not in a card,
// docs/design-system.md "Usage rules"), the button, and what came of it. The
// fields start from `stored` and, after a refused save, from what was typed. While the action runs the
// whole form is disabled (its values were read when it was sent), which also loses the focus: an error gives
// it to its first field, anything else to the button. A save that can be undone offers it under the form, in a
// form of its own; after it the fields start again from what is stored then. The browser's own checks are off (`noValidate`): their
// words are in the browser's language.
export function DetailsForm({
  form,
  businessId,
  entryId = null,
  stored,
  readOnly,
  fields: Custom,
}: {
  form: FormName;
  businessId: string;
  entryId?: string | null;
  stored: FormValues;
  readOnly: boolean;
  // A form whose fields draw their own cards, in a page as wide as they like (T211: the receptionist's settings).
  // When what is stored changes, which a suggestion that was approved does, its fields start again from it: what
  // was typed and not saved stays, and the form says that it is not saved.
  fields?: React.ComponentType;
}) {
  const t = useTranslations("DetailsForm");
  const id = useId();
  const [state, formAction, pending] = useActionState(save, START);
  // On the receptionist's page the form has no Save of its own (T301): the page's one Save sends it, and says what came
  // of it. The form tells the page what it holds and hands over its element.
  const group = useContext(SaveGroupContext);
  const { element, button } = useAnswerFocus(state, group?.button);
  const refused = state.status === "refused" ? state : null;
  const Fields = Custom ?? FIELDS[form as keyof typeof FIELDS];
  const { carried, unsaved, onChange } = useUnsaved({
    off: !Custom,
    form: element,
    fields: formOf(form).fields,
    stored,
    state,
  });
  const saved = state.status === "saved" ? state : null;
  const [undone, setUndone] = useState<string>();
  const wasUndone = undone !== undefined && undone === saved?.change;
  const part = form === "configuration" || form === "preferences" ? form : null;
  const report = group?.report;
  useEffect(() => {
    if (part !== null) report?.(part, { unsaved, pending, answer: state });
  }, [report, part, unsaved, pending, state]);
  const register = group?.register;
  useEffect(() => {
    if (part === null || !register) return;
    register(part, element.current);
    return () => register(part, null);
  }, [register, part, element]);

  const fields = (
    <FormContext
      value={{
        id,
        values: carried ?? refused?.values ?? stored,
        problems: refused?.fields ?? {},
        readOnly,
        edited: onChange,
      }}
    >
      <Fields key={Custom ? `${undone}|${JSON.stringify(stored)}` : undone} />
    </FormContext>
  );
  if (readOnly) {
    if (Custom) return fields;
    return (
      <Card className={WIDTH}>
        <dl className="flex flex-col gap-4">{fields}</dl>
      </Card>
    );
  }
  return (
    <div className={cn(!Custom && WIDTH, "flex flex-col gap-4")}>
      <form ref={element} action={formAction} noValidate onChange={Custom ? onChange : undefined}>
        <Target form={form} businessId={businessId} entryId={entryId} />
        <fieldset disabled={pending} className="flex min-w-0 flex-col gap-5">
          {fields}
          {!group && (
            <div className={cn(!Custom && "border-t pt-5")}>
              <p role="alert" className={cn(PROBLEM, "not-empty:mt-0 not-empty:mb-3")}>
                {refused?.problem && t(`problems.${refused.problem}`)}
              </p>
              <div className={cn(Custom && "flex flex-wrap items-center gap-x-4 gap-y-2")}>
                <SubmitButton ref={button} label={t("save")} pendingLabel={t("pending")} />
                {/* Only what is typed and not saved yet: the form has one Save, so nothing is saved until it. */}
                {unsaved && <p className="text-small text-muted-foreground">{t("unsaved")}</p>}
              </div>
              {/* Always in the page and empty until a save (a live region that exists is announced reliably); the news
                  in it is the kit's success alert, with its check, like the saved notice of a list. */}
              <div role="status" className="not-empty:mt-4">
                {saved && !wasUndone && !pending && (
                  <Alert tone="success">
                    <p>{t("saved")}</p>
                  </Alert>
                )}
              </div>
            </div>
          )}
        </fieldset>
      </form>
      {!group && saved?.change && (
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
      <summary
        className={cn(
          buttonVariants({ variant: "destructive" }),
          "w-fit cursor-pointer list-none [&::-webkit-details-marker]:hidden",
        )}
      >
        {t("delete.open")}
      </summary>
      <form action={formAction} className="mt-4 max-w-2xl">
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
