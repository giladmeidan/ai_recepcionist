"use client";

import { useEffect, useRef } from "react";
import { useTranslations } from "next-intl";
import { Button } from "@aibos/ui";
import type { GiftMarkView } from "../api/diary";
import { useFocusBack } from "./diary-staff-status";

// The gift in an appointment's window (T373): which visit this is; when one is due, the owner's words for it and
// "given"; after that, undo. The desk presses; a viewer reads. No customer is told.
export function GiftBox({
  visits,
  gift,
  mark,
  desk,
  pending,
  disabled,
  onPress,
}: {
  visits: number;
  // The owner's words.
  gift: string;
  mark: GiftMarkView;
  // Owner, administrator or operator.
  desk: boolean;
  pending: boolean;
  // Another change of the appointment is on its way.
  disabled: boolean;
  onPress: (given: boolean) => void;
}) {
  const t = useTranslations("Diary.gift.window");
  const title = useRef<HTMLHeadingElement>(null);
  const was = useRef(mark.given);
  const press = useFocusBack(pending);
  // The pressed button is gone once the mark changed: the focus goes to what it says now.
  useEffect(() => {
    if (was.current === mark.given) return;
    was.current = mark.given;
    title.current?.focus();
  }, [mark.given]);

  const state = mark.given ? "given" : mark.due ? "due" : "count";
  const button = (given: boolean, label: string) => (
    <Button
      type="button"
      variant="secondary"
      className="self-start"
      loading={pending}
      disabled={disabled}
      onClick={(event) => {
        press(event.currentTarget);
        onPress(given);
      }}
    >
      {label}
    </Button>
  );

  return (
    <section
      data-gift={state}
      className="flex flex-col gap-2 rounded-xl border border-accent-border bg-accent-faint p-4 text-sm"
    >
      <h3 ref={title} tabIndex={-1} className="text-h3 text-foreground">
        {state === "given" ? t("given") : t(state, { visit: mark.visit, visits })}
      </h3>
      {state !== "count" && (
        <p className="font-medium wrap-anywhere">
          <bdi>{gift}</bdi>
        </p>
      )}
      {state === "given" && (
        <>
          <p className="text-muted-foreground">{t("restart")}</p>
          {desk && button(false, t("undo"))}
        </>
      )}
      {state === "due" && (
        <>
          {desk && mark.refusal === null && button(true, t("give"))}
          {mark.refusal === "not_started" && <p>{t("later")}</p>}
          <p className="text-muted-foreground">{t("waits")}</p>
        </>
      )}
    </section>
  );
}
