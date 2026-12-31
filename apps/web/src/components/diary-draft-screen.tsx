"use client";

import { useEffect, useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import {
  Alert,
  Badge,
  Button,
  buttonVariants,
  Card,
  cn,
  ConfirmDialog,
  PageHeader,
} from "@aibos/ui";
import type { DraftStatus, DraftView } from "../api/diary-draft";
import type { DiaryMode } from "../api/diary";
import {
  confirmDraftAction,
  discardDraftAction,
  setDraftPersonAction,
  type Confirmed,
  type DraftActionState,
} from "../business/diary-draft-actions";
import { draftRules, openNames, type RuleRow, type Week } from "../business/diary-draft";
import type { Rules, Template } from "../business/diary-settings";
import { diarySettingsPath, integrationsPath, staffPath } from "../business/sections";
import { getPathname } from "../i18n/navigation";
import {
  entriesOf,
  filled,
  ItemControls,
  ItemWords,
  useItemText,
  type Entry,
} from "./diary-draft-item";
import { MakeDraft, WRAPS } from "./diary-draft-make";
import { DraftResult } from "./diary-draft-result";
import { useTemplateText } from "./diary-settings-cards";
import { useRuleText, useSpan } from "./diary-settings-text";
import { DiaryStatus, useActionForm, useDiaryAction, useFocusBack } from "./diary-staff-status";

// The check screen of the draft of our diary (T351, "כבר מילאנו בשבילכם"): what waits for the owner first, then the
// team, the treatments and the rules, each saying where it came from. Nothing reaches the diary before the confirm,
// which the API refuses while an item is to check. Operators and viewers get a line and no action.

type Props = {
  businessId: string;
  // The owner or an administrator. Without it there is no status either: the API does not give one.
  manage: boolean;
  status: DraftStatus | null;
  templates: Template[];
  rules: Rules;
  defaults: Rules;
  mode: DiaryMode;
  // The salon's open days and hours, for "the same as the salon's".
  week: Week;
};

type Source = NonNullable<Entry["item"]["source"]>;

// Where a shown value came from; an open one says only that it waits.
function SourceBadge({ source, open }: { source: Source | null; open: boolean }) {
  const t = useTranslations("Diary.draft.badge");
  if (open) return <Badge tone="warning">{t("toCheck")}</Badge>;
  if (source === "setup") return <Badge tone="success">{t("setup")}</Badge>;
  if (source === "owner") return <Badge tone="success">{t("checked")}</Badge>;
  return source === "template" ? <Badge tone="neutral">{t("template")}</Badge> : null;
}

// Leaving a person of the Brain out of the draft, or taking them back: in the team, and on each of their open cards.
// When the button stays where it is, a failure or the answer leaves it the focus.
function PersonButton({
  businessId,
  person,
  onDone,
}: {
  businessId: string;
  person: DraftView["people"][number];
  onDone?: () => void;
}) {
  const t = useTranslations("Diary.draft.team");
  const form = useActionForm(businessId);
  const [state, run, pending] = useDiaryAction<DraftActionState>(setDraftPersonAction, (next) => {
    if (next.status === "person") onDone?.();
  });
  const press = useFocusBack(pending);
  return (
    <>
      <Button
        type="button"
        variant="ghost"
        className={cn("self-start", WRAPS)}
        loading={pending}
        aria-label={t(person.included ? "outNamed" : "backNamed", { name: person.name })}
        onClick={(event) => {
          press(event.currentTarget);
          run(form({ employee_id: person.employee_id, included: String(!person.included) }));
        }}
      >
        {t(person.included ? "out" : "back")}
      </Button>
      <DiaryStatus state={state} />
    </>
  );
}

type Shared = {
  businessId: string;
  view: DraftView;
  week: Week;
  openIds: Set<string>;
  onAnswered: (id: string, wasOpen: boolean) => void;
  // A person was left out from one of their open cards.
  onLeft: (employeeId: string) => void;
};

function OpenCard({
  entry,
  businessId,
  view,
  week,
  onAnswered,
  onLeft,
}: Omit<Shared, "openIds"> & { entry: Entry }) {
  const text = useItemText(view.treatments);
  const person =
    entry.kind === "hours" || entry.kind === "services"
      ? view.people.find((one) => entry.id.endsWith(one.employee_id))
      : undefined;
  return (
    <li
      className="flex min-w-0 flex-col gap-2 rounded-xl border border-warning/30 bg-card p-4 has-[[data-editor]]:col-span-full"
      data-open-item={entry.id}
    >
      <h3 tabIndex={-1} className="text-h3 wrap-anywhere text-foreground">
        {text.question(entry)}
      </h3>
      <ItemWords entry={entry} />
      {filled(entry) && <div className="text-sm wrap-anywhere">{text.value(entry)}</div>}
      <ItemControls
        businessId={businessId}
        entry={entry}
        open
        treatments={view.treatments}
        week={week}
        onAnswered={onAnswered}
        extra={
          person && (
            <PersonButton
              businessId={businessId}
              person={person}
              onDone={() => onLeft(person.employee_id)}
            />
          )
        }
      />
    </li>
  );
}

// One line of a list below: the value, where it came from and, once checked, "fix".
function Line({
  title,
  entry,
  businessId,
  view,
  week,
  openIds,
  onAnswered,
}: Shared & { title: React.ReactNode; entry: Entry }) {
  const text = useItemText(view.treatments);
  const open = openIds.has(entry.id);
  return (
    <div className="flex flex-col gap-1" data-item={entry.id}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0 flex-1 wrap-anywhere">
          <p className="font-medium text-foreground">{title}</p>
          <div className="text-muted-foreground">{text.value(entry)}</div>
        </div>
        <SourceBadge source={entry.item.source} open={open} />
      </div>
      {!open && (
        <ItemControls
          businessId={businessId}
          entry={entry}
          open={false}
          treatments={view.treatments}
          week={week}
          onAnswered={onAnswered}
        />
      )}
    </div>
  );
}

// A person of the Brain: what the diary has, what was filled, and leaving out who takes no customers.
function TeamMember({
  person,
  entries,
  ...shared
}: Shared & { person: DraftView["people"][number]; entries: Entry[] }) {
  const t = useTranslations("Diary.draft.team");
  const badge = useTranslations("Diary.draft.badge");
  const { businessId, view } = shared;
  const about = (["specialties", "notes"] as const).flatMap((key) =>
    person[key] ? [[key, person[key]] as const] : [],
  );

  return (
    <li
      className="flex flex-col gap-3 border-t py-3 first:border-t-0"
      data-person={person.already_there ? "there" : person.included ? "in" : "out"}
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0 wrap-anywhere">
          <h3 className="text-h3 text-foreground">
            <bdi>{person.name}</bdi>
          </h3>
          {person.role && (
            <p className="text-small text-muted-foreground">
              <bdi>{person.role}</bdi>
            </p>
          )}
        </div>
        {person.already_there ? (
          <Badge tone="neutral">{badge("already")}</Badge>
        ) : (
          <Badge tone="success">{badge("setup")}</Badge>
        )}
      </div>
      {person.already_there ? (
        <p className="text-muted-foreground">{t("already")}</p>
      ) : (
        <>
          {about.map(([key, value]) => (
            <p key={key} className="text-small wrap-anywhere text-muted-foreground">
              {t(key)}: <bdi>{value}</bdi>
            </p>
          ))}
          {person.included ? (
            entries.map((entry) => (
              <Line
                key={entry.id}
                {...shared}
                entry={entry}
                title={t(entry.kind === "hours" ? "hours" : "services")}
              />
            ))
          ) : (
            <p className="text-muted-foreground">{t("isOut")}</p>
          )}
          {person.included && view.treatments.length === 0 && (
            <p className="text-muted-foreground">{t("noTreatments")}</p>
          )}
          <PersonButton businessId={businessId} person={person} />
        </>
      )}
    </li>
  );
}

function RulesCard({
  rows,
  cancel,
  ...shared
}: Shared & { rows: RuleRow[]; cancel: Entry | undefined }) {
  const t = useTranslations("Diary.draft.rules");
  const badge = useTranslations("Diary.draft.badge");
  const names = useTranslations("Diary.setup.rules");
  const ruleText = useRuleText();
  const span = useSpan();
  const value = cancel?.kind === "cancel" ? cancel.item.value : null;
  const open = cancel !== undefined && shared.openIds.has(cancel.id);

  return (
    <Card className="flex flex-col gap-3" data-draft="rules">
      <h2 className="text-h2 text-foreground">{t("title")}</h2>
      <p className="text-small text-muted-foreground">{t("lead")}</p>
      <ul className="flex flex-col">
        {rows.map((row) => {
          const isCancel = row.key === "cancel_until_minutes" && cancel !== undefined;
          return (
            <li
              key={row.key}
              className="flex flex-col gap-1 border-t py-2.5 first:border-t-0"
              data-rule={row.key}
              data-item={isCancel ? cancel.id : undefined}
            >
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="min-w-0 flex-1 wrap-anywhere">
                  <p className="font-medium text-foreground">{names(row.key)}</p>
                  <div className="text-muted-foreground">{ruleText(row.key, row.value)}</div>
                </div>
                <div>
                  {isCancel && open ? (
                    <Badge tone="warning">{badge("toCheck")}</Badge>
                  ) : row.from === "cancel" ? (
                    <Badge tone="success">{badge("checked")}</Badge>
                  ) : (
                    <Badge tone="neutral">{badge(row.from)}</Badge>
                  )}
                </div>
              </div>
              {isCancel &&
                !open &&
                row.from === "kept" &&
                value !== null &&
                value !== row.value && (
                  <p className="text-small text-muted-foreground">
                    {t("ignored", { span: span(value) })}
                  </p>
                )}
              {isCancel && !open && (
                <ItemControls
                  businessId={shared.businessId}
                  entry={cancel}
                  open={false}
                  treatments={shared.view.treatments}
                  week={shared.week}
                  onAnswered={shared.onAnswered}
                />
              )}
            </li>
          );
        })}
      </ul>
    </Card>
  );
}

export function DiaryDraftScreen({
  businessId,
  manage,
  status,
  templates,
  rules,
  defaults,
  mode,
  week,
}: Props) {
  const t = useTranslations("Diary.draft");
  const templateText = useTemplateText();
  const locale = useLocale();
  const form = useActionForm(businessId);
  const view = status?.draft ?? null;
  const open = view?.state === "open" ? view : null;
  const confirmed = view?.state === "confirmed" ? view : null;
  const main = useRef<HTMLElement>(null);
  const title = useRef<HTMLHeadingElement>(null);

  const [result, setResult] = useState<Confirmed | null>(null);
  const [confirmation, confirm, confirming] = useDiaryAction<DraftActionState>(
    confirmDraftAction,
    (next) => {
      if (next.status !== "confirmed") return;
      // A second press adds nothing: what the first one added stays said, with the lengths as they are now.
      setResult((before) =>
        before
          ? {
              ...before,
              saved: [...before.saved, ...next.result.saved],
              failed: next.result.failed,
              skipped: next.result.skipped,
            }
          : next.result,
      );
    },
  );
  const [asking, setAsking] = useState(false);
  const [discarding, discard, discardPending] = useDiaryAction<DraftActionState>(
    discardDraftAction,
    () => setAsking(false),
  );

  // The names of what a refused confirm waits for, while they wait.
  const openIds = new Set(open?.open_items.map((one) => one.id) ?? []);
  const blocked =
    open && confirmation.status === "unchecked"
      ? openNames(
          open,
          confirmation.items.filter((id) => openIds.has(id)),
        )
      : [];
  const press = useFocusBack(confirming);
  const warning = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (confirmation.status === "unchecked") warning.current?.focus();
  }, [confirmation]);

  // After an answer the card is gone: the focus goes to the card now in its place (the one before, if it was last), or
  // to "all checked"; after a "fix" of a checked item, back to its button.
  const [answered, setAnswered] = useState<{ id: string; wasOpen: boolean; at: number } | null>(
    null,
  );
  const handled = useRef<object | null>(null);
  useEffect(() => {
    if (answered === null || handled.current === answered) return;
    // The page with the answer is not here yet.
    if (answered.wasOpen && view?.open_items.some((one) => one.id === answered.id)) return;
    handled.current = answered;
    const find = (selector: string) => main.current?.querySelector<HTMLElement>(selector);
    const cards = main.current?.querySelectorAll<HTMLElement>("[data-open-item] h3") ?? [];
    const target = answered.wasOpen
      ? (cards[Math.min(answered.at, cards.length - 1)] ?? find("[data-all-checked]"))
      : find(`[data-item="${answered.id}"] button`);
    target?.focus();
  }, [answered, view]);

  // A draft made or deleted is a new page under the same address: the focus goes to its title.
  const kind = view?.state ?? "none";
  const shownKind = useRef(kind);
  useEffect(() => {
    if (shownKind.current === kind) return;
    shownKind.current = kind;
    if (kind !== "confirmed") title.current?.focus();
  }, [kind]);

  const head = (heading: string, lead?: string, actions?: React.ReactNode) => (
    <PageHeader
      title={heading}
      description={lead}
      actions={actions}
      titleProps={{ ref: title, tabIndex: -1 }}
    />
  );
  const link = (href: string, label: string, primary = false) => (
    <a
      href={getPathname({ href, locale })}
      className={cn(buttonVariants({ variant: primary ? "default" : "secondary" }), WRAPS)}
    >
      {label}
    </a>
  );

  if (!manage || status === null) {
    return (
      <main className="flex flex-col gap-4">
        {head(t("titleStart"))}
        <p className="text-small text-muted-foreground" data-read-only>
          {t("readOnly")}
        </p>
      </main>
    );
  }

  if (view === null) {
    // "You stayed with Google" is no longer so once our diary is on.
    const before =
      status.state === "discarded" || (status.state === "declined" && mode !== "own")
        ? status.state
        : null;
    return (
      <main className="flex flex-col gap-4">
        {head(t("titleStart"))}
        {status.allowed ? (
          <Card className="flex max-w-2xl flex-col gap-3 text-sm" data-draft="start">
            {before && <p role="status">{t(`start.${before}`)}</p>}
            <p className="text-muted-foreground">{t("start.text")}</p>
            <MakeDraft businessId={businessId} label={t("start.button")} />
          </Card>
        ) : (
          <Alert tone="info">
            <p>{t("notHere")}</p>
          </Alert>
        )}
        <DiaryStatus state={confirmation} />
        <DiaryStatus state={discarding} />
      </main>
    );
  }

  const entries = entriesOf(view);
  // The draft's template is named only where it gives the rules: a template the owner chose stays (its lengths keep
  // their own label).
  const template =
    rules.template === null ? (templates.find((one) => one.id === view.template) ?? null) : null;
  const lengthNames = view.lengths.flatMap((one) => {
    const name = view.treatments.find((it) => it.service_id === one.service_id)?.name;
    return one.value === null || name === undefined ? [] : [{ id: one.service_id, name }];
  });
  const send = () =>
    confirm(form(Object.fromEntries(lengthNames.map(({ id, name }) => [`name-${id}`, name]))));
  const waiting = entries.filter((entry) => openIds.has(entry.id));
  const shared: Shared = {
    businessId,
    view,
    week,
    openIds,
    // Where the card stood when it was answered; a person left out takes all their cards, so from their first.
    onAnswered: (id, wasOpen) =>
      setAnswered({ id, wasOpen, at: waiting.findIndex((one) => one.id === id) }),
    onLeft: (employeeId) => {
      const at = waiting.findIndex((one) => one.id.endsWith(employeeId));
      if (at >= 0) setAnswered({ id: waiting[at]!.id, wasOpen: true, at });
    },
  };

  if (confirmed) {
    return (
      <main ref={main} className="flex flex-col gap-4">
        {head(t("titleDone"))}
        {result && (
          <div className="max-w-3xl">
            <DraftResult result={result} rules={rules} />
          </div>
        )}
        <Card className="flex max-w-3xl flex-col gap-3 text-sm" data-draft="done">
          <p>{t("done.text")}</p>
          {lengthNames.length > 0 && (
            <div className="flex flex-col items-start gap-2" data-draft="pending">
              <p>
                {t("done.pending")} <bdi>{lengthNames.map((one) => one.name).join(", ")}</bdi>
              </p>
              <Button
                type="button"
                variant="secondary"
                className={WRAPS}
                loading={confirming}
                onClick={(event) => {
                  press(event.currentTarget);
                  send();
                }}
              >
                {t("done.saveLengths")}
              </Button>
            </div>
          )}
          <DiaryStatus state={confirmation} />
          {mode === "own" && <p>{t("done.on")}</p>}
          <div className="flex flex-wrap gap-2">
            {mode === "google" && link(integrationsPath(businessId), t("done.switch"), true)}
            {link(staffPath(businessId), t("done.staff"))}
            {link(diarySettingsPath(businessId), t("done.settings"))}
          </div>
        </Card>
      </main>
    );
  }

  const cancel = entries.find((entry) => entry.kind === "cancel");
  const people = entries.filter((entry) => entry.kind === "hours" || entry.kind === "services");
  const rows = draftRules(
    template,
    rules,
    templates,
    defaults,
    cancel?.kind === "cancel" ? cancel.item.value : null,
  );

  return (
    <main ref={main} className="flex flex-col gap-4 text-sm">
      {head(
        t("title"),
        [template && t("template", { name: templateText(template.id).name }), t("lead")]
          .filter(Boolean)
          .join(" "),
        <div className="flex flex-wrap gap-2">
          <Button
            type="button"
            variant="secondary"
            className={WRAPS}
            disabled={confirming}
            onClick={() => setAsking(true)}
          >
            {t("discard")}
          </Button>
          <Button
            type="button"
            className={WRAPS}
            loading={confirming}
            onClick={(event) => {
              press(event.currentTarget);
              send();
            }}
          >
            {t("confirm")}
          </Button>
        </div>,
      )}
      <DiaryStatus state={confirmation} />
      <DiaryStatus state={discarding} />
      {blocked.length > 0 && (
        <Alert ref={warning} tabIndex={-1} tone="warning" role="alert" data-blocked>
          <p className="font-medium">{t("blocked")}</p>
          <ul className="list-disc ps-5">
            {blocked.map(({ id, kind: about, name }) => (
              <li key={id}>
                <button
                  type="button"
                  className="min-h-11 text-start font-medium text-brand underline md:min-h-0"
                  onClick={() =>
                    main.current?.querySelector<HTMLElement>(`[data-open-item="${id}"] h3`)?.focus()
                  }
                >
                  {t(`label.${about}`, { name: name ?? "" })}
                </button>
              </li>
            ))}
          </ul>
        </Alert>
      )}
      {view.reading !== "done" && waiting.length > 0 && (
        <Alert tone="info" data-reading={view.reading}>
          <p>{t(`reading.${view.reading}`)}</p>
        </Alert>
      )}

      {waiting.length === 0 ? (
        <Alert tone="success">
          <p tabIndex={-1} data-all-checked>
            {t("check.none")}
          </p>
        </Alert>
      ) : (
        <section
          aria-labelledby="draft-check"
          className="flex flex-col gap-3 rounded-xl bg-warning-soft p-4"
          data-draft="check"
        >
          <h2 id="draft-check" className="text-h2 text-foreground">
            {t("check.title", { count: waiting.length })}
          </h2>
          <p className="text-muted-foreground">{t("check.lead")}</p>
          <ul className="grid items-start gap-3 md:grid-cols-2 xl:grid-cols-3">
            {waiting.map((entry) => (
              <OpenCard key={entry.id} {...shared} entry={entry} />
            ))}
          </ul>
        </section>
      )}

      <div className="grid items-start gap-4 lg:grid-cols-2">
        <Card className="flex flex-col gap-3" data-draft="team">
          <h2 className="text-h2 text-foreground">{t("team.title")}</h2>
          {view.people.length === 0 ? (
            <p className="text-muted-foreground">{t("team.empty")}</p>
          ) : (
            <>
              <p className="text-small text-muted-foreground">{t("team.outHint")}</p>
              <ul className="flex flex-col">
                {view.people.map((person) => (
                  <TeamMember
                    key={person.employee_id}
                    {...shared}
                    person={person}
                    entries={people.filter((entry) => entry.id.endsWith(person.employee_id))}
                  />
                ))}
              </ul>
            </>
          )}
        </Card>
        <div className="flex min-w-0 flex-col gap-4">
          <Card className="flex flex-col gap-3" data-draft="treatments">
            <h2 className="text-h2 text-foreground">{t("treatments.title")}</h2>
            {view.treatments.length === 0 ? (
              <p className="text-muted-foreground">{t("treatments.empty")}</p>
            ) : (
              <ul className="flex flex-col">
                {view.treatments.map((treatment) => {
                  const entry = entries.find((one) => one.id === `length:${treatment.service_id}`);
                  return (
                    <li key={treatment.service_id} className="border-t py-2.5 first:border-t-0">
                      {entry ? (
                        <Line {...shared} entry={entry} title={<bdi>{treatment.name}</bdi>} />
                      ) : (
                        <div className="flex flex-wrap items-start justify-between gap-2">
                          <div className="min-w-0 flex-1 wrap-anywhere">
                            <p className="font-medium text-foreground">
                              <bdi>{treatment.name}</bdi>
                            </p>
                            <p className="text-muted-foreground">
                              {t("treatments.minutes", {
                                count: treatment.duration_minutes ?? 0,
                              })}
                            </p>
                          </div>
                          <SourceBadge source="setup" open={false} />
                        </div>
                      )}
                    </li>
                  );
                })}
              </ul>
            )}
          </Card>
          <RulesCard {...shared} rows={rows} cancel={cancel} />
        </div>
      </div>

      <ConfirmDialog
        open={asking}
        onCancel={() => setAsking(false)}
        onConfirm={() => discard(form())}
        loading={discardPending}
        title={t("discardDialog.title")}
        description={t("discardDialog.text")}
        confirmLabel={t("discardDialog.confirm")}
        cancelLabel={t("discardDialog.cancel")}
        tone="destructive"
      />
    </main>
  );
}
