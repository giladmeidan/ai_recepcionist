"use client";

import { useEffect, useId, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { Button, Checkbox, FieldError, Input, Label } from "@aibos/ui";
import type { DraftView } from "../api/diary-draft";
import { answerDraftAction, type DraftActionState } from "../business/diary-draft-actions";
import {
  cancelHoursText,
  cancelMinutesOf,
  daysOfShifts,
  fillSalonHours,
  groupDays,
  shiftsOfDays,
  type Week,
} from "../business/diary-draft";
import { checkDraft, WEEKDAYS, type DayDraft, type Problems } from "../business/diary-form";
import { lengthOf } from "../business/diary-settings";
import { useDayName } from "./day-name";
import { useSpan } from "./diary-settings-text";
import { WRAPS } from "./diary-draft-make";
import { DiaryStatus, useActionForm, useDiaryAction, useFocusBack } from "./diary-staff-status";
import { Times } from "./diary-text";
import { WeekFields } from "./diary-week-fields";

// One item of the draft (T351): what it says, the words it came from, "right" and "fix". An answer is always the whole
// value, so an incomplete one has no "right".

type Item<K extends keyof DraftView> = NonNullable<DraftView[K]>;
type Person = Item<"people">[number];

export type Entry =
  | { kind: "hours"; id: string; name: string; about: string; item: NonNullable<Person["hours"]> }
  | {
      kind: "services";
      id: string;
      name: string;
      about: string;
      item: NonNullable<Person["services"]>;
    }
  | { kind: "cancel"; id: string; name: string; item: Item<"cancel"> }
  | { kind: "length"; id: string; name: string; item: Item<"lengths">[number] };

const aboutOf = (person: Person) => [person.specialties, person.notes].filter(Boolean).join(" · ");

// Every item there is: a person's (not of one the diary has, or who was left out), the cancel limit, the lengths.
export function entriesOf(view: DraftView): Entry[] {
  const people = view.people.flatMap((person): Entry[] => {
    if (person.already_there || !person.included) return [];
    const own = { name: person.name, about: aboutOf(person) };
    return [
      ...(person.hours
        ? [{ kind: "hours" as const, id: person.hours.id, item: person.hours, ...own }]
        : []),
      ...(person.services
        ? [{ kind: "services" as const, id: person.services.id, item: person.services, ...own }]
        : []),
    ];
  });
  const cancel: Entry[] = view.cancel
    ? [{ kind: "cancel", id: view.cancel.id, name: "", item: view.cancel }]
    : [];
  const lengths: Entry[] = view.lengths.map((item) => ({
    kind: "length",
    id: item.id,
    name: view.treatments.find((one) => one.service_id === item.service_id)?.name ?? "",
    item,
  }));
  return [...people, ...cancel, ...lengths];
}

// Whether anything is filled in, whole or not.
export const filled = (entry: Entry): boolean =>
  Array.isArray(entry.item.value) ? entry.item.value.length > 0 : entry.item.value !== null;

// Whether the value is a whole one, which "right" can send.
function complete(entry: Entry): boolean {
  switch (entry.kind) {
    case "hours":
      return entry.item.value.length > 0 && entry.item.value.every((shift) => shift.starts_at);
    case "services":
      return entry.item.value.length > 0;
    default:
      return entry.item.value !== null;
  }
}

function answerOf(entry: Entry) {
  switch (entry.kind) {
    case "hours":
      return {
        hours: entry.item.value.map(({ weekday, starts_at, ends_at }) => ({
          weekday,
          starts_at,
          ends_at,
        })),
      };
    case "services":
      return { service_ids: entry.item.value };
    default:
      return { minutes: entry.item.value };
  }
}

export function useItemText(treatments: DraftView["treatments"]) {
  const t = useTranslations("Diary.draft");
  const minutes = useTranslations("Diary.draft.treatments");
  const span = useSpan();
  const dayName = useDayName();
  const names = (ids: string[]) =>
    treatments.filter((one) => ids.includes(one.service_id)).map((one) => one.name);

  return {
    label: (entry: Entry) => t(`label.${entry.kind}`, { name: entry.name }),
    question(entry: Entry): string {
      const { name } = entry;
      switch (entry.kind) {
        case "hours": {
          if (entry.item.value.length === 0) return t("question.noHours", { name });
          return complete(entry) ? t("question.hours", { name }) : t("question.times", { name });
        }
        case "services":
          return entry.item.value.length === 0
            ? t("question.noServices", { name })
            : t("question.services", { name });
        case "cancel": {
          const { value } = entry.item;
          if (value === null) return t("question.noCancel");
          return value === 0
            ? t("question.cancelAtStart")
            : t("question.cancel", { span: span(value) });
        }
        case "length":
          return t("question.length", { name });
      }
    },
    // A day nobody gave times for says so; nothing at all says it is not filled.
    value(entry: Entry): React.ReactNode {
      const empty = <span className="text-muted-foreground">{t("value.empty")}</span>;
      switch (entry.kind) {
        case "hours": {
          if (entry.item.value.length === 0) return empty;
          return groupDays(entry.item.value).map((group) => (
            <span key={group.weekdays[0]} className="block">
              {group.weekdays.map((weekday) => dayName({ weekday })).join(", ")}
              {" · "}
              {group.times.length === 0
                ? t("value.noTimes")
                : group.times.map(([from, to], i) => (
                    <span key={from}>
                      {i > 0 && ", "}
                      <Times from={from} to={to} />
                    </span>
                  ))}
              {group.part && ` (${t("value.partDay")})`}
            </span>
          ));
        }
        case "services":
          return entry.item.value.length === 0 ? (
            empty
          ) : (
            <bdi>{names(entry.item.value).join(", ")}</bdi>
          );
        case "cancel": {
          const { value } = entry.item;
          if (value === null) return empty;
          return value === 0 ? t("value.atStart") : t("value.before", { span: span(value) });
        }
        case "length":
          if (entry.item.value !== null) {
            return minutes("minutes", { count: entry.item.value });
          }
          return entry.item.to_check ? empty : t("value.noLength");
      }
    },
  };
}

// The words an item came from; for an empty one, what the owner did write, or that nobody said.
export function ItemWords({ entry }: { entry: Entry }) {
  const t = useTranslations("Diary.draft.words");
  const quote = (key: "said" | "policy" | "unread", words: string) => (
    <p className="text-small wrap-anywhere text-muted-foreground" data-words>
      {t.rich(key, { words: () => <bdi>{words}</bdi> })}
    </p>
  );
  const { item } = entry;
  // The owner's answer waits again: what it stood beside changed. What is written now is shown.
  if (item.source === "owner" && item.to_check) {
    return (
      <>
        <p className="text-small text-muted-foreground">{t("changed")}</p>
        {entry.kind === "cancel" && quote("policy", entry.item.statement)}
        {(entry.kind === "hours" || entry.kind === "services") &&
          entry.about &&
          quote("said", entry.about)}
      </>
    );
  }
  if (item.words) return quote(entry.kind === "cancel" ? "policy" : "said", item.words);
  if (entry.kind === "cancel" && item.source === null) return quote("policy", entry.item.statement);
  if (item.source !== null) return null;
  if ((entry.kind === "hours" || entry.kind === "services") && entry.about) {
    return quote("unread", entry.about);
  }
  return <p className="text-small text-muted-foreground">{t("nobody")}</p>;
}

type EditorProps = {
  pending: boolean;
  refused: boolean;
  onSend: (answer: object) => void;
  onCancel: () => void;
};

// A form of one item: its fields, what is wrong with them, save and back. The first field takes the focus, and after
// a refusal the first wrong one.
function EditorForm({
  pending,
  refused,
  problem,
  attempt,
  onSubmit,
  onCancel,
  children,
}: {
  pending: boolean;
  refused: boolean;
  problem: string | null;
  // Counts the presses of "save" that found something wrong, so the focus moves each time.
  attempt: number;
  onSubmit: () => void;
  onCancel: () => void;
  children: React.ReactNode;
}) {
  const t = useTranslations("Diary.draft");
  const form = useRef<HTMLFormElement>(null);
  const id = useId();
  const press = useFocusBack(pending);
  useEffect(() => {
    form.current?.querySelector<HTMLElement>('[aria-invalid="true"], input')?.focus();
  }, [attempt]);

  return (
    <form
      ref={form}
      noValidate
      data-editor
      className="flex flex-col gap-3"
      onSubmit={(event) => {
        event.preventDefault();
        onSubmit();
      }}
    >
      {children}
      <FieldError id={id} role="alert">
        {problem ?? (refused ? t("editor.refused") : null)}
      </FieldError>
      <div className="flex flex-wrap gap-2">
        <Button
          type="submit"
          variant="secondary"
          className={WRAPS}
          loading={pending}
          onClick={(event) => press(event.currentTarget)}
        >
          {t("actions.save")}
        </Button>
        <Button
          type="button"
          variant="ghost"
          className={WRAPS}
          disabled={pending}
          onClick={onCancel}
        >
          {t("actions.cancel")}
        </Button>
      </div>
    </form>
  );
}

function HoursEditor({
  entry,
  week,
  ...editor
}: EditorProps & { entry: Extract<Entry, { kind: "hours" }>; week: Week }) {
  const t = useTranslations("Diary.draft.editor");
  const dayName = useDayName();
  const id = useId();
  const [days, setDays] = useState<DayDraft[]>(() => daysOfShifts(entry.item.value));
  const [problems, setProblems] = useState<Problems>({});
  const [none, setNone] = useState(false);
  const [skipped, setSkipped] = useState<number[]>([]);
  const [attempt, setAttempt] = useState(0);
  const partDays = entry.item.value.filter((one) => one.part_of_day).map((one) => one.weekday);

  function submit() {
    const noDays = days.every((day) => !day.on);
    const found = checkDraft({ name: "-", serviceIds: [], days });
    setNone(noDays);
    setProblems(found);
    if (noDays || Object.keys(found).length > 0) setAttempt((count) => count + 1);
    else editor.onSend({ hours: shiftsOfDays(days) });
  }

  return (
    <EditorForm {...editor} problem={none ? t("noDays") : null} attempt={attempt} onSubmit={submit}>
      {Object.keys(week).length > 0 && (
        <Button
          type="button"
          variant="secondary"
          className={`self-start ${WRAPS}`}
          onClick={() => {
            const filled = fillSalonHours(days, partDays, week);
            setDays(filled.days);
            setSkipped(filled.skipped);
            setProblems({});
            setNone(false);
          }}
        >
          {t("salon")}
        </Button>
      )}
      <p role="status" className={skipped.length > 0 ? "text-small" : "sr-only"}>
        {skipped.length > 0 &&
          t("skipped", {
            days: WEEKDAYS.filter((day) => skipped.includes(day))
              .map((weekday) => dayName({ weekday }))
              .join(", "),
          })}
      </p>
      <div className="flex min-w-0 flex-col">
        <WeekFields
          id={id}
          days={days}
          problems={problems}
          onDay={(weekday, change) =>
            setDays((now) => now.map((day, i) => (i === weekday ? { ...day, ...change } : day)))
          }
        />
      </div>
    </EditorForm>
  );
}

export function ServicesEditor({
  entry,
  treatments,
  ...editor
}: EditorProps & {
  entry: Extract<Entry, { kind: "services" }>;
  treatments: DraftView["treatments"];
}) {
  const t = useTranslations("Diary.draft");
  const [chosen, setChosen] = useState<string[]>(entry.item.value);
  const [none, setNone] = useState(false);
  const [attempt, setAttempt] = useState(0);

  return (
    <EditorForm
      {...editor}
      problem={none ? t("editor.noServices") : null}
      attempt={attempt}
      onSubmit={() => {
        setNone(chosen.length === 0);
        if (chosen.length === 0) setAttempt((count) => count + 1);
        else editor.onSend({ service_ids: chosen });
      }}
    >
      <fieldset>
        <legend className="sr-only">{t("label.services", { name: entry.name })}</legend>
        <ul className="grid gap-x-6 sm:grid-cols-2">
          {treatments.map(({ service_id: service, name }) => (
            <li key={service} className="min-w-0">
              <Checkbox
                checked={chosen.includes(service)}
                onChange={(event) => {
                  const on = event.target.checked;
                  setChosen((now) =>
                    on ? [...now, service] : now.filter((one) => one !== service),
                  );
                }}
              >
                <span className="min-w-0 py-1 wrap-anywhere">
                  <bdi>{name}</bdi>
                </span>
              </Checkbox>
            </li>
          ))}
        </ul>
      </fieldset>
    </EditorForm>
  );
}

// The cancel limit, in hours as the owner says it, or a length in minutes.
export function NumberEditor({
  entry,
  ...editor
}: EditorProps & { entry: Extract<Entry, { kind: "cancel" | "length" }> }) {
  const t = useTranslations("Diary.draft.editor");
  const id = useId();
  const cancel = entry.kind === "cancel";
  const [text, setText] = useState(() =>
    cancel ? cancelHoursText(entry.item.value) : String(entry.item.value ?? ""),
  );
  const [bad, setBad] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const press = useFocusBack(editor.pending);

  return (
    <EditorForm
      {...editor}
      problem={null}
      attempt={attempt}
      onSubmit={() => {
        const value = cancel ? cancelMinutesOf(text) : lengthOf(text);
        setBad(value === null);
        if (value === null) setAttempt((count) => count + 1);
        else editor.onSend({ minutes: value });
      }}
    >
      <div className="flex flex-col items-start gap-1.5">
        <Label htmlFor={id}>{t(cancel ? "cancel" : "minutes")}</Label>
        <Input
          id={id}
          inputMode={cancel ? "decimal" : "numeric"}
          autoComplete="off"
          dir="ltr"
          className="w-28 rtl:text-end"
          value={text}
          onChange={(event) => setText(event.target.value)}
          {...(bad ? { "aria-invalid": true, "aria-describedby": `${id}-error` } : {})}
        />
        <FieldError id={`${id}-error`} role="alert">
          {bad ? t(cancel ? "badCancel" : "badMinutes") : null}
        </FieldError>
      </div>
      {!cancel && (
        <div className="flex flex-col items-start gap-1">
          <Button
            type="button"
            variant="secondary"
            className={WRAPS}
            disabled={editor.pending}
            onClick={(event) => {
              press(event.currentTarget);
              editor.onSend({ minutes: null });
            }}
          >
            {t("noLength")}
          </Button>
          <p className="text-small text-muted-foreground">{t("noLengthHint")}</p>
        </div>
      )}
    </EditorForm>
  );
}

// "Right" (only for an open item with a whole value) and "fix", which opens the item's form in place.
export function ItemControls({
  businessId,
  entry,
  open,
  treatments,
  week,
  onAnswered,
  extra,
}: {
  businessId: string;
  entry: Entry;
  // The item waits for the owner.
  open: boolean;
  treatments: DraftView["treatments"];
  week: Week;
  onAnswered: (id: string, wasOpen: boolean) => void;
  // What else stands in the row of buttons.
  extra?: React.ReactNode;
}) {
  const t = useTranslations("Diary.draft.actions");
  const words = useTranslations("Diary.draft");
  const text = useItemText(treatments);
  const form = useActionForm(businessId);
  const [editing, setEditing] = useState(false);
  const fix = useRef<HTMLButtonElement>(null);
  const [left, setLeft] = useState(0);
  const [state, run, pending, reset] = useDiaryAction<DraftActionState>(
    answerDraftAction,
    (next) => {
      if (next.status !== "answered") return;
      setEditing(false);
      onAnswered(entry.id, open);
    },
  );
  useEffect(() => {
    if (left > 0) fix.current?.focus();
  }, [left]);
  const press = useFocusBack(pending);

  const send = (answer: object) => run(form({ item: entry.id, answer: JSON.stringify(answer) }));
  const label = text.label(entry);
  const editor = {
    pending,
    refused: state.status === "invalid",
    onSend: send,
    onCancel: () => {
      reset();
      setEditing(false);
      setLeft((count) => count + 1);
    },
  };
  // A part that is filled is completed (days with no times), an empty item is filled.
  const action = !open || complete(entry) ? "fix" : filled(entry) ? "complete" : "fill";

  return (
    <div className="flex flex-col gap-2">
      {editing ? (
        entry.kind === "hours" ? (
          <HoursEditor {...editor} entry={entry} week={week} />
        ) : entry.kind === "services" ? (
          <ServicesEditor {...editor} entry={entry} treatments={treatments} />
        ) : (
          <NumberEditor {...editor} entry={entry} />
        )
      ) : (
        <div className="flex flex-wrap gap-2">
          {open && complete(entry) && (
            <Button
              type="button"
              variant="secondary"
              className={WRAPS}
              loading={pending}
              aria-label={t("named", { action: t("right"), label })}
              onClick={(event) => {
                press(event.currentTarget);
                send(answerOf(entry));
              }}
            >
              {t("right")}
            </Button>
          )}
          <Button
            ref={fix}
            type="button"
            variant={open ? "secondary" : "ghost"}
            className={WRAPS}
            disabled={pending}
            aria-label={t("named", { action: t(action), label })}
            onClick={() => {
              reset();
              setEditing(true);
            }}
          >
            {t(action)}
          </Button>
          {extra}
        </div>
      )}
      {!editing && state.status === "invalid" && (
        <p role="alert" className="text-sm text-destructive">
          {words("editor.refused")}
        </p>
      )}
      <DiaryStatus state={state} />
    </div>
  );
}
