"use client";

import { useLocale, useTranslations } from "next-intl";
import { Button, Card, cn } from "@aibos/ui";
import type { DiaryMode } from "../api/diary";
import { setDiaryModeAction } from "../business/diary-actions";
import { staffPath } from "../business/sections";
import { getPathname } from "../i18n/navigation";
import { DiaryStatus, HiddenFields, useDiaryAction } from "./diary-staff-status";

// Google or our own diary (T348), on "חיבורים". Drawn only in the local setup: the add-on cannot be bought yet. The
// switch moves and cancels no appointment. A link to the staff screen, so the team can be set up before switching.
export function DiaryModeCard({
  businessId,
  mode,
}: {
  businessId: string;
  // Null: it could not be read.
  mode: DiaryMode | null;
}) {
  const t = useTranslations("Diary.mode");
  const locale = useLocale();
  const [state, run, pending] = useDiaryAction(setDiaryModeAction);
  const other: DiaryMode = mode === "own" ? "google" : "own";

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
            <Button type="submit" variant="secondary" loading={pending}>
              {t(other === "own" ? "toOwn" : "toGoogle")}
            </Button>
          </form>
          {state.status === "switched" ? (
            <p role="status" className="text-sm">
              {t(`switched.${state.mode}`)}
            </p>
          ) : (
            <DiaryStatus state={state} />
          )}
        </>
      )}
      <a
        href={getPathname({ href: staffPath(businessId), locale })}
        className={cn(
          "inline-flex min-h-11 items-center self-start text-sm font-medium text-brand hover:text-brand-hover hover:underline",
        )}
      >
        {t("staff")}
      </a>
    </Card>
  );
}
