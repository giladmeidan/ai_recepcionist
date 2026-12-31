"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { Alert, type AlertTone } from "@aibos/ui";
import type { CardNoticeKind } from "../business/card-setup";

// What "חיוב" says after the owner comes back from the card page (T460). While the card is being saved the page is
// drawn again every two seconds, for a minute; after that it says to look again later.
const TONES: Record<CardNoticeKind, AlertTone> = {
  saving: "info",
  saved: "success",
  failed: "danger",
  cancelled: "info",
  expired: "warning",
  invalid: "warning",
  unavailable: "warning",
};
const EVERY_MS = 2000;
const TIMES = 30;

export function CardNotice({ kind }: { kind: CardNoticeKind }) {
  const t = useTranslations("Billing.cardNotice");
  const router = useRouter();
  const [asked, setAsked] = useState(0);
  const waiting = kind === "saving" && asked < TIMES;
  useEffect(() => {
    if (!waiting) return;
    const later = setTimeout(() => {
      router.refresh();
      setAsked((n) => n + 1);
    }, EVERY_MS);
    return () => clearTimeout(later);
  }, [waiting, asked, router]);
  return (
    <Alert
      tone={TONES[kind]}
      title={t(`${kind}.title`)}
      role={kind === "failed" ? "alert" : "status"}
      data-card-notice={kind}
    >
      <p>{t(kind === "saving" && !waiting ? "saving.slow" : `${kind}.text`)}</p>
    </Alert>
  );
}
