import "server-only";
import { notFound } from "next/navigation";
import { readChat, readInbox, type InboxDetail, type InboxPage } from "../api/conversations";
import { AuthUnavailableError, redirectToSignIn, requireUser } from "../auth/session";
import type { AppLocale } from "../i18n/locale";
import { conversationsPath, type InboxQuery } from "./params";

// What the screen of "שיחות" needs: the page of the list and the chat opened. The layout above has decided 404 and sign-in;
// what is left is the page's own error state. A chat that cannot be read is no reason to lose the list: the list stays and
// the part that failed says so (`detail`: "gone" when the chat is not there any more, "error" when it could not be read).
export type ConversationsData =
  | { status: "error" }
  | {
      status: "ok";
      page: InboxPage;
      chosen: string | null;
      detail: InboxDetail | null;
      detailProblem: "gone" | "error" | null;
    };

export async function loadConversations(
  locale: AppLocale,
  businessId: string,
  query: InboxQuery,
): Promise<ConversationsData> {
  const path = conversationsPath(businessId, query);
  let accessToken: string;
  try {
    ({ accessToken } = await requireUser(locale, path));
  } catch (error) {
    if (error instanceof AuthUnavailableError) return { status: "error" };
    throw error;
  }
  const list = await readInbox(accessToken, businessId, query);
  if (list.status === "unauthenticated") return redirectToSignIn(locale, path);
  if (list.status === "not_found") notFound();
  if (list.status !== "ok") return { status: "error" };
  // Only the chat the address names is opened: with none, the list alone (T327), so the screen is not crowded by default.
  const chosen = query.chat;
  if (chosen === null) {
    return { status: "ok", page: list.page, chosen: null, detail: null, detailProblem: null };
  }
  const chat = await readChat(accessToken, businessId, chosen);
  if (chat.status === "unauthenticated") return redirectToSignIn(locale, path);
  if (chat.status === "ok") {
    return { status: "ok", page: list.page, chosen, detail: chat.detail, detailProblem: null };
  }
  return {
    status: "ok",
    page: list.page,
    chosen,
    detail: null,
    detailProblem: chat.status === "not_found" ? "gone" : "error",
  };
}
