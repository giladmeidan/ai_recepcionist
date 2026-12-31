"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import { Alert, Button, type AlertTone } from "@aibos/ui";
import type { CardNoticeKind } from "../business/card-setup";
import type { AppLocale } from "../i18n/locale";
import { getPathname } from "../i18n/navigation";

// What "חיוב" says after the owner comes back from the card page (T460). It is part of the page as it loads, so a
// live region would not be announced: the focus goes to it instead. While the card is being saved, or a payment is
// about to change (`settling`), the page is drawn again every two seconds, a minute at most; a card still not saved
// by then is said to be slow. Without a notice it shows nothing and only draws the page again.
const TONES: Record<CardNoticeKind, AlertTone> = {
  saving: "info",
  saved: "success",
  superseded: "info",
  failed: "danger",
  cancelled: "info",
  expired: "warning",
  invalid: "warning",
  unavailable: "warning",
  unanswered: "warning",
  closed: "info",
};
const EVERY_MS = 2000;
const TIMES = 30;

export function CardNotice({
  kind,
  settling = false,
}: {
  kind: CardNoticeKind | null;
  settling?: boolean;
}) {
  const t = useTranslations("Billing.cardNotice");
  const locale = useLocale() as AppLocale;
  const router = useRouter();
  const [asked, setAsked] = useState(0);
  const box = useRef<HTMLDivElement>(null);
  const waiting = (kind === "saving" || settling) && asked < TIMES;
  useEffect(() => {
    if (!waiting) return;
    const later = setTimeout(() => {
      router.refresh();
      setAsked((n) => n + 1);
    }, EVERY_MS);
    return () => clearTimeout(later);
  }, [waiting, asked, router]);
  useEffect(() => {
    if (kind !== null) box.current?.focus();
  }, [kind]);
  if (kind === null) return null;
  return (
    <Alert
      ref={box}
      tabIndex={-1}
      tone={TONES[kind]}
      title={t(`${kind}.title`)}
      role={kind === "failed" ? "alert" : "status"}
      data-card-notice={kind}
      // A plain link: nothing may fetch the return ahead of the press.
      actions={
        kind === "unanswered" ? (
          <Button asChild size="sm" variant="secondary">
            <a href={getPathname({ href: "/auth/billing-card", locale })}>
              {t("unanswered.retry")}
            </a>
          </Button>
        ) : undefined
      }
    >
      <p>{t(kind === "saving" && asked >= TIMES ? "saving.slow" : `${kind}.text`)}</p>
    </Alert>
  );
}
