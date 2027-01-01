"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import { Badge, Button, Card, CheckIcon } from "@aibos/ui";
import {
  declineDraftAction,
  readDraftOfferAction,
  type DraftActionState,
} from "../business/diary-draft-actions";
import { diaryDraftPath } from "../business/sections";
import { getPathname } from "../i18n/navigation";
import { useStillHere } from "./business-navigation";
import { MakeDraft, WRAPS } from "./diary-draft-make";
import { DiaryStatus, useActionForm, useDiaryAction, useFocusBack } from "./diary-staff-status";

// The offer of our diary on the setup's last chapter (T351). The API alone says whether to make it; it is asked when
// the card is drawn, and a read that fails shows nothing (the link on "חיבורים" stays). "Stay with Google" is one tap.

export function DiaryOffer({ businessId }: { businessId: string }) {
  const [offered, setOffered] = useState(false);
  const form = useActionForm(businessId);

  useEffect(() => {
    let here = true;
    void readDraftOfferAction(form())
      .then((read) => {
        if (here && read.status === "offer" && read.offer) setOffered(true);
      })
      .catch(() => undefined);
    return () => {
      here = false;
    };
    // Once, when the chapter is drawn.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [businessId]);

  return offered ? <OfferCard businessId={businessId} /> : null;
}

export function OfferCard({ businessId }: { businessId: string }) {
  const t = useTranslations("Diary.draft.offer");
  const locale = useLocale();
  const router = useRouter();
  // The draft can take a minute: who has moved to another page meanwhile stays there.
  const stillHere = useStillHere();
  const form = useActionForm(businessId);
  const [state, decline, declining] = useDiaryAction<DraftActionState>(declineDraftAction);
  const stayed = useRef<HTMLParagraphElement>(null);
  const press = useFocusBack(declining);
  const href = getPathname({ href: diaryDraftPath(businessId), locale });

  // The buttons are gone: the focus goes to what was decided.
  useEffect(() => {
    if (state.status === "declined" || state.status === "drafted") stayed.current?.focus();
  }, [state]);

  if (state.status === "declined") {
    return (
      <Card className="text-sm" data-offer="declined">
        <p ref={stayed} tabIndex={-1} role="status">
          {t("stayed")}
        </p>
      </Card>
    );
  }

  // A draft was made meanwhile: the "no" saved nothing, so the card leads to it.
  if (state.status === "drafted") {
    return (
      <Card className="flex flex-col items-start gap-1 text-sm" data-offer="drafted">
        <p ref={stayed} tabIndex={-1} role="status">
          {t("drafted")}
        </p>
        <a href={href} className="inline-flex min-h-11 items-center font-medium underline">
          {t("open")}
        </a>
      </Card>
    );
  }

  return (
    <Card className="flex flex-col gap-3 border-accent-border text-sm" data-offer="open">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-h3 text-foreground">{t("title")}</h2>
        <Badge tone="brand">{t("badge")}</Badge>
      </div>
      <p>{t("text")}</p>
      <ul className="flex flex-col gap-1">
        {(["filled", "check", "nothing"] as const).map((key) => (
          <li key={key} className="flex items-start gap-2">
            <CheckIcon className="mt-1 size-4 shrink-0 text-brand" />
            <span>{t(key)}</span>
          </li>
        ))}
      </ul>
      <MakeDraft
        businessId={businessId}
        label={t("show")}
        variant="secondary"
        onMade={() => stillHere() && router.push(href)}
        other={(making) => (
          <Button
            type="button"
            variant="ghost"
            className={WRAPS}
            loading={declining}
            disabled={making}
            onClick={(event) => {
              press(event.currentTarget);
              decline(form());
            }}
          >
            {t("stay")}
          </Button>
        )}
        lost={
          <a href={href} className="inline-flex min-h-11 items-center font-medium underline">
            {t("open")}
          </a>
        }
      />
      <DiaryStatus state={state} />
    </Card>
  );
}
