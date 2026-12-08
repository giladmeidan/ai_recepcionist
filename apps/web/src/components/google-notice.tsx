"use client";

import { useEffect, useState } from "react";
import { useTranslations } from "next-intl";
import { Alert } from "@aibos/ui";

// What the Google callback left on the sign-in page (`?error=google` or `?error=unavailable`, T215):
// shown above the form until the first answer, then gone, as the forgot-password page does (T092
// D9). Left on the page, "Google did not work" would stand above the answer to the next attempt. The
// forms of the page are separate components with their own state, so "the first answer" is the first
// form the person submits (any of them, Google's button included): a `submit` event on the document,
// seen while it is still on the way down. T217: the kit's danger `Alert`, with its role kept.
export function GoogleNotice({ notice }: { notice: "google" | "unavailable" | null }) {
  const t = useTranslations("Google");
  const [dismissed, setDismissed] = useState(false);
  useEffect(() => {
    const dismiss = () => setDismissed(true);
    document.addEventListener("submit", dismiss, { capture: true, once: true });
    return () => document.removeEventListener("submit", dismiss, { capture: true });
  }, []);
  if (!notice || dismissed) return null;
  return (
    <Alert tone="danger" role="alert" className="mt-6">
      {notice === "google" ? t("noticeGoogle") : t("noticeUnavailable")}
    </Alert>
  );
}
