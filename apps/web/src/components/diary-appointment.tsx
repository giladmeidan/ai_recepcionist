"use client";

import { useEffect, useId, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { Alert, Button, Dialog, Input, Label, Select } from "@aibos/ui";
import type { AppointmentView, GiftDay, StaffView } from "../api/diary";
import {
  cancelAppointmentAction,
  giftPressAction,
  moveAppointmentAction,
  noShowAction,
  type AppointmentState,
} from "../business/diary-appointment-actions";
import type { FreeChoice } from "../business/diary-day";
import { addDays, DAYS_AHEAD, localDay } from "../business/diary-time";
import { bookableDay, stillFree, TimeChoices, useFreeTimes } from "./diary-free-times";
import { GiftBox } from "./diary-gift-box";
import { ProblemAlert, useProblemText } from "./diary-problem";
import type { Treatment } from "./diary-staff-screen";
import { useActionForm, useDiaryAction } from "./diary-staff-status";
import { PhoneLink, useWhen } from "./diary-text";

// One appointment (T349): what it is, and at the desk its changes. Move and cancel ask first, naming what is there and
// what will be; a refused move leaves the old time, and says so. No customer is told, and the screen says that too.
// The salon's own questions are under it with the customer's words (T352): their text, and only ever drawn as text.
//
// From a row of the waiting list (T394) it opens at the move, with the free time chosen: saving also ends that request,
// and the window says so.

export type MoveFromWaitlist = { waitlistId: string; staffId: string; startsAt: string };
export type Change = "moved" | "cancelled" | "marked" | "unmarked";
type Step = "view" | "cancel" | "move" | "confirm";

export function AppointmentDialog({
  open,
  appointment: one,
  businessId,
  timeZone,
  today,
  staff,
  services,
  desk,
  gift,
  from = null,
  onClose,
  onDone,
}: {
  open: boolean;
  appointment: AppointmentView;
  businessId: string;
  timeZone: string;
  today: string;
  staff: StaffView[];
  services: Treatment[];
  // Owner, administrator or operator: the changes.
  desk: boolean;
  // The gift beside the day's appointments (T373); none while off or on Google.
  gift?: GiftDay | null;
  from?: MoveFromWaitlist | null;
  onClose: () => void;
  onDone: (change: Change, appointment: AppointmentView) => void;
}) {
  const t = useTranslations("Diary.appointment");
  const times = useTranslations("Diary.times");
  const when = useWhen(timeZone);
  const problemText = useProblemText();
  const actionForm = useActionForm(businessId);
  const router = useRouter();
  const id = useId();
  const [step, setStep] = useState<Step>(from ? "move" : "view");
  const [last, setLast] = useState<AppointmentState | null>(null);
  const unanswered = useRef(false);
  const lead = useRef<HTMLParagraphElement>(null);
  const moved = useRef(false);
  // Each opening is a new mount, so this is when it was opened.
  const [openedAt] = useState(() => Date.now());

  const giftMark = gift?.marks[one.id];
  const personName = (staffId: string) => staff.find((p) => p.id === staffId)?.name ?? "";
  const people = staff.filter((p) => p.is_active && p.service_ids.includes(one.service_id));
  const movable = services.some((s) => s.id === one.service_id && s.duration !== null);

  // A move keeps it.
  const length = Date.parse(one.ends_at) - Date.parse(one.starts_at);
  const stored = localDay(one.starts_at, timeZone);
  const first = from ? localDay(from.startsAt, timeZone) : stored;
  const [date, setDate] = useState(bookableDay(first, today) ? first : today);
  const wanted = from?.staffId ?? one.staff_id;
  const [staffId, setStaffId] = useState(
    people.some((p) => p.id === wanted) ? wanted : (people[0]?.id ?? ""),
  );
  const [chose, setPicked] = useState<FreeChoice | null>(
    from && { startsAt: from.startsAt, staffId: from.staffId },
  );
  const [version, setVersion] = useState(0);
  const free = useFreeTimes(
    businessId,
    timeZone,
    open && step === "move" && movable && staffId !== "" && bookableDay(date, today)
      ? {
          serviceId: one.service_id,
          day: date,
          staffId,
          // The times that overlap its own are offered too; not the one it stands at.
          moving: { id: one.id, skip: staffId === one.staff_id ? one.starts_at : "" },
        }
      : null,
    version,
  );
  const picked = stillFree(chose, free);
  // The row's time was taken between the look and the press.
  const went = chose !== null && picked === null;

  function answered(next: AppointmentState) {
    if (next.status === "moved") return onDone("moved", next.appointment);
    if (next.status === "cancel_done") return onDone("cancelled", next.appointment);
    if (next.status === "marked") {
      return onDone(
        next.appointment.status === "no_show" ? "marked" : "unmarked",
        next.appointment,
      );
    }
    // The gift's press keeps the window open: the day was read again, and the box says how it stands now.
    if (next.status === "gift_pressed") return setLast(null);
    // After a lost answer the request may have been ended by that very try.
    const own = unanswered.current && next.status === "waitlist_gone";
    setLast(own ? { status: "maybe_saved" } : next);
    if (next.status.startsWith("gift_")) lead.current?.focus();
    if (next.status === "unavailable") unanswered.current = true;
    // It is no longer what this step is about.
    else if (["was_cancelled", "was_no_show", "diary_off", "gone"].includes(next.status)) {
      setStep("view");
    } else if (step === "confirm") {
      // The old time stands. The times are read again.
      setStep("move");
      setPicked(null);
      setVersion((now) => now + 1);
    }
  }
  const [, move, moving] = useDiaryAction(moveAppointmentAction, answered);
  const [, cancel, cancelling] = useDiaryAction(cancelAppointmentAction, answered);
  const [, mark, marking] = useDiaryAction(noShowAction, answered);
  const [, pressGift, pressing] = useDiaryAction(giftPressAction, answered);
  const pending = moving || cancelling || marking || pressing;

  const go = (next: Step) => {
    moved.current = true;
    setLast(null);
    setStep(next);
  };
  // A new step has nothing focused in it: the focus goes to its first line.
  useEffect(() => {
    if (moved.current) lead.current?.focus();
  }, [step]);

  function close() {
    if (unanswered.current) router.refresh();
    onClose();
  }
  const send = (run: (form: FormData) => void, fields: Record<string, string> = {}) => {
    setLast(null);
    run(actionForm({ appointment_id: one.id, ...fields }));
  };

  const started = Date.parse(one.starts_at) <= openedAt;
  const after = picked && {
    starts_at: picked.startsAt,
    ends_at: new Date(Date.parse(picked.startsAt) + length).toISOString(),
  };
  const back = (
    <Button
      type="button"
      variant="secondary"
      disabled={pending}
      onClick={() => (step === "move" && from ? close() : go(step === "confirm" ? "move" : "view"))}
    >
      {t(step === "move" && from ? "close" : "back")}
    </Button>
  );

  const actions = {
    view: (
      // On a phone they stack, the last one here on top; from `sm` they are the dialog's own row.
      <div className="flex w-full flex-col-reverse gap-2 sm:contents">
        <Button type="button" variant="ghost" disabled={pending} onClick={close}>
          {t("close")}
        </Button>
        {desk && one.status === "booked" && (
          <>
            <Button
              type="button"
              variant="destructive"
              disabled={pending}
              onClick={() => go("cancel")}
            >
              {t("cancel")}
            </Button>
            {started && (
              <Button
                type="button"
                variant="secondary"
                loading={marking}
                disabled={pressing}
                onClick={() => send(mark, { no_show: "true" })}
              >
                {t("noShow")}
              </Button>
            )}
            <Button type="button" disabled={pending} onClick={() => go("move")}>
              {t("move")}
            </Button>
          </>
        )}
        {desk && one.status === "no_show" && (
          <Button
            type="button"
            loading={marking}
            disabled={pressing}
            onClick={() => send(mark, { no_show: "false" })}
          >
            {t("undoNoShow")}
          </Button>
        )}
      </div>
    ),
    cancel: (
      <>
        {back}
        <Button
          type="button"
          variant="destructive"
          loading={cancelling}
          onClick={() => send(cancel)}
        >
          {t("cancel")}
        </Button>
      </>
    ),
    move: (
      <>
        {back}
        <Button type="button" disabled={picked === null} onClick={() => go("confirm")}>
          {t("next")}
        </Button>
      </>
    ),
    confirm: (
      <>
        {back}
        <Button
          type="button"
          loading={moving}
          onClick={() =>
            picked &&
            send(move, {
              staff_id: picked.staffId,
              starts_at: picked.startsAt,
              ...(from === null ? {} : { waitlist_id: from.waitlistId }),
            })
          }
        >
          {t("confirm")}
        </Button>
      </>
    ),
  }[step];

  const rows: [string, React.ReactNode][] = [
    [t("service"), <bdi key="s">{one.service_name}</bdi>],
    [t("when"), when(one)],
    [t("with"), <bdi key="w">{personName(one.staff_id)}</bdi>],
    [t("name"), <bdi key="n">{one.customer_name}</bdi>],
    [t("phone"), <PhoneLink key="p" phone={one.phone} />],
  ];
  const title = {
    view: "title",
    cancel: "cancelTitle",
    move: "moveTitle",
    confirm: "confirmTitle",
  };

  return (
    <Dialog
      open={open}
      onClose={close}
      busy={pending}
      title={t(title[step] as "title")}
      actions={actions}
    >
      <div className="flex flex-col gap-3" data-step={step}>
        {step === "view" && (
          <>
            {one.status !== "booked" && (
              <Alert tone={one.status === "no_show" ? "warning" : "info"}>
                <p>
                  {t(
                    one.status === "no_show"
                      ? "wasNoShow"
                      : one.customer_change === "cancelled"
                        ? "customerCancelled"
                        : "wasCancelled",
                  )}
                </p>
              </Alert>
            )}
            {one.customer_change === "moved" && (
              <Alert tone="info">
                <p>{t("customerMoved")}</p>
              </Alert>
            )}
            <p ref={lead} tabIndex={-1} className="sr-only">
              {one.customer_name}
            </p>
            {gift && giftMark && (
              <GiftBox
                visits={gift.visits}
                gift={gift.gift}
                mark={giftMark}
                desk={desk}
                pending={pressing}
                disabled={marking}
                onPress={(given) => send(pressGift, { given: `${given}` })}
              />
            )}
            <dl className="flex flex-col text-sm">
              {rows.map(([label, value]) => (
                <div
                  key={label}
                  className="flex min-h-11 items-center justify-between gap-4 border-t first:border-t-0"
                >
                  <dt className="text-muted-foreground">{label}</dt>
                  <dd className="min-w-0 text-end wrap-anywhere">{value}</dd>
                </div>
              ))}
              {one.answers.map(({ question, answer }, index) => (
                // Stacked, not side by side: both may be long.
                <div key={index} data-question className="flex flex-col gap-1 border-t py-2">
                  <dt className="text-muted-foreground wrap-anywhere">
                    <bdi>{question}</bdi>
                  </dt>
                  <dd className="wrap-anywhere whitespace-pre-wrap">
                    {answer === null ? (
                      <span className="text-muted-foreground">{t("notAnswered")}</span>
                    ) : (
                      <bdi>{answer}</bdi>
                    )}
                  </dd>
                </div>
              ))}
            </dl>
          </>
        )}
        {step === "cancel" && (
          <>
            <p ref={lead} tabIndex={-1} className="text-sm font-medium">
              <bdi>{one.customer_name}</bdi> · <bdi>{one.service_name}</bdi> · {when(one)} ·{" "}
              <bdi>{personName(one.staff_id)}</bdi>
            </p>
            <p className="text-sm text-muted-foreground">{t("cancelNote")}</p>
          </>
        )}
        {from !== null && (step === "move" || step === "confirm") && (
          <Alert tone="info" data-from-waitlist>
            <p>{t("fromWaitlist")}</p>
          </Alert>
        )}
        {step === "move" && (
          <>
            <p ref={lead} tabIndex={-1} className="text-sm font-medium">
              <bdi>{one.customer_name}</bdi> · {when(one)} · <bdi>{personName(one.staff_id)}</bdi>
            </p>
            {!movable ? (
              <p className="text-sm">{t("noMove")}</p>
            ) : people.length === 0 ? (
              <p className="text-sm">{t("noPeople")}</p>
            ) : (
              <>
                <div className="grid gap-3 sm:grid-cols-2">
                  <div className="flex min-w-0 flex-col gap-1.5">
                    <Label htmlFor={`${id}-date`}>{t("date")}</Label>
                    <Input
                      id={`${id}-date`}
                      type="date"
                      min={today}
                      max={addDays(today, DAYS_AHEAD)}
                      value={date}
                      onChange={(event) => {
                        setDate(event.target.value);
                        setPicked(null);
                      }}
                    />
                  </div>
                  <div className="flex min-w-0 flex-col gap-1.5">
                    <Label htmlFor={`${id}-person`}>{t("person")}</Label>
                    <Select
                      id={`${id}-person`}
                      value={staffId}
                      onChange={(event) => {
                        setStaffId(event.target.value);
                        setPicked(null);
                      }}
                    >
                      {people.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.name}
                        </option>
                      ))}
                    </Select>
                  </div>
                </div>
                {bookableDay(date, today) ? (
                  <TimeChoices
                    timeZone={timeZone}
                    free={free}
                    value={picked}
                    onChange={(choice) => {
                      setLast(null);
                      setPicked(choice);
                    }}
                    onRetry={() => setVersion((now) => now + 1)}
                    error={null}
                  />
                ) : (
                  <p className="text-sm text-muted-foreground">{times("past")}</p>
                )}
                {went && (
                  <p role="alert" className="text-sm text-destructive" data-went>
                    {problemText({ status: "time_not_free" })}
                  </p>
                )}
              </>
            )}
          </>
        )}
        {step === "confirm" && after && picked && (
          <>
            <p ref={lead} tabIndex={-1} className="text-sm font-medium">
              <bdi>{one.customer_name}</bdi> · <bdi>{one.service_name}</bdi>
            </p>
            <dl className="flex flex-col gap-2 text-sm">
              <div data-now>
                <dt className="text-muted-foreground">{t("now")}</dt>
                <dd>
                  {when(one)} · <bdi>{personName(one.staff_id)}</bdi>
                </dd>
              </div>
              <div data-after>
                <dt className="text-muted-foreground">{t("after")}</dt>
                <dd className="font-medium">
                  {when(after)} · <bdi>{personName(picked.staffId)}</bdi>
                </dd>
              </div>
            </dl>
            <p className="text-sm text-muted-foreground">{t("moveNote")}</p>
          </>
        )}
        <ProblemAlert>
          {last !== null && (
            <>
              {(step === "move" || step === "confirm") &&
                !["unavailable", "maybe_saved"].includes(last.status) && <p>{t("notMoved")}</p>}
              <p>{problemText(last.status === "invalid" ? { status: "error" } : last)}</p>
            </>
          )}
        </ProblemAlert>
      </div>
    </Dialog>
  );
}
