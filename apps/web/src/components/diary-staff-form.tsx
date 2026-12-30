"use client";

import { useEffect, useId, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { Button, Card, Checkbox, cn, FieldError, Input, Label } from "@aibos/ui";
import type { StaffView } from "../api/diary";
import { saveStaffAction } from "../business/diary-actions";
import {
  checkDraft,
  draftOf,
  problemsOfRefusal,
  WEEKDAYS,
  type DayDraft,
  type Problems,
} from "../business/diary-form";
import { useDayName } from "./day-name";
import { ServicesLink, type Treatment } from "./diary-staff-screen";
import { DiaryStatus, HiddenFields, useDiaryAction } from "./diary-staff-status";

// Adding or editing a person, all in one form (the API replaces the treatments and the hours as a whole). The fields
// are the form's own state, so whatever the save comes to, what was typed stays. A problem is said at its field, and
// the focus goes to the first one.

const NAME_MAX = 120;

export function StaffForm({
  businessId,
  person,
  services,
  onCancel,
  onSaved,
}: {
  businessId: string;
  // Null: a new person.
  person: StaffView | null;
  services: Treatment[];
  onCancel: () => void;
  onSaved: (staffId: string) => void;
}) {
  const t = useTranslations("Diary.form");
  const treatments = useTranslations("Diary.treatments");
  const diary = useTranslations("Diary");
  const dayName = useDayName();
  const id = useId();
  const [draft, setDraft] = useState(() => draftOf(person));
  // What is wrong, and whether it was not about any field.
  const [problems, setProblems] = useState<Problems>({});
  const [general, setGeneral] = useState(false);
  // A new object for each refusal, so the focus moves even when the same field is wrong again.
  const [refusal, setRefusal] = useState(0);
  const form = useRef<HTMLFormElement>(null);
  const title = useRef<HTMLHeadingElement>(null);
  const router = useRouter();
  // A save went unanswered, so it may have been made: the page is read again once the form closes. Not while it is
  // open, where a page that cannot be read would drop what was typed.
  const unanswered = useRef(false);

  const show = (found: Problems, foot: boolean) => {
    setProblems(found);
    setGeneral(foot);
    setRefusal((count) => count + 1);
  };

  const [state, save, saving] = useDiaryAction(saveStaffAction, (next) => {
    if (next.status === "saved") return onSaved(next.staffId);
    if (next.status === "unavailable") unanswered.current = true;
    if (next.status === "invalid") {
      const found = problemsOfRefusal(next.fields, draft);
      show(found, Object.keys(found).length === 0);
    }
  });

  useEffect(() => title.current?.focus(), []);
  useEffect(() => {
    if (refusal === 0) return;
    form.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus();
  }, [refusal]);

  function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const found = checkDraft(draft);
    show(found, false);
    if (Object.keys(found).length === 0) save(new FormData(event.currentTarget));
  }

  const setDay = (weekday: number, change: Partial<DayDraft>) =>
    setDraft((now) => ({
      ...now,
      days: now.days.map((day, i) => (i === weekday ? { ...day, ...change } : day)),
    }));

  const problem = (key: string) => {
    const found = problems[key];
    return (
      <FieldError id={`${id}-${key}`} role="alert">
        {found ? t(`problems.${found}`) : null}
      </FieldError>
    );
  };
  const about = (key: string) =>
    problems[key] ? { "aria-invalid": true, "aria-describedby": `${id}-${key}` } : {};

  const time = (
    weekday: number,
    name: string,
    field: keyof Omit<DayDraft, "on">,
    label: string,
  ) => (
    <div className="flex min-w-0 flex-col gap-1.5">
      <Label htmlFor={`${id}-${name}-${weekday}`}>{label}</Label>
      <Input
        id={`${id}-${name}-${weekday}`}
        name={`${name}-${weekday}`}
        type="time"
        value={draft.days[weekday]![field]}
        onChange={(event) => setDay(weekday, { [field]: event.target.value })}
        {...about(`day-${weekday}`)}
      />
    </div>
  );

  return (
    <Card>
      <form ref={form} noValidate onSubmit={submit} className="flex flex-col gap-6">
        <HiddenFields businessId={businessId} />
        {person !== null && <input type="hidden" name="staff_id" value={person.id} />}
        <h2 ref={title} tabIndex={-1} className="text-h2 text-foreground">
          {person === null
            ? t("addTitle")
            : t.rich("editTitle", { name: () => <bdi>{person.name}</bdi> })}
        </h2>

        <div className="flex max-w-sm flex-col gap-1.5">
          <Label htmlFor={`${id}-name-input`}>{t("name")}</Label>
          <Input
            id={`${id}-name-input`}
            name="name"
            maxLength={NAME_MAX}
            autoComplete="off"
            value={draft.name}
            onChange={(event) => setDraft((now) => ({ ...now, name: event.target.value }))}
            {...about("name")}
          />
          {problem("name")}
        </div>

        <fieldset className="flex flex-col gap-1">
          <legend className="mb-1 text-h3 text-foreground">{treatments("title")}</legend>
          {services.length === 0 ? (
            <>
              <p className="text-sm text-muted-foreground">{diary("noServices")}</p>
              <ServicesLink businessId={businessId} text={diary("toServices")} />
            </>
          ) : (
            <>
              <ul className="grid gap-x-6 sm:grid-cols-2">
                {services.map((service) => (
                  <li key={service.id} className="min-w-0">
                    <Checkbox
                      name="service"
                      value={service.id}
                      checked={draft.serviceIds.includes(service.id)}
                      onChange={(event) => {
                        const on = event.target.checked;
                        setDraft((now) => ({
                          ...now,
                          serviceIds: on
                            ? [...now.serviceIds, service.id]
                            : now.serviceIds.filter((one) => one !== service.id),
                        }));
                      }}
                      {...about("services")}
                    >
                      <span className="min-w-0 py-1 wrap-anywhere">
                        <bdi>{service.name}</bdi>
                        <span className="block text-caption text-muted-foreground">
                          {service.duration === null
                            ? treatments("noLength")
                            : treatments("minutes", { count: service.duration })}
                        </span>
                      </span>
                    </Checkbox>
                  </li>
                ))}
              </ul>
              {services.some((service) => service.duration === null) && (
                <ServicesLink businessId={businessId} text={treatments("fix")} />
              )}
            </>
          )}
          {problem("services")}
        </fieldset>

        <fieldset className="flex min-w-0 flex-col">
          <legend className="mb-1 text-h3 text-foreground">{t("days")}</legend>
          {WEEKDAYS.map((weekday) => {
            const name = dayName({ weekday });
            return (
              <div
                key={weekday}
                role="group"
                aria-label={name}
                className="flex flex-col gap-2 border-t py-2 first-of-type:border-t-0 lg:flex-row lg:items-start lg:gap-6"
              >
                <Checkbox
                  name={`on-${weekday}`}
                  checked={draft.days[weekday]!.on}
                  onChange={(event) => setDay(weekday, { on: event.target.checked })}
                  // The box stays at the start of its line, and in line with the hours once they show.
                  className={cn(
                    "shrink-0 justify-start self-start lg:w-36",
                    draft.days[weekday]!.on && "lg:mt-6",
                  )}
                >
                  {name}
                </Checkbox>
                {draft.days[weekday]!.on && (
                  <div className="flex min-w-0 flex-1 flex-col gap-1.5 pb-1">
                    <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                      {time(weekday, "from", "from", t("from"))}
                      {time(weekday, "to", "to", t("to"))}
                      {time(weekday, "break-from", "breakFrom", t("breakFrom"))}
                      {time(weekday, "break-to", "breakTo", t("breakTo"))}
                    </div>
                    {problem(`day-${weekday}`)}
                  </div>
                )}
              </div>
            );
          })}
        </fieldset>

        {general && (
          <p role="alert" className="text-sm text-destructive">
            {t("problems.form")}
          </p>
        )}
        <DiaryStatus state={state} />
        {state.status === "unavailable" && (
          <p className="-mt-4 text-sm text-muted-foreground">{t("kept")}</p>
        )}
        <div className="flex flex-wrap gap-2">
          <Button type="submit" loading={saving}>
            {t("save")}
          </Button>
          <Button
            type="button"
            variant="secondary"
            disabled={saving}
            onClick={() => {
              if (unanswered.current) router.refresh();
              onCancel();
            }}
          >
            {t("cancel")}
          </Button>
        </div>
      </form>
    </Card>
  );
}
