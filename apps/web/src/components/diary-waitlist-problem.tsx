"use client";

import { useTranslations } from "next-intl";
import type { WaitlistState } from "../business/diary-waitlist-actions";

// The words for what stopped a change of the waiting list (T394): its own two, and what every write of the diary can say.
export function useWaitlistProblem() {
  const shared = useTranslations("Diary.results");
  const diary = useTranslations("Diary.problems");
  const own = useTranslations("Diary.waitlist");
  return (state: WaitlistState): string | null => {
    switch (state.status) {
      case "limit":
      case "too_many":
      case "forbidden":
      case "gone":
      case "unavailable":
      case "paused":
      case "error":
        return shared(state.status);
      case "diary_off":
        return diary("diary_off");
      case "waitlist_off":
        return own("offMeanwhile");
      case "invalid":
        return shared("error");
      default:
        return null;
    }
  };
}
