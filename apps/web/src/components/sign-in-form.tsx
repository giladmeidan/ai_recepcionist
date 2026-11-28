"use client";

import { useActionState, useEffect, useId, useRef } from "react";
import { useFormStatus } from "react-dom";
import { useTranslations } from "next-intl";
import { Input, Label } from "@aibos/ui";
import { signInAction, type SignInState } from "../auth/actions";
import { SubmitButton } from "./submit-button";

const START: SignInState = { email: "", error: null };

type Problems = { email: boolean; password: boolean; describedBy: string };

// The fields and the status line. They are a child of the form so that `useFormStatus` can read the
// form's pending state: while the action runs the fields are disabled (a form value is read when the
// form is submitted, so disabling afterwards loses nothing) and a polite status line says so for
// screen readers.
function Fields({
  defaultEmail,
  problems,
  emailRef,
  passwordRef,
}: {
  defaultEmail: string;
  problems: Problems;
  emailRef: React.Ref<HTMLInputElement>;
  passwordRef: React.Ref<HTMLInputElement>;
}) {
  const t = useTranslations("SignIn");
  const { pending } = useFormStatus();
  return (
    <>
      <div className="flex flex-col gap-2">
        <Label htmlFor="email">{t("email")}</Label>
        <Input
          ref={emailRef}
          id="email"
          name="email"
          type="email"
          autoComplete="email"
          dir="ltr"
          required
          disabled={pending}
          defaultValue={defaultEmail}
          aria-invalid={problems.email || undefined}
          aria-describedby={problems.email ? problems.describedBy : undefined}
        />
      </div>

      <div className="flex flex-col gap-2">
        <Label htmlFor="password">{t("password")}</Label>
        <Input
          ref={passwordRef}
          id="password"
          name="password"
          type="password"
          autoComplete="current-password"
          dir="ltr"
          required
          disabled={pending}
          aria-invalid={problems.password || undefined}
          aria-describedby={problems.password ? problems.describedBy : undefined}
        />
      </div>

      {/* Read out, not shown: the button already shows the same text. */}
      <p role="status" className="sr-only">
        {pending ? t("submitting") : ""}
      </p>
    </>
  );
}

// The sign-in form. The action runs on the server (`signInAction`); this component only shows what
// it returns. After an error the email is still in the field (the action returns it) and the
// password is empty (it is never sent back). `locale` and `next` travel as hidden fields; the action
// checks both again. `initialState` is for tests and for restoring a state.
//
// `noValidate`: the browser's own messages are in the browser's language, not the page's. The fields
// keep `required` and `type="email"` (keyboards, autofill), and the server checks everything again,
// so the page's own messages show.
export function SignInForm({
  locale,
  next,
  initialState = START,
}: {
  locale: string;
  next: string;
  initialState?: SignInState;
}) {
  const t = useTranslations("SignIn");
  const errors = useTranslations("AuthErrors");
  const [state, formAction] = useActionState(signInAction, initialState);
  const errorId = useId();
  const emailRef = useRef<HTMLInputElement>(null);
  const passwordRef = useRef<HTMLInputElement>(null);

  const problems: Problems = {
    email: state.error === "emailRequired" || state.error === "emailInvalid",
    password: state.error === "passwordRequired",
    describedBy: errorId,
  };

  // The fields are disabled while the action runs, and a disabled field loses focus. After an error
  // put it back where the person has to type: the email when that is the problem, else the password.
  const answered = useRef(false);
  useEffect(() => {
    if (!answered.current) {
      answered.current = true;
      return;
    }
    if (state.error) (problems.email ? emailRef : passwordRef).current?.focus();
  }, [state, problems.email]);

  return (
    <form
      action={formAction}
      noValidate
      aria-describedby={state.error ? errorId : undefined}
      className="mt-6 flex max-w-sm flex-col gap-4"
    >
      <input type="hidden" name="locale" value={locale} />
      <input type="hidden" name="next" value={next} />

      <Fields
        defaultEmail={state.email}
        problems={problems}
        emailRef={emailRef}
        passwordRef={passwordRef}
      />

      {/* Always in the page, with room reserved, so an error does not push the form around. A live
          region that already exists is announced reliably when its text is filled in. */}
      <p id={errorId} role="alert" className="min-h-5 text-sm font-medium text-destructive">
        {state.error ? errors(state.error) : ""}
      </p>

      <SubmitButton label={t("submit")} pendingLabel={t("submitting")} className="self-start" />
    </form>
  );
}
