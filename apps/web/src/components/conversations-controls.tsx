"use client";

import { useActionState, useId, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Alert, FieldError, FieldHint, Label, Textarea } from "@aibos/ui";
import { CHAT_REFUSAL_OF } from "../chat/failure";
import { newKey } from "../chat/uuid";
import { keyAfter, keyForPress } from "../conversations/reply-key";
import { orUnavailable } from "../business/or-unavailable";
import { REPLY_MAX_CHARS } from "../conversations/constants";
import {
  replyAction,
  resumeAction,
  takeOverAction,
  type ChatActionState,
} from "../conversations/actions";
import { SubmitButton } from "./submit-button";

// The three things an owner or an administrator does with a chat (T309): write to the customer, give the chat back to the
// receptionist, take it over. Each is a form of a server action with `locale`, `business` and `conversation`; the API
// decides again who may. What is written stays in the box until the API has stored it, and a retry of the same reply
// carries the same key, so the customer is never written to twice.

const IDLE: ChatActionState = { status: "idle" };
const reply = orUnavailable<ChatActionState>(replyAction, () => ({ status: "unavailable" }));
const resume = orUnavailable<ChatActionState>(resumeAction, () => ({ status: "unavailable" }));
const takeOver = orUnavailable<ChatActionState>(takeOverAction, () => ({ status: "unavailable" }));

// What a refused or failed action says, in the screen's words. `own` is the line for a failure whose outcome is not
// clear (the reply's: it may have been stored).
function problemWords(state: ChatActionState, own: "unavailable" | "replyUnavailable") {
  switch (state.status) {
    case "refused":
      return {
        key: `refusal.${CHAT_REFUSAL_OF[state.code]}`,
        values: { max: REPLY_MAX_CHARS },
      } as const;
    case "invalid":
      return { key: "refusal.invalid", values: { max: REPLY_MAX_CHARS } } as const;
    case "forbidden":
    case "gone":
    case "error":
      return { key: `refusal.${state.status}`, values: { max: REPLY_MAX_CHARS } } as const;
    case "unavailable":
      return { key: `refusal.${own}`, values: { max: REPLY_MAX_CHARS } } as const;
    default:
      return null;
  }
}

function Hidden({ businessId, conversationId }: { businessId: string; conversationId: string }) {
  const locale = useLocale();
  return (
    <>
      <input type="hidden" name="locale" value={locale} />
      <input type="hidden" name="business" value={businessId} />
      <input type="hidden" name="conversation" value={conversationId} />
    </>
  );
}

export function ReplyBox({
  businessId,
  conversationId,
}: {
  businessId: string;
  conversationId: string;
}) {
  const t = useTranslations("Conversations");
  const [state, formAction] = useActionState(reply, IDLE);
  const [text, setText] = useState("");
  // One key per reply the person sends: made at the first press, the same for every retry of it, and dropped once the API
  // has stored it. Made on the press and not at the first draw, so the server's markup and the browser's are the same.
  const [key, setKey] = useState<string | null>(null);
  const [handled, setHandled] = useState<ChatActionState>(state);
  if (state !== handled) {
    setHandled(state);
    setKey(keyAfter(state, key));
    if (state.status === "sent") setText("");
  }
  const id = useId();
  const problem = problemWords(state, "replyUnavailable");
  const send = (formData: FormData) => {
    const current = keyForPress(key, newKey);
    if (current !== key) setKey(current);
    formData.set("client_key", current);
    formAction(formData);
  };
  return (
    <form action={send} className="flex flex-col gap-2" data-conversation-reply>
      <Hidden businessId={businessId} conversationId={conversationId} />
      <Label htmlFor={`${id}-text`}>{t("reply.label")}</Label>
      <Textarea
        id={`${id}-text`}
        name="text"
        dir="auto"
        value={text}
        maxLength={REPLY_MAX_CHARS}
        onChange={(event) => setText(event.target.value)}
        aria-describedby={`${id}-hint ${id}-error`}
        aria-invalid={problem === null ? undefined : true}
        required
      />
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1">
        <FieldHint id={`${id}-hint`} className="min-w-0 flex-1">
          {t("reply.hint")}
        </FieldHint>
        <span className="text-small text-muted-foreground tabular-nums">
          <bdi>{t("reply.counter", { count: text.length, max: REPLY_MAX_CHARS })}</bdi>
        </span>
      </div>
      <FieldError id={`${id}-error`} role="alert">
        {problem === null ? null : t(problem.key, problem.values)}
      </FieldError>
      <p role="status" className="text-small text-muted-foreground empty:hidden">
        {state.status === "sent" ? t("reply.sent") : null}
      </p>
      <div>
        <SubmitButton
          variant="primary"
          label={t("reply.send")}
          pendingLabel={t("reply.sending")}
          disabled={text.trim() === ""}
        />
      </div>
    </form>
  );
}

export function ResumeButton({
  businessId,
  conversationId,
}: {
  businessId: string;
  conversationId: string;
}) {
  const t = useTranslations("Conversations");
  const [state, formAction] = useActionState(resume, IDLE);
  const problem = problemWords(state, "unavailable");
  return (
    <form action={formAction} className="flex flex-col items-start gap-2" data-conversation-resume>
      <Hidden businessId={businessId} conversationId={conversationId} />
      <SubmitButton
        variant="secondary"
        label={t("resume.button")}
        pendingLabel={t("resume.pending")}
      />
      <FieldHint id="conversation-resume-hint">{t("resume.hint")}</FieldHint>
      <FieldError id="conversation-resume-error" role="alert">
        {problem === null ? null : t(problem.key, problem.values)}
      </FieldError>
      <p role="status" className="text-small text-muted-foreground empty:hidden">
        {state.status === "resumed" ? t("resume.done") : null}
      </p>
    </form>
  );
}

export function TakeOverButton({
  businessId,
  conversationId,
}: {
  businessId: string;
  conversationId: string;
}) {
  const t = useTranslations("Conversations");
  const [state, formAction] = useActionState(takeOver, IDLE);
  const problem = problemWords(state, "unavailable");
  return (
    <form
      action={formAction}
      className="flex flex-col items-start gap-2"
      data-conversation-takeover
    >
      <Hidden businessId={businessId} conversationId={conversationId} />
      <SubmitButton
        variant="secondary"
        label={t("takeOver.button")}
        pendingLabel={t("takeOver.pending")}
      />
      <FieldHint id="conversation-takeover-hint">{t("takeOver.hint")}</FieldHint>
      <FieldError id="conversation-takeover-error" role="alert">
        {problem === null ? null : t(problem.key, problem.values)}
      </FieldError>
      <p role="status" className="text-small text-muted-foreground empty:hidden">
        {state.status === "took_over" ? t("takeOver.done") : null}
      </p>
    </form>
  );
}

// What stands in the place of the box when the window is closed.
export function WindowClosedNotice() {
  const t = useTranslations("Conversations.banner");
  return (
    <Alert tone="warning" title={t("windowClosedTitle")}>
      {t("windowClosedText")}
    </Alert>
  );
}
