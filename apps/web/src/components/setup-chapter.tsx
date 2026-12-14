"use client";

import { useId, useRef, useEffect } from "react";
import { useTranslations } from "next-intl";
import { Button, Card, CheckIcon, cn } from "@aibos/ui";
import { numberOf, sequence, TOTAL, type Chapter } from "../setup/chapters";

// The chapter pieces of the setup screen (T224): the header with the position and the progress bar, the recap line of a
// chapter the owner is out of, the card that ends a chapter, the optional questions' card and the wait card of a
// chapter whose answers a reading is still finding. Words are `Setup.chapters.*`; what each says comes from the
// stored session and readiness, never from the model.

// The estimate of a chapter's length, or null for `later` (it has none).
export function useEstimate() {
  const t = useTranslations("Setup.chapters");
  return (chapter: Chapter): string | null =>
    chapter === "later" ? null : t(`estimate.${chapter}`);
}

// "פרק N מתוך 7 · כדקה" and the bar of the seven chapters, with the way back. The line takes the focus after a move
// (`focusKey` changes), where a screen reader reads "פרק N מתוך 7: <name>".
export function ChapterHeader({
  chapter,
  hasSources,
  focusKey,
  title,
  children,
}: {
  chapter: Chapter;
  hasSources: boolean | null;
  focusKey: number;
  title: string;
  children?: React.ReactNode;
}) {
  const t = useTranslations("Setup.chapters");
  const estimate = useEstimate();
  const line = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    if (focusKey > 0) line.current?.focus();
  }, [focusKey]);
  const own = estimate(chapter);
  const bar = sequence(hasSources, false);
  // "עוד כמה פרטים" is not one of the seven (spec 3.1): it has no segment and no number. The bar shows every question
  // chapter done and none current, and the line says its name alone (a draft for the owner).
  const later = chapter === "later";
  const at = later ? -1 : bar.indexOf(chapter);
  const done = later ? bar.indexOf("review") : at;
  const name = t(`name.${chapter}`);
  const n = chapter === "later" ? 0 : numberOf(chapter, hasSources);
  return (
    <header className="flex flex-col gap-3">
      <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
        <div className="min-w-0">
          <h1 className="text-h1">{title}</h1>
          <h2
            ref={line}
            tabIndex={-1}
            className="mt-1 rounded-sm text-sm font-normal text-muted-foreground"
          >
            <span aria-hidden="true">
              {own === null
                ? name
                : `${name} · ${t("position", { n, total: TOTAL, estimate: own })}`}
            </span>
            <span className="sr-only">
              {later ? name : t("announce", { n, total: TOTAL, name })}
            </span>
          </h2>
        </div>
        {children}
      </div>
      <ol
        aria-label={t("barLabel")}
        className="flex list-none gap-1.5 p-0"
        data-testid="chapter-bar"
      >
        {bar.map((one, index) => {
          // Not told by colour alone: a check in a done segment, and its state in words for a screen reader.
          const state = index < done ? "done" : index === at ? "current" : "upcoming";
          return (
            <li
              key={one}
              aria-current={index === at ? "step" : undefined}
              data-state={state}
              className="flex min-w-0 flex-1 flex-col gap-1"
            >
              <span aria-hidden="true" className="flex h-3.5 items-center text-brand">
                {state === "done" && <CheckIcon className="size-3.5" />}
              </span>
              <span
                aria-hidden="true"
                className={cn(
                  "h-1.5 rounded-sm",
                  state === "done" ? "bg-brand" : state === "current" ? "bg-primary" : "bg-border",
                )}
              />
              <span className="sr-only">
                {t("barItem", { name: t(`name.${one}`), state: t(`state.${state}`) })}
              </span>
            </li>
          );
        })}
      </ol>
    </header>
  );
}

