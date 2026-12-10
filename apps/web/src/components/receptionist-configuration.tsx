"use client";

import { createContext, useContext, useEffect, useId, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import {
  Badge,
  Button,
  Card,
  cn,
  FieldHint,
  LockIcon,
  SegmentedControl,
  Select,
  Switch,
} from "@aibos/ui";
import {
  ACTIONS,
  CONDITIONS,
  MAX_RULES,
  OUTSIDE_HOURS,
  RULES_FIELD,
  rulesOf,
  rulesText,
  type Rule,
  type Switched,
} from "../business/receptionist-configuration";
import { DetailsForm } from "./details-form";
import { Fact, FormContext } from "./form-fields";
import type { FormValues } from "../business/details-forms";

// What the receptionist may do (T301): four cards of one form, with one Save and one undo. It is the typed
// configuration of the Brain (`receptionist-configuration.ts`), the one thing published for it. What the owner
// writes in her own words (tone, greeting, topics to avoid, more cases to hand over) is the form below it.

// Whether booking can happen at all: there is no calendar behind the receptionist in a real business yet, and
// the local demo calendar in the playground of a demo (T301 step 2).
export type Calendar = "demo" | "none";
const CalendarContext = createContext<Calendar>("none");

// One card: its name, what it is for (a role that may edit is told) and its rows.
function Group({
  id,
  title,
  hint,
  className,
  children,
}: {
  id: string;
  title: string;
  hint: string;
  className?: string;
  children: React.ReactNode;
}) {
  const { readOnly } = useContext(FormContext);
  return (
    <Card id={id} className={cn("scroll-mt-4", className)}>
      <h2 className="text-h3">{title}</h2>
      {!readOnly && <p className="mt-1 mb-4 text-small text-muted-foreground">{hint}</p>}
      {readOnly ? (
        <dl className="mt-4 flex flex-col gap-4">{children}</dl>
      ) : (
        <div className="flex flex-col gap-5">{children}</div>
      )}
    </Card>
  );
}

// One thing she may do: a switch, with what it means under it. A switch sends "true" when on and nothing when off.
function Permission({
  name,
  label,
  hint,
  extra,
}: {
  name: Switched;
  label: string;
  hint: string;
  extra?: React.ReactNode;
}) {
  const t = useTranslations("Receptionist.configuration");
  const { id, values, readOnly } = useContext(FormContext);
  const hintId = `${id}-${name}-hint`;
  if (readOnly) {
    return (
      <Fact label={label}>
        {t(values[name] === "true" ? "on" : "off")}
        {extra}
      </Fact>
    );
  }
  return (
    <div className="flex flex-col gap-1.5">
      <Switch
        name={name}
        value="true"
        defaultChecked={values[name] === "true"}
        aria-describedby={hintId}
      >
        <span className="text-sm font-medium">{label}</span>
      </Switch>
      <FieldHint id={hintId}>{hint}</FieldHint>
      {extra}
    </div>
  );
}

// The message is her way out when she cannot help, so it is on and cannot be switched off: it is drawn as a switch that
// is on and locked, and says why. It sends nothing.
function MessageAlways() {
  const t = useTranslations("Receptionist.configuration");
  const { id, readOnly } = useContext(FormContext);
  const hintId = `${id}-take_message-hint`;
  if (readOnly) return <Fact label={t("message.label")}>{t("always")}</Fact>;
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
        <Switch checked disabled readOnly aria-describedby={hintId} aria-label={t("message.label")}>
          <span className="text-sm font-medium">{t("message.label")}</span>
        </Switch>
        <Badge tone="brand">
          <LockIcon aria-hidden="true" className="size-3.5" />
          {t("always")}
        </Badge>
      </div>
      <FieldHint id={hintId}>{t("message.hint")}</FieldHint>
    </div>
  );
}

// Whether she can book: the line says what is behind it, so that a switch that is on never promises a calendar that is
// not there.
function CalendarLine() {
  const t = useTranslations("Receptionist.configuration.calendar");
  const calendar = useContext(CalendarContext);
  return (
    <p className="flex items-start gap-2 text-small text-muted-foreground" data-calendar={calendar}>
      <Badge tone={calendar === "demo" ? "brand" : "neutral"}>{t(`${calendar}.badge`)}</Badge>
      <span>{t(`${calendar}.line`)}</span>
    </p>
  );
}

// The conditions that have no rule yet are the ones a new rule can be about; one rule per condition.
function RuleRow({
  rule,
  taken,
  index,
  onChange,
  onRemove,
}: {
  rule: Rule;
  taken: readonly string[];
  index: number;
  onChange: (rule: Rule) => void;
  onRemove: () => void;
}) {
  const t = useTranslations("Receptionist.configuration.rules");
  const id = useId();
  return (
    <li className="flex flex-wrap items-end gap-3 rounded-lg border bg-muted/30 p-3">
      <div className="flex min-w-48 flex-1 flex-col gap-1.5">
        <label htmlFor={`${id}-condition`} className="text-small font-medium">
          {t("whenLabel")}
        </label>
        <Select
          id={`${id}-condition`}
          value={rule.condition}
          onChange={(event) =>
            onChange({ ...rule, condition: event.target.value as Rule["condition"] })
          }
        >
          {CONDITIONS.filter((c) => c === rule.condition || !taken.includes(c)).map((c) => (
            <option key={c} value={c}>
              {t(`conditions.${c}`)}
            </option>
          ))}
        </Select>
      </div>
      <div className="flex min-w-40 flex-1 flex-col gap-1.5">
        <label htmlFor={`${id}-action`} className="text-small font-medium">
          {t("thenLabel")}
        </label>
        <Select
          id={`${id}-action`}
          value={rule.action}
          onChange={(event) => onChange({ ...rule, action: event.target.value as Rule["action"] })}
        >
          {ACTIONS.map((a) => (
            <option key={a} value={a}>
              {t(`actions.${a}`)}
            </option>
          ))}
        </Select>
      </div>
      <Button
        type="button"
        variant="outline"
        onClick={onRemove}
        aria-label={t("remove", { condition: t(`conditions.${rule.condition}`) })}
        data-rule={index}
      >
        {t("removeShort")}
      </Button>
    </li>
  );
}

