"use client";

import { useTranslations } from "next-intl";
import type { AppointmentProblem, AppointmentState } from "../business/diary-appointment-actions";

// The words for what stopped a change of an appointment (T349). The region is always in the page, empty until filled,
// so a screen reader says the message.

// What every write of the diary can say (`Diary.results`); the rest is the appointments' own (`Diary.problems`).
const SHARED = ["too_many", "forbidden", "gone", "unavailable", "paused", "error"] as const;
type Shared = (typeof SHARED)[number];
const isShared = (status: AppointmentProblem): status is Shared =>
  (SHARED as readonly string[]).includes(status);

const DONE = [
  "idle",
  "added",
  "moved",
  "cancel_done",
  "marked",
  "times",
  "invalid",
  "gift_pressed",
];

export function useProblemText() {
  const shared = useTranslations("Diary.results");
  const own = useTranslations("Diary.problems");
  return (state: AppointmentState | null): string | null => {
    if (state === null || DONE.includes(state.status)) return null;
    const status = state.status as AppointmentProblem;
    return isShared(status) ? shared(status) : own(status);
  };
}

export function ProblemAlert({ children }: { children: React.ReactNode }) {
  return (
    <div role="alert" className={children ? "text-sm text-destructive" : "sr-only"} data-problem>
      {children}
    </div>
  );
}