// A chapter the owner is out of: what it holds ("✓ 5 מתוך 6", "חסר 1") and, when it has a conversation, "פתיחה"
// that unfolds its turns read-only (the screen passes them as children). The undo in them still works.
export function RecapLine({
  chapter,
  summary,
  canOpen,
  open,
  onToggle,
  children,
}: {
  chapter: Chapter;
  summary: React.ReactNode;
  canOpen: boolean;
  open: boolean;
  onToggle: () => void;
  children?: React.ReactNode;
}) {
  const t = useTranslations("Setup.chapters");
  const id = useId();
  return (
    <li className="flex flex-col gap-2" data-recap={chapter}>
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 rounded-lg border bg-card px-3.5 py-2 text-sm">
        <p className="min-w-0">
          <span className="font-medium">{t(`name.${chapter}`)}</span>
          {summary !== null && <span className="text-muted-foreground"> · {summary}</span>}
        </p>
        {canOpen && (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="min-h-11 sm:min-h-8"
            aria-expanded={open}
            aria-controls={id}
            onClick={onToggle}
          >
            {open ? t("recap.close") : t("recap.open")}
            <span className="sr-only"> {t(`name.${chapter}`)}</span>
          </Button>
        )}
      </div>
      {open && (
        <ol id={id} className="flex list-none flex-col gap-3.5 ps-2 sm:ps-4">
          {children}
        </ol>
      )}
    </li>
  );
}

// What ends a chapter: what it recorded, what comes next, and "ממשיכים" (for who writes). It replaces the next
// question and, being derived from what is stored, is there again after a reload.
export function EndCard({
  chapter,
  done,
  total,
  next,
  writes,
  busy,
  moving,
  onContinue,
}: {
  chapter: Chapter;
  done: number;
  total: number;
  next: Chapter | null;
  writes: boolean;
  busy: boolean;
  moving: boolean;
  onContinue: () => void;
}) {
  const t = useTranslations("Setup.chapters");
  const estimate = useEstimate();
  const nextEstimate = next === null ? null : estimate(next);
  const key = chapter === "later" ? "later" : chapter;
  return (
    <Card className="flex flex-col items-start gap-3 text-sm" data-card="end">
      {/* a polite live region: the card appears after the reply and focus stays in the message box, so the end of the
          chapter is read out beside the reply (T237 review UX5) */}
      <p role="status" className="font-medium">
        {t(`end.done.${key as "business"}`, { done, total })}
      </p>
      {next !== null && (
        <p className="text-muted-foreground">
          {nextEstimate === null
            ? t("end.nextNoEstimate", { name: t(`name.${next}`) })
            : t("end.next", { name: t(`name.${next}`), estimate: nextEstimate })}
        </p>
      )}
      {writes && next !== null && (
        <Button type="button" disabled={busy} onClick={onContinue}>
          {moving ? t("end.continuing") : t("end.continue")}
        </Button>
      )}
    </Card>
  );
}

// The critical questions of a chapter are answered, some useful ones are left: the owner answers them, or goes on
// (those are passed, once, in the move).
export function OptionalCard({
  count,
  next,
  writes,
  busy,
  moving,
  onAnswer,
  onContinue,
}: {
  count: number;
  next: Chapter | null;
  writes: boolean;
  busy: boolean;
  moving: boolean;
  onAnswer: () => void;
  onContinue: () => void;
}) {
  const t = useTranslations("Setup.chapters");
  return (
    <Card className="flex flex-col items-start gap-3 text-sm" data-card="optional">
      <p className="font-medium">{t("end.optional", { n: count })}</p>
      {writes && (
        <div className="flex flex-wrap gap-2">
          <Button type="button" variant="secondary" disabled={busy} onClick={onAnswer}>
            {t("end.answer")}
          </Button>
          {next !== null && (
            <Button type="button" disabled={busy} onClick={onContinue}>
              {moving ? t("end.continuing") : t("end.continue")}
            </Button>
          )}
        </div>
      )}
    </Card>
  );
}

// Hours or services while a document or a website is being read: what it finds may answer them, so the question waits
// for it (a minute, usually); the owner may answer themselves, which opens the question.
export function WaitCard({
  source,
  writes,
  onAnswer,
}: {
  source: string;
  writes: boolean;
  onAnswer: () => void;
}) {
  const t = useTranslations("Setup.chapters.wait");
  return (
    <Card className="flex flex-col items-start gap-3 text-sm" data-card="wait">
      <p>{t("text", { source: `\u2068${source}\u2069` })}</p>
      {writes && (
        <Button type="button" variant="secondary" onClick={onAnswer}>
          {t("answer")}
        </Button>
      )}
    </Card>
  );
}
