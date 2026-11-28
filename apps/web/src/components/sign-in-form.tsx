"use client";

import { useActionState, useId } from "react";
import { useTranslations } from "next-intl";
import { Input, Label } from "@aibos/ui";
import { signInAction, type SignInState } from "../auth/actions";
import { SubmitButton } from "./submit-button";

const START: SignInState = { email: "", error: null };

// The sign-in form. The action runs on the server (`signInAction`); this component only shows what
// it returns. After an error the email is still in the field (the action returns it) and the
// password is empty (it is never sent back). `locale` and `next` travel as hidden fields; the action
// checks both again. `initialState` is for tests and for restoring a state.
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

  const emailProblem = state.error === "emailRequired" || state.error === "emailInvalid";
  const passwordProblem = state.error === "passwordRequired";

  return (
    <form
      action={formAction}
      aria-describedby={state.error ? errorId : undefined}
      className="mt-6 flex max-w-sm flex-col gap-4"
    >
      <input type="hidden" name="locale" value={locale} />
      <input type="hidden" name="next" value={next} />

      {state.error ? (
        <p id={errorId} role="alert" className="text-sm font-medium text-destructive">
          {errors(state.error)}
        </p>
      ) : null}

      <div className="flex flex-col gap-2">
        <Label htmlFor="email">{t("email")}</Label>
        <Input
          id="email"
          name="email"
          type="email"
          autoComplete="email"
          dir="ltr"
          required
          defaultValue={state.email}
          aria-invalid={emailProblem || undefined}
          aria-describedby={emailProblem ? errorId : undefined}
        />
      </div>

      <div className="flex flex-col gap-2">
        <Label htmlFor="password">{t("password")}</Label>
        <Input
          id="password"
          name="password"
          type="password"
          autoComplete="current-password"
          dir="ltr"
          required
          aria-invalid={passwordProblem || undefined}
          aria-describedby={passwordProblem ? errorId : undefined}
        />
      </div>

      <SubmitButton label={t("submit")} pendingLabel={t("submitting")} className="self-start" />
    </form>
  );
}
