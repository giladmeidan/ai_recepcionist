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
import { AUTH_INPUT_CLASS, AUTH_SUBMIT_CLASS, IconInput } from "./auth-card";
import { ArrowRightIcon, MailIcon } from "./auth-icons";
import { PasswordField } from "./password-field";
import { SubmitButton } from "./submit-button";

export type AuthFormKind = "sign-in" | "sign-up";

const START: AuthFormState = { email: "", error: null };

// What is wrong, and where the message goes. The email's message sits under the email field. The
// password's, and every error that is not about a field (wrong credentials, rate limit, the service
// down), sit under the password field, just above the button: the password is where the person
// types next, because the action always empties it.
type Problems = {
  email: boolean;
  password: boolean;
  /** An error that is about neither field. It is described to the password field, which is not invalid. */
  other: boolean;
  emailRegionId: string;
  lowerRegionId: string;
  emailMessage: string;
  lowerMessage: string;
};

// The fields, the two error regions and the status line. They are a child of the form so that
// `useFormStatus` can read the form's pending state: while the action runs the fields are disabled
// (a form value is read when the form is submitted, so disabling afterwards loses nothing) and a
// polite status line says so for screen readers.
//
// Both regions are always in the page, empty until there is an error: a live region that already
// exists is announced reliably when its text is filled in, and one added with its text may not be.
// An empty region has no height, margin or gap of its own (the form is a block, not a flex column
// with a gap, because a gap would be drawn around an empty region too), so a fresh form has the
// spacing of a form with no error slot; the message gets its margin only when it is there. They are
// not hidden with `display: none`, which would take them out of the accessibility tree.
function Fields({
  kind,
  passwordAside,
  defaultEmail,
  problems,
  emailRef,
  passwordRef,
}: {
  kind: AuthFormKind;
  defaultEmail: string;
  passwordAside?: React.ReactNode;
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

  // On sign-up the password field is always described by the hint, then by the message under it
  // when that is about the password or about nothing in particular.
  const passwordDescribedBy = [
    isSignUp ? hintId : undefined,
    problems.password || problems.other ? problems.lowerRegionId : undefined,
  ]
    .filter(Boolean)
    .join(" ");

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
            aria-invalid={problems.email || undefined}
            aria-describedby={problems.email ? problems.emailRegionId : undefined}
          />
        </IconInput>
      </div>
      <p
        id={problems.emailRegionId}
        role="alert"
        className="text-small font-medium text-destructive not-empty:mt-1.5"
      >
        {problems.emailMessage}
      </p>

      <div className="mt-3.5 flex flex-col gap-1.5">
        <PasswordField
          aside={passwordAside}
          label={t("password")}
          inputRef={passwordRef}
          id="password"
          name="password"
          autoComplete={isSignUp ? "new-password" : "current-password"}
          minLength={isSignUp ? MIN_PASSWORD_LENGTH : undefined}
          dir="ltr"
          required
          disabled={pending}
          aria-invalid={problems.password || undefined}
          aria-describedby={passwordDescribedBy || undefined}
        />
        {isSignUp ? (
          <p id={hintId} className="text-small text-muted-foreground">
            {signUp("passwordHint", { min: MIN_PASSWORD_LENGTH })}
          </p>
        ) : null}
      </div>
      <p
        id={problems.lowerRegionId}
        role="alert"
        className="text-small font-medium text-destructive not-empty:mt-1.5"
      >
        {problems.lowerMessage}
      </p>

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
  passwordAside,
}: {
  kind: AuthFormKind;
  passwordAside?: React.ReactNode;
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
  const emailRegionId = useId();
  const lowerRegionId = useId();
  const emailRef = useRef<HTMLInputElement>(null);
  const passwordRef = useRef<HTMLInputElement>(null);

  const error = state.error;
  const message = error ? errors(error, { min: MIN_PASSWORD_LENGTH }) : "";
  const emailProblem =
    error === "emailRequired" || error === "emailInvalid" || error === "emailTaken";
  const passwordProblem =
    error === "passwordRequired" || error === "weakPassword" || error === "passwordTooLong";
  const problems: Problems = {
    email: emailProblem,
    password: passwordProblem,
    other: error !== null && !emailProblem && !passwordProblem,
    emailRegionId,
    lowerRegionId,
    emailMessage: emailProblem ? message : "",
    lowerMessage: emailProblem ? "" : message,
  };

  // The fields are disabled while the action runs, and a disabled field loses focus. After an error
  // put it back where the person has to type: the email when that is the problem, else the password
  // (which every error empties, and which now also describes the message under it).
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
      aria-describedby={error ? (emailProblem ? emailRegionId : lowerRegionId) : undefined}
      className="mt-4"
    >
      <input type="hidden" name="locale" value={locale} />
      <input type="hidden" name="next" value={next} />

      <Fields
        kind={kind}
        passwordAside={passwordAside}
        defaultEmail={state.email}
        problems={problems}
        emailRef={emailRef}
        passwordRef={passwordRef}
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
  );
}

type FormProps<State> = { locale: string; next: string; initialState?: State };

// `passwordAside` is what sign-in puts in the row under the password field (the "forgot your
// password?" link).
export function SignInForm(props: FormProps<SignInState> & { passwordAside?: React.ReactNode }) {
  return <AuthForm kind="sign-in" {...props} />;
}

export function SignUpForm(props: FormProps<SignUpState>) {
  return <AuthForm kind="sign-up" {...props} />;
}
