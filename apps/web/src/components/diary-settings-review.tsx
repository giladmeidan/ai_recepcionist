"use client";

import { useEffect, useId, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { Alert, Button, Card, Checkbox, FieldError, Input } from "@aibos/ui";
import { applyTemplateAction, type Applied } from "../business/diary-settings-actions";
import type { SettingsState } from "../business/diary-settings-actions";
import {
  lengthOf,
  planOf,
  type Rules,
  type Service,
  type Template,
} from "../business/diary-settings";
import { ServicesLink } from "./diary-staff-screen";
import { DiaryStatus, HiddenFields, useDiaryAction } from "./diary-staff-status";
import { useRuleText } from "./diary-settings-text";

// Before a template is applied (T350): what will change, what stays because the owner set it, and a suggested length
// for each treatment that has none, to edit or to leave out. Nothing is saved before the confirm. The review is made
// from the page's own read, so after a refusal for a change it shows the settings as they are now.

type Choice = { on?: boolean; text?: string };

export function TemplateReview({
  businessId,
  template,
  settings,
  templates,
  defaults,
  services,
  onBack,
  onApplied,
}: {
  businessId: string;
  template: Template;
  settings: Rules;
  templates: Template[];
  defaults: Rules;
  services: Service[];
  onBack: () => void;
  onApplied: (result: Applied) => void;
}) {
  const t = useTranslations("Diary.setup.review");
  const names = useTranslations("Diary.setup.rules");
  const diary = useTranslations("Diary.setup");
  const ruleText = useRuleText();
  const id = useId();
  const plan = planOf(template, settings, templates, defaults, services);
  // The same template again: its suggestions start unticked, so confirming changes nothing.
  const [again] = useState(() => settings.template === template.id);
  const [choices, setChoices] = useState<Record<string, Choice>>({});
  const [bad, setBad] = useState<string[]>([]);
  const form = useRef<HTMLFormElement>(null);

  const [state, run, saving] = useDiaryAction<SettingsState>(applyTemplateAction, (next) => {
    if (next.status === "applied") onApplied(next);
  });

  const lengths = plan.suggestions.map(({ id: service, name, minutes }) => ({
    service,
    name,
    on: choices[service]?.on ?? !again,
    text: choices[service]?.text ?? String(minutes),
  }));
  const nothing = !plan.writesRules && !lengths.some((one) => one.on);
  const choose = (service: string, change: Choice) =>
    setChoices((now) => ({ ...now, [service]: { ...now[service], ...change } }));

  // The refusal is at the top, and the button that was pressed may be far below it.
  const warning = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (state.status === "changed") warning.current?.focus();
  }, [state]);

  useEffect(() => {
    if (bad.length > 0) {
      form.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus();
    }
  }, [bad]);

  function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const wrong = lengths.filter((one) => one.on && lengthOf(one.text) === null);
    setBad(wrong.map((one) => one.service));
    if (wrong.length === 0) run(new FormData(event.currentTarget));
  }

  return (
    <form ref={form} noValidate onSubmit={submit} className="flex max-w-3xl flex-col gap-4">
      <HiddenFields businessId={businessId} />
      <input type="hidden" name="template" value={template.id} />
      {/* What this review was made from: the action saves nothing when it is no longer so. */}
      <input type="hidden" name="seen" value={JSON.stringify(settings)} />

      {state.status === "changed" && (
        <Alert ref={warning} tabIndex={-1} tone="warning" role="alert">
          {t("changed")}
        </Alert>
      )}

      <Card className="flex flex-col gap-3" data-review="changes">
        <h2 className="text-h3 text-foreground">{t("changesTitle")}</h2>
        {plan.changes.length === 0 ? (
          <p className="text-sm text-muted-foreground">{t("noChanges")}</p>
        ) : (
          <dl className="flex flex-col">
            {plan.changes.map(({ key, from, to }) => (
              <div key={key} className="border-t py-2.5 first:border-t-0" data-rule={key}>
                <dt className="text-sm font-medium text-foreground">{names(key)}</dt>
                <dd className="mt-1 grid gap-x-6 gap-y-1 text-sm sm:grid-cols-2">
                  <span className="min-w-0 wrap-anywhere text-muted-foreground">
                    <span className="block text-caption">{t("now")}</span>
                    {ruleText(key, from)}
                  </span>
                  <span className="min-w-0 wrap-anywhere text-foreground">
                    <span className="block text-caption text-muted-foreground">{t("after")}</span>
                    {ruleText(key, to)}
                  </span>
                </dd>
              </div>
            ))}
          </dl>
        )}
      </Card>

      {plan.kept.length > 0 && (
        <Card className="flex flex-col gap-3" data-review="kept">
          <h2 className="text-h3 text-foreground">{t("keptTitle")}</h2>
          <dl className="flex flex-col">
            {plan.kept.map(({ key, current, offered }) => (
              <div key={key} className="border-t py-2.5 first:border-t-0" data-rule={key}>
                <dt className="text-sm font-medium text-foreground">{names(key)}</dt>
                <dd className="mt-1 text-sm wrap-anywhere">
                  <div>{ruleText(key, current)}</div>
                  <div className="text-muted-foreground">
                    {t.rich("offered", { value: () => <>{ruleText(key, offered)}</> })}
                  </div>
                </dd>
              </div>
            ))}
          </dl>
        </Card>
      )}

      {(plan.suggestions.length > 0 || plan.unmatched > 0) && (
        <Card className="flex flex-col gap-3" data-review="lengths">
          <h2 className="text-h3 text-foreground">{t("lengthsTitle")}</h2>
          {lengths.length > 0 && (
            <>
              <p className="text-small text-muted-foreground">{t("lengthsLead")}</p>
              <ul className="flex flex-col">
                {lengths.map(({ service, name, on, text }) => {
                  const wrong = bad.includes(service);
                  const error = `${id}-${service}-error`;
                  return (
                    <li key={service} className="border-t py-2 first:border-t-0">
                      <input type="hidden" name={`name-${service}`} value={name} />
                      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
                        <Checkbox
                          checked={on}
                          onChange={(event) => choose(service, { on: event.target.checked })}
                          className="min-w-0 flex-1 justify-start"
                        >
                          <span className="min-w-0 wrap-anywhere">
                            <bdi>{name}</bdi>
                          </span>
                        </Checkbox>
                        <span className="flex items-center gap-2">
                          <Input
                            // Sent only when ticked: a disabled field is not.
                            name={`length-${service}`}
                            aria-label={t("minutesLabel", { name })}
                            inputMode="numeric"
                            autoComplete="off"
                            dir="ltr"
                            className="w-24 rtl:text-end"
                            disabled={!on}
                            value={text}
                            onChange={(event) => choose(service, { text: event.target.value })}
                            {...(wrong && on
                              ? { "aria-invalid": true, "aria-describedby": error }
                              : {})}
                          />
                          <span aria-hidden="true" className="text-small text-muted-foreground">
                            {t("minutes")}
                          </span>
                        </span>
                      </div>
                      <FieldError id={error} role="alert">
                        {wrong && on ? t("badLength") : null}
                      </FieldError>
                    </li>
                  );
                })}
              </ul>
            </>
          )}
          {plan.unmatched > 0 && (
            <div className="text-small text-muted-foreground">
              <p>{t("unmatched", { count: plan.unmatched })}</p>
              <ServicesLink businessId={businessId} text={t("unmatchedLink")} />
            </div>
          )}
        </Card>
      )}

      {nothing && <p className="text-sm text-muted-foreground">{t("nothing")}</p>}
      <DiaryStatus state={state} />
      {state.status === "unavailable" && (
        <p className="-mt-2 text-sm text-muted-foreground">{diary("form.kept")}</p>
      )}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" loading={saving} disabled={nothing}>
          {t("confirm")}
        </Button>
        <Button type="button" variant="secondary" disabled={saving} onClick={onBack}>
          {t("back")}
        </Button>
      </div>
    </form>
  );
}
