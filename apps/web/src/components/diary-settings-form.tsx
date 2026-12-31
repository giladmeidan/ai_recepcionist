"use client";

import { useEffect, useId, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { Button, Card, FieldError, FieldHint, Input, Label, Select, Switch } from "@aibos/ui";
import { saveRulesAction, type SettingsState } from "../business/diary-settings-actions";
import {
  draftOfRules,
  MAX_QUESTIONS,
  problemsOfRefusal,
  rulesFromDraft,
  sameRules,
  STEPS,
  type DraftField,
  type Rules,
  type RulesDraft,
} from "../business/diary-settings";
import { BookingPreview } from "./diary-settings-preview";
import { DiaryStatus, HiddenFields, useDiaryAction } from "./diary-staff-status";

// Every booking rule in one form (T350), with the preview beside it. The fields are the form's own state, so whatever
// a save comes to, what was typed stays; the API holds the limits and a refusal is said at its field. A role that may
// not change them sees the same fields switched off.

const APPROVALS = ["never", "first_visit", "always"] as const;
const ALWAYS = ["noDouble", "details", "yes", "saved", "health", "order"] as const;

export function RulesForm({
  businessId,
  manage,
  settings,
  service,
  onUnsaved,
}: {
  businessId: string;
  manage: boolean;
  settings: Rules;
  // A treatment's name for the example chat, if the business has one.
  service: string | null;
  // Whether something is typed that is not saved, which leaving the form would lose.
  onUnsaved: (unsaved: boolean) => void;
}) {
  const t = useTranslations("Diary.setup.form");
  const values = useTranslations("Diary.setup.values");
  const span = useTranslations("Diary.setup.span");
  const always = useTranslations("Diary.setup.always");
  const id = useId();
  const stored = JSON.stringify(settings);
  const [base, setBase] = useState(stored);
  const [draft, setDraft] = useState(() => draftOfRules(settings));
  const [problems, setProblems] = useState<Record<string, true>>({});
  const [general, setGeneral] = useState(false);
  // A new object for each refusal, so the focus moves even when the same field is wrong again.
  const [refusal, setRefusal] = useState(0);
  const form = useRef<HTMLFormElement>(null);
  const add = useRef<HTMLButtonElement>(null);
  // The line whose field takes the focus once it is drawn.
  const added = useRef<number | null>(null);

  // What is stored changed (saved, or a template applied): the fields show it.
  if (base !== stored) {
    setBase(stored);
    setDraft(draftOfRules(settings));
    setProblems({});
    setGeneral(false);
  }

  const [state, save, saving, reset] = useDiaryAction<SettingsState>(saveRulesAction, (next) => {
    if (next.status !== "invalid") return;
    const found = problemsOfRefusal(next.fields, draft);
    setProblems(found);
    setGeneral(Object.keys(found).length === 0);
    setRefusal((count) => count + 1);
  });

  // As the API would get it, so an empty line that was added and left is nothing to lose.
  const unsaved = !sameRules(rulesFromDraft(draft, settings.template), settings);
  useEffect(() => onUnsaved(unsaved), [unsaved, onUnsaved]);

  useEffect(() => {
    if (refusal === 0) return;
    form.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus();
  }, [refusal]);
  useEffect(() => {
    if (added.current === null) return;
    document.getElementById(`${id}-question-${added.current}`)?.focus();
    added.current = null;
  }, [draft.questions.length, id]);

  const change = (next: Partial<RulesDraft>) => {
    // "Saved" is about what was saved, not about what is typed after it.
    if (state.status === "saved") reset();
    setDraft((now) => ({ ...now, ...next }));
  };
  const about = (key: string, hint?: string) => ({
    "aria-invalid": problems[key] ? true : undefined,
    "aria-describedby":
      [problems[key] && `${id}-${key}-error`, hint].filter(Boolean).join(" ") || undefined,
  });
  const problem = (key: string, words: DraftField | "question") => (
    <FieldError id={`${id}-${key}-error`} role="alert">
      {problems[key] ? t(`problems.${words}`) : null}
    </FieldError>
  );

  const number = (field: "notice" | "days" | "gap" | "cancel") => (
    <div className="flex min-w-0 flex-col gap-1.5">
      <Label htmlFor={`${id}-${field}`}>{t(field)}</Label>
      <Input
        id={`${id}-${field}`}
        name={field}
        inputMode={field === "days" || field === "gap" ? "numeric" : "decimal"}
        autoComplete="off"
        dir="ltr"
        className="max-w-32 rtl:text-end"
        value={draft[field]}
        onChange={(event) => change({ [field]: event.target.value })}
        {...about(field, `${id}-${field}-hint`)}
      />
      <FieldHint id={`${id}-${field}-hint`}>{t(`${field}Hint`)}</FieldHint>
      {problem(field, field)}
    </div>
  );

  const questions = draft.questions;

  return (
    <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1fr)_20rem]">
      <form
        ref={form}
        noValidate
        onSubmit={(event) => {
          event.preventDefault();
          setProblems({});
          setGeneral(false);
          save(new FormData(event.currentTarget));
        }}
        className="min-w-0"
      >
        <HiddenFields businessId={businessId} />
        <input type="hidden" name="template" value={settings.template ?? ""} />
        <fieldset disabled={!manage} className="flex min-w-0 flex-col gap-4">
          <Card className="flex flex-col gap-4">
            <h2 className="text-h3 text-foreground">{t("how")}</h2>
            <div className="flex flex-col gap-1">
              <Switch
                name="picks"
                checked={draft.customerPicks}
                onChange={(event) => change({ customerPicks: event.target.checked })}
                aria-describedby={`${id}-picks-hint`}
              >
                {t("picks")}
              </Switch>
              <FieldHint id={`${id}-picks-hint`}>{t("picksHint")}</FieldHint>
            </div>
            <div className="flex max-w-sm flex-col gap-1.5">
              <Label htmlFor={`${id}-approval`}>{t("approval")}</Label>
              <Select
                id={`${id}-approval`}
                name="approval"
                value={draft.approval}
                onChange={(event) =>
                  change({ approval: event.target.value as RulesDraft["approval"] })
                }
                {...about("approval", `${id}-approval-hint`)}
              >
                {APPROVALS.map((one) => (
                  <option key={one} value={one}>
                    {values(one)}
                  </option>
                ))}
              </Select>
              <FieldHint id={`${id}-approval-hint`}>{t("approvalHint")}</FieldHint>
              {problem("approval", "approval")}
            </div>
          </Card>

          <Card className="flex flex-col gap-3">
            <h2 className="text-h3 text-foreground">{t("questions")}</h2>
            <p className="text-small text-muted-foreground">{t("questionsHint")}</p>
            <p className="text-small font-medium text-foreground" data-health>
              {t("health")}
            </p>
            {questions.map((question, i) => (
              <div key={i} className="flex flex-col">
                <Label htmlFor={`${id}-question-${i}`} className="mb-1.5">
                  {t("question", { n: i + 1 })}
                </Label>
                <div className="flex gap-2">
                  <Input
                    id={`${id}-question-${i}`}
                    name="question"
                    autoComplete="off"
                    dir={question === "" ? undefined : "auto"}
                    containerClassName="flex-1"
                    className="min-w-0"
                    value={question}
                    onChange={(event) =>
                      change({
                        questions: questions.map((one, at) =>
                          at === i ? event.target.value : one,
                        ),
                      })
                    }
                    {...about(`question-${i}`)}
                  />
                  {manage && (
                    <Button
                      type="button"
                      variant="secondary"
                      aria-label={t("removeLabel", { n: i + 1 })}
                      onClick={() => {
                        change({ questions: questions.filter((_, at) => at !== i) });
                        setProblems({});
                        add.current?.focus();
                      }}
                    >
                      {t("remove")}
                    </Button>
                  )}
                </div>
                {problem(`question-${i}`, "question")}
              </div>
            ))}
            {manage && (
              // It stays when the list is full, so the focus has a place to be.
              <Button
                ref={add}
                type="button"
                variant="secondary"
                className="self-start"
                aria-disabled={questions.length >= MAX_QUESTIONS || undefined}
                onClick={() => {
                  if (questions.length >= MAX_QUESTIONS) return;
                  added.current = questions.length;
                  change({ questions: [...questions, ""] });
                }}
              >
                {t("add")}
              </Button>
            )}
          </Card>

          <Card className="flex flex-col gap-4">
            <h2 className="text-h3 text-foreground">{t("times")}</h2>
            <div className="grid gap-4 sm:grid-cols-2">
              {number("notice")}
              {number("days")}
              {number("gap")}
              <div className="flex min-w-0 flex-col gap-1.5">
                <Label htmlFor={`${id}-step`}>{t("step")}</Label>
                <Select
                  id={`${id}-step`}
                  name="step"
                  containerClassName="max-w-48"
                  value={draft.step}
                  onChange={(event) => change({ step: event.target.value })}
                  {...about("step", `${id}-step-hint`)}
                >
                  {STEPS.map((step) => (
                    <option key={step} value={step}>
                      {span("minutes", { count: step })}
                    </option>
                  ))}
                </Select>
                <FieldHint id={`${id}-step-hint`}>{t("stepHint")}</FieldHint>
                {problem("step", "step")}
              </div>
              {number("cancel")}
            </div>
          </Card>

          <Card className="flex flex-col gap-2">
            <h2 className="text-h3 text-foreground">{always("title")}</h2>
            <ul className="list-disc ps-5 text-sm text-muted-foreground">
              {ALWAYS.map((key) => (
                <li key={key}>{always(key)}</li>
              ))}
            </ul>
          </Card>

          {general && (
            <p role="alert" className="text-sm text-destructive">
              {t("problems.form")}
            </p>
          )}
          <DiaryStatus state={state} />
          {state.status === "unavailable" && (
            <p className="-mt-2 text-sm text-muted-foreground">{t("kept")}</p>
          )}
          {manage && (
            <Button type="submit" loading={saving} className="self-start">
              {t("save")}
            </Button>
          )}
        </fieldset>
      </form>
      <BookingPreview draft={draft} service={service} />
    </div>
  );
}
