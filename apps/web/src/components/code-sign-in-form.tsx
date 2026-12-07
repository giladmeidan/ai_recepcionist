"use client";

import { useActionState, useEffect, useId, useRef, useState } from "react";
import { useFormStatus } from "react-dom";
import { useTranslations } from "next-intl";
import { Button, Input, Label, cn } from "@aibos/ui";
import { requestCodeAction, verifyCodeAction } from "../auth/code-actions";
import {
  CODE_EXPIRY_S,
  CODE_RESEND_S,
  type CodeRequestState,
  type CodeVerifyState,
} from "../auth/code";
import { AUTH_INPUT_CLASS, AUTH_SUBMIT_CLASS, IconInput } from "./auth-card";
import { ArrowRightIcon, KeyIcon, MailIcon } from "./auth-icons";
import { SubmitButton } from "./submit-button";

const START_REQUEST: CodeRequestState = { email: "", sent: false, sentAt: null, error: null };
const START_VERIFY: CodeVerifyState = { email: "", error: null };

// Seconds left of the resend countdown, from the moment the code step appeared (`from`) and the
// clock now (both the browser's own, so a browser whose clock differs from the server's still counts
// 60 seconds). Never below 0, never above `CODE_RESEND_S`.
export function resendSecondsLeft(from: number, now: number): number {
  const passed = Math.floor((now - from) / 1000);
  return Math.min(CODE_RESEND_S, Math.max(0, CODE_RESEND_S - passed));
}

// What the code way remembers between answers, kept in one object so that the moves between steps are
// plain functions (tested without a browser). `seen` is the last request looked at; `sent` the code
// step that is open (the address, the server's send time, and the browser's clock when the answer
// arrived, which starts the countdown); `changing` is "another address"; `resent` says the last
// answer was a new code for the same address. `quietVerify` and `quietRequest` are answers that were
// shown once and no longer are: a refusal of an old code is not shown beside a new one, and a failed
// resend is not shown on the address step.
export type CodeStep = {
  seen: CodeRequestState;
  sent: { email: string; sentAt: number; from: number } | null;
  changing: boolean;
  resent: boolean;
  quietVerify: CodeVerifyState | null;
  quietRequest: CodeRequestState | null;
};

export function firstStep(request: CodeRequestState, now: number): CodeStep {
  return {
    seen: request,
    sent: request.sent && request.sentAt !== null ? asSent(request, now) : null,
    changing: false,
    resent: false,
    quietVerify: null,
    quietRequest: null,
  };
}

function asSent(request: CodeRequestState, now: number) {
  return { email: request.email, sentAt: request.sentAt as number, from: now };
}

// A new answer to a request. A code that was sent opens the code step with a new countdown and
// silences the verification answer that is current (it was about an older code); it counts as "a new
// code" when a code step was open. A failed request leaves everything where it is.
export function stepOnRequest(
  step: CodeStep,
  request: CodeRequestState,
  verify: CodeVerifyState,
  now: number,
): CodeStep {
  if (request === step.seen) return step;
  if (request.sent && request.sentAt !== null) {
    return {
      ...step,
      seen: request,
      sent: asSent(request, now),
      changing: false,
      resent: step.sent !== null && !step.changing,
      quietVerify: verify,
    };
  }
  return { ...step, seen: request, resent: false };
}

// "Another address": the address step, without the message of the request that came before it.
export function stepOnChange(step: CodeStep): CodeStep {
  return { ...step, changing: true, quietRequest: step.seen };
}

// The messages of the code way: the format, send and refusal texts are this way's own; the address
// problems and the IP limit are the sign-in page's.
function useCodeErrors() {
  const own = useTranslations("CodeErrors");
  const shared = useTranslations("AuthErrors");
  return (key: string) => {
    switch (key) {
      case "emailRequired":
      case "emailInvalid":
      case "rateLimited":
        return shared(key);
      default:
        return own(key as "codeFormat" | "codeWrong" | "codeExpired" | "codeUnavailable");
    }
  };
}

// The address step's field, its message and the status line. A child of the form so that
// `useFormStatus` can read its pending state (the field is disabled while the action runs, a form
// value is read at submit). Both regions are always in the page, empty until there is something to
// say: a live region that already exists is announced reliably when its text is filled in.
function AddressFields({
  defaultEmail,
  errorRegionId,
  errorMessage,
  emailRef,
}: {
  defaultEmail: string;
  errorRegionId: string;
  errorMessage: string;
  emailRef: React.Ref<HTMLInputElement>;
}) {
  const t = useTranslations("SignIn");
  const code = useTranslations("SignInCode");
  const { pending } = useFormStatus();
  const hintId = useId();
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
            aria-invalid={errorMessage ? true : undefined}
            aria-describedby={errorMessage ? `${hintId} ${errorRegionId}` : hintId}
          />
        </IconInput>
        <p id={hintId} className="text-small text-muted-foreground">
          {code("requestHint")}
        </p>
      </div>
      <p
        id={errorRegionId}
        role="alert"
        className="text-small font-medium text-destructive not-empty:mt-1.5"
      >
        {errorMessage}
      </p>
      <p role="status" className="sr-only">
        {pending ? code("sending") : ""}
      </p>
    </>
  );
}

