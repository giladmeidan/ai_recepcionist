// What the sidebar shows of the business's state, asked once after a move between its pages (T371): the layout, which
// first gave it, does not run again then. No React, so a test proves the timing.
import { askOnce, type AskDeps } from "./ask-once";

export type MenuNumbers = {
  // Suggestions that wait for a decision, and customers who wait for a person. Null is "not known"; 0 is also for who gets no badge.
  suggestions: number | null;
  chats: number | null;
  // Whether the business books in our own diary. Null is "not known".
  diary: boolean | null;
};

function numbers(body: unknown): MenuNumbers | null {
  if (typeof body !== "object" || body === null) return null;
  const { suggestions, chats, diary } = body as Record<string, unknown>;
  const count = (value: unknown) =>
    typeof value === "number" && Number.isInteger(value) && value >= 0 ? value : null;
  return {
    suggestions: count(suggestions),
    chats: count(chats),
    diary: typeof diary === "boolean" ? diary : null,
  };
}

// Asks the route once and hands over a good answer; any other says nothing, and the sidebar keeps what it shows. The
// returned function aborts it (`ask-once.ts`).
export function askMenu(
  url: string,
  onAnswer: (answer: MenuNumbers) => void,
  deps: AskDeps = {},
): () => void {
  return askOnce(
    url,
    numbers,
    (answer) => {
      if (answer !== null) onAnswer(answer);
    },
    deps,
  );
}
