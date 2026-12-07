"use client";

import { useActionState, useEffect, useId, useRef, useState } from "react";
import { useFormStatus } from "react-dom";
import { useTranslations } from "next-intl";
import { Button, Input, Label } from "@aibos/ui";
import { requestCodeAction, verifyCodeAction } from "../auth/code-actions";
import {
  CODE_EXPIRY_S,
  CODE_RESEND_S,
  type CodeRequestState,
  type CodeVerifyState,
} from "../auth/code";
import { AuthLink } from "./auth-link";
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
          aria-invalid={errorMessage ? true : undefined}
          aria-describedby={errorMessage ? `${hintId} ${errorRegionId}` : hintId}
        />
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
        <Input
          ref={codeRef}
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
  const sentId = useId();
  const emailRef = useRef<HTMLInputElement>(null);
  const codeRef = useRef<HTMLInputElement>(null);

  // The step is derived while rendering (not in an effect): the last request that was sent, the
  // browser's clock when it arrived, and whether the person asked for another address. A request that
  // failed (the limit, Auth down) leaves the code step where it is and says so beside "send again".
  const [now, setNow] = useState(() => Date.now());
  const [seen, setSeen] = useState(request);
  const [sent, setSent] = useState<{ email: string; sentAt: number; from: number } | null>(
    initialRequest?.sent && initialRequest.sentAt !== null
      ? { email: initialRequest.email, sentAt: initialRequest.sentAt, from: now }
      : null,
  );
  const [changing, setChanging] = useState(false);
  if (request !== seen) {
    setSeen(request);
    if (request.sent && request.sentAt !== null) {
      setSent({ email: request.email, sentAt: request.sentAt, from: now });
      setChanging(false);
    }
  }
  const inCodeStep = sent !== null && !changing;

  // One tick a second, whichever step is open, so `now` is never more than a second old when a code
  // is sent (the countdown starts from it). The countdown is shown, not announced.
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  const secondsLeft = sent ? resendSecondsLeft(sent.from, now) : 0;

  // Focus goes where the person has to type. A disabled field loses focus while its action runs, so
  // after an answer it is put back: the address after an address problem, the code field when the
  // code step opens and after a refusal, the address field after "another address". The first run of
  // an effect is the mount, not an answer.
  const mounted = useRef(false);
  useEffect(() => {
    if (!mounted.current) return;
    if (request.sent) codeRef.current?.focus();
    else if (request.error && !inCodeStep) emailRef.current?.focus();
  }, [request]); // eslint-disable-line react-hooks/exhaustive-deps -- reacts to an answer only
  useEffect(() => {
    if (mounted.current && verify.error) codeRef.current?.focus();
  }, [verify]);
  useEffect(() => {
    if (mounted.current && changing) emailRef.current?.focus();
  }, [changing]);
  useEffect(() => {
    mounted.current = true;
  }, []);

  if (inCodeStep && sent) {
    const verifyMessage = verify.error ? codeErrors(verify.error) : "";
    const resendMessage = request.error ? codeErrors(request.error) : "";
    return (
      <div className="mt-6">
        <p id={sentId} className="text-small">
          {t.rich("sentTo", {
            minutes: CODE_EXPIRY_S / 60,
            // The tag's function ignores its content and shows the address itself, isolated so it
            // reads left to right inside Hebrew (as the forgot page's sent message does).
            email: () => (
              <bdi dir="ltr" className="inline-block max-w-full [overflow-wrap:anywhere]">
                {sent.email}
              </bdi>
            ),
          })}
        </p>
        <form
          action={verifyAction}
          noValidate
          aria-describedby={verify.error ? codeErrorId : undefined}
          className="mt-6"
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
          <div className="mt-5">
            <SubmitButton label={t("verify")} pendingLabel={t("verifying")} />
          </div>
        </form>
        <div className="mt-4 flex flex-wrap items-center gap-3">
          <form action={requestAction}>
            <input type="hidden" name="email" value={sent.email} />
            <SubmitButton
              variant="secondary"
              label={t("resend")}
              pendingLabel={t("resending")}
              disabled={secondsLeft > 0}
            />
          </form>
          <Button type="button" variant="ghost" onClick={() => setChanging(true)}>
            {t("otherAddress")}
          </Button>
        </div>
        {/* The countdown is shown, not a live region: it would read out every second. */}
        <p className="mt-2 text-small text-muted-foreground">
          {secondsLeft > 0 ? t("resendIn", { seconds: secondsLeft }) : ""}
        </p>
        <p
          id={resendErrorId}
          role="alert"
          className="text-small font-medium text-destructive not-empty:mt-1.5"
        >
          {resendMessage}
        </p>
        <p className="mt-6 text-small text-muted-foreground">
          {t.rich("noAccount", {
            link: (chunks) => (
              <AuthLink to="/sign-up" next={next}>
                {chunks}
              </AuthLink>
            ),
          })}
        </p>
      </div>
    );
  }

  return (
    <form
      action={requestAction}
      noValidate
      aria-describedby={request.error ? addressErrorId : undefined}
      className="mt-6"
    >
      <AddressFields
        defaultEmail={request.email}
        errorRegionId={addressErrorId}
        errorMessage={request.error ? codeErrors(request.error) : ""}
        emailRef={emailRef}
      />
      <div className="mt-5">
        <SubmitButton label={t("send")} pendingLabel={t("sending")} />
      </div>
    </form>
  );
}
