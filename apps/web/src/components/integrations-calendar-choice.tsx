"use client";

import { useLocale, useTranslations } from "next-intl";
import { Badge, Button, Card, CheckIcon, cn } from "@aibos/ui";
import type { DiaryMode } from "../api/diary";
import type { DraftStatus } from "../api/diary-draft";
import { diaryDraftPath, diaryPath, diarySwitchPath, staffPath } from "../business/sections";
import { getPathname } from "../i18n/navigation";
import { CalendarIcon } from "./calendar-icon";
import { WRAPS } from "./diary-draft-make";
import { CalendarCard, LaterIcon, UseBand } from "./integrations-calendar-card";

// "היומן לתורים" on "חיבורים" (T348, T390): Google Calendar and our own diary as one choice of two cards with the same
// parts in the same places (is it in use, what it is, what she does in it, the buttons at the bottom). Drawn only in the
// local setup: the add-on cannot be bought yet. The card that is not in use links to the switch, a page of its own (T354).
// While the copy back to Google is not finished, both cards say so, and the link goes on with it. Our card links to the
// diary, the team and the draft the setup offers (T351).

const LINK =
  "inline-flex min-h-11 items-center text-sm font-medium text-brand hover:text-brand-hover hover:underline";
const OWN_CAN = ["check_availability", "create_booking", "change_booking"] as const;

export function CalendarChoice({
  businessId,
  mode,
  paused = false,
  draft,
  google,
}: {
  businessId: string;
  // Null: it could not be read. No card is then said to be in use, and there is no switch.
  mode: DiaryMode | null;
  // The appointments of our diary are being copied back to Google, or were and it stopped: nothing is booked.
  paused?: boolean;
  // Null: it could not be read, and the link says only what it is for.
  draft: DraftStatus | null;
  google: Omit<React.ComponentProps<typeof CalendarCard>, "use" | "switcher" | "pause">;
}) {
  const t = useTranslations("Diary.mode");
  const locale = useLocale();
  const href = (path: string) => getPathname({ href: path, locale });
  const view = draft?.draft ?? null;
  const open = view?.open_items.length ?? 0;
  const draftLink =
    view?.state === "confirmed"
      ? t("draftDone")
      : view?.state === "open"
        ? open > 0
          ? t("draftWaits", { count: open })
          : t("draftReady")
        : t("draft");
  const own = mode === "own";
  const books = own && !paused;

  const switchLink = (to: DiaryMode) => (
    <Button asChild variant="secondary" className={WRAPS}>
      <a href={href(diarySwitchPath(businessId))} data-switch-to={to}>
        {t(paused ? "goOn" : to === "own" ? "toOwn" : "toGoogle")}
      </a>
    </Button>
  );

  return (
    <section
      aria-labelledby="calendar-choice"
      className="flex flex-col gap-4"
      data-diary-mode={mode ?? "unknown"}
    >
      <div className="flex flex-col gap-1">
        <h2 id="calendar-choice" className="text-h2 text-foreground">
          {t("title")}
        </h2>
        <p className="text-sm text-muted-foreground">
          {t("lead")} {t("note")}
        </p>
      </div>
      {mode === null && (
        <p role="alert" className="text-sm text-destructive">
          {t("loadError")}
        </p>
      )}
      <div className="grid gap-4 lg:grid-cols-2">
        <CalendarCard
          {...google}
          use={mode === null ? "unknown" : own ? "other" : "here"}
          pause={paused ? "copying" : null}
          switcher={own ? switchLink("google") : null}
        />
        <Card
          className={
            own
              ? cn(
                  "flex flex-col gap-4 overflow-hidden pt-0",
                  paused ? "border-warning/50" : "border-brand",
                )
              : "flex flex-col gap-4 overflow-hidden pt-0"
          }
          data-own-diary={mode === null ? "unknown" : own ? "here" : "other"}
        >
          {mode !== null && (
            <UseBand use={own ? "here" : "other"} warning={own && paused ? "paused" : null} />
          )}
          <div className={mode === null ? "flex items-start gap-3 pt-5" : "flex items-start gap-3"}>
            <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-primary text-primary-foreground">
              <CalendarIcon className="size-4.5" />
            </span>
            <div className="flex min-w-0 flex-1 flex-col">
              <h3 className="text-h3 text-foreground">{t("ownName")}</h3>
              <p className="text-small text-muted-foreground">{t("ownWhat")}</p>
            </div>
            <Badge tone="neutral">{t("local")}</Badge>
          </div>
          <div className="flex flex-col gap-2" data-capabilities={books ? "now" : "later"}>
            <h4 className="text-sm font-medium text-foreground">
              {t(books ? "canNow" : mode === "google" ? "canLater" : "canUnknown")}
            </h4>
            <ul className="flex flex-col gap-1.5 text-sm">
              {OWN_CAN.map((can) => (
                <li
                  key={can}
                  className={
                    books
                      ? "flex items-center gap-2"
                      : "flex items-center gap-2 text-muted-foreground"
                  }
                >
                  {books ? (
                    <CheckIcon className="size-3.5 shrink-0 text-brand" />
                  ) : (
                    <LaterIcon className="size-3.5 shrink-0" />
                  )}
                  {t(`can.${can}`)}
                </li>
              ))}
            </ul>
            <p className="text-small text-muted-foreground">{t("ownEvents")}</p>
          </div>
          <div className="mt-auto flex flex-wrap items-center gap-x-4 gap-y-2">
            {mode === "google" && switchLink("own")}
            {own && (
              <Button asChild variant="secondary" className={WRAPS}>
                <a href={href(diaryPath(businessId))}>{t("openDiary")}</a>
              </Button>
            )}
            {/* After going back to Google the appointments of our diary stay in it to read (T354). Whether any are ahead,
                or there ever were, is not known here; the page itself says so when there are none. */}
            {mode === "google" && (
              <a href={href(diaryPath(businessId))} className={LINK} data-read-diary>
                {t("readDiary")}
              </a>
            )}
            <a href={href(staffPath(businessId))} className={LINK}>
              {t("staff")}
            </a>
            <a href={href(diaryDraftPath(businessId))} className={LINK}>
              {draftLink}
            </a>
          </div>
        </Card>
      </div>
    </section>
  );
}
