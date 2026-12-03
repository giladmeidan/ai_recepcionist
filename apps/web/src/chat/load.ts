import "server-only";
import { readChat, readVersions, type ChatView, type VersionChoice } from "../api/chat";
import { AuthUnavailableError, redirectToSignIn, requireUser } from "../auth/session";
import type { AppLocale } from "../i18n/locale";
import { playgroundPath } from "./paths";

// What the playground page needs from the API: the versions a chat can start on, and the chat named in the
// address, if any. The layout above has already decided the 404 of the business and the sign-in, so what is
// left here is the page's own error state. A chat that is not there (another business's too) is not an
// error of the page: the page says so and offers a new one.
export type PlaygroundData =
  | { status: "error" }
  | {
      status: "ok";
      versions: VersionChoice[];
      truncated: boolean;
      // The chat of the address and what became of it.
      chat:
        { status: "none" } | { status: "ok"; view: ChatView } | { status: "gone" | "unreadable" };
    };

export async function loadPlayground(
  locale: AppLocale,
  businessId: string,
  chatId: string | null,
): Promise<PlaygroundData> {
  const path = playgroundPath(businessId);
  let accessToken: string;
  try {
    ({ accessToken } = await requireUser(locale, path));
  } catch (error) {
    if (error instanceof AuthUnavailableError) return { status: "error" };
    throw error;
  }
  const [versions, chat] = await Promise.all([
    readVersions(accessToken, businessId),
    chatId === null ? null : readChat(accessToken, businessId, chatId),
  ]);
  if (versions.status === "unauthenticated" || chat?.status === "unauthenticated") {
    return redirectToSignIn(locale, path);
  }
  if (versions.status !== "ok") return { status: "error" };
  return {
    status: "ok",
    versions: versions.versions,
    truncated: versions.truncated,
    chat:
      chat === null
        ? { status: "none" }
        : chat.status === "ok"
          ? { status: "ok", view: chat.chat }
          : { status: chat.status === "not_found" ? "gone" : "unreadable" },
  };
}