// The typed rules. The form sends one field, `handoff_rules`, the pairs as text; adding or removing a rule is not
// a change of a field, so the form is told after it (it shows "not saved" and keeps what was typed).
function Rules() {
  const t = useTranslations("Receptionist.configuration.rules");
  const { values, readOnly } = useContext(FormContext);
  const [rules, setRules] = useState<Rule[]>(() => rulesOf(values[RULES_FIELD]));
  const field = useRef<HTMLInputElement>(null);
  const first = useRef(true);
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    field.current?.dispatchEvent(new Event("change", { bubbles: true }));
  }, [rules]);
  const taken = rules.map((rule) => rule.condition);
  const free = CONDITIONS.find((c) => !taken.includes(c));
  if (readOnly) {
    return rules.length === 0 ? (
      <Fact label={t("title")}>{t("none")}</Fact>
    ) : (
      <>
        {rules.map((rule) => (
          <Fact key={rule.condition} label={t(`conditions.${rule.condition}`)}>
            {t(`actions.${rule.action}`)}
          </Fact>
        ))}
      </>
    );
  }
  return (
    <div className="flex flex-col gap-3">
      <input ref={field} type="hidden" name={RULES_FIELD} value={rulesText(rules)} />
      {rules.length === 0 ? (
        <p className="text-sm text-muted-foreground">{t("none")}</p>
      ) : (
        <ul className="flex flex-col gap-3">
          {rules.map((rule, index) => (
            <RuleRow
              key={rule.condition}
              rule={rule}
              index={index}
              taken={taken}
              onChange={(next) => setRules(rules.map((one, at) => (at === index ? next : one)))}
              onRemove={() => setRules(rules.filter((_, at) => at !== index))}
            />
          ))}
        </ul>
      )}
      <div className="flex flex-wrap items-center gap-3">
        <Button
          type="button"
          variant="outline"
          disabled={free === undefined || rules.length >= MAX_RULES}
          onClick={() => free && setRules([...rules, { condition: free, action: "hand_off" }])}
        >
          {t("add")}
        </Button>
        {free === undefined && <p className="text-small text-muted-foreground">{t("allUsed")}</p>}
      </div>
    </div>
  );
}

function OutsideHours() {
  const t = useTranslations("Receptionist.configuration.outside");
  const { id, values, readOnly } = useContext(FormContext);
  const value = values.outside_hours ?? "as_usual";
  const label = `${id}-outside-label`;
  const hint = `${id}-outside-hint`;
  if (readOnly) {
    return <Fact label={t("label")}>{t(`options.${value as "as_usual"}`)}</Fact>;
  }
  return (
    <div className="flex flex-col gap-1.5">
      <p id={label} className="text-small font-medium">
        {t("label")}
      </p>
      <SegmentedControl
        name="outside_hours"
        aria-labelledby={label}
        aria-describedby={hint}
        className="w-fit max-w-full"
        defaultValue={value}
        options={OUTSIDE_HOURS.map((option) => ({ value: option, label: t(`options.${option}`) }))}
      />
      <FieldHint id={hint}>
        {OUTSIDE_HOURS.map((option) => t(`hints.${option}`)).join(" ")}
      </FieldHint>
    </div>
  );
}

export function ConfigurationFields() {
  const t = useTranslations("Receptionist.configuration");
  return (
    <div className="grid items-start gap-4 lg:grid-cols-2">
      <Group
        id="receptionist-permissions"
        title={t("permissions.title")}
        hint={t("permissions.hint")}
      >
        <MessageAlways />
        <Permission name="handoff" label={t("handoff.label")} hint={t("handoff.hint")} />
        <Permission name="capture_lead" label={t("lead.label")} hint={t("lead.hint")} />
        <Permission
          name="book"
          label={t("book.label")}
          hint={t("book.hint")}
          extra={<CalendarLine />}
        />
      </Group>
      <div className="flex flex-col gap-4">
        <Group id="receptionist-upselling" title={t("upselling.title")} hint={t("upselling.hint")}>
          <Permission
            name="upselling"
            label={t("upselling.label")}
            hint={t("upselling.switchHint")}
          />
        </Group>
        <Group id="receptionist-outside" title={t("outside.title")} hint={t("outside.hint")}>
          <OutsideHours />
        </Group>
      </div>
      <Group
        id="receptionist-rules"
        title={t("rules.title")}
        hint={t("rules.hint")}
        className="lg:col-span-2"
      >
        <Rules />
      </Group>
    </div>
  );
}

// The form, with the calendar line's answer: a client component of its own because `DetailsForm` takes its fields
// as a component, which cannot carry a value from the page.
export function ConfigurationForm({
  businessId,
  stored,
  readOnly,
  calendar,
}: {
  businessId: string;
  stored: FormValues;
  readOnly: boolean;
  calendar: Calendar;
}) {
  return (
    <CalendarContext value={calendar}>
      <DetailsForm
        form="configuration"
        businessId={businessId}
        stored={stored}
        readOnly={readOnly}
        fields={ConfigurationFields}
      />
    </CalendarContext>
  );
}