// The code step's field, its message and the status line (as above).
function CodeFields({
  errorRegionId,
  sentId,
  errorMessage,
  codeRef,
}: {
  errorRegionId: string;
  sentId: string;
  errorMessage: string;
  codeRef: React.Ref<HTMLInputElement>;
}) {
  const t = useTranslations("SignInCode");
  const { pending } = useFormStatus();
  return (
    <>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="code">{t("code")}</Label>
        {/* One field, not six boxes: pasting "123 456", autofill and screen readers all work with it.
            No `maxLength`, which would cut a pasted "123 456"; the server cleans and checks it. */}
        <IconInput icon={<KeyIcon />}>
          <Input
            ref={codeRef}
            className={`${AUTH_INPUT_CLASS} tracking-[0.3em]`}
            id="code"
            name="code"
            type="text"
            inputMode="numeric"
            autoComplete="one-time-code"
            dir="ltr"
            required
            disabled={pending}
            aria-invalid={errorMessage ? true : undefined}
            aria-describedby={errorMessage ? `${sentId} ${errorRegionId}` : sentId}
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
      <p role="status" className="sr-only">
        {pending ? t("verifying") : ""}
      </p>
    </>
  );
}

// The resend button: `SubmitButton`'s pending behaviour (it reads its form's status), plus the
// `aria-describedby` that ties the disabled button to the countdown line and to a failed resend's
// message. `SubmitButton` is shared beyond these pages and is left as it is.
function ResendButton({
  label,
  pendingLabel,
  disabled,
  describedBy,
}: {
  label: string;
  pendingLabel: string;
  disabled: boolean;
  describedBy: string | undefined;
}) {
  const { pending } = useFormStatus();
  return (
    <Button
      type="submit"
      variant="secondary"
      disabled={pending || disabled}
      aria-describedby={describedBy}
    >
      <span className="inline-grid">
        <span
          className={cn("col-start-1 row-start-1", pending && "invisible")}
          aria-hidden={pending || undefined}
        >
          {label}
        </span>
        <span
          className={cn("col-start-1 row-start-1", !pending && "invisible")}
          aria-hidden={!pending || undefined}
        >
          {pendingLabel}
        </span>
      </span>
    </Button>
  );
}

