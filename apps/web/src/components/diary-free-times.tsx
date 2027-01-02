"use client";

import { useEffect, useId, useState } from "react";
import { unstable_rethrow } from "next/navigation";
import { useTranslations } from "next-intl";
import { Button, FieldError } from "@aibos/ui";
import { freeTimesAction, type AppointmentState } from "../business/diary-appointment-actions";
import type { FreeChoice } from "../business/diary-day";
import { addDays, clockOf, DAYS_AHEAD, startOfDay } from "../business/diary-time";
import { useActionForm } from "./diary-staff-status";

// The free times of one treatment on one day, read when the choice is made and again when `version` goes up (a time
// was taken meanwhile). Only these can be booked here.

// `moving` is null for a new one. For a move: the appointment, whose own time counts as free, and `skip`, the start
// that would change nothing ("" with another person).
export type FreeQuery = {
  serviceId: string;
  day: string;
  staffId: string;
  moving: { id: string; skip: string } | null;
};

export type FreeTimesState =
  | { status: "idle" }
  | { status: "loading" }
  | { status: "failed" }
  | { status: "ready"; times: FreeChoice[] };

// Today and up to a year ahead: what the add and the move can choose.
export const bookableDay = (day: string, today: string) =>
  day >= today && day <= addDays(today, DAYS_AHEAD);

// A choice as the times that were read hold it, or null when they do not hold it any more. Until they are read it stands.
export function stillFree(choice: FreeChoice | null, free: FreeTimesState): FreeChoice | null {
  if (choice === null || free.status !== "ready") return choice;
  const at = Date.parse(choice.startsAt);
  return free.times.find((one) => Date.parse(one.startsAt) === at) ?? null;
}

export function useFreeTimes(
  businessId: string,
  timeZone: string,
  query: FreeQuery | null,
  version: number,
): FreeTimesState {
  const actionForm = useActionForm(businessId);
  const key =
    query &&
    [query.serviceId, query.day, query.staffId, query.moving?.id, query.moving?.skip, version].join(
      "|",
    );
  const [answer, setAnswer] = useState<{ key: string; state: AppointmentState } | null>(null);

  useEffect(() => {
    if (query === null || key === null) return;
    // An answer to an older choice is dropped.
    let current = true;
    const ask = async () => {
      let state: AppointmentState;
      try {
        state = await freeTimesAction(
          { status: "idle" },
          actionForm({
            service_id: query.serviceId,
            day: query.day,
            staff_id: query.staffId,
            moving: query.moving?.id ?? "",
            skip: query.moving?.skip ?? "",
            from: startOfDay(query.day, timeZone).toISOString(),
            to: startOfDay(addDays(query.day, 1), timeZone).toISOString(),
          }),
        );
      } catch (error) {
        unstable_rethrow(error);
        state = { status: "unavailable" };
      }
      if (current) setAnswer({ key, state });
    };
    void ask();
    return () => {
      current = false;
    };
    // `key` holds everything that changes the question.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  if (key === null) return { status: "idle" };
  if (answer?.key !== key) return { status: "loading" };
  return answer.state.status === "times"
    ? { status: "ready", times: answer.state.times }
    : { status: "failed" };
}

export function TimeChoices({
  timeZone,
  free,
  value,
  onChange,
  onRetry,
  error,
  firstRef,
  startHere = false,
}: {
  timeZone: string;
  free: FreeTimesState;
  value: FreeChoice | null;
  onChange: (choice: FreeChoice) => void;
  onRetry: () => void;
  error: string | null;
  // The first time, for the focus when a choice is missing.
  firstRef?: React.Ref<HTMLInputElement>;
  // The dialog opens with the focus here, before the times are read.
  startHere?: boolean;
}) {
  const t = useTranslations("Diary.times");
  const id = useId();
  const said =
    free.status === "idle"
      ? t("pick")
      : free.status === "loading"
        ? t("loading")
        : free.status === "ready" && free.times.length === 0
          ? t("none")
          : null;

  return (
    <fieldset
      className="flex min-w-0 flex-col gap-2"
      aria-describedby={error !== null ? `${id}-error` : undefined}
      aria-busy={free.status === "loading" || undefined}
      data-times={free.status}
      tabIndex={startHere ? -1 : undefined}
      data-autofocus={startHere ? "" : undefined}
    >
      <legend className="mb-1.5 text-small font-medium text-foreground">{t("title")}</legend>
      <p role="status" className={said === null ? "sr-only" : "text-sm text-muted-foreground"}>
        {said}
      </p>
      {free.status === "failed" && (
        <div className="flex flex-wrap items-center gap-2">
          <p role="alert" className="text-sm text-destructive">
            {t("error")}
          </p>
          <Button type="button" variant="secondary" size="sm" onClick={onRetry}>
            {t("retry")}
          </Button>
        </div>
      )}
      {free.status === "ready" && free.times.length > 0 && (
        <div className="grid max-h-56 grid-cols-3 gap-2 overflow-y-auto p-1 sm:grid-cols-4">
          {free.times.map((choice, i) => (
            <label
              key={choice.startsAt}
              className="relative flex h-11 items-center justify-center rounded-lg border text-sm font-medium has-checked:border-primary has-checked:bg-primary has-checked:text-primary-foreground"
            >
              <input
                ref={i === 0 ? firstRef : undefined}
                type="radio"
                name={`${id}-time`}
                checked={value?.startsAt === choice.startsAt}
                onChange={() => onChange(choice)}
                aria-invalid={error !== null || undefined}
                className="absolute inset-0 cursor-pointer appearance-none rounded-lg"
              />
              <bdi dir="ltr" className="tabular-nums">
                {clockOf(choice.startsAt, timeZone)}
              </bdi>
            </label>
          ))}
        </div>
      )}
      <FieldError id={`${id}-error`} role="alert">
        {error}
      </FieldError>
    </fieldset>
  );
}
