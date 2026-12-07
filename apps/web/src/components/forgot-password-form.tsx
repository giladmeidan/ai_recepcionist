"use client";

import { useActionState, useEffect, useId, useRef } from "react";
import { useFormStatus } from "react-dom";
import { useTranslations } from "next-intl";
import { Input, Label } from "@aibos/ui";
import { requestPasswordResetAction } from "../auth/recovery-actions";
import type { ForgotPasswordState } from "../auth/recovery";
import { STATUS_CUE } from "./status-cue";
import { AUTH_INPUT_CLASS, AUTH_SUBMIT_CLASS, IconInput } from "./auth-card";
import { ArrowRightIcon, MailIcon } from "./auth-icons";
import { SubmitButton } from "./submit-button";

const START: ForgotPasswordState = { email: "", sent: false, error: null };

// The field and the status line. A child of the form so that `useFormStatus` can read its pending
// state: the field is disabled while the action runs (a form value is read at submit, so disabling
// afterwards loses nothing) and a polite status line says so for screen readers.
//
// Both regions are always in the page, empty until there is something to say: a live region that
// already exists is announced reliably when its text is filled in, and one added with its text may
// not be. An empty region has no height or margin of its own (`not-empty:`), and is not hidden with
// `display: none`, which would take it out of the accessibility tree.
function Fields({
  defaultEmail,
  errorRegionId,
  errorMessage,
  invalid,
  emailRef,
}: {
  defaultEmail: string;
  errorRegionId: string;
  errorMessage: string;
  invalid: boolean;
  emailRef: React.Ref<HTMLInputElement>;
}) {
  const t = useTranslations("SignIn");
  const forgot = useTranslations("ForgotPassword");
  const { pending } = useFormStatus();
  return (
    <>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="email">{t("email")}</Label>
        <IconInput icon={<MailIcon />}>
          <Input
            ref={emailRef}
            className={AUTH_INPUT_CLASS}
            id="email"
            name="email"
            type="email"
            autoComplete="email"
            dir="ltr"
            required
            disabled={pending}
            defaultValue={defaultEmail}
            aria-invalid={invalid || undefined}
            aria-describedby={errorMessage ? errorRegionId : undefined}
          />
        </IconInput>
      </div>
      <p
        id={errorRegionId}
        role="alert"
        className="text-small font-medium text-destructive not-empty:mt-1.5"
      >
        {errorMessage}
      </p>
      {/* Read out, not shown: the button already shows the same text. */}
      <p role="status" className="sr-only">
        {pending ? forgot("submitting") : ""}
      </p>
    </>
  );
}

// The forgot-password form. The action runs on the server; this component only shows what it
// returns. After any answer the email is still in the field. `locale` travels as a hidden field (the
// action uses it to build the link's return path); there is no `next` anywhere in this flow.
// `noValidate`: the browser's own messages are in the browser's language, not the page's; the
// server checks everything again. `initialState` is for tests.
//
// `notice` is what the callback left (`?error=link`, `?error=unavailable`, T092 D9): shown above the
// form until the first answer, then gone. Left on the page, "this link no longer works" would stand
// above "we've sent it a link". The answer is a `sent` or an `error`, never anything else.
export function ForgotPasswordForm({
  locale,
  notice = null,
  initialState = START,
}: {
  locale: string;
  notice?: "link" | "unavailable" | null;
  initialState?: ForgotPasswordState;
}) {
  const t = useTranslations("ForgotPassword");
  const errors = useTranslations("AuthErrors");
  const [state, formAction] = useActionState(requestPasswordResetAction, initialState);
  const errorRegionId = useId();
  const emailRef = useRef<HTMLInputElement>(null);

  const error = state.error;
  const fieldProblem = error === "emailRequired" || error === "emailInvalid";

  // The field is disabled while the action runs, and a disabled field loses focus. After an error
  // put it back where the person has to type: the email field. After "sent" move focus to the
  // message (a status region, focusable by script only), so focus does not fall to the top of the
  // page and a screen reader reads the message. The global focus ring stays: the design rules allow
  // removing it in one place only (the error heading), and `:focus-visible` shows it after a
  // keyboard submit, which is when a keyboard user needs to see where focus went.
  const sentRef = useRef<HTMLDivElement>(null);
  const answered = useRef(false);
  useEffect(() => {
    if (!answered.current) {
      answered.current = true;
      return;
    }
    if (state.error) emailRef.current?.focus();
    else if (state.sent) sentRef.current?.focus();
  }, [state]);

  const answeredNow = state.sent || state.error !== null;

  return (
    <>
      {notice && !answeredNow ? (
        <p className="mt-6 text-small font-medium text-destructive">
          {notice === "link" ? t("linkInvalid") : errors("resetUnavailable")}
        </p>
      ) : null}
      {/* The sent message is a live region that is always in the page, empty until the answer. It has
          the accent border and fill only while it has text (`STATUS_CUE`, T092 D10). */}
      <div ref={sentRef} role="status" tabIndex={-1} className={STATUS_CUE}>
        {state.sent ? (
          <>
            <p>
              {/* The approved message names the tag and the argument alike (`<email>{email}</email>`),
                  and a rich-text value cannot be both. The tag's function ignores its content and
                  shows the email itself, isolated so it reads left to right inside Hebrew. */}
              {t.rich("sent", {
                email: () => (
                  <bdi dir="ltr" className="inline-block max-w-full [overflow-wrap:anywhere]">
                    {state.email}
                  </bdi>
                ),
              })}
            </p>
            <p className="mt-2 text-small text-muted-foreground">{t("sentHelp")}</p>
          </>
        ) : null}
      </div>
      <form
        action={formAction}
        noValidate
        aria-describedby={error ? errorRegionId : undefined}
        className="mt-4"
      >
        <input type="hidden" name="locale" value={locale} />
        <Fields
          defaultEmail={state.email}
          errorRegionId={errorRegionId}
          errorMessage={error ? errors(error) : ""}
          invalid={fieldProblem}
          emailRef={emailRef}
        />
        <div className="mt-4">
          <SubmitButton
            label={t("submit")}
            pendingLabel={t("submitting")}
            className={AUTH_SUBMIT_CLASS}
            icon={<ArrowRightIcon />}
          />
        </div>
      </form>
    </>
  );
}
