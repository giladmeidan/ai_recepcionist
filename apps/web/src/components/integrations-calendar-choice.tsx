"use client";

import { useEffect, useRef } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Badge, Button, Card, CheckIcon } from "@aibos/ui";
import type { DiaryMode } from "../api/diary";
import type { DraftStatus } from "../api/diary-draft";
import { setDiaryModeAction } from "../business/diary-actions";
import { diaryDraftPath, diaryPath, staffPath } from "../business/sections";
import { getPathname } from "../i18n/navigation";
import { CalendarIcon } from "./calendar-icon";
import { WRAPS } from "./diary-draft-make";
import { DiaryStatus, HiddenFields, useDiaryAction, useFocusBack } from "./diary-staff-status";
import { CalendarCard, LaterIcon, UseBand } from "./integrations-calendar-card";

// "היומן לתורים" on "חיבורים" (T348, T390): Google Calendar and our own diary as one choice of two cards with the same
// parts in the same places (is it in use, what it is, what she does in it, the buttons at the bottom). Drawn only in the
// local setup: the add-on cannot be bought yet. The switch is on the card that is not in use; it moves and cancels no
// appointment. Our card links to the diary, the team and the draft the setup offers (T351); while that draft has items
// to check, the switch is refused and they are named there.

const LINK =
  "inline-flex min-h-11 items-center text-sm font-medium text-brand hover:text-brand-hover hover:underline";
const OWN_CAN = ["check_availability", "create_booking", "change_booking"] as const;

export function CalendarChoice({
  businessId,
  mode,
  draft,
  google,
}: {
  businessId: string;
  // Null: it could not be read. No card is then said to be in use, and there is no switch.
  mode: DiaryMode | null;
  // Null: it could not be read, and the link says only what it is for.
  draft: DraftStatus | null;
  google: Omit<React.ComponentProps<typeof CalendarCard>, "use" | "switcher">;
}) {
  const t = useTranslations("Diary.mode");
  const item = useTranslations("Diary.draft");
  const locale = useLocale();
  const [state, run, pending] = useDiaryAction(setDiaryModeAction);
  const press = useFocusBack(pending);
  const said = useRef<HTMLDivElement>(null);
  // The pressed button is gone after a switch, and a refusal lists what to check: both take the focus.
  useEffect(() => {
    if (state.status === "unchecked" || state.status === "switched") said.current?.focus();
  }, [state]);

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

  // What a failed switch came to stands on a line of its own under the button. Its regions are in the page while nothing
  // is said, so a failure is announced.
  const quiet = ["idle", "switched", "unchecked"].includes(state.status);
  const switchTo = (to: DiaryMode) => (
    <>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          run(new FormData(event.currentTarget));
        }}
      >
        <HiddenFields businessId={businessId} />
        <input type="hidden" name="mode" value={to} />
        <Button
          type="submit"
          variant="secondary"
          className={WRAPS}
          loading={pending}
          onClick={(event) => press(event.currentTarget)}
        >
          {t(to === "own" ? "toOwn" : "toGoogle")}
        </Button>
      </form>
      <div className={quiet ? "sr-only" : "order-last basis-full"}>
        <DiaryStatus state={state} />
      </div>
    </>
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
      {state.status === "switched" && (
        <div ref={said} tabIndex={-1} role="status" className="text-sm">
          {t(`switched.${state.mode}`)}
        </div>
      )}
      <div className="grid gap-4 lg:grid-cols-2">
        <CalendarCard
          {...google}
          use={mode === null ? "unknown" : own ? "other" : "here"}
          switcher={own ? switchTo("google") : null}
        />
        <Card
          className={
            own
              ? "flex flex-col gap-4 overflow-hidden border-brand pt-0"
              : "flex flex-col gap-4 overflow-hidden pt-0"
          }
          data-own-diary={mode === null ? "unknown" : own ? "here" : "other"}
        >
          {mode !== null && <UseBand use={own ? "here" : "other"} />}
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
          <div className="flex flex-col gap-2">
            <h4 className="text-sm font-medium text-foreground">
              {t(mode === null ? "canUnknown" : own ? "canNow" : "canLater")}
            </h4>
            <ul className="flex flex-col gap-1.5 text-sm">
              {OWN_CAN.map((can) => (
                <li
                  key={can}
                  className={
                    own
                      ? "flex items-center gap-2"
                      : "flex items-center gap-2 text-muted-foreground"
                  }
                >
                  {own ? (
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
          {state.status === "unchecked" && (
            <div ref={said} tabIndex={-1} role="alert" className="text-sm" data-unchecked>
              <p className="font-medium text-destructive">
                {t(state.items.length > 0 ? "unchecked" : "uncheckedNone")}
              </p>
              <ul className="list-disc ps-5">
                {state.items.map(({ id, kind, name }) => (
                  <li key={id}>{item(`label.${kind}`, { name: name ?? "" })}</li>
                ))}
              </ul>
              <a href={href(diaryDraftPath(businessId))} className={LINK}>
                {t("toDraft")}
              </a>
            </div>
          )}
          <div className="mt-auto flex flex-wrap items-center gap-x-4 gap-y-2">
            {mode === "google" && switchTo("own")}
            {own && (
              <Button asChild variant="secondary" className={WRAPS}>
                <a href={href(diaryPath(businessId))}>{t("openDiary")}</a>
              </Button>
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
