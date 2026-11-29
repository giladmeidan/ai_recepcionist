"use client";

import { useActionState, useEffect, useId, useRef } from "react";
import { useFormStatus } from "react-dom";
import { useTranslations } from "next-intl";
import { Input, Label } from "@aibos/ui";
import {
  signInAction,
  signUpAction,
  type AuthFormState,
  type SignInState,
  type SignUpState,
} from "../auth/actions";
import { MIN_PASSWORD_LENGTH } from "../auth/password-rules";
import { SubmitButton } from "./submit-button";

export type AuthFormKind = "sign-in" | "sign-up";

const START: AuthFormState = { email: "", error: null };

type Problems = { email: boolean; password: boolean; describedBy: string };

// The fields and the status line. They are a child of the form so that `useFormStatus` can read the
// form's pending state: while the action runs the fields are disabled (a form value is read when the
// form is submitted, so disabling afterwards loses nothing) and a polite status line says so for
// screen readers.
function Fields({
  kind,
  defaultEmail,
  problems,
  emailRef,
  passwordRef,
}: {
  kind: AuthFormKind;
  defaultEmail: string;
  problems: Problems;
  emailRef: React.Ref<HTMLInputElement>;
  passwordRef: React.Ref<HTMLInputElement>;
}) {
  // The labels are the sign-in page's for both forms; the pending text is each form's own.
  const t = useTranslations("SignIn");
  const signUp = useTranslations("SignUp");
  const { pending } = useFormStatus();
  const hintId = useId();
  const isSignUp = kind === "sign-up";

  // On sign-up the password field is always described by the hint, and by the error as well when
  // the error is about the password.
  const passwordDescribedBy = [
    isSignUp ? hintId : undefined,
    problems.password ? problems.describedBy : undefined,
  ]
    .filter(Boolean)
    .join(" ");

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
          autoComplete={isSignUp ? "new-password" : "current-password"}
          minLength={isSignUp ? MIN_PASSWORD_LENGTH : undefined}
          dir="ltr"
          required
          disabled={pending}
          aria-invalid={problems.password || undefined}
          aria-describedby={passwordDescribedBy || undefined}
        />
        {isSignUp ? (
          <p id={hintId} className="text-sm text-muted-foreground">
            {signUp("passwordHint", { min: MIN_PASSWORD_LENGTH })}
          </p>
        ) : null}
      </div>

      {/* Read out, not shown: the button already shows the same text. */}
      <p role="status" className="sr-only">
        {pending ? (isSignUp ? signUp("submitting") : t("submitting")) : ""}
      </p>
    </>
  );
}

// The sign-in and sign-up form: one component, because the two differ only in the action, the
// password field's attributes (`new-password`, `minLength`, a hint) and a few texts. The action runs
// on the server; this component only shows what it returns. After an error the email is still in
// the field (the action returns it) and the password is empty (it is never sent back). `locale` and
// `next` travel as hidden fields; the action checks both again. `initialState` is for tests and for
// restoring a state.
//
// `noValidate`: the browser's own messages are in the browser's language, not the page's. The fields
// keep `required`, `type="email"` and, on sign-up, `minLength` (keyboards, autofill, password
// managers, the `:invalid` state), and the server checks everything again, so the page's own
// messages show. Because of `noValidate` the browser does not stop a short password: the sign-up
// action's check, before any call to Auth, is the one that counts.
function AuthForm({
  kind,
  locale,
  next,
  initialState = START,
}: {
  kind: AuthFormKind;
  locale: string;
  next: string;
  initialState?: AuthFormState;
}) {
  const isSignUp = kind === "sign-up";
  const t = useTranslations(isSignUp ? "SignUp" : "SignIn");
  const errors = useTranslations("AuthErrors");
  const action: (previous: AuthFormState, formData: FormData) => Promise<AuthFormState> = isSignUp
    ? signUpAction
    : signInAction;
  const [state, formAction] = useActionState(action, initialState);
  const errorId = useId();
  const emailRef = useRef<HTMLInputElement>(null);
  const passwordRef = useRef<HTMLInputElement>(null);

  const problems: Problems = {
    email:
      state.error === "emailRequired" ||
      state.error === "emailInvalid" ||
      state.error === "emailTaken",
    password:
      state.error === "passwordRequired" ||
      state.error === "weakPassword" ||
      state.error === "passwordTooLong",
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
        kind={kind}
        defaultEmail={state.email}
        problems={problems}
        emailRef={emailRef}
        passwordRef={passwordRef}
      />

      {/* Always in the page, with room reserved, so an error does not push the form around. A live
          region that already exists is announced reliably when its text is filled in. */}
      <p id={errorId} role="alert" className="min-h-5 text-sm font-medium text-destructive">
        {state.error ? errors(state.error, { min: MIN_PASSWORD_LENGTH }) : ""}
      </p>

      <SubmitButton label={t("submit")} pendingLabel={t("submitting")} className="self-start" />
    </form>
  );
}

type FormProps<State> = { locale: string; next: string; initialState?: State };

export function SignInForm(props: FormProps<SignInState>) {
  return <AuthForm kind="sign-in" {...props} />;
}

export function SignUpForm(props: FormProps<SignUpState>) {
  return <AuthForm kind="sign-up" {...props} />;
}
