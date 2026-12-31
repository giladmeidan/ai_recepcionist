"use client";

import { useTranslations } from "next-intl";
import { Button } from "@aibos/ui";
import { makeDraftAction, type DraftActionState } from "../business/diary-draft-actions";
import { DiaryStatus, useActionForm, useDiaryAction, useFocusBack } from "./diary-staff-status";

// A button of the draft's screens wraps its words on a narrow screen: the kit's does not.
export const WRAPS = "h-auto min-h-11 max-w-full shrink py-2 whitespace-normal";

// The press that makes the draft (T351), on the offer and on the draft's page. The API reads the owner's notes with
// a model, which can take a minute: the button is off meanwhile. A lost answer is safe to press again, since an open
// draft comes back as it is.
export function MakeDraft({
  businessId,
  label,
  variant = "default",
  onMade,
  other,
  lost,
}: {
  businessId: string;
  label: string;
  variant?: "default" | "secondary";
  onMade?: () => void;
  // What stands beside the button, off while the draft is being made.
  other?: (pending: boolean) => React.ReactNode;
  // What else is said after a lost answer.
  lost?: React.ReactNode;
}) {
  const t = useTranslations("Diary.draft.start");
  const form = useActionForm(businessId);
  const [state, run, pending] = useDiaryAction<DraftActionState>(makeDraftAction, (next) => {
    if (next.status === "made") onMade?.();
  });

  const press = useFocusBack(pending);

  return (
    <div className="flex flex-col items-start gap-3">
      <div className="flex flex-wrap gap-2">
        <Button
          type="button"
          variant={variant}
          className={WRAPS}
          loading={pending}
          onClick={(event) => {
            press(event.currentTarget);
            run(form());
          }}
        >
          {label}
        </Button>
        {other?.(pending)}
      </div>
      {/* In the page before it is filled, so a screen reader says it. */}
      <p role="status" className={pending ? "text-sm text-muted-foreground" : "sr-only"}>
        {pending ? t("waiting") : null}
      </p>
      {state.status === "unavailable" && !pending ? (
        <div role="alert" className="flex flex-col items-start gap-1 text-sm text-destructive">
          <p>{t("lost")}</p>
          {lost}
        </div>
      ) : (
        <DiaryStatus state={pending ? { status: "idle" } : state} />
      )}
    </div>
  );
}
