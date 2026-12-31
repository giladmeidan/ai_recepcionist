"use client";

import { createContext, useContext, useEffect, useId, useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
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
import type { Calendar as BrainCalendar } from "../api/brain";
import { integrationsPath } from "../business/sections";
import { getPathname } from "../i18n/navigation";
import { DetailsForm } from "./details-form";
import { Fact, FormContext } from "./form-fields";
import type { FormValues } from "../business/details-forms";

// What the receptionist may do (T301): four cards of one form, with one Save and one undo. It is the typed
// configuration of the Brain (`receptionist-configuration.ts`), the one thing published for it. What the owner
// writes in her own words (tone, greeting, topics to avoid, more cases to hand over) is the form below it.

// Whether booking can happen at all: the business's Google Calendar (T303: connected, or needing a reconnect), our own
// diary (T352), the local demo calendar in the playground of a demo (T301 step 2), or none.
export type Calendar = BrainCalendar;
const CalendarContext = createContext<Calendar>("none");
const CalendarBusiness = createContext<string>("");
const BADGE_TONE = {
  google: "brand",
  demo: "brand",
  diary: "brand",
  needs_reconnect: "danger",
  none: "neutral",
} as const;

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
  onToggle,
}: {
  name: Switched;
  label: string;
  hint: string;
  extra?: React.ReactNode;
  // Told when the switch is turned, by what else on the page depends on it.
  onToggle?: (on: boolean) => void;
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
        onChange={onToggle && ((event) => onToggle(event.target.checked))}
      >
        <span className="text-sm font-medium">{label}</span>
      </Switch>
      <FieldHint id={hintId}>{hint}</FieldHint>
      {extra}
    </div>
  );
}

