"use client";

import { useActionState, useEffect, useId, useRef } from "react";
import { useFormStatus } from "react-dom";
import { useTranslations } from "next-intl";
import { buttonVariants, cn } from "@aibos/ui";
import { updatePasswordAction } from "../auth/recovery-actions";
import { MIN_PASSWORD_LENGTH } from "../auth/password-rules";
import type { ResetErrorKey, ResetPasswordState } from "../auth/recovery";
import { Link } from "../i18n/navigation";
import { PasswordField } from "./password-field";
import { STATUS_CUE } from "./status-cue";
import { AUTH_SUBMIT_CLASS } from "./auth-card";
import { ArrowRightIcon } from "./auth-icons";
import { SubmitButton } from "./submit-button";

const START: ResetPasswordState = { done: false, error: null };

// Errors that are about the password itself: the field turns invalid for them. The others (the rate
// limit, the service down, a save that failed) are about nothing in the field.
const PASSWORD_PROBLEMS: ReadonlySet<ResetErrorKey> = new Set([
  "passwordRequired",
  "weakPassword",
  "passwordTooLong",
  "samePassword",
]);

// The field, its hint, the error message and the status line. A child of the form so that
// `useFormStatus` can read its pending state: the field is disabled while the action runs (a form
// value is read at submit, so disabling afterwards loses nothing) and a polite status line says so
// for screen readers. Both live regions are always in the page, empty until there is something to
// say, and an empty one has no height or margin (`not-empty:`); neither is hidden with
// `display: none`, which would take it out of the accessibility tree.
function Fields({
  errorRegionId,
  errorMessage,
  invalid,
  passwordRef,
}: {
  errorRegionId: string;
  errorMessage: string;
  invalid: boolean;
  passwordRef: React.Ref<HTMLInputElement>;
}) {
  const t = useTranslations("ResetPassword");
  const signUp = useTranslations("SignUp");
  const { pending } = useFormStatus();
  const hintId = useId();
  // While the next save is pending the earlier answer is not shown (it is about the last attempt, and
  // the button already says "Saving..."); the region stays in the page, empty.
  const message = pending ? "" : errorMessage;
  return (
    <>
      <div className="flex flex-col gap-1.5">
        <PasswordField
          label={t("newPassword")}
          inputRef={passwordRef}
          id="password"
          name="password"
          autoComplete="new-password"
          minLength={MIN_PASSWORD_LENGTH}
          dir="ltr"
          required
          disabled={pending}
          aria-invalid={(invalid && !pending) || undefined}
          aria-describedby={message ? `${hintId} ${errorRegionId}` : hintId}
        />
        <p id={hintId} className="text-small text-muted-foreground">
          {signUp("passwordHint", { min: MIN_PASSWORD_LENGTH })}
        </p>
      </div>
      <p
        id={errorRegionId}
        role="alert"
        className="text-small font-medium text-destructive not-empty:mt-1.5"
      >
        {message}
      </p>
      {/* Read out, not shown: the button already shows the same text. */}
      <p role="status" className="sr-only">
        {pending ? t("submitting") : ""}
      </p>
    </>
  );
}

// The new-password form. The action runs on the server; this component only shows what it returns.
// The password is never sent back, so the field is empty after every answer. `locale` travels as a
// hidden field (the action uses it for the redirect when the session is no longer usable); there is no
// `next` anywhere in this flow. `noValidate`: the browser's own messages are in the browser's language,
// not the page's; the server checks everything again. `initialState` is for tests.
//
// After "done" the form is gone and the person stays signed in: the message, in a live region that
// was already in the page, and a primary link to the businesses.
//
// `account` is the verified id of the account the page names; it travels as a hidden field and the
// action refuses the save unless the session in the jar is that account's (two tabs opened from two
// people's links share one jar). `email` is the same account's address, in a visually hidden read-only
// `username` field so a password manager can attach the new password to the right account; it is not
// focusable, hidden from screen readers (the page already shows the address), and the action ignores it.
export function ResetPasswordForm({
  locale,
  account,
  email,
  initialState = START,
}: {
  locale: string;
  account: string;
  email: string | null;
  initialState?: ResetPasswordState;
}) {
  const t = useTranslations("ResetPassword");
  const errors = useTranslations("AuthErrors");
  const [state, formAction] = useActionState(updatePasswordAction, initialState);
  const errorRegionId = useId();
  const passwordRef = useRef<HTMLInputElement>(null);
  const doneRef = useRef<HTMLDivElement>(null);

  const error = state.error;

  // The field is disabled while the action runs, and a disabled field loses focus. After an error put
  // it back where the person has to type. After "done" the form (and the field) is gone, so move focus
  // to the message (a status region, focusable by script only), so focus does not fall to the top of
  // the page and a screen reader reads the message. The global focus ring stays.
  const answered = useRef(false);
  useEffect(() => {
    if (!answered.current) {
      answered.current = true;
      return;
    }
    if (state.error) passwordRef.current?.focus();
    else if (state.done) doneRef.current?.focus();
  }, [state]);

  return (
    <>
      {/* The done message is a live region that is always in the page, empty until the answer. */}
      <div ref={doneRef} role="status" tabIndex={-1} className={STATUS_CUE}>
        {state.done ? <p>{t("done")}</p> : null}
      </div>
      {state.done ? (
        <div className="mt-6">
          <Link href="/businesses" className={cn(buttonVariants(), AUTH_SUBMIT_CLASS)}>
            {t("continue")}
          </Link>
        </div>
      ) : (
        <form
          action={formAction}
          noValidate
          aria-describedby={error ? errorRegionId : undefined}
          className="mt-6"
        >
          <input type="hidden" name="locale" value={locale} />
          <input type="hidden" name="account" value={account} />
          {email ? (
            <input
              type="text"
              name="username"
              value={email}
              readOnly
              tabIndex={-1}
              aria-hidden="true"
              autoComplete="username"
              dir="ltr"
              className="sr-only"
            />
          ) : null}
          <Fields
            errorRegionId={errorRegionId}
            errorMessage={error ? errors(error, { min: MIN_PASSWORD_LENGTH }) : ""}
            invalid={error !== null && PASSWORD_PROBLEMS.has(error)}
            passwordRef={passwordRef}
          />
          <div className="mt-6">
            <SubmitButton
              label={t("submit")}
              pendingLabel={t("submitting")}
              className={AUTH_SUBMIT_CLASS}
              icon={<ArrowRightIcon />}
            />
          </div>
        </form>
      )}
    </>
  );
}
