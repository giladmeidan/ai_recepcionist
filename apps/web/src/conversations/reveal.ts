// A customer's full number on the screen (T367): held in the screen's memory only, never in an address or storage, for the
// chat that is open. It goes when another chat is opened, and a late answer for a chat that was left is dropped. No React.
import { CALL_TIMEOUT_MS } from "./poller";

export type Reveal =
  | { status: "hidden" | "asking" | "no_phone" | "forbidden" | "failed" }
  | { status: "shown"; phone: string };

// `ticket` counts the openings of chats: an answer is for the opening it was asked in.
export type Held = { chat: string | null; ticket: number; reveal: Reveal };

export const hidden = (chat: string | null, ticket = 0): Held => ({
  chat,
  ticket,
  reveal: { status: "hidden" },
});

export const forChat = (held: Held, chat: string | null): Held =>
  held.chat === chat ? held : hidden(chat, held.ticket + 1);

export const answered = (held: Held, ticket: number, reveal: Reveal): Held =>
  held.ticket === ticket ? { ...held, reveal } : held;

// The server action's answer. One with no answer is a failure the person can try again: a navigation while it is on its
// way leaves the framework's promise unsettled for good.
export function numberAnswer(asked: Promise<Reveal>): Promise<Reveal> {
  let timer: ReturnType<typeof setTimeout>;
  const given = new Promise<Reveal>((resolve) => {
    timer = setTimeout(() => resolve({ status: "failed" }), CALL_TIMEOUT_MS);
  });
  return Promise.race([asked, given]).finally(() => clearTimeout(timer));
}
