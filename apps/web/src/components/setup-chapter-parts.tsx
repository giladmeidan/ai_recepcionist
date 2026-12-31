"use client";

import { useEffect, useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Button, buttonVariants, Card, cn } from "@aibos/ui";
import type { RefusalKind } from "../chat/failure";
import { publishPath, receptionistPath } from "../business/sections";
import { getPathname } from "../i18n/navigation";
import type { UndoProblem } from "../business/undo-action";
import { settingsAnchor, type OnboardingSession, type OnboardingStatus } from "../setup/view";
import type { Refused } from "../setup/state";
import type { Chapter } from "../setup/chapters";
import { ReadyMissing } from "./setup-parts";

// The setup screen's smaller parts (T224, split from `setup-screen.tsx`): one undo of what an answer recorded, what a
// refused message says, and what the last two chapters offer.
export const RETRYABLE: readonly RefusalKind[] = [
  "busy",
  "modelUnavailable",
  "signedOut",
  "unavailable",
  "overloaded",
];

// One undo of what an answer recorded: its button, then what came of it (which gets the focus, since the button goes).
export function UndoButton({
  target,
  run,
}: {
  target: { kind: "change" | "none"; id: string; name: string };
  run: (target: {
    kind: "change" | "none";
    id: string;
    name: string;
  }) => Promise<UndoProblem | null>;
}) {
  const t = useTranslations("Setup.echo");
  const undo = useTranslations("Undo");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<UndoProblem | null>(null);
  const message = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    if (problem !== null) message.current?.focus();
  }, [problem]);
  return (
    <div className="flex flex-col items-end gap-1">
      <Button
        type="button"
        variant="secondary"
        size="sm"
        className="min-h-11 sm:min-h-8"
        disabled={busy}
        aria-label={t("undoOf", { name: target.name })}
        onClick={async () => {
          setBusy(true);
          setProblem(null);
          const found = await run(target).catch((): UndoProblem => "unavailable");
          setBusy(false);
          setProblem(found);
        }}
      >
        {busy ? t("undoing") : t("undo")}
      </Button>
      {problem !== null && (
        <p ref={message} tabIndex={-1} className="text-small text-destructive">
          {undo(`problems.${problem}`)}
        </p>
      )}
    </div>
  );
}

export function RefusalText({
  refusal,
  signInHref,
  onRetry,
}: {
  refusal: Refused;
  signInHref: string;
  onRetry: (text: string) => void;
}) {
  const t = useTranslations("Setup");
  const kind = refusal.refusal;
  const retryable = RETRYABLE.includes(kind) && refusal.text !== "";
  return (
    <div className="flex flex-col items-start gap-2">
      <p>
        {kind === "signedOut"
          ? t.rich("refusal.signedOut", {
              link: (text) => (
                <a
                  href={signInHref}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="font-medium underline underline-offset-4"
                >
                  {text}
                </a>
              ),
            })
          : t(`refusal.${kind}`)}
        {retryable && <> {t(refusal.restored ? "refusal.inField" : "refusal.inButton")}</>}
      </p>
      {retryable && !refusal.restored && (
        <Button
          type="button"
          variant="secondary"
          size="sm"
          className="min-h-11 sm:min-h-8"
          onClick={() => onRetry(refusal.text)}
        >
          {t("tryAgain")}
        </Button>
      )}
    </div>
  );
}

// What the last two chapters offer (REVIEW, READY); the questions' chapters have their cards in the chat.
// The sources chapter has its card in the chat itself (T223). READY (spec 3.7): what is still missing with the fix of
// each, the receptionist's settings card, then publish.
export function ChapterNote({
  chapter,
  waiting,
  suggestionsHref,
  businessId,
  writes,
  publishes,
  readiness,
  session,
  onComplete,
  onContinue,
  busy,
  moving,
  diaryOffer,
}: {
  chapter: Chapter;
  waiting: number | null;
  suggestionsHref: string;
  businessId: string;
  writes: boolean;
  publishes: boolean;
  readiness: OnboardingStatus;
  session: OnboardingSession;
  onComplete: (requirement: string) => void;
  onContinue: (() => void) | null;
  busy: boolean;
  moving: boolean;
  // The offer of our diary (T351), which decides itself whether to show.
  diaryOffer?: React.ReactNode;
}) {
  const t = useTranslations("Setup.stepText");
  const ready = useTranslations("Setup.readyStep");
  const card = useTranslations("Receptionist.setupCard");
  const publish = useTranslations("Publish");
  const chapters = useTranslations("Setup.chapters.end");
  const locale = useLocale();
  const settingsHref = (requirement: string | null) => {
    const anchor = requirement === null ? null : settingsAnchor(requirement);
    return (
      getPathname({ href: receptionistPath(businessId), locale }) + (anchor ? `#${anchor}` : "")
    );
  };
  switch (chapter) {
    case "review":
      return (
        <Card className="flex flex-wrap items-center justify-between gap-3 text-sm">
          <p>{waiting === null ? null : t("review", { count: waiting })}</p>
          <div className="flex flex-wrap gap-2">
            <a href={suggestionsHref} className={cn(buttonVariants({ variant: "secondary" }))}>
              {t("reviewLink")}
            </a>
            {writes && onContinue !== null && (
              <Button type="button" disabled={busy} onClick={onContinue}>
                {moving ? chapters("continuing") : chapters("continue")}
              </Button>
            )}
          </div>
        </Card>
      );
    case "ready":
      return (
        <div className="flex flex-col gap-4">
          <Card className="flex flex-col gap-3 text-sm">
            <h2 className="text-h3">{ready("missingTitle")}</h2>
            <ReadyMissing
              readiness={readiness}
              suggestionsHref={suggestionsHref}
              settingsHref={settingsHref}
              onComplete={writes ? onComplete : null}
              passed={session.passed}
              busy={busy}
            />
          </Card>
          <Card className="flex flex-wrap items-center justify-between gap-3 text-sm">
            <p className="min-w-0 flex-1 basis-80">{card("text")}</p>
            <a href={settingsHref(null)} className={cn(buttonVariants({ variant: "secondary" }))}>
              {card("link")}
            </a>
          </Card>
          {diaryOffer}
          <Card className="text-sm">
            {publishes ? (
              <div className="flex flex-wrap items-center justify-between gap-3">
                <p className="min-w-0 flex-1 basis-80">{t("ready")}</p>
                <a
                  href={getPathname({ href: publishPath(businessId), locale })}
                  className={buttonVariants()}
                >
                  {publish("link")}
                </a>
              </div>
            ) : (
              <p>
                {t("ready")} {publish("ownerOnly")}
              </p>
            )}
          </Card>
        </div>
      );
    default:
      return null;
  }
}
