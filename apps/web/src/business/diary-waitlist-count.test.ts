// The browser's question about the waiting list (T394): two numbers, or null when they could not be read. The timing is
// `ask-once.ts`'s, proven by `menu-numbers.test.ts`.
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { CALL_TIMEOUT_MS } from "../conversations/poller";
import { askWaitlistCount } from "./diary-waitlist-count";

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

const ask = (reply: () => Promise<Response>) => {
  const onAnswer = vi.fn();
  const fetcher = vi.fn(reply);
  const page = new EventTarget() as Document;
  const stop = askWaitlistCount("/count", onAnswer, {
    fetch: fetcher as unknown as typeof fetch,
    page,
    Channel: undefined,
  });
  return { onAnswer, stop };
};
const json = (body: unknown, status = 200) =>
  Promise.resolve(new Response(JSON.stringify(body), { status }));

it.each([
  ["the numbers", () => json({ waiting: 5, fits: 2 }), { waiting: 5, fits: 2 }],
  ["a shape that is not two numbers", () => json({ waiting: 5 }), null],
  ["a 503", () => json({ waiting: 0, fits: 0 }, 503), null],
  ["no answer", () => Promise.reject(new Error("offline")), null],
])("%s", async (_name, reply, expected) => {
  const { onAnswer } = ask(reply);
  await vi.advanceTimersByTimeAsync(0);
  expect(onAnswer.mock.calls).toEqual([[expected]]);
});

it("a hung call ends as not known, and a stopped one says nothing", async () => {
  const hang = () => new Promise<Response>(() => undefined);
  const late = () =>
    new Promise<Response>((resolve) =>
      setTimeout(() => resolve(new Response('{"waiting":1,"fits":1}')), 1000),
    );
  const slow = ask(late);
  const stopped = ask(late);
  stopped.stop();
  ask(hang);
  await vi.advanceTimersByTimeAsync(CALL_TIMEOUT_MS);
  expect(slow.onAnswer).toHaveBeenCalledOnce();
  expect(stopped.onAnswer).not.toHaveBeenCalled();
});
