"use client";

import { useId, useState } from "react";
import { useTranslations } from "next-intl";
import { Badge, Button, Card, cn } from "@aibos/ui";
import { chapterOf, isAsking, type Chapter } from "../setup/chapters";
import {
  chapterProgress,
  groupTone,
  missingInOrder,
  type OnboardingSession,
  type OnboardingStatus,
} from "../setup/view";
import { BAR_TONE, MISSING_SHOWN, useCatalog } from "./setup-parts";

// The readiness beside the chat, smaller (T224, spec 3.5): the chapter the owner is in, with its own bar, what it still
// misses ("חשוב" on a critical one) and one small line for the whole setup. The full "עדיין חסר" list is chapter 7's.
// On a laptop it stands beside the chat; on a phone the header's "N%" opens this same panel in a dialog.

// What the panel lists for a chapter: a question chapter's own missing items, `later`'s the put-off ones; the sources,
// review and publish chapters ask nothing, so nothing.
function itemsOf(
  readiness: Pick<OnboardingStatus, "missing">,
  session: Pick<OnboardingSession, "skipped">,
  chapter: Chapter,
) {
  if (!isAsking(chapter)) return [];
  return readiness.missing.filter((item) =>
    chapter === "later" ? session.skipped.includes(item.id) : chapterOf(item.id) === chapter,
  );
}

export function ChapterPanel({
  readiness,
  session,
  chapter,
  suggestionsHref,
  level = 2,
  limit = MISSING_SHOWN,
}: {
  readiness: OnboardingStatus;
  session: OnboardingSession;
  chapter: Chapter;
  suggestionsHref: string;
  // The panel's own headings sit one level below the page's, or the dialog's.
  level?: 2 | 3;
  // How many missing items show before "and N more": the dialog on a phone shows fewer, so its close button stays in view.
  limit?: number;
}) {
  const Heading = level === 3 ? "h3" : "h2";
  const t = useTranslations("Setup.panel");
  const words = useTranslations("Setup.chapters");
  const catalog = useCatalog();
  const [all, setAll] = useState(false);
  const listId = useId();
  const missing = missingInOrder(
    itemsOf(readiness, session, chapter).filter((item) => catalog(item.id, "label") !== null),
  );
  const shown = all ? missing : missing.slice(0, limit);
  const { done, total } = chapterProgress(readiness, chapter);
  const tone = groupTone(done, total);
  const width = total === 0 ? 0 : Math.round((done / total) * 100);
  return (
    <div className="flex flex-col gap-4">
      {isAsking(chapter) && (
        <Card className="flex flex-col gap-3" data-panel="chapter">
          <div className="flex flex-col gap-1.5">
            <div className="flex items-baseline justify-between gap-3">
              <Heading className="text-h3">{words("panel.title")}</Heading>
              {total > 0 && (
                <bdi dir="ltr" className="text-caption text-muted-foreground tabular-nums">
                  {done}/{total}
                </bdi>
              )}
            </div>
            <p className="text-sm text-muted-foreground">{words(`name.${chapter}`)}</p>
            {total > 0 && (
              <div aria-hidden="true" className="h-1.5 rounded-sm bg-muted">
                <div
                  data-tone={tone}
                  className={cn("h-1.5 rounded-sm", BAR_TONE[tone])}
                  style={{ width: `${width}%` }}
                />
              </div>
            )}
          </div>
          {missing.length === 0 ? (
            <p className="text-sm text-muted-foreground">{t("nothingMissing")}</p>
          ) : (
            <ul id={listId} className="flex list-none flex-col gap-2 p-0">
              {shown.map((item) => {
                const label = catalog(item.id, "label")!;
                const why = catalog(item.id, "why");
                return (
                  <li
                    key={item.id}
                    className="flex flex-col gap-1 border-t pt-2 first:border-t-0 first:pt-0"
                  >
                    <span className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
                      {label}
                      {item.tier === "critical" && <Badge tone="danger">{t("critical")}</Badge>}
                      {item.status === "waiting" && (
                        <a
                          href={suggestionsHref}
                          className="inline-flex min-h-11 items-center text-caption text-brand underline underline-offset-4 hover:text-brand-hover sm:min-h-0"
                        >
                          {t("waiting")}
                        </a>
                      )}
                      {item.status === "missing" && session.skipped.includes(item.id) && (
                        <span className="text-caption text-muted-foreground">{t("later")}</span>
                      )}
                    </span>
                    {why !== null && (
                      <details className="text-small text-muted-foreground">
                        <summary className="min-h-11 cursor-pointer py-3 sm:min-h-0 sm:py-1">
                          <span aria-hidden="true">{t("whyLabel")}</span>
                          <span className="sr-only">{t("whyAbout", { label })}</span>
                        </summary>
                        <p className="pt-1">{why}</p>
                      </details>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
          {missing.length > limit && (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              aria-expanded={all}
              aria-controls={listId}
              className="min-h-11 self-start sm:min-h-8"
              onClick={() => setAll(!all)}
            >
              {all ? t("less") : t("more", { count: missing.length - limit })}
            </Button>
          )}
        </Card>
      )}
      <p className="text-small text-muted-foreground" data-testid="overall-percent">
        {words("panel.overall", { percent: readiness.percent })}
      </p>
    </div>
  );
}
