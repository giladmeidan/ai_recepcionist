"use client";

import { useEffect, useId, useRef, useState } from "react";
import { useFormatter, useTranslations } from "next-intl";
import {
  Alert,
  Badge,
  Button,
  Card,
  ConfirmDialog,
  Dialog,
  FieldError,
  Input,
  Label,
  Radio,
} from "@aibos/ui";
import type { StaffView, TimeOffView } from "../api/diary";
import {
  addTimeOffAction,
  removeTimeOffAction,
  reviewTimeOffAction,
  type Affected,
  type DiaryState,
} from "../business/diary-actions";
import { addDays, DAYS_AHEAD, localDay, startOfDay, wholeDays } from "../business/diary-time";
import { DiaryStatus, IDLE, useActionForm, useDiaryAction } from "./diary-staff-status";

// Time off, whole local days, for one person or for everyone. Before it is saved, the booked appointments inside it
// are listed; after it, the API's own list of them is what is said. No appointment is moved and no customer is told,
// and the screen says both.

// A local date as the owner reads it. It is the day, not an instant, so it is formatted in UTC.
function useDayText() {
  const format = useFormatter();
  return (day: string) =>
    format.dateTime(new Date(`${day}T12:00:00Z`), {
      weekday: "short",
      day: "numeric",
      month: "numeric",
      year: "numeric",
      timeZone: "UTC",
    });
}

// A stored time off: its days, or, when it is not whole days, its two moments.
export function useTimeOffText(timeZone: string) {
  const t = useTranslations("Diary.timeOff");
  const format = useFormatter();
  const day = useDayText();
  return ({ starts_at, ends_at }: { starts_at: string; ends_at: string }) => {
    const [first, after] = [localDay(starts_at, timeZone), localDay(ends_at, timeZone)];
    const whole =
      startOfDay(first, timeZone).getTime() === Date.parse(starts_at) &&
      startOfDay(after, timeZone).getTime() === Date.parse(ends_at);
    if (whole) {
      const last = addDays(after, -1);
      return first === last ? day(first) : t("range", { from: day(first), to: day(last) });
    }
    const moment = (iso: string) =>
      format.dateTime(new Date(iso), { dateStyle: "short", timeStyle: "short", timeZone });
    return t("range", { from: moment(starts_at), to: moment(ends_at) });
  };
}

function AffectedList({
  appointments,
  timeZone,
  staff,
}: {
  appointments: Affected[];
  timeZone: string;
  // Given when the time off is for everyone: each line then names whose appointment it is.
  staff: StaffView[] | null;
}) {
  const format = useFormatter();
  return (
    <ul className="flex max-h-52 flex-col gap-1 overflow-y-auto text-sm" data-affected>
      {appointments.map((one) => (
        <li key={one.id} className="flex flex-wrap gap-x-2">
          <span className="whitespace-nowrap tabular-nums">
            {format.dateTime(new Date(one.startsAt), {
              weekday: "short",
              day: "numeric",
              month: "numeric",
              hour: "2-digit",
              minute: "2-digit",
              timeZone,
            })}
          </span>
          <bdi>{one.customerName}</bdi>
          <bdi className="text-muted-foreground">{one.serviceName}</bdi>
          {staff !== null && (
            <bdi className="text-muted-foreground">
              {staff.find((person) => person.id === one.staffId)?.name}
            </bdi>
          )}
        </li>
      ))}
    </ul>
  );
}

