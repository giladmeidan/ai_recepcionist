"use client";

import { useEffect, useId, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { Alert, Button, Dialog, FieldError, Input, Label, Select } from "@aibos/ui";
import type { AppointmentView, StaffView } from "../api/diary";
import { addAppointmentAction, type AppointmentState } from "../business/diary-appointment-actions";
import { keysOfForm, type FreeChoice } from "../business/diary-day";
import { addDays, clockOf, DAYS_AHEAD, localDay } from "../business/diary-time";
import { bookableDay, stillFree, TimeChoices, useFreeTimes } from "./diary-free-times";
import { ProblemAlert, useProblemText } from "./diary-problem";
import { ServicesLink, type Treatment } from "./diary-staff-screen";
import { useActionForm, useDiaryAction } from "./diary-staff-status";
import { readPhone } from "./diary-text";

// A phone or desk booking, in one form (T349): who, what, with whom and when, only at a free time. What is typed stays
// through every refusal. After a lost answer the same details carry the same key, so sending them again makes no
// second appointment.
//
// From a row of the waiting list (T394) it opens filled in, with the free time chosen: saving also ends that request,
// and the form says so. If the time has gone by then, it says that and keeps the rest.
export type FromWaitlist = {
  waitlistId: string;
  name: string;
  // As it is stored: "+972501234567".
  phone: string;
  serviceId: string;
  staffId: string;
  startsAt: string;
};

type Problem =
  | "nameRequired"
  | "phoneRequired"
  | "serviceRequired"
  | "timeRequired"
  | "name"
  | "phone"
  | "time"
  | "form";
type Problems = Partial<Record<"name" | "phone" | "service" | "time" | "form", Problem>>;

// The API's refused fields as the form's.
function refusedFields(fields: string[]): Problems {
  if (fields.includes("customer_name")) return { name: "name" };
  if (fields.includes("phone")) return { phone: "phone" };
  if (fields.includes("starts_at")) return { time: "time" };
  return { form: "form" };
}

export function AddAppointment({
  open,
  businessId,
  timeZone,
  today,
  day: shown,
  staff,
  services,
  from = null,
  onClose,
  onAdded,
}: {
  open: boolean;
  businessId: string;
  timeZone: string;
  today: string;
  // The day the diary shows: the form starts there, unless it has passed.
  day: string;
  staff: StaffView[];
  services: Treatment[];
  from?: FromWaitlist | null;
  onClose: () => void;
  onAdded: (appointment: AppointmentView) => void;
}) {
  const t = useTranslations("Diary.new");
  const appointment = useTranslations("Diary.appointment");
  const times = useTranslations("Diary.times");
  const treatments = useTranslations("Diary.treatments");
  const problemText = useProblemText();
  const actionForm = useActionForm(businessId);
  const router = useRouter();
  const id = useId();
  const [name, setName] = useState(from?.name ?? "");
  const [phone, setPhone] = useState(from ? readPhone(from.phone) : "");
  const [serviceId, setServiceId] = useState(from?.serviceId ?? "");
  // Empty: whoever is free.
  const [staffId, setStaffId] = useState(from?.staffId ?? "");
  const first = from ? localDay(from.startsAt, timeZone) : shown;
  const [day, setDay] = useState(bookableDay(first, today) ? first : today);
  const [chose, setPicked] = useState<FreeChoice | null>(
    from && { startsAt: from.startsAt, staffId: from.staffId },
  );
  const [version, setVersion] = useState(0);
  const [problems, setProblems] = useState<Problems>({});
  const [last, setLast] = useState<AppointmentState | null>(null);
  const [keyFor] = useState(() => keysOfForm(() => crypto.randomUUID()));
  const unanswered = useRef(false);
  const form = useRef<HTMLFormElement>(null);
  const nameField = useRef<HTMLInputElement>(null);
  const phoneField = useRef<HTMLInputElement>(null);
  const serviceField = useRef<HTMLSelectElement>(null);
  const firstTime = useRef<HTMLInputElement>(null);

  const people = staff.filter((one) => one.is_active && one.service_ids.includes(serviceId));
  // Closed, it asks nothing: one from the waiting list is filled in.
  const query =
    open && serviceId !== "" && bookableDay(day, today)
      ? { serviceId, day, staffId, moving: null }
      : null;
  const free = useFreeTimes(businessId, timeZone, query, version);
  const picked = stillFree(chose, free);
  // The row's time was taken between the look and the press.
  const went = chose !== null && picked === null;
  const chosen = picked && staff.find((one) => one.id === picked.staffId);
  const noLength = services.some((service) => service.duration === null);

  // From a row everything is filled in, and what is left is to look at the time and save: both are brought into view, and
  // the focus, which waits at the times until they are read, goes to the chosen one. Only once, and not if it moved on.
  const arrived = useRef(from === null);
  useEffect(() => {
    if (arrived.current || free.status === "idle" || free.status === "loading") return;
    arrived.current = true;
    const choices = form.current?.querySelector<HTMLElement>("[data-times]");
    if (!choices || document.activeElement !== choices) return;
    const time =
      choices.querySelector<HTMLElement>("input:checked") ?? choices.querySelector("input");
    const dialog = form.current?.closest("dialog");
    if (dialog) dialog.scrollTop = dialog.scrollHeight;
    time?.focus();
  }, [free.status]);

  function focusFirst(found: Problems) {
    if (found.name) nameField.current?.focus();
    else if (found.phone) phoneField.current?.focus();
    else if (found.service) serviceField.current?.focus();
    else if (found.time) firstTime.current?.focus();
  }

  const [, save, saving] = useDiaryAction(addAppointmentAction, (next) => {
    if (next.status === "added") return onAdded(next.appointment);
    // After a lost answer a taken time may be taken by that very try: choosing another would book twice.
    const own = unanswered.current && ["time_taken", "waitlist_gone"].includes(next.status);
    setLast(own ? { status: "maybe_saved" } : next);
    if (next.status === "unavailable") unanswered.current = true;
    // The time is gone, or what it was offered for is: the times are read again.
    if (["time_taken", "time_not_free", "gone"].includes(next.status)) {
      setPicked(null);
      setVersion((now) => now + 1);
    }
    if (next.status === "invalid") setProblems(refusedFields(next.fields));
  });

  // A refused field takes the focus once the form is open for typing again.
  const refused = last?.status === "invalid" ? last : null;
  useEffect(() => {
    if (refused !== null && !saving) focusFirst(refusedFields(refused.fields));
  }, [refused, saving]);

  // Any edit: what was said about the last try is not about this one.
  function edit(change: () => void, field: keyof Problems) {
    change();
    setLast(null);
    setProblems((now) => ({ ...now, [field]: undefined, form: undefined }));
  }

  function submit(event: React.FormEvent) {
    event.preventDefault();
    const found: Problems = {
      name: name.trim() === "" ? "nameRequired" : undefined,
      phone: phone.trim() === "" ? "phoneRequired" : undefined,
      service: serviceId === "" ? "serviceRequired" : undefined,
      time: picked === null ? "timeRequired" : undefined,
    };
    setProblems(found);
    setLast(null);
    if (found.name || found.phone || found.service || picked === null) return focusFirst(found);
    const details = {
      staff_id: picked.staffId,
      service_id: serviceId,
      starts_at: picked.startsAt,
      customer_name: name,
      phone,
    };
    save(
      actionForm({
        ...details,
        request_key: keyFor(details),
        ...(from === null ? {} : { waitlist_id: from.waitlistId }),
      }),
    );
  }

  function close() {
    if (unanswered.current) router.refresh();
    onClose();
  }

  const about = (field: keyof Problems) =>
    problems[field] ? { "aria-invalid": true, "aria-describedby": `${id}-${field}-error` } : {};
  const error = (field: keyof Problems) => (
    <FieldError id={`${id}-${field}-error`} role="alert">
      {problems[field] ? t(`problems.${problems[field]}`) : null}
    </FieldError>
  );
  const field = (name: string) => ({ id: `${id}-${name}` });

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
            {picked && chosen
              ? t("saveAt", { name: chosen.name, time: clockOf(picked.startsAt, timeZone) })
              : t("save")}
          </Button>
        </>
      }
    >
      <form id={`${id}-form`} ref={form} noValidate onSubmit={submit} data-add>
        <fieldset disabled={saving} className="flex min-w-0 flex-col gap-4">
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`${id}-name`}>{t("name")}</Label>
            <Input
              {...field("name")}
              ref={nameField}
              maxLength={100}
              autoComplete="off"
              value={name}
              onChange={(event) => edit(() => setName(event.target.value), "name")}
              {...about("name")}
            />
            {error("name")}
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`${id}-phone`}>{t("phone")}</Label>
            <Input
              {...field("phone")}
              ref={phoneField}
              type="tel"
              dir="ltr"
              maxLength={40}
              autoComplete="off"
              value={phone}
              onChange={(event) => edit(() => setPhone(event.target.value), "phone")}
              {...about("phone")}
            />
            {error("phone")}
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`${id}-service`}>{t("service")}</Label>
            <Select
              {...field("service")}
              ref={serviceField}
              value={serviceId}
              onChange={(event) =>
                edit(() => {
                  setServiceId(event.target.value);
                  setStaffId("");
                  setPicked(null);
                }, "service")
              }
              {...about("service")}
            >
              <option value="" disabled>
                {t("choose")}
              </option>
              {services.map((service) => (
                <option key={service.id} value={service.id} disabled={service.duration === null}>
                  {service.duration === null ? t("noLength", { name: service.name }) : service.name}
                </option>
              ))}
            </Select>
            {noLength && (
              <p className="flex flex-wrap items-center gap-x-2 text-small text-muted-foreground">
                {t("noLengthHint")}
                <ServicesLink businessId={businessId} text={treatments("fix")} />
              </p>
            )}
            {error("service")}
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="flex min-w-0 flex-col gap-1.5">
              <Label htmlFor={`${id}-person`}>{t("person")}</Label>
              <Select
                {...field("person")}
                value={staffId}
                onChange={(event) =>
                  edit(() => {
                    setStaffId(event.target.value);
                    setPicked(null);
                  }, "time")
                }
              >
                <option value="">{t("anyone")}</option>
                {people.map((one) => (
                  <option key={one.id} value={one.id}>
                    {one.name}
                  </option>
                ))}
              </Select>
            </div>
            <div className="flex min-w-0 flex-col gap-1.5">
              <Label htmlFor={`${id}-date`}>{t("date")}</Label>
              <Input
                {...field("date")}
                type="date"
                min={today}
                max={addDays(today, DAYS_AHEAD)}
                value={day}
                onChange={(event) =>
                  edit(() => {
                    setDay(event.target.value);
                    setPicked(null);
                  }, "time")
                }
              />
            </div>
          </div>
          {serviceId !== "" && people.length === 0 ? (
            <p className="text-sm text-muted-foreground">{appointment("noPeople")}</p>
          ) : !bookableDay(day, today) ? (
            <p className="text-sm text-muted-foreground">{times("past")}</p>
          ) : (
            <TimeChoices
              timeZone={timeZone}
              free={free}
              value={picked}
              onChange={(choice) => edit(() => setPicked(choice), "time")}
              onRetry={() => setVersion((now) => now + 1)}
              error={problems.time ? t(`problems.${problems.time}`) : null}
              firstRef={firstTime}
              startHere={from !== null}
            />
          )}
          {went && (
            <p role="alert" className="text-sm text-destructive" data-went>
              {problemText({ status: "time_not_free" })}
            </p>
          )}
          {chosen && (
            <p role="status" className="text-sm font-medium text-foreground" data-chosen>
              {t("chosen", { name: chosen.name })}
            </p>
          )}
          {/* Beside the button that does it. */}
          {from !== null && (
            <Alert tone="info" data-from-waitlist>
              <p>{t("fromWaitlist")}</p>
            </Alert>
          )}
        </fieldset>
        <div className="mt-2 flex flex-col gap-2">
          {error("form")}
          <ProblemAlert>
            {last?.status === "unavailable" ? t("lost") : problemText(last)}
          </ProblemAlert>
        </div>
      </form>
    </Dialog>
  );
}
