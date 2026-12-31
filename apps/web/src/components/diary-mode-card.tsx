"use client";

import { useEffect, useRef } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Button, Card } from "@aibos/ui";
import type { DiaryMode } from "../api/diary";
import type { DraftStatus } from "../api/diary-draft";
import { setDiaryModeAction } from "../business/diary-actions";
import { diaryDraftPath, staffPath } from "../business/sections";
import { getPathname } from "../i18n/navigation";
import { WRAPS } from "./diary-draft-make";
import { DiaryStatus, HiddenFields, useDiaryAction, useFocusBack } from "./diary-staff-status";

const LINK =
  "inline-flex min-h-11 items-center self-start text-sm font-medium text-brand hover:text-brand-hover hover:underline";

// Google or our own diary (T348), on "חיבורים". Drawn only in the local setup: the add-on cannot be bought yet. The
// switch moves and cancels no appointment. A link to the staff screen, so the team can be set up before switching, and
// one to the draft the setup offers (T351), which says whether one waits or was confirmed; while that draft has items
// to check, the switch is refused and they are named here.
export function DiaryModeCard({
  businessId,
  mode,
  draft,
}: {
  businessId: string;
  // Null: it could not be read.
  mode: DiaryMode | null;
  // Null: it could not be read, and the link says only what it is for.
  draft: DraftStatus | null;
}) {
  const t = useTranslations("Diary.mode");
  const locale = useLocale();
  const [state, run, pending] = useDiaryAction(setDiaryModeAction);
  const other: DiaryMode = mode === "own" ? "google" : "own";
  const item = useTranslations("Diary.draft");
  const draftHref = getPathname({ href: diaryDraftPath(businessId), locale });
  const waiting = useRef<HTMLDivElement>(null);
  const press = useFocusBack(pending);
  useEffect(() => {
    if (state.status === "unchecked") waiting.current?.focus();
  }, [state]);
  const view = draft?.draft ?? null;
  const open = view?.open_items.length ?? 0;
  const link =
    view?.state === "confirmed"
      ? t("draftDone")
      : view?.state === "open"
        ? open > 0
          ? t("draftWaits", { count: open })
          : t("draftReady")
        : t("draft");

  return (
    <Card className="flex flex-col gap-3" data-diary-mode={mode ?? "unknown"}>
      <h2 className="text-h3 text-foreground">{t("title")}</h2>
      <p className="text-small text-muted-foreground">{t("local")}</p>
      {mode === null ? (
        <p role="alert" className="text-sm text-destructive">
          {t("loadError")}
        </p>
      ) : (
        <>
          <p className="text-sm font-medium text-foreground">{t(mode)}</p>
          <p className="text-sm text-muted-foreground">{t("note")}</p>
          <form
            onSubmit={(event) => {
              event.preventDefault();
              run(new FormData(event.currentTarget));
            }}
          >
            <HiddenFields businessId={businessId} />
            <input type="hidden" name="mode" value={other} />
            <Button
              type="submit"
              variant="secondary"
              className={WRAPS}
              loading={pending}
              onClick={(event) => press(event.currentTarget)}
            >
              {t(other === "own" ? "toOwn" : "toGoogle")}
            </Button>
          </form>
          {state.status === "unchecked" ? (
            <div ref={waiting} tabIndex={-1} role="alert" className="text-sm" data-unchecked>
              <p className="font-medium text-destructive">
                {t(state.items.length > 0 ? "unchecked" : "uncheckedNone")}
              </p>
              <ul className="list-disc ps-5">
                {state.items.map(({ id, kind, name }) => (
                  <li key={id}>{item(`label.${kind}`, { name: name ?? "" })}</li>
                ))}
              </ul>
              <a href={draftHref} className={LINK}>
                {t("toDraft")}
              </a>
            </div>
          ) : state.status === "switched" ? (
            <p role="status" className="text-sm">
              {t(`switched.${state.mode}`)}
            </p>
          ) : (
            <DiaryStatus state={state} />
          )}
        </>
      )}
      <div className="flex flex-wrap gap-x-4">
        <a href={getPathname({ href: staffPath(businessId), locale })} className={LINK}>
          {t("staff")}
        </a>
        <a href={draftHref} className={LINK}>
          {link}
        </a>
      </div>
    </Card>
  );
}
