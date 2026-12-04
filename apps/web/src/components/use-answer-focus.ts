"use client";

import { useEffect, useRef } from "react";

// Where the focus goes after the answer of a form: to its first field in error, and else to the button, which has
// the message just above it. While the action runs the whole form is disabled, so the focus is lost.
export function useAnswerFocus(state: { status: string }) {
  const element = useRef<HTMLFormElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (state.status === "idle") return;
    const field = element.current?.querySelector<HTMLElement>('[aria-invalid="true"]');
    if (field) {
      const closed = field.closest("details");
      if (closed) closed.open = true;
      field.focus();
    } else {
      button.current?.focus();
    }
  }, [state]);
  return { element, button };
}