// The message is her way out when she cannot help, so it is on and cannot be switched off: it is drawn as a switch that
// is on and locked, and says why. It sends nothing. It is `aria-disabled`, not `disabled`: a disabled control is dimmed
// to half, and this one is on and meant to look it; the lock badge says that it is fixed.
function MessageAlways() {
  const t = useTranslations("Receptionist.configuration");
  const { id, readOnly } = useContext(FormContext);
  const hintId = `${id}-take_message-hint`;
  if (readOnly) return <Fact label={t("message.label")}>{t("always")}</Fact>;
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
        <Switch
          checked
          readOnly
          aria-disabled="true"
          aria-describedby={hintId}
          aria-label={t("message.label")}
          className="cursor-default"
        >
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
// A Google Calendar that needs reconnecting links to "חיבורים", where it is reconnected.
function CalendarLine() {
  const t = useTranslations("Receptionist.configuration.calendar");
  const locale = useLocale();
  const calendar = useContext(CalendarContext);
  const businessId = useContext(CalendarBusiness);
  return (
    <p className="flex items-start gap-2 text-small text-muted-foreground" data-calendar={calendar}>
      <Badge tone={BADGE_TONE[calendar]}>{t(`${calendar}.badge`)}</Badge>
      <span>
        {t(`${calendar}.line`)}
        {calendar === "needs_reconnect" && businessId && (
          <>
            {" "}
            <a
              href={getPathname({ href: integrationsPath(businessId), locale })}
              className="font-medium text-brand underline underline-offset-4 hover:text-brand-hover"
            >
              {t("toIntegrations")}
            </a>
          </>
        )}
      </span>
    </p>
  );
}

// The conditions that have no rule yet are the ones a new rule can be about; one rule per condition. A rule has a key
// of its own (not its condition, which the owner changes in the row: the row would be drawn again and lose the focus).
type Keyed = { key: number; rule: Rule };

function RuleRow({
  item,
  taken,
  handoffOn,
  onChange,
  onRemove,
}: {
  item: Keyed;
  taken: readonly string[];
  // Whether handing over to a person is switched on above; off, a rule that hands over is not in effect.
  handoffOn: boolean;
  onChange: (rule: Rule) => void;
  onRemove: () => void;
}) {
  const t = useTranslations("Receptionist.configuration.rules");
  const id = useId();
  const { rule } = item;
  const idle = !handoffOn && rule.action === "hand_off";
  const noteId = `${id}-note`;
  return (
    <li
      className="flex flex-wrap items-end gap-3 rounded-lg border bg-muted/30 p-3"
      data-rule={item.key}
    >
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
          aria-describedby={idle ? noteId : undefined}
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
        data-remove={item.key}
      >
        {t("removeShort")}
      </Button>
      {idle && (
        <p id={noteId} className="basis-full text-small text-muted-foreground">
          {t("handoffOff")}
        </p>
      )}
    </li>
  );
}

// The typed rules. The form sends one field, `handoff_rules`, the pairs as text; adding or removing a rule is not
// a change of a field the form can see (React sends no change event for a hidden input), so the form is told after it (it shows "not saved" and keeps what was typed). The focus goes
// to the new rule, or after a removal to the next one (or the add button), and a status line says what happened.
function Rules({ handoffOn }: { handoffOn: boolean }) {
  const t = useTranslations("Receptionist.configuration.rules");
  const { values, readOnly, edited } = useContext(FormContext);
  const [stored] = useState(() => rulesOf(values[RULES_FIELD]));
  const next = useRef(stored.length);
  const [items, setItems] = useState<Keyed[]>(() => stored.map((rule, key) => ({ key, rule })));
  const [said, setSaid] = useState("");
  const list = useRef<HTMLUListElement>(null);
  const add = useRef<HTMLButtonElement>(null);
  const first = useRef(true);
  // Where the focus goes after the rules changed: a rule's key (its condition) or the add button.
  const focus = useRef<{ row: number } | "add" | null>(null);
  const rules = items.map((item) => item.rule);
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    edited?.();
    const target = focus.current;
    focus.current = null;
    if (target === "add") add.current?.focus();
    else if (target)
      list.current?.querySelector<HTMLElement>(`[data-rule="${target.row}"] select`)?.focus();
  }, [items]); // eslint-disable-line react-hooks/exhaustive-deps -- only a change of the rules is an edit
  const taken = rules.map((rule) => rule.condition);
  const free = CONDITIONS.find((c) => !taken.includes(c));
  if (readOnly) {
    return items.length === 0 ? (
      <Fact label={t("title")}>{t("none")}</Fact>
    ) : (
      <>
        {items.map(({ key, rule }) => (
          <Fact key={key} label={t(`conditions.${rule.condition}`)}>
            {t(`actions.${rule.action}`)}
          </Fact>
        ))}
      </>
    );
  }
  const remove = (at: number) => {
    const rest = items.filter((_, index) => index !== at);
    const near = rest[Math.min(at, rest.length - 1)];
    focus.current = near ? { row: near.key } : "add";
    setSaid(t("removed"));
    setItems(rest);
  };
  return (
    <div className="flex flex-col gap-3">
      <input type="hidden" name={RULES_FIELD} value={rulesText(rules)} />
      {items.length === 0 ? (
        <p className="text-sm text-muted-foreground">{t("none")}</p>
      ) : (
        <ul ref={list} className="flex flex-col gap-3">
          {items.map((item, index) => (
            <RuleRow
              key={item.key}
              item={item}
              taken={taken}
              handoffOn={handoffOn}
              onChange={(rule) => {
                setSaid("");
                setItems(items.map((one, at) => (at === index ? { ...one, rule } : one)));
              }}
              onRemove={() => remove(index)}
            />
          ))}
        </ul>
      )}
      <div className="flex flex-wrap items-center gap-3">
        <Button
          ref={add}
          type="button"
          variant="outline"
          disabled={free === undefined || items.length >= MAX_RULES}
          onClick={() => {
            if (!free) return;
            const key = next.current++;
            focus.current = { row: key };
            setSaid(t("added"));
            setItems([...items, { key, rule: { condition: free, action: "hand_off" } }]);
          }}
        >
          {t("add")}
        </Button>
        {free === undefined && <p className="text-small text-muted-foreground">{t("allUsed")}</p>}
      </div>
      <p role="status" className="sr-only">
        {said}
      </p>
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
  const { values } = useContext(FormContext);
  // The handoff switch is read by the rules below it: with it off, a rule that hands over is not in effect.
  const [handoffOn, setHandoffOn] = useState(values.handoff === "true");
  return (
    <div className="grid items-start gap-4 lg:grid-cols-2">
      <Group
        id="receptionist-permissions"
        title={t("permissions.title")}
        hint={t("permissions.hint")}
      >
        <MessageAlways />
        <Permission
          name="handoff"
          label={t("handoff.label")}
          hint={t("handoff.hint")}
          onToggle={setHandoffOn}
        />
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
        <Rules handoffOn={handoffOn} />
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
      <CalendarBusiness value={businessId}>
        <DetailsForm
          form="configuration"
          businessId={businessId}
          stored={stored}
          readOnly={readOnly}
          fields={ConfigurationFields}
        />
      </CalendarBusiness>
    </CalendarContext>
  );
}
