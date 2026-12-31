"use client";

import { useTranslations } from "next-intl";
import { Badge } from "@aibos/ui";
import { rulesFromDraft, type RulesDraft } from "../business/diary-settings";
import { AgentBubble, OwnerBubble } from "./chat-parts";
import { useSpan } from "./diary-settings-text";

// A short example chat made by code from what the form holds now (T350): no model, nothing saved. A number the form
// does not hold as one is left out of the chat rather than guessed.

const DAY = 1440;

export function BookingPreview({ draft, service }: { draft: RulesDraft; service: string | null }) {
  const t = useTranslations("Diary.setup.preview");
  const time = useTranslations("Diary.setup.span");
  const span = useSpan();
  const rules = rulesFromDraft(draft, null);
  const notice = rules.min_notice_minutes as number | null;
  const horizon = rules.horizon_days as number | null;
  const cancel = rules.cancel_until_minutes as number | null;
  // Where the salon approves bookings itself, nothing is held or booked: she takes a message (T352).
  const books = rules.approval === "never";
  // Up, to whole days: a day rounded down offers a time the notice forbids.
  const days = notice === null || notice < 0 ? 0 : Math.ceil(notice / DAY);
  const when =
    days === 0
      ? t("today")
      : days === 1
        ? t("tomorrow")
        : t("inDays", { span: time("days", { count: days }) });

  const customer = (key: string, children: React.ReactNode) => (
    <OwnerBubble key={key} who={t("customer")}>
      {children}
    </OwnerBubble>
  );
  const business = (key: string, children: React.ReactNode) => (
    <AgentBubble key={key} name={t("business")}>
      {children}
    </AgentBubble>
  );

  // A returning customer of "first visit" books, and may cancel there (T353), so the example keeps that part.
  const cancelExample = rules.approval !== "always" &&
    cancel !== null &&
    cancel >= 0 && [
      customer("cancel-ask", t("cancelAsk")),
      business(
        "cancel",
        cancel === 0 ? t("cancelAnytime") : t("cancelUntil", { span: span(cancel) }),
      ),
    ];

  return (
    <aside
      aria-labelledby="booking-preview"
      className="flex min-w-0 flex-col gap-3 rounded-xl border bg-background p-4 lg:sticky lg:top-4"
      data-preview
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="booking-preview" className="text-h3 text-foreground">
          {t("title")}
        </h2>
        <Badge tone="neutral">{t("badge")}</Badge>
      </div>
      <p className="text-small text-muted-foreground">{t("note")}</p>
      <div className="flex flex-col gap-2 wrap-anywhere">
        {customer("ask", t.rich("ask", { service: () => <bdi>{service ?? t("treatment")}</bdi> }))}
        {books ? (
          <>
            {rules.customer_picks_staff && [
              business("who", t("who")),
              customer("anyone", t("anyone")),
            ]}
            {rules.questions!.flatMap((question, i) => [
              business(`question-${i}`, <bdi>{question}</bdi>),
              customer(`answer-${i}`, t("answer")),
            ])}
            {business("offer", t("offer", { when }))}
            {customer("yes", t("yes"))}
            {business("booked", t("booked"))}
          </>
        ) : (
          <>
            {business("message", t(rules.approval === "always" ? "messageAlways" : "messageFirst"))}
            {customer("yes", t("yes"))}
            {business("noted", t("noted"))}
          </>
        )}
        {cancelExample}
      </div>
      {rules.approval !== "always" &&
        notice !== null &&
        notice >= 0 &&
        horizon !== null &&
        horizon > 0 && (
          <p className="text-small text-muted-foreground" data-preview-limits>
            {notice === 0
              ? t("limitsNoNotice", { days: time("days", { count: horizon }) })
              : t("limits", { notice: span(notice), days: time("days", { count: horizon }) })}
          </p>
        )}
    </aside>
  );
}
