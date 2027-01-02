"use client";

import { useEffect, useId, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import {
  Button,
  Checkbox,
  Dialog,
  FieldError,
  Input,
  Label,
  SegmentedControl,
  Select,
  StrokeIcon,
} from "@aibos/ui";
import type { StaffView } from "../api/diary";
import type { WaitlistRow } from "../api/diary-waitlist";
import { addDays } from "../business/diary-time";
import {
  draftProblems,
  presetsFor,
  rangeOf,
  refusedProblems,
  WAIT_DAYS,
  type WaitDraft,
  type WaitField,
  type WaitProblems,
} from "../business/diary-waitlist";
import { addToWaitlistAction } from "../business/diary-waitlist-actions";
import { ProblemAlert } from "./diary-problem";
import { ServicesLink, type Treatment } from "./diary-staff-screen";
import { useActionForm, useDiaryAction } from "./diary-staff-status";
import { useWaitlistProblem } from "./diary-waitlist-problem";
import { useShortDay, useWeekdayName } from "./diary-waitlist-text";

// Adding somebody to the waiting list by hand (T394): who, what, and either any time in the coming month or days that
// were chosen, with presses that fill them. A person, hours and weekdays are optional. What is typed stays through every
// refusal. Sending the same again replaces the request, so a lost answer makes no second one.

const ORDER: WaitField[] = ["name", "phone", "service", "person", "days", "hours"];
const WEEKDAYS = [0, 1, 2, 3, 4, 5, 6];

export function AddToWaitlist({
  open,
  businessId,
  today,
  staff,
  services,
  onClose,
  onListed,
}: {
  open: boolean;
  businessId: string;
  // The salon's today, YYYY-MM-DD.
  today: string;
  staff: StaffView[];
  services: Treatment[];
  onClose: () => void;
  // The request as stored; `cut`: it ends before the last day that was asked for.
  onListed: (row: WaitlistRow, replaced: boolean, cut: boolean) => void;
}) {
  const t = useTranslations("Diary.waitlist.form");
  const shared = useTranslations("Diary.new");
  const appointment = useTranslations("Diary.appointment");
  const treatments = useTranslations("Diary.treatments");
  const problemText = useWaitlistProblem();
  const actionForm = useActionForm(businessId);
  const router = useRouter();
  const weekdayName = useWeekdayName();
  const short = useShortDay();
  const id = useId();
  const [draft, setDraft] = useState<WaitDraft>({
    name: "",
    phone: "",
    serviceId: "",
    staffId: "",
    anyTime: true,
    first: "",
    last: "",
    from: "",
    until: "",
    weekdays: [],
  });
  const [problems, setProblems] = useState<WaitProblems>({});
  // A new number for each refusal, so the focus moves even when the same field is wrong again.
  const [refusal, setRefusal] = useState(0);
  const [failed, setFailed] = useState<string | null>(null);
  const unanswered = useRef(false);
  const form = useRef<HTMLFormElement>(null);

  const active = staff.filter((one) => one.is_active);
  const people = active.filter((one) => one.service_ids.includes(draft.serviceId));
  const noLength = services.some((service) => service.duration === null);
  // Whose working days the presses look at: who may do it, as far as it is chosen.
  const asked =
    draft.serviceId === ""
      ? active
      : people.filter((one) => draft.staffId === "" || one.id === draft.staffId);

  const [, save, saving] = useDiaryAction(addToWaitlistAction, (next) => {
    if (next.status === "listed") {
      return onListed(next.row, next.replaced, !draft.anyTime && next.row.last_day < draft.last);
    }
    if (next.status === "unavailable") unanswered.current = true;
    if (next.status === "invalid") {
      setProblems(refusedProblems(next.fields, draft.anyTime));
      setRefusal((count) => count + 1);
    } else setFailed(problemText(next));
  });

  // Once the form is open for typing again.
  useEffect(() => {
    if (refusal === 0 || saving) return;
    const wrong = form.current?.querySelector<HTMLElement>('[aria-invalid="true"]');
    // The hours are in a part that may be folded.
    wrong?.closest("details")?.setAttribute("open", "");
    wrong?.focus();
  }, [refusal, saving]);

  // Any edit: what was said about the last try is not about this one.
  function edit(change: Partial<WaitDraft>, field: WaitField) {
    setDraft((now) => ({ ...now, ...change }));
    setFailed(null);
    setProblems((now) => ({ ...now, [field]: undefined, form: undefined }));
  }

  function submit(event: React.FormEvent) {
    event.preventDefault();
    const found = draftProblems(draft, today);
    setProblems(found);
    setFailed(null);
    if (ORDER.some((field) => found[field])) return setRefusal((count) => count + 1);
    const data = actionForm({
      customer_name: draft.name,
      phone: draft.phone,
      service_id: draft.serviceId,
      staff_id: draft.staffId,
      any_time: `${draft.anyTime}`,
      first_day: draft.first,
      last_day: draft.last,
      from_time: draft.from,
      until_time: draft.until,
    });
    for (const weekday of draft.weekdays) data.append("weekday", `${weekday}`);
    save(data);
  }

  function close() {
    if (unanswered.current) router.refresh();
    onClose();
  }

  const about = (field: WaitField) =>
    problems[field] ? { "aria-invalid": true, "aria-describedby": `${id}-${field}-error` } : {};
  const error = (field: WaitField) => (
    <FieldError id={`${id}-${field}-error`} role="alert">
      {problems[field] ? t(`problems.${problems[field]}`) : null}
    </FieldError>
  );

  return (
    <Dialog
      open={open}
      onClose={close}
      busy={saving}
      title={t("title")}
      actions={
        <>
          <Button type="button" variant="secondary" disabled={saving} onClick={close}>
            {t("cancel")}
          </Button>
          <Button type="submit" form={`${id}-form`} loading={saving}>
            {t("save")}
          </Button>
        </>
      }
    >
      <form id={`${id}-form`} ref={form} noValidate onSubmit={submit} data-add-waitlist>
        <fieldset disabled={saving} className="flex min-w-0 flex-col gap-4">
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`${id}-name`}>{shared("name")}</Label>
            <Input
              id={`${id}-name`}
              maxLength={100}
              autoComplete="off"
              value={draft.name}
              onChange={(event) => edit({ name: event.target.value }, "name")}
              {...about("name")}
            />
            {error("name")}
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`${id}-phone`}>{shared("phone")}</Label>
            <Input
              id={`${id}-phone`}
              type="tel"
              dir="ltr"
              maxLength={40}
              autoComplete="off"
              value={draft.phone}
              onChange={(event) => edit({ phone: event.target.value }, "phone")}
              {...about("phone")}
            />
            {error("phone")}
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`${id}-service`}>{shared("service")}</Label>
            <Select
              id={`${id}-service`}
              value={draft.serviceId}
              onChange={(event) => edit({ serviceId: event.target.value, staffId: "" }, "service")}
              {...about("service")}
            >
              <option value="" disabled>
                {shared("choose")}
              </option>
              {services.map((service) => (
                <option key={service.id} value={service.id} disabled={service.duration === null}>
                  {service.duration === null
                    ? shared("noLength", { name: service.name })
                    : service.name}
                </option>
              ))}
            </Select>
            {noLength && (
              <p className="flex flex-wrap items-center gap-x-2 text-small text-muted-foreground">
                {shared("noLengthHint")}
                <ServicesLink businessId={businessId} text={treatments("fix")} />
              </p>
            )}
            {error("service")}
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`${id}-person`}>{shared("person")}</Label>
            <Select
              id={`${id}-person`}
              value={draft.staffId}
              onChange={(event) => edit({ staffId: event.target.value }, "person")}
              {...about("person")}
            >
              <option value="">{t("anybody")}</option>
              {people.map((one) => (
                <option key={one.id} value={one.id}>
                  {one.name}
                </option>
              ))}
            </Select>
            {draft.serviceId !== "" && people.length === 0 && (
              <p className="text-small text-muted-foreground">{appointment("noPeople")}</p>
            )}
            {error("person")}
          </div>

          <div className="flex flex-col gap-3">
            <p id={`${id}-kind`} className="text-small font-medium text-foreground">
              {t("when")}
            </p>
            <SegmentedControl
              name={`${id}-kind`}
              aria-labelledby={`${id}-kind`}
              value={draft.anyTime ? "any" : "days"}
              onValueChange={(kind) => edit({ anyTime: kind === "any" }, "days")}
              options={[
                { value: "any", label: t("any") },
                { value: "days", label: t("days") },
              ]}
            />
            {draft.anyTime ? (
              <div className="flex flex-col gap-1.5">
                <p className="text-small text-muted-foreground">
                  {t("anyHint", { last: short(addDays(today, WAIT_DAYS), true) })}
                </p>
                {error("days")}
              </div>
            ) : (
              <>
                <div role="group" aria-label={t("presses")} className="flex flex-wrap gap-2">
                  {presetsFor(today, asked).map((preset) => {
                    const range = rangeOf(preset, today);
                    const chosen = draft.first === range.first && draft.last === range.last;
                    return (
                      <Button
                        key={preset}
                        type="button"
                        variant={chosen ? "default" : "secondary"}
                        aria-pressed={chosen}
                        onClick={() => edit(range, "days")}
                      >
                        {t(`presets.${preset}`)}
                      </Button>
                    );
                  })}
                </div>
                <div className="grid grid-cols-2 gap-3">
                  {(["first", "last"] as const).map((field) => (
                    <div key={field} className="flex min-w-0 flex-col gap-1.5">
                      <Label htmlFor={`${id}-${field}`}>{t(field)}</Label>
                      <Input
                        id={`${id}-${field}`}
                        type="date"
                        min={today}
                        max={addDays(today, WAIT_DAYS)}
                        value={draft[field]}
                        onChange={(event) => edit({ [field]: event.target.value }, "days")}
                        {...about("days")}
                      />
                    </div>
                  ))}
                </div>
                <p className="text-small text-muted-foreground">{t("daysHint")}</p>
                {error("days")}
              </>
            )}
          </div>

          {/* It folds: no frame, so that it is not taken for a field. */}
          <details className="group" data-narrow>
            <summary className="flex min-h-11 w-fit cursor-pointer list-none items-center gap-2 text-sm font-medium text-brand [&::-webkit-details-marker]:hidden">
              <StrokeIcon className="group-open:rotate-180">
                <path d="M4 6l4 4 4-4" />
              </StrokeIcon>
              {t("narrow")}
            </summary>
            <div className="flex flex-col gap-3">
              <div className="grid grid-cols-2 gap-3">
                {(["from", "until"] as const).map((field) => (
                  <div key={field} className="flex min-w-0 flex-col gap-1.5">
                    <Label htmlFor={`${id}-${field}`}>{t(field)}</Label>
                    <Input
                      id={`${id}-${field}`}
                      type="time"
                      value={draft[field]}
                      onChange={(event) => edit({ [field]: event.target.value }, "hours")}
                      {...about("hours")}
                    />
                  </div>
                ))}
              </div>
              {error("hours")}
              <fieldset className="min-w-0">
                <legend className="text-small font-medium">{t("weekdays")}</legend>
                <div className="grid grid-cols-3 sm:grid-cols-4">
                  {WEEKDAYS.map((weekday) => (
                    <Checkbox
                      key={weekday}
                      className="justify-start"
                      checked={draft.weekdays.includes(weekday)}
                      onChange={(event) =>
                        edit(
                          {
                            weekdays: event.target.checked
                              ? [...draft.weekdays, weekday]
                              : draft.weekdays.filter((one) => one !== weekday),
                          },
                          "hours",
                        )
                      }
                    >
                      {weekdayName(weekday)}
                    </Checkbox>
                  ))}
                </div>
                <p className="text-small text-muted-foreground">{t("weekdaysHint")}</p>
              </fieldset>
            </div>
          </details>
        </fieldset>
        <div className="mt-2 flex flex-col gap-2">
          {error("form")}
          <ProblemAlert>{failed}</ProblemAlert>
        </div>
      </form>
    </Dialog>
  );
}
