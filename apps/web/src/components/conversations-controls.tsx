"use client";

import { useActionState, useEffect, useId, useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import {
  Alert,
  Button,
  cn,
  Dialog,
  FieldError,
  FieldHint,
  Label,
  Radio,
  Textarea,
} from "@aibos/ui";
import { CHAT_REFUSAL_OF } from "../chat/failure";
import { newKey } from "../chat/uuid";
import { afterSend, keyForPress, type Draft } from "../conversations/reply-key";
import { orUnavailable } from "../business/or-unavailable";
import { BLOCK_REASONS, REPLY_MAX_CHARS } from "../conversations/constants";
import {
  blockAction,
  replyAction,
  resumeAction,
  takeOverAction,
  unblockAction,
  type ChatActionState,
} from "../conversations/actions";
import { SubmitButton } from "./submit-button";

// The three things an owner or an administrator does with a chat (T309): write to the customer, give the chat back to the
// receptionist, take it over. Each is a form of a server action with `locale`, `business` and `conversation`; the API
// decides again who may. What is written stays in the box until the API has stored it, and a retry of the same reply
// carries the same key, so the customer is never written to twice.

// From how long a reply the counter shows on a phone.
const COUNTER_FROM = REPLY_MAX_CHARS * 0.8;

const IDLE: ChatActionState = { status: "idle" };
const reply = orUnavailable<ChatActionState>(replyAction, () => ({ status: "unavailable" }));
const resume = orUnavailable<ChatActionState>(resumeAction, () => ({ status: "unavailable" }));
const takeOver = orUnavailable<ChatActionState>(takeOverAction, () => ({ status: "unavailable" }));
const block = orUnavailable<ChatActionState>(blockAction, () => ({ status: "unavailable" }));
const unblock = orUnavailable<ChatActionState>(unblockAction, () => ({ status: "unavailable" }));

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

export type ChangeDraft = (change: (draft: Draft) => Draft) => void;

export function ReplyBox({
  businessId,
  conversationId,
  draft,
  onDraft,
  onSend,
}: {
  businessId: string;
  conversationId: string;
  // What is written and not stored yet. The screen holds it, one per chat (T360): another chat has its own, and it is
  // still there when this box is not. The box is keyed by the chat, so its "sent" or error line is this chat's too.
  draft: Draft;
  onDraft: ChangeDraft;
  // Pressed "send": the transcript follows the person's own line.
  onSend?: () => void;
}) {
  const t = useTranslations("Conversations");
  const [state, formAction] = useActionState(async (previous: ChatActionState, form: FormData) => {
    const result = await reply(previous, form);
    // Here and not at a draw of this box: the person may have opened another chat while it was on its way.
    onDraft((now) => afterSend(result, now));
    return result;
  }, IDLE);
  const { text } = draft;
  const id = useId();
  const problem = problemWords(state, "replyUnavailable");
  const send = (formData: FormData) => {
    // One key per reply the person sends: made at the first press, the same for every retry of it, and dropped once the
    // API has stored it. Made on the press and not at the first draw, so the server's markup and the browser's are the same.
    const current = keyForPress(draft.key, newKey);
    onDraft((now) => ({ ...now, key: current }));
    formData.set("client_key", current);
    onSend?.();
    formAction(formData);
  };
  return (
    <form
      action={send}
      // On a phone the page scrolls, so the box stays in reach at the foot of the window: over the transcript, under the
      // sidebar's menu (T362). It is short there.
      className="flex flex-col gap-1.5 border-t bg-card px-4 pt-3 pb-3 max-lg:sticky max-lg:bottom-0 max-lg:z-sticky"
      data-conversation-reply
      data-stuck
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
          onChange={(event) => {
            const { value } = event.target;
            onDraft((now) => ({ ...now, text: value }));
          }}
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
      {/* On a phone the hint is for a screen reader only (the banner says until when) and the counter shows near the limit;
          `contents`, so that the row that holds nothing to see takes no room. */}
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1 max-lg:contents">
        <FieldHint id={`${id}-hint`} className="min-w-0 flex-1 max-lg:sr-only">
          {t("reply.hint")}
        </FieldHint>
        <span
          className={cn(
            "self-end text-small text-muted-foreground tabular-nums",
            text.length < COUNTER_FROM && "max-lg:hidden",
          )}
        >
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
        className="h-auto min-h-11 shrink py-1.5 whitespace-normal"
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

// What was written and not sent, when the box is gone (T360): the chat was given back, the window closed or she was
// blocked, perhaps by someone else while the person was typing. The words stay, to be copied.
export function UnsentReply({ text }: { text: string }) {
  const t = useTranslations("Conversations.reply");
  return (
    <div data-unsent className="flex flex-col gap-1.5 border-t bg-card px-4 py-3">
      <p role="status" className="text-small font-medium text-warning">
        {t("unsent")}
      </p>
      <p
        dir="auto"
        tabIndex={0}
        className="max-h-48 overflow-y-auto rounded-lg border bg-background px-3 py-2 text-sm wrap-anywhere whitespace-pre-wrap select-all"
      >
        {text}
      </p>
    </div>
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

// What stands in the place of the box for an owner or an administrator on a chat whose customer is blocked (T321): nothing
// is sent to her, so there is nothing to write; the notice says why and has "ביטול חסימה" right there (the same action as
// the customer's details). It is drawn for every owner or administrator, blocked or not, because the status line of what
// the press did must already be in the page, and the focus goes to it once the notice is gone with the block; a person
// who may not unblock sees no notice (the badge says it, and the details say the block is active).
export function BlockedNotice({
  businessId,
  conversationId,
  blocked,
}: {
  businessId: string;
  conversationId: string;
  blocked: boolean;
}) {
  const t = useTranslations("Conversations");
  const locale = useLocale();
  const [state, formAction] = useActionState(unblock, IDLE);
  const id = useId();
  const problem = blockProblem(state);
  const lifted = !blocked && state.status === "unblocked";
  const region = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    if (!lifted) return;
    const active = document.activeElement;
    if (active === null || active === document.body) region.current?.focus();
  }, [lifted]);
  return (
    <>
      {blocked && (
        <div
          data-conversation-blocked-notice
          className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-t bg-card px-4 py-3"
        >
          <p id={`${id}-text`} className="min-w-0 flex-1 text-small text-muted-foreground">
            {t("refusal.contactBlocked")}
          </p>
          <form action={formAction} className="flex max-w-full flex-col items-stretch gap-1">
            <input type="hidden" name="locale" value={locale} />
            <input type="hidden" name="business" value={businessId} />
            <input type="hidden" name="conversation" value={conversationId} />
            <SubmitButton
              variant="secondary"
              label={t("block.unblock")}
              pendingLabel={t("block.unblockPending")}
              describedBy={`${id}-text ${id}-error`}
              className="min-h-11"
            />
            <FieldError id={`${id}-error`} role="alert">
              {problem === null ? null : t(problem)}
            </FieldError>
          </form>
        </div>
      )}
      <p
        ref={region}
        role="status"
        tabIndex={-1}
        className="border-t bg-card px-4 py-3 text-small text-muted-foreground outline-offset-[-2px] empty:hidden"
      >
        {lifted ? t("block.unblockedDone") : null}
      </p>
    </>
  );
}

// What a refused or failed block or unblock says (T321), in the screen's words. No refusal of a 409 exists for these two;
// the screen words the ones of the contract all the same.
type BlockProblem = `refusal.${
  | "blockForbidden"
  | "gone"
  | "unavailable"
  | "error"
  | (typeof CHAT_REFUSAL_OF)[keyof typeof CHAT_REFUSAL_OF]}`;

function blockProblem(state: ChatActionState): BlockProblem | null {
  switch (state.status) {
    case "refused":
      return `refusal.${CHAT_REFUSAL_OF[state.code]}`;
    case "forbidden":
      return "refusal.blockForbidden";
    case "gone":
    case "unavailable":
      return `refusal.${state.status}`;
    case "invalid":
    case "error":
      return "refusal.error";
    default:
      return null;
  }
}

// "חסימת איש קשר" and "ביטול חסימה" (T321), in the customer's details: for an owner or an administrator. A contact who is
// not blocked has the button that opens the question (the optional reason, a fixed list, "בלי סיבה" chosen first); one who is
// has "ביטול חסימה", which asks nothing. What was done is said in a status line that takes the focus, since the button
// the person pressed is not there any more (the other takes its place) and the focus would fall to the top of the page.
export function BlockControl({
  businessId,
  conversationId,
  blocked,
}: {
  businessId: string;
  conversationId: string;
  blocked: boolean;
}) {
  const t = useTranslations("Conversations");
  const locale = useLocale();
  const [blockState, blockForm, blocking] = useActionState(block, IDLE);
  const [unblockState, unblockForm] = useActionState(unblock, IDLE);
  const [asking, setAsking] = useState(false);
  // The last thing done, noticed when its answer arrives; it is said only while the chat still is as it left it.
  const [done, setDone] = useState<"blocked" | "unblocked" | null>(null);
  const [seen, setSeen] = useState({ blockState, unblockState });
  if (blockState !== seen.blockState || unblockState !== seen.unblockState) {
    setSeen({ blockState, unblockState });
    if (blockState !== seen.blockState && blockState.status === "blocked") {
      setAsking(false);
      setDone("blocked");
    }
    if (unblockState !== seen.unblockState && unblockState.status === "unblocked") {
      setDone("unblocked");
    }
  }
  const said =
    done === "blocked" && blocked
      ? "blocked"
      : done === "unblocked" && !blocked
        ? "unblocked"
        : null;

  const region = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    if (said === null) return;
    const active = document.activeElement;
    if (active === null || active === document.body) region.current?.focus();
  }, [said]);

  const id = useId();
  const reasons = [...BLOCK_REASONS, "none"] as const;
  const askProblem = blockProblem(blockState);
  const unblockProblem = blockProblem(unblockState);
  const hidden = (
    <>
      <input type="hidden" name="locale" value={locale} />
      <input type="hidden" name="business" value={businessId} />
      <input type="hidden" name="conversation" value={conversationId} />
    </>
  );

  return (
    <div className="flex flex-col gap-2" data-block-control={blocked ? "blocked" : "open"}>
      {blocked ? (
        <form action={unblockForm} className="flex flex-col items-start gap-1">
          {hidden}
          <SubmitButton
            variant="secondary"
            label={t("block.unblock")}
            pendingLabel={t("block.unblockPending")}
            describedBy={`${id}-unblock-error`}
            className="min-h-11"
          />
          <FieldError id={`${id}-unblock-error`} role="alert">
            {unblockProblem === null ? null : t(unblockProblem)}
          </FieldError>
        </form>
      ) : (
        <>
          <Button
            type="button"
            variant="secondary"
            className="min-h-11 self-start"
            aria-haspopup="dialog"
            onClick={() => setAsking(true)}
          >
            {t("block.button")}
          </Button>
          <Dialog
            open={asking}
            onClose={() => setAsking(false)}
            title={t("block.dialogTitle")}
            description={t("block.dialogText")}
            busy={blocking}
          >
            <form action={blockForm} className="flex flex-col gap-4" data-block-form>
              {hidden}
              <fieldset
                className="flex min-w-0 flex-col"
                disabled={blocking}
                aria-describedby={`${id}-error`}
              >
                <legend className="mb-1 text-sm font-medium">{t("block.reasonLegend")}</legend>
                {reasons.map((reason) => (
                  <Radio
                    key={reason}
                    name="reason"
                    value={reason === "none" ? "" : reason}
                    defaultChecked={reason === "none"}
                    className="justify-start"
                  >
                    {t(`block.reasons.${reason}`)}
                  </Radio>
                ))}
              </fieldset>
              <FieldError id={`${id}-error`} role="alert">
                {askProblem === null ? null : t(askProblem)}
              </FieldError>
              <div className="flex flex-wrap justify-end gap-2">
                <Button
                  type="button"
                  variant="secondary"
                  onClick={() => setAsking(false)}
                  disabled={blocking}
                  data-autofocus=""
                >
                  {t("block.cancel")}
                </Button>
                <SubmitButton
                  variant="destructive"
                  label={t("block.confirm")}
                  pendingLabel={t("block.pending")}
                />
              </div>
            </form>
          </Dialog>
        </>
      )}
      <p
        ref={region}
        role="status"
        tabIndex={-1}
        className="rounded-md text-small text-muted-foreground outline-offset-4 empty:hidden"
      >
        {said === null
          ? null
          : said === "blocked"
            ? t("block.blockedDone")
            : t("block.unblockedDone")}
      </p>
    </div>
  );
}
