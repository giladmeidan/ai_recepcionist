"use client";

import { useEffect, useRef, useState, useTransition } from "react";
import { unstable_rethrow } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import type { DiaryState } from "../business/diary-actions";

// What the diary's screens share (T348): running one of their actions, the two hidden fields every form carries, and
// the words for what an action came to.

export const IDLE: DiaryState = { status: "idle" };

// One server action, run by a button or a form's submit (not as the form's `action`, so React never empties what was
// typed). A call that fails in the browser (no network, or an answer that is not an action's) is "unavailable", as in
// `orUnavailable`; Next's own redirect and 404 go on. `answered` runs with each answer.
export function useDiaryAction<S extends { status: string } = DiaryState>(
  action: (previous: S, form: FormData) => Promise<S>,
  answered?: (state: S) => void,
) {
  const idle = IDLE as unknown as S;
  const [state, setState] = useState<S>(idle);
  const [pending, start] = useTransition();
  const run = (form: FormData) =>
    start(async () => {
      let next: S;
      try {
        next = await action(idle, form);
      } catch (error) {
        unstable_rethrow(error);
        next = { status: "unavailable" } as S;
      }
      start(() => {
        setState(next);
        answered?.(next);
      });
    });
  return [state, run, pending, () => setState(idle)] as const;
}

// A loading button is off, so it loses the focus. Its press is noted here, and it gets the focus back when the call
// ends with nothing else having taken it (a lost answer, a refusal).
export function useFocusBack(pending: boolean) {
  const pressed = useRef<HTMLElement | null>(null);
  useEffect(() => {
    const button = pressed.current;
    if (pending || button === null) return;
    pressed.current = null;
    const at = document.activeElement;
    if (button.isConnected && (at === null || at === document.body)) button.focus();
  }, [pending]);
  return (button: HTMLElement) => {
    pressed.current = button;
  };
}

// The form of an action that has no `<form>` of its own.
export function useActionForm(businessId: string) {
  const locale = useLocale();
  return (fields: Record<string, string> = {}) => {
    const form = new FormData();
    for (const [name, value] of Object.entries({ locale, business: businessId, ...fields })) {
      form.set(name, value);
    }
    return form;
  };
}

export function HiddenFields({ businessId }: { businessId: string }) {
  const locale = useLocale();
  return (
    <>
      <input type="hidden" name="locale" value={locale} />
      <input type="hidden" name="business" value={businessId} />
    </>
  );
}

const SAID = [
  "saved",
  "removed",
  "limit",
  "too_many",
  "forbidden",
  "gone",
  "unavailable",
  "mode_refused",
  "paused",
  "error",
] as const;
type Said = (typeof SAID)[number];
const GOOD: readonly Said[] = ["saved", "removed"];

// A success is a status (polite), a failure an alert (read at once). Both regions are always in the page, empty until
// filled, so a screen reader announces the message. States with a view of their own (a review, a refused field) say
// nothing here.
export function DiaryStatus({
  state,
  partDay = false,
}: {
  // Any diary action's state: one with no words here says nothing.
  state: DiaryState | { status: string };
  // What was removed was a block of part of a day, not days off.
  partDay?: boolean;
}) {
  const t = useTranslations("Diary.results");
  const said = SAID.find((one) => one === state.status) ?? null;
  const bad = said !== null && !GOOD.includes(said);
  const region = (role: "status" | "alert", shown: boolean) => (
    <p
      role={role}
      className={shown ? (bad ? "text-sm text-destructive" : "text-sm") : "sr-only"}
      data-result={shown && said !== null ? said : undefined}
    >
      {shown && said !== null ? t(partDay && said === "removed" ? "unblocked" : said) : null}
    </p>
  );
  return (
    <>
      {region("status", said !== null && !bad)}
      {region("alert", bad)}
    </>
  );
}
