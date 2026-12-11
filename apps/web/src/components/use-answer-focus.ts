"use client";

import { useEffect, useRef } from "react";

// Where the focus goes after the answer of a form: to its first field in error, and else to the button, which has
// the message just above it. While the action runs the whole form is disabled, so the focus is lost.
//
// `shared` is the button of a page that has one Save for several forms (T301): it is the page's, so the form only
// gives the focus to a field in error, and the page gives it to the button once every form has answered (while one
// was running the button was disabled, and a field in error has the focus before it).
export function useAnswerFocus(
  state: { status: string },
  shared?: React.RefObject<HTMLButtonElement | null>,
) {
  const element = useRef<HTMLFormElement>(null);
  const own = useRef<HTMLButtonElement>(null);
  const button = shared ?? own;
  useEffect(() => {
    if (state.status === "idle") return;
    const field = element.current?.querySelector<HTMLElement>('[aria-invalid="true"]');
    if (field) {
      const closed = field.closest("details");
      if (closed) closed.open = true;
      field.focus();
    } else if (!shared) {
      button.current?.focus();
    }
  }, [state, shared, button]);
  return { element, button };
}
