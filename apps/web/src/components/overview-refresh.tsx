"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { OVERVIEW_REFRESH_MS } from "../conversations/constants";
import { pollWaiting } from "../conversations/poller";
import { LINK } from "./overview-parts";

// "סקירה" stays current (T366) with T360's poller: while the tab is seen, and at once when it is seen again, the route
// that counts who waits is asked and on a good answer the page is drawn again (`router.refresh`, which keeps the focus
// and the reading place; the sidebar's badge gets its number from the same draw). With no good answer there is no draw,
// and one line says the page is not current.
export function OverviewRefresh({
  waitingUrl,
  pageUrl,
  children,
}: {
  waitingUrl: string;
  pageUrl: string;
  children: React.ReactNode;
}) {
  const router = useRouter();
  const t = useTranslations("Conversations");
  const [problem, setProblem] = useState<"failed" | "signedOut" | null>(null);
  useEffect(
    () =>
      pollWaiting({
        url: waitingUrl,
        intervalMs: OVERVIEW_REFRESH_MS,
        whileHidden: false,
        onWaiting: () => {
          setProblem(null);
          router.refresh();
        },
        onFailed: (signedOut) => setProblem(signedOut ? "signedOut" : "failed"),
      }).stop,
    [waitingUrl, router],
  );
  return (
    <>
      {/* A live region must be in the page before it is filled. */}
      <p
        role="status"
        data-not-current=""
        className={problem === null ? undefined : "mb-4 text-small text-warning"}
      >
        {problem === "failed" && t("notCurrent")}
        {problem === "signedOut" && (
          <>
            {t("signedOut")}{" "}
            <a href={pageUrl} className={LINK}>
              {t("signInAgain")}
            </a>
          </>
        )}
      </p>
      {children}
    </>
  );
}