// The code way of the sign-in page (T214): one component in two steps. The address step asks for a
// code (`requestCodeAction`); the code step takes it (`verifyCodeAction`), with "send again" (disabled
// for `CODE_RESEND_S` seconds, with the count shown) and "another address". The actions run on the
// server; this component only shows what they return. `locale` and `next` travel as hidden fields of
// the code step and are checked again there; so is the address, and the time the code was asked for
// (`sentAt`), which only picks the wording of a refusal.
//
// The code step stays on screen after a refusal or a failed resend, until "another address" or a
// new address is sent. `noValidate`: the browser's own messages are in the browser's language; the
// server checks everything. `initialRequest` and `initialVerify` are for tests.
export function CodeSignInForm({
  locale,
  next,
  initialEmail = "",
  initialRequest,
  initialVerify,
}: {
  locale: string;
  next: string;
  initialEmail?: string;
  initialRequest?: CodeRequestState;
  initialVerify?: CodeVerifyState;
}) {
  const t = useTranslations("SignInCode");
  const codeErrors = useCodeErrors();
  const [request, requestAction] = useActionState(
    requestCodeAction,
    initialRequest ?? { ...START_REQUEST, email: initialEmail },
  );
  const [verify, verifyAction] = useActionState(
    verifyCodeAction,
    initialVerify ?? { ...START_VERIFY, email: initialEmail },
  );
  const addressErrorId = useId();
  const codeErrorId = useId();
  const resendErrorId = useId();
  const countdownId = useId();
  const sentId = useId();
  const emailRef = useRef<HTMLInputElement>(null);
  const codeRef = useRef<HTMLInputElement>(null);

  // The step is derived while rendering (not in an effect): see `CodeStep`. A request that failed
  // (the limit, Auth down) leaves the code step where it is and says so beside "send again".
  const [now, setNow] = useState(() => Date.now());
  const [step, setStep] = useState(() => ({
    ...firstStep(initialRequest ?? request, now),
    seen: request, // the same object as `initialRequest`, but for a test that supplies its own answers
  }));
  const current = stepOnRequest(step, request, verify, now);
  if (current !== step) setStep(current);
  const sent = current.sent;
  const inCodeStep = sent !== null && !current.changing;
  const verifyError = verify !== current.quietVerify ? verify.error : null;
  const requestError = request !== current.quietRequest ? request.error : null;

  // One tick a second, whichever step is open, so `now` is never more than a second old when a code
  // is sent (the countdown starts from it). The countdown is shown, not announced.
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  const secondsLeft = sent ? resendSecondsLeft(sent.from, now) : 0;

  // Focus goes where the person has to type. A disabled field loses focus while its action runs, so
  // after an answer it is put back: the address after an address problem, the code field when the
  // code step opens and after a refusal or a failed resend (the resend button is disabled again by
  // then), the address field after "another address". The first run of
  // an effect is the mount, not an answer.
  const mounted = useRef(false);
  useEffect(() => {
    if (!mounted.current) return;
    if (request.sent) codeRef.current?.focus();
    else if (request.error) (inCodeStep ? codeRef : emailRef).current?.focus();
  }, [request]); // eslint-disable-line react-hooks/exhaustive-deps -- reacts to an answer only
  useEffect(() => {
    if (mounted.current && verify.error) codeRef.current?.focus();
  }, [verify]);
  useEffect(() => {
    if (mounted.current && current.changing) emailRef.current?.focus();
  }, [current.changing]);
  useEffect(() => {
    mounted.current = true;
  }, []);

  if (inCodeStep && sent) {
    const verifyMessage = verifyError ? codeErrors(verifyError) : "";
    const resendMessage = requestError ? codeErrors(requestError) : "";
    const resendDescribedBy =
      [secondsLeft > 0 ? countdownId : "", resendMessage ? resendErrorId : ""].join(" ").trim() ||
      undefined;
    return (
      <div className="mt-4">
        <p
          id={sentId}
          className="rounded-lg border border-accent-border/60 bg-accent/60 px-4 py-2.5 text-small"
        >
          {t.rich("sentTo", {
            minutes: CODE_EXPIRY_S / 60,
            // The tag's function ignores its content and shows the address itself, isolated so it
            // reads left to right inside Hebrew (as the forgot page's sent message does).
            email: () => (
              <bdi dir="ltr" className="break-all">
                {sent.email}
              </bdi>
            ),
          })}
        </p>
        <form
          action={verifyAction}
          noValidate
          aria-describedby={verifyError ? codeErrorId : undefined}
          className="mt-4"
        >
          <input type="hidden" name="locale" value={locale} />
          <input type="hidden" name="next" value={next} />
          <input type="hidden" name="email" value={sent.email} />
          <input type="hidden" name="sentAt" value={sent.sentAt} />
          <CodeFields
            errorRegionId={codeErrorId}
            sentId={sentId}
            errorMessage={verifyMessage}
            codeRef={codeRef}
          />
          <div className="mt-4">
            <SubmitButton
              label={t("verify")}
              pendingLabel={t("verifying")}
              className={AUTH_SUBMIT_CLASS}
              icon={<ArrowRightIcon />}
            />
          </div>
        </form>
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <form action={requestAction}>
            <input type="hidden" name="email" value={sent.email} />
            <ResendButton
              label={t("resend")}
              pendingLabel={t("resending")}
              disabled={secondsLeft > 0}
              describedBy={resendDescribedBy}
            />
          </form>
          <Button type="button" variant="ghost" onClick={() => setStep(stepOnChange(current))}>
            {t("otherAddress")}
          </Button>
        </div>
        {/* The countdown is shown, not a live region: it would read out every second. */}
        <p id={countdownId} className="mt-2 text-small text-muted-foreground">
          {secondsLeft > 0 ? t("resendIn", { seconds: secondsLeft }) : ""}
        </p>
        {/* The one live region of the code step's resend: a new code was asked for. Not shown after a
            later refusal, which is about the code the person has just typed. */}
        <p role="status" className="text-small not-empty:mt-1.5">
          {current.resent && verify === current.quietVerify ? t("resent") : ""}
        </p>
        <p
          id={resendErrorId}
          role="alert"
          className="text-small font-medium text-destructive not-empty:mt-1.5"
        >
          {resendMessage}
        </p>
      </div>
    );
  }

  return (
    <form
      action={requestAction}
      noValidate
      aria-describedby={requestError ? addressErrorId : undefined}
      className="mt-4"
    >
      <AddressFields
        defaultEmail={request.email}
        errorRegionId={addressErrorId}
        errorMessage={requestError ? codeErrors(requestError) : ""}
        emailRef={emailRef}
      />
      <div className="mt-4">
        <SubmitButton
          label={t("send")}
          pendingLabel={t("sending")}
          className={AUTH_SUBMIT_CLASS}
          icon={<ArrowRightIcon />}
        />
      </div>
    </form>
  );
}
