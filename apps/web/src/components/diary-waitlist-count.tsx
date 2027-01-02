"use client";

import { useEffect, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Badge, buttonVariants, cn } from "@aibos/ui";
import type { WaitlistCount } from "../api/diary-waitlist";
import { askWaitlistCount } from "../business/diary-waitlist-count";
import { waitlistPath } from "../business/sections";
import { getPathname } from "../i18n/navigation";
import { LinkRow } from "./link-row";

// How many wait for a time (T394), on the button in "יומן" and in "מה מחכה לכם" of "סקירה". Both pages are drawn without
// it: the browser asks once after each draw.

// Undefined until the first answer, null when it could not be read. A later draw keeps the last numbers while it asks.
function useWaitlistCount(businessId: string, draw: unknown): WaitlistCount | null | undefined {
  const locale = useLocale();
  const url = getPathname({ href: `${waitlistPath(businessId)}/count`, locale });
  const [count, setCount] = useState<WaitlistCount | null>();
  useEffect(() => askWaitlistCount(url, setCount), [url, draw]);
  return count;
}

const useListHref = (businessId: string) =>
  getPathname({ href: waitlistPath(businessId), locale: useLocale() });

// The count comes after the page, so the button has room for it from the start, at every width: it must not push the
// day's other buttons as they are pressed.
const ROOM = "w-72 max-w-full justify-start";

// The button's face: the words, how many wait, and how many of them fit a free time now.
export function WaitlistButtonFace({ count }: { count: WaitlistCount | null | undefined }) {
  const t = useTranslations("Diary.waitlist.button");
  return (
    <>
      {t("label")}
      {count != null && count.waiting > 0 && (
        <Badge className="ms-auto min-w-5.5 justify-center rounded-full px-1.5 tabular-nums">
          <span aria-hidden="true">{count.waiting}</span>
          <span className="sr-only">{t("waiting", { count: count.waiting })}</span>
        </Badge>
      )}
      {count != null && count.fits > 0 && (
        <Badge tone="brand">{t("fits", { count: count.fits })}</Badge>
      )}
    </>
  );
}

export function WaitlistButton({ businessId, draw }: { businessId: string; draw: unknown }) {
  const count = useWaitlistCount(businessId, draw);
  return (
    <a
      href={useListHref(businessId)}
      className={cn(buttonVariants({ variant: "secondary" }), ROOM)}
      data-waitlist={count === undefined ? "asking" : count === null ? "unknown" : "known"}
    >
      <WaitlistButtonFace count={count} />
    </a>
  );
}

// The line of "מה מחכה לכם": only when somebody fits, and no name. `alone`: nothing else waits, which is said only once
// this says so too.
export function WaitlistLineFace({
  count,
  alone,
  href,
}: {
  count: WaitlistCount | null | undefined;
  alone: boolean;
  href: string;
}) {
  const t = useTranslations("Dashboard.waiting");
  const words =
    count === undefined
      ? alone && t("waitlistAsking")
      : count === null
        ? t("waitlistUnknown")
        : count.fits === 0 && alone && t("none");
  if (count != null && count.fits > 0) {
    return (
      <LinkRow href={href}>
        <span className="flex min-w-0 flex-col gap-0.5" data-waitlist-line>
          <span className="text-sm font-semibold text-foreground">
            {t("waitlist", { count: count.fits })}
          </span>
          <span className="text-small text-muted-foreground">{t("waitlistText")}</span>
        </span>
      </LinkRow>
    );
  }
  return words ? (
    <li className="border-t px-5 py-3.5 text-sm text-muted-foreground">{words}</li>
  ) : null;
}

export function WaitlistLine({
  businessId,
  alone,
  draw,
}: {
  businessId: string;
  alone: boolean;
  // Another value at each draw of the page, which draws itself again while it is open.
  draw: number;
}) {
  const count = useWaitlistCount(businessId, draw);
  return <WaitlistLineFace count={count} alone={alone} href={useListHref(businessId)} />;
}
