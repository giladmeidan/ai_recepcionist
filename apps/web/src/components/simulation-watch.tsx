"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import type { RunDetail } from "../api/simulation";
import { readRunAction } from "../simulation/actions";
import { cannotRefresh, endedAs, type Ended, watchRun } from "../simulation/poll";

// "פרסום" follows a running simulation (T363), with the poll of "סימולציה": when the run ends, finished or stalled,
// the page is drawn again and the live region, which is always in the page, says so.

export function followRun({
  read,
  onEnded,
  onFailing,
}: {
  read: () => Promise<{ detail: RunDetail } | null>;
  onEnded: (how: Ended) => void;
  // Several reads in a row failed, or one worked again.
  onFailing: (failing: boolean) => void;
}): () => void {
  let misses = 0;
  return watchRun({
    read,
    onRead: ({ detail }) => {
      misses = 0;
      onFailing(false);
      const how = endedAs(detail.run.state);
      if (how !== null) onEnded(how);
    },
    onUnread: () => {
      misses += 1;
      onFailing(cannotRefresh(misses));
    },
  });
}

export function SimulationWatch({
  businessId,
  running,
  runId,
  quiet,
}: {
  businessId: string;
  // The condition says a simulation is running.
  running: boolean;
  // The run to follow; null: none is running, or it could not be read, which is said.
  runId: string | null;
  // The page has nothing to publish: how a run ended is no news.
  quiet: boolean;
}) {
  const t = useTranslations("Simulation");
  const locale = useLocale();
  const router = useRouter();
  const [ended, setEnded] = useState<Ended | null>(null);
  const [failing, setFailing] = useState(false);
  // Another run: what was said about the one before it goes.
  const [watched, setWatched] = useState(runId);
  if (runId !== null && runId !== watched) {
    setWatched(runId);
    setEnded(null);
    setFailing(false);
  }

  // Published meanwhile: it is not said again when something waits once more.
  if (quiet && ended !== null) setEnded(null);

  useEffect(() => {
    if (runId === null) return;
    return followRun({
      read: async () => {
        const form = new FormData();
        form.set("locale", locale);
        form.set("business", businessId);
        form.set("run", runId);
        try {
          const read = await readRunAction(form);
          return read.status === "ok" ? read : null;
        } catch {
          return null;
        }
      },
      onEnded: (how) => {
        setEnded(how);
        router.refresh();
      },
      onFailing: setFailing,
    });
  }, [runId, businessId, locale, router]);

  return (
    <>
      <p role="status" className="text-small text-muted-foreground empty:hidden">
        {ended === null ? null : ended === "stalled" ? t("stalled.title") : t("finished")}
      </p>
      {(runId === null ? running : failing) && (
        <p data-poll-failed className="text-small text-muted-foreground">
          {t("pollFailed")}
        </p>
      )}
    </>
  );
}
