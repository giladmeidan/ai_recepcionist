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
    <form
      action={send}
      className="flex flex-col gap-1.5 border-t bg-card px-4 pt-3 pb-3"
      data-conversation-reply
    >
      <Hidden businessId={businessId} conversationId={conversationId} />
      <Label htmlFor={`${id}-text`} className="sr-only">
        {t("reply.label")}
      </Label>
      <div className="flex items-end gap-2">
        <Textarea
          id={`${id}-text`}
          name="text"
          dir="auto"
          rows={1}
          value={text}
          maxLength={REPLY_MAX_CHARS}
          placeholder={t("reply.placeholder")}
          onChange={(event) => setText(event.target.value)}
          aria-describedby={`${id}-hint ${id}-error`}
          aria-invalid={problem === null ? undefined : true}
          className="max-h-48 min-h-11 min-w-0 flex-1 resize-none"
          required
        />
        <SubmitButton
          variant="primary"
          label={t("reply.send")}
          pendingLabel={t("reply.sending")}
          disabled={text.trim() === ""}
          className="min-h-11 shrink-0"
        />
      </div>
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
    </form>
  );
}

// The one control of the chat's header (T325): "החזרת השיחה למזכירה" on a paused chat, "השתלטות" on one that may be taken
// over. Its hint is its description (the details panel says the same in "הפעולה הבאה"); a refusal shows under it.
function HeaderControl({
  businessId,
  conversationId,
  action,
  kind,
  done,
}: {
  businessId: string;
  conversationId: string;
  action: typeof resume;
  kind: "resume" | "takeOver";
  done: ChatActionState["status"];
}) {
  const t = useTranslations("Conversations");
  const [state, formAction] = useActionState(action, IDLE);
  const problem = problemWords(state, "unavailable");
  const name = kind === "resume" ? "conversation-resume" : "conversation-takeover";
  return (
    <form
      action={formAction}
      className="flex max-w-full flex-col items-stretch gap-1 sm:max-w-80 sm:items-end"
      data-conversation-resume={kind === "resume" ? "" : undefined}
      data-conversation-takeover={kind === "takeOver" ? "" : undefined}
    >
      <Hidden businessId={businessId} conversationId={conversationId} />
      <SubmitButton
        variant="secondary"
        label={t(`${kind}.button`)}
        pendingLabel={t(`${kind}.pending`)}
        describedBy={`${name}-hint`}
        className="min-h-11"
      />
      <FieldHint id={`${name}-hint`} className="sr-only">
        {t(`${kind}.hint`)}
      </FieldHint>
      <FieldError id={`${name}-error`} role="alert" className="text-end">
        {problem === null ? null : t(problem.key, problem.values)}
      </FieldError>
      <p role="status" className="sr-only">
        {state.status === done ? t(`${kind}.done`) : null}
      </p>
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
  return (
    <HeaderControl
      businessId={businessId}
      conversationId={conversationId}
      action={resume}
      kind="resume"
      done="resumed"
    />
  );
}

export function TakeOverButton({
  businessId,
  conversationId,
}: {
  businessId: string;
  conversationId: string;
}) {
  return (
    <HeaderControl
      businessId={businessId}
      conversationId={conversationId}
      action={takeOver}
      kind="takeOver"
      done="took_over"
    />
  );
}

// What stands in the place of the box when the window is closed.
export function WindowClosedNotice() {
  const t = useTranslations("Conversations.banner");
  return (
    <div className="border-t bg-card px-4 py-3">
      <Alert tone="warning" title={t("windowClosedTitle")}>
        {t("windowClosedText")}
      </Alert>
    </div>
  );
}

// What stands in the place of the box for an owner on a chat the receptionist is answering: the way to write is the
// header's "השתלטות".
export function TakeOverFirstNotice() {
  const t = useTranslations("Conversations.reply");
  return (
    <p className="border-t bg-card px-4 py-3 text-small text-muted-foreground">
      {t("takeOverFirst")}
    </p>
  );
}
