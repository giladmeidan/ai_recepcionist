"use client";

import { useEffect, useId, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { Button, Card, ConfirmDialog, Input, Label, Select } from "@aibos/ui";
import type { StaffView, TimeOffView } from "../api/diary";
import { removeTimeOffAction, type Affected } from "../business/diary-actions";
import { addDays, DAYS_AHEAD, instantAt } from "../business/diary-time";
import { bookableDay } from "./diary-free-times";
import { DiaryStatus, useActionForm, useDiaryAction } from "./diary-staff-status";
import {
  ReviewedTimeOff,
  useRemovalWords,
  useTimeOffText,
  type Checked,
} from "./diary-staff-time-off";

// Blocked time in the diary (T349): a part of one day, for one person or everyone, through the staff screen's review;
// and what is blocked on the day shown, with its removal. Owner and administrator only, as the API.

export function BlockTime({
  open,
  businessId,
  timeZone,
  today,
  day: shown,
  staff,
  onClose,
  onAdded,
}: {
  open: boolean;
  businessId: string;
  timeZone: string;
  today: string;
  day: string;
  staff: StaffView[];
  onClose: () => void;
  onAdded: (affected: Affected[], everyone: boolean) => void;
}) {
  const t = useTranslations("Diary.block");
  const everyone = useTranslations("Diary.timeOff");
  const id = useId();
  const router = useRouter();
  // Closing after a lost answer reads the day again.
  const unanswered = useRef(false);
  // Empty: everyone.
  const [who, setWho] = useState("");
  const [day, setDay] = useState(bookableDay(shown, today) ? shown : today);
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");

  function check(): Checked {
    if (day === "" || from === "" || to === "") return { problem: "datesRequired" };
    // "HH:MM" sorts as text.
    if (to <= from) return { problem: "datesOrder" };
    if (!bookableDay(day, today)) return { problem: "datesRange" };
    const [start, end] = [instantAt(day, from, timeZone), instantAt(day, to, timeZone)];
    if (end.getTime() <= Date.now()) return { problem: "datesPast" };
    return { ask: { staff_id: who, starts_at: start.toISOString(), ends_at: end.toISOString() } };
  }

  return (
    <ReviewedTimeOff
      open={open}
      businessId={businessId}
      timeZone={timeZone}
      staff={staff}
      words="Diary.block"
      check={check}
      onUnanswered={() => (unanswered.current = true)}
      onClose={() => {
        if (unanswered.current) router.refresh();
        onClose();
      }}
      onAdded={onAdded}
      fields={(about, firstField) => (
        <>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`${id}-who`}>{t("who")}</Label>
            <Select id={`${id}-who`} value={who} onChange={(event) => setWho(event.target.value)}>
              <option value="">{everyone("everyone")}</option>
              {staff
                .filter((one) => one.is_active)
                .map((one) => (
                  <option key={one.id} value={one.id}>
                    {one.name}
                  </option>
                ))}
            </Select>
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`${id}-date`}>{t("date")}</Label>
            <Input
              ref={firstField}
              id={`${id}-date`}
              type="date"
              min={today}
              max={addDays(today, DAYS_AHEAD)}
              value={day}
              onChange={(event) => setDay(event.target.value)}
              {...about}
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            {(
              [
                ["from", from, setFrom],
                ["to", to, setTo],
              ] as const
            ).map(([name, value, set]) => (
              <div key={name} className="flex min-w-0 flex-col gap-1.5">
                <Label htmlFor={`${id}-${name}`}>{t(name)}</Label>
                <Input
                  id={`${id}-${name}`}
                  type="time"
                  value={value}
                  onChange={(event) => set(event.target.value)}
                  {...about}
                />
              </div>
            ))}
          </div>
        </>
      )}
    />
  );
}

export function DayTimeOff({
  businessId,
  timeZone,
  manage,
  entries,
  staff,
}: {
  businessId: string;
  timeZone: string;
  manage: boolean;
  // What overlaps the day shown.
  entries: TimeOffView[];
  staff: StaffView[];
}) {
  const t = useTranslations("Diary.timeOff");
  const day = useTranslations("Diary.day");
  const text = useTimeOffText(timeZone);
  const actionForm = useActionForm(businessId);
  const result = useRef<HTMLDivElement>(null);
  const removal = useRemovalWords(timeZone);
  const router = useRouter();
  const [removing, setRemoving] = useState<TimeOffView | null>(null);
  const [removed, remove, deleting] = useDiaryAction(removeTimeOffAction, (next) => {
    setRemoving(null);
    // It may have been removed: the day is read again.
    if (next.status === "unavailable") router.refresh();
  });

  // The button that opened the question is gone with its entry: the focus goes to what is said.
  useEffect(() => {
    if (removed.status === "removed" || removed.status === "gone") result.current?.focus();
  }, [removed]);

  const who = (entry: TimeOffView) =>
    entry.staff_id === null
      ? t("everyone")
      : (staff.find((one) => one.id === entry.staff_id)?.name ?? "");

  return (
    <>
      {entries.length > 0 && (
        <Card className="flex flex-col gap-2" data-time-off>
          <h3 className="text-h3 text-foreground">{day("timeOff")}</h3>
          <ul className="flex flex-col">
            {entries.map((entry) => (
              <li
                key={entry.id}
                className="flex flex-wrap items-center justify-between gap-2 border-t py-2 text-sm first:border-t-0"
                data-entry
              >
                <span className="min-w-0">
                  <bdi className="font-medium">{who(entry)}</bdi> · {text(entry)}
                </span>
                {manage && (
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    aria-label={removal.of(entry)("removeLabel", {
                      dates: `${who(entry)}, ${text(entry)}`,
                    })}
                    disabled={deleting}
                    onClick={() => setRemoving(entry)}
                  >
                    {t("remove")}
                  </Button>
                )}
              </li>
            ))}
          </ul>
        </Card>
      )}
      <div ref={result} tabIndex={-1}>
        <DiaryStatus state={removed} partDay={removal.part} />
      </div>
      {manage && (
        <ConfirmDialog
          open={removing !== null}
          onCancel={() => setRemoving(null)}
          onConfirm={() => {
            if (removing === null) return;
            removal.asked(removing);
            remove(actionForm({ time_off_id: removing.id }));
          }}
          title={removal.of(removing)("removeTitle")}
          description={
            removing ? t("removeText", { who: who(removing), dates: text(removing) }) : ""
          }
          confirmLabel={t("removeConfirm")}
          cancelLabel={t("cancel")}
          tone="destructive"
          loading={deleting}
        />
      )}
    </>
  );
}