export function TimeOff({
  businessId,
  timeZone,
  today,
  manage,
  person,
  entries,
  staff,
}: {
  businessId: string;
  timeZone: string;
  today: string;
  manage: boolean;
  person: StaffView;
  // This person's and everyone's.
  entries: TimeOffView[];
  staff: StaffView[];
}) {
  const t = useTranslations("Diary.timeOff");
  const text = useTimeOffText(timeZone);
  const actionForm = useActionForm(businessId);
  const heading = useRef<HTMLHeadingElement>(null);
  // The dialog stays in the page while closed, so it gives the focus back to the button that opened it. Each opening
  // is a new `key`: it starts empty.
  const [adding, setAdding] = useState({ open: false, count: 0 });
  const close = () => setAdding((now) => ({ ...now, open: false }));
  const [added, setAdded] = useState<{ affected: Affected[]; everyone: boolean } | null>(null);
  const [removing, setRemoving] = useState<TimeOffView | null>(null);
  // "Saved" and "removed" are each about the last thing done: either one clears the other.
  const [removed, remove, deleting, forgetRemoved] = useDiaryAction(removeTimeOffAction, (next) => {
    setRemoving(null);
    if (next.status === "removed" || next.status === "gone") setAdded(null);
  });

  // The button that opened the question is gone with its entry: the focus goes to the card's heading.
  useEffect(() => {
    if (removed.status === "removed" || removed.status === "gone") heading.current?.focus();
  }, [removed]);

  const who = (entry: TimeOffView) => (entry.staff_id === null ? t("everyone") : person.name);

  return (
    <Card className="flex flex-col gap-3" data-time-off>
      <h3 ref={heading} tabIndex={-1} className="text-h3 text-foreground">
        {t("title")}
      </h3>
      {entries.length === 0 ? (
        <p className="text-sm text-muted-foreground">{t("empty")}</p>
      ) : (
        <ul className="flex flex-col">
          {entries.map((entry) => (
            <li
              key={entry.id}
              className="flex flex-wrap items-center justify-between gap-2 border-t py-2 text-sm first:border-t-0"
              data-entry
            >
              <span className="flex min-w-0 flex-wrap items-center gap-2">
                <span>{text(entry)}</span>
                {entry.staff_id === null && <Badge tone="brand">{t("everyone")}</Badge>}
              </span>
              {manage && (
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  aria-label={t("removeLabel", { dates: text(entry) })}
                  disabled={deleting}
                  onClick={() => setRemoving(entry)}
                >
                  {t("remove")}
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}

      {added !== null && (
        <Alert tone="success" title={t("added")} role="status" data-added>
          {added.affected.length === 0 ? (
            <p>{t("addedNone")}</p>
          ) : (
            <>
              <p>{t("addedSome", { count: added.affected.length })}</p>
              <AffectedList
                appointments={added.affected}
                timeZone={timeZone}
                staff={added.everyone ? staff : null}
              />
            </>
          )}
        </Alert>
      )}
      <DiaryStatus state={removed} />

      {manage && (
        <Button
          type="button"
          variant="secondary"
          className="self-start"
          onClick={() => {
            setAdded(null);
            setAdding((now) => ({ open: true, count: now.count + 1 }));
          }}
        >
          {t("add")}
        </Button>
      )}

      {manage && (
        <AddTimeOff
          key={adding.count}
          open={adding.open}
          businessId={businessId}
          timeZone={timeZone}
          today={today}
          person={person}
          staff={staff}
          onClose={close}
          onAdded={(affected, everyone) => {
            forgetRemoved();
            setAdded({ affected, everyone });
            close();
          }}
        />
      )}
      {manage && (
        <ConfirmDialog
          open={removing !== null}
          onCancel={() => setRemoving(null)}
          onConfirm={() => removing && remove(actionForm({ time_off_id: removing.id }))}
          title={t("removeTitle")}
          description={
            removing ? t("removeText", { who: who(removing), dates: text(removing) }) : ""
          }
          confirmLabel={t("removeConfirm")}
          cancelLabel={t("cancel")}
          tone="destructive"
          loading={deleting}
        />
      )}
    </Card>
  );
}

// The dialog, in two steps: who and which days, then what is booked in them, and only then the save.
function AddTimeOff({
  open,
  businessId,
  timeZone,
  today,
  person,
  staff,
  onClose,
  onAdded,
}: {
  open: boolean;
  businessId: string;
  timeZone: string;
  today: string;
  person: StaffView;
  staff: StaffView[];
  onClose: () => void;
  onAdded: (affected: Affected[], everyone: boolean) => void;
}) {
  const t = useTranslations("Diary.timeOff");
  const text = useTimeOffText(timeZone);
  const actionForm = useActionForm(businessId);
  const id = useId();
  const [everyone, setEveryone] = useState(false);
  const [first, setFirst] = useState("");
  const [last, setLast] = useState("");
  const [wrong, setWrong] = useState<"datesRequired" | "datesOrder" | "datesRange" | null>(null);
  const title = useRef<HTMLParagraphElement>(null);
  const firstDate = useRef<HTMLInputElement>(null);
  const max = addDays(today, DAYS_AHEAD);

  const [reviewed, review, reviewing, back] = useDiaryAction(reviewTimeOffAction);
  const [saved, save, saving, forget] = useDiaryAction(addTimeOffAction, (next) => {
    if (next.status === "added") onAdded(next.affected, asked?.staffId === null);
  });
  // The API refuses a time off that has ended, which a page left open past midnight can still send: back to the
  // dates, which say so.
  const past = saved.status === "invalid" && saved.fields.includes("ends_at");
  const asked = reviewed.status === "review" ? reviewed.asked : null;
  const listed = reviewed.status === "review" && !past ? reviewed.appointments : null;
  const pending = reviewing || saving;
  const shownWrong = wrong ?? (past ? "datesPast" : null);

  // The second step has nothing focused in it: the focus goes to its first line.
  useEffect(() => {
    if (listed !== null) title.current?.focus();
  }, [listed]);
  useEffect(() => {
    if (past) firstDate.current?.focus();
  }, [past]);

  function next(event: React.FormEvent) {
    event.preventDefault();
    const problem =
      first === "" || last === ""
        ? "datesRequired"
        : last < first
          ? "datesOrder"
          : first < today || last > max
            ? "datesRange"
            : null;
    setWrong(problem);
    // A new question: the last review and its refused save are not about it.
    forget();
    back();
    if (problem === null) {
      review(
        actionForm({ staff_id: everyone ? "" : person.id, ...wholeDays(first, last, timeZone) }),
      );
    }
  }

  // What the review's answer says when it is not a list.
  const reviewFailed: DiaryState = reviewed.status === "review" ? IDLE : reviewed;

  const date = (
    name: string,
    label: string,
    value: string,
    set: (value: string) => void,
    ref?: React.Ref<HTMLInputElement>,
  ) => (
    <div className="flex min-w-0 flex-col gap-1.5">
      <Label htmlFor={`${id}-${name}`}>{label}</Label>
      <Input
        ref={ref}
        id={`${id}-${name}`}
        type="date"
        min={name === "last" && first > today ? first : today}
        max={max}
        value={value}
        onChange={(event) => set(event.target.value)}
        aria-invalid={shownWrong !== null || undefined}
        aria-describedby={shownWrong !== null ? `${id}-wrong` : undefined}
      />
    </div>
  );

  return (
    <Dialog
      open={open}
      onClose={onClose}
      busy={saving}
      title={listed === null ? t("add") : t("reviewTitle")}
      actions={
        listed === null ? (
          <>
            <Button type="button" variant="secondary" disabled={pending} onClick={onClose}>
              {t("cancel")}
            </Button>
            <Button type="submit" form={`${id}-form`} loading={reviewing}>
              {t("next")}
            </Button>
          </>
        ) : (
          <>
            <Button
              type="button"
              variant="secondary"
              disabled={saving}
              onClick={() => {
                forget();
                back();
              }}
            >
              {t("back")}
            </Button>
            <Button
              type="button"
              loading={saving}
              onClick={() =>
                asked &&
                save(
                  actionForm({
                    staff_id: asked.staffId ?? "",
                    starts_at: asked.startsAt,
                    ends_at: asked.endsAt,
                  }),
                )
              }
            >
              {t("save")}
            </Button>
          </>
        )
      }
    >
      {listed === null || asked === null ? (
        <form id={`${id}-form`} noValidate onSubmit={next} className="flex flex-col gap-4">
          {/* Nothing changes under a review that is being read. */}
          <fieldset disabled={reviewing} className="flex min-w-0 flex-col gap-4">
            <fieldset>
              <legend className="text-small font-medium text-foreground">{t("who")}</legend>
              <div className="flex flex-wrap gap-x-6">
                <Radio name="who" checked={!everyone} onChange={() => setEveryone(false)}>
                  <bdi>{person.name}</bdi>
                </Radio>
                <Radio name="who" checked={everyone} onChange={() => setEveryone(true)}>
                  {t("everyone")}
                </Radio>
              </div>
            </fieldset>
            <div className="grid gap-3 sm:grid-cols-2">
              {date("first", t("first"), first, setFirst, firstDate)}
              {date("last", t("last"), last, setLast)}
            </div>
          </fieldset>
          <FieldError id={`${id}-wrong`} role="alert">
            {shownWrong !== null ? t(shownWrong) : null}
          </FieldError>
          {reviewFailed.status === "unavailable" || reviewFailed.status === "error" ? (
            <p role="alert" className="text-sm text-destructive">
              {t("reviewError")}
            </p>
          ) : (
            <DiaryStatus state={reviewFailed} />
          )}
        </form>
      ) : (
        <div className="flex flex-col gap-3" data-review>
          <p ref={title} tabIndex={-1} className="text-sm font-medium text-foreground">
            <bdi>
              {asked.staffId === null
                ? t("everyone")
                : staff.find((one) => one.id === asked.staffId)?.name}
            </bdi>{" "}
            · {text({ starts_at: asked.startsAt, ends_at: asked.endsAt })}
          </p>
          {listed.length === 0 ? (
            <p className="text-sm">{t("reviewNone")}</p>
          ) : (
            <>
              <p className="text-sm">{t("reviewSome", { count: listed.length })}</p>
              <AffectedList
                appointments={listed}
                timeZone={timeZone}
                staff={asked.staffId === null ? staff : null}
              />
              <p className="text-sm text-muted-foreground">{t("stay")}</p>
            </>
          )}
          <DiaryStatus state={saved.status === "invalid" ? { status: "error" } : saved} />
        </div>
      )}
    </Dialog>
  );
}
