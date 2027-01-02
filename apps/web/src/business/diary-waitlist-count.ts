// How many wait on the waiting list, and how many of them fit a free time (T394): asked from the browser once the page
// is drawn, so neither "סקירה" nor "יומן" waits for the look over the diary. Two numbers and nothing else.
import { askOnce, type AskDeps } from "../conversations/ask-once";
import type { WaitlistCount } from "../api/diary-waitlist";

const whole = (value: unknown): value is number =>
  typeof value === "number" && Number.isInteger(value) && value >= 0;

function countOf(body: unknown): WaitlistCount | null {
  if (typeof body !== "object" || body === null) return null;
  const { waiting, fits } = body as Record<string, unknown>;
  return whole(waiting) && whole(fits) ? { waiting, fits } : null;
}

// Null: it could not be read.
export const askWaitlistCount = (
  url: string,
  onAnswer: (count: WaitlistCount | null) => void,
  deps?: AskDeps,
) => askOnce(url, countOf, onAnswer, deps);
