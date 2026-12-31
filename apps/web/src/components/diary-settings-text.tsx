"use client";

import { useTranslations } from "next-intl";
import type { RuleKey, RuleValue } from "../business/diary-settings";

// How the booking settings are said (T350): a length of time, and a rule's value.

// Whole hours as hours, anything else as minutes.
export function useSpan() {
  const t = useTranslations("Diary.setup.span");
  return (minutes: number) =>
    minutes > 0 && minutes % 60 === 0
      ? t("hours", { count: minutes / 60 })
      : t("minutes", { count: minutes });
}

export function useRuleText() {
  const values = useTranslations("Diary.setup.values");
  const time = useTranslations("Diary.setup.span");
  const span = useSpan();
  return (key: RuleKey, value: RuleValue): React.ReactNode => {
    switch (key) {
      case "customer_picks_staff":
        return values(value ? "yes" : "no");
      case "approval":
        return values(value as "never" | "first_visit" | "always");
      case "questions": {
        const questions = value as string[];
        if (questions.length === 0) return values("none");
        // The owner's own words, each on its line.
        return questions.map((question, i) => (
          <bdi key={i} className="block">
            {question}
          </bdi>
        ));
      }
      case "horizon_days":
        return time("days", { count: value as number });
      case "gap_minutes":
        return value === 0 ? values("none") : span(value as number);
      default:
        return span(value as number);
    }
  };
}
