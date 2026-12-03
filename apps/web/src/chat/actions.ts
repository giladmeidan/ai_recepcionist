"use server";

import { readChat, startChat } from "../api/chat";
import { redirectToSignIn } from "../auth/session";
import { openAction } from "../business/action-context";
import { parseBusinessId } from "../business/id";
import { playgroundPath } from "./paths";
import type { TurnView } from "./sse";

// The two calls the playground makes from the browser besides the send (which streams, `relay.ts`): starting
// a chat and reading it again. Both are server actions in the style of the details forms: the form holds
// `locale` and `business`, the session is checked on the server, and what comes back is plain data.
export type StartState =
  | { status: "ok"; chat: { id: string; version: number; greeting: string } }
  | { status: "not_published" | "not_found" | "unavailable" | "error" };

export type ReadState =
  | { status: "ok"; turns: TurnView[]; running: boolean }
  | { status: "not_found" | "unavailable" | "error" };

// `""` is the live version. Anything but plain digits is refused here: the API would refuse it too.
function versionOf(value: FormDataEntryValue | null): number | null | "invalid" {
  if (value === null || value === "") return null;
  if (typeof value !== "string" || !/^[1-9]\d{0,9}$/.test(value)) return "invalid";
  const version = Number(value);
  return version <= 2_147_483_647 ? version : "invalid";
}

export async function startChatAction(formData: FormData): Promise<StartState> {
  const version = versionOf(formData.get("version"));
  if (version === "invalid") return { status: "error" };
  const context = await openAction(formData, playgroundPath);
  if (context.status !== "ok") return context;
  const result = await startChat(context.accessToken, context.businessId, version);
  switch (result.status) {
    case "ok":
      return {
        status: "ok",
        chat: {
          id: result.chat.conversation_id,
          version: result.chat.version,
          greeting: result.chat.greeting,
        },
      };
    case "unauthenticated":
      return redirectToSignIn(context.locale, context.path);
    default:
      return result;
  }
}

export async function readChatAction(formData: FormData): Promise<ReadState> {
  const chat = parseBusinessId(formData.get("chat"));
  if (chat === null) return { status: "not_found" };
  const context = await openAction(formData, playgroundPath);
  if (context.status !== "ok") return context;
  const result = await readChat(context.accessToken, context.businessId, chat);
  switch (result.status) {
    case "ok":
      return { status: "ok", turns: result.chat.turns, running: result.chat.running };
    case "unauthenticated":
      return redirectToSignIn(context.locale, context.path);
    default:
      return result;
  }
}
