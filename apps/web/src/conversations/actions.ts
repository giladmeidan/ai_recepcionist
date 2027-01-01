"use server";

import { refresh } from "next/cache";
import {
  blockContact,
  resumeChat,
  revealPhone,
  sendReply,
  takeOverChat,
  unblockContact,
  type RefusalCode,
} from "../api/conversations";
import { redirectToSignIn } from "../auth/session";
import { openAction } from "../business/action-context";
import { parseBusinessId } from "../business/id";
import { BLOCK_REASONS, REPLY_MAX_CHARS } from "./constants";
import { conversationsPath } from "./params";
import type { Reveal } from "./reveal";

const pathOf = (id: string) => conversationsPath(id);

// What the screen shows after a button of a chat. The words are the screen's, from the code; nothing the API said and
// nothing the person wrote comes back.
export type ChatActionState =
  | { status: "idle" }
  // The reply was stored (the worker sends it); the box is empty again.
  | { status: "sent" }
  // Resume / take over done.
  | { status: "resumed" | "took_over" }
  // Block / unblock done (T321); a repeat of either is the same to the person.
  | { status: "blocked" | "unblocked" }
  // The API refused and wrote nothing.
  | { status: "refused"; code: RefusalCode }
  | { status: "invalid" | "forbidden" | "gone" | "unavailable" | "error" };

type Failure = { status: string; code?: RefusalCode };

function failed(result: Failure): ChatActionState {
  switch (result.status) {
    case "refused":
      return { status: "refused", code: result.code as RefusalCode };
    case "invalid":
    case "forbidden":
    case "unavailable":
      return { status: result.status };
    case "not_found":
      return { status: "gone" };
    default:
      return { status: "error" };
  }
}

const KEY = /^[A-Za-z0-9_-]{1,64}$/;

// The reply box. The form holds `locale`, `business`, `conversation`, `client_key` (made in the browser, one per reply and
// the same for a retry) and `text`. The text is checked here for the limits the API checks again.
export async function replyAction(
  _previous: ChatActionState,
  formData: FormData,
): Promise<ChatActionState> {
  const conversation = parseBusinessId(formData.get("conversation"));
  const key = formData.get("client_key");
  const text = formData.get("text");
  if (conversation === null || typeof key !== "string" || !KEY.test(key))
    return { status: "error" };
  if (typeof text !== "string" || text.trim() === "" || text.length > REPLY_MAX_CHARS) {
    return { status: "invalid" };
  }
  const context = await openAction(formData, pathOf);
  if (context.status !== "ok") return context;
  const result = await sendReply(context.accessToken, context.businessId, conversation, {
    text,
    clientKey: key,
  });
  if (result.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
  if (result.status !== "ok") {
    // A refusal says the chat is not what the page showed: draw it again.
    if (result.status === "refused") refresh();
    return failed(result);
  }
  refresh();
  return { status: "sent" };
}

// "החזרת השיחה למזכירה".
export async function resumeAction(
  _previous: ChatActionState,
  formData: FormData,
): Promise<ChatActionState> {
  const conversation = parseBusinessId(formData.get("conversation"));
  if (conversation === null) return { status: "error" };
  const context = await openAction(formData, pathOf);
  if (context.status !== "ok") return context;
  const result = await resumeChat(context.accessToken, context.businessId, conversation);
  if (result.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
  if (result.status !== "ok") {
    if (result.status === "refused") refresh();
    return failed(result);
  }
  refresh();
  return { status: "resumed" };
}

// "השתלטות".
export async function takeOverAction(
  _previous: ChatActionState,
  formData: FormData,
): Promise<ChatActionState> {
  const conversation = parseBusinessId(formData.get("conversation"));
  if (conversation === null) return { status: "error" };
  const context = await openAction(formData, pathOf);
  if (context.status !== "ok") return context;
  const result = await takeOverChat(context.accessToken, context.businessId, conversation);
  if (result.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
  if (result.status !== "ok") {
    if (result.status === "refused") refresh();
    return failed(result);
  }
  refresh();
  return { status: "took_over" };
}

// "חסימה" (T321): the form's `reason` is one of the four codes or empty (no reason). Anything else is not sent.
export async function blockAction(
  _previous: ChatActionState,
  formData: FormData,
): Promise<ChatActionState> {
  const conversation = parseBusinessId(formData.get("conversation"));
  if (conversation === null) return { status: "error" };
  const asked = formData.get("reason");
  const reason = BLOCK_REASONS.find((code) => code === asked) ?? null;
  if (asked !== null && asked !== "" && reason === null) return { status: "invalid" };
  const context = await openAction(formData, pathOf);
  if (context.status !== "ok") return context;
  const result = await blockContact(context.accessToken, context.businessId, conversation, reason);
  if (result.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
  if (result.status !== "ok") return failed(result);
  refresh();
  return { status: "blocked" };
}

// "ביטול חסימה" (T321): no reason, no question.
export async function unblockAction(
  _previous: ChatActionState,
  formData: FormData,
): Promise<ChatActionState> {
  const conversation = parseBusinessId(formData.get("conversation"));
  if (conversation === null) return { status: "error" };
  const context = await openAction(formData, pathOf);
  if (context.status !== "ok") return context;
  const result = await unblockContact(context.accessToken, context.businessId, conversation);
  if (result.status === "unauthenticated") return redirectToSignIn(context.locale, context.path);
  if (result.status !== "ok") return failed(result);
  refresh();
  return { status: "unblocked" };
}

// "הצגת המספר" (T367): the full number of this chat's customer, for the screen's memory only. The API decides who may
// read it and records each one it answers. Nothing is drawn again, and nothing here logs.
export async function revealPhoneAction(formData: FormData): Promise<Reveal> {
  const conversation = parseBusinessId(formData.get("conversation"));
  if (conversation === null) return { status: "failed" };
  const context = await openAction(formData, pathOf);
  if (context.status !== "ok") return { status: "failed" };
  const result = await revealPhone(context.accessToken, context.businessId, conversation);
  switch (result.status) {
    case "ok":
      return { status: "shown", phone: result.phone };
    case "unauthenticated":
      return redirectToSignIn(context.locale, context.path);
    case "no_phone":
    case "forbidden":
      return { status: result.status };
    default:
      return { status: "failed" };
  }
}
